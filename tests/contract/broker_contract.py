"""The contract every broker adapter must satisfy.

To test an adapter, subclass BrokerAdapterContract in a test module and provide a `harness`
fixture holding a disconnected, flat adapter that supports the XAUUSD symbol.
"""

import asyncio
import contextlib
import inspect
from collections.abc import Awaitable, Callable
from decimal import Decimal as D
from typing import Any, Protocol

import pytest

from adapters.brokers.base import BrokerAdapter
from core.domain.enums import OrderStatus, Side
from core.domain.market import MarketTick
from core.domain.orders import Order, OrderRequest
from core.domain.portfolio import AccountSnapshot
from core.execution.errors import (
    BrokerNotConnectedError,
    DuplicateOrderError,
    OrderNotCancellableError,
    OrderNotFoundError,
    OrderRejectedError,
    QuoteUnavailableError,
)
from tests import factories as make

OPEN = {OrderStatus.CREATED, OrderStatus.SUBMITTED}


class BrokerHarness(Protocol):
    """Gives the suite control over the market behind an adapter."""

    @property
    def broker(self) -> BrokerAdapter: ...

    async def publish(self, tick: MarketTick) -> None:
        """Make this the latest quote. Called before any order is submitted."""
        ...

    async def fill_open_orders(self) -> None:
        """Cause every open order to be filled as far as the adapter permits."""
        ...


def close_request(key: str = "close-1", quantity: D = D("0.10")) -> OrderRequest:
    """A reduce-only sell, the exit for the default buy."""
    decision = make.risk_decision(
        decision_id=f"decision-{key}",
        side=Side.SELL,
        reduce_only=True,
        approved_quantity=quantity,
        maximum_loss=D(0),
        stop_loss=None,
    )
    return make.order_request(
        idempotency_key=key,
        side=Side.SELL,
        quantity=quantity,
        stop_loss=None,
        take_profit=None,
        risk_decision=decision,
    )


class BrokerAdapterContract:
    @pytest.fixture
    async def broker(self, harness: BrokerHarness) -> BrokerAdapter:
        """The adapter under test, connected and with a quote."""
        await harness.broker.connect()
        await harness.publish(make.tick())
        return harness.broker

    async def open_position(self, harness: BrokerHarness) -> Order:
        order = await harness.broker.submit_order(make.order_request())
        await harness.fill_open_orders()
        return await harness.broker.get_order(order.order_id)

    # Interface and connection

    def test_implements_the_async_interface(self, harness: BrokerHarness) -> None:
        assert isinstance(harness.broker, BrokerAdapter)
        for name in (n for n in vars(BrokerAdapter) if not n.startswith("_")):
            assert inspect.iscoroutinefunction(getattr(harness.broker, name)), name

    @pytest.mark.parametrize("reconnect", [False, True], ids=["never-connected", "disconnected"])
    @pytest.mark.parametrize(
        "call",
        [
            lambda b: b.get_account(),
            lambda b: b.get_positions(),
            lambda b: b.get_quote(make.SYMBOL),
            lambda b: b.submit_order(make.order_request()),
            lambda b: b.cancel_order("any"),
            lambda b: b.get_order("any"),
        ],
        ids=["account", "positions", "quote", "submit", "cancel", "order"],
    )
    async def test_calls_need_a_connection(
        self,
        harness: BrokerHarness,
        call: Callable[[BrokerAdapter], Awaitable[Any]],
        reconnect: bool,
    ) -> None:
        if reconnect:
            await harness.broker.connect()
            await harness.broker.disconnect()
        with pytest.raises(BrokerNotConnectedError):
            await call(harness.broker)

    async def test_connect_and_disconnect_can_be_repeated(self, harness: BrokerHarness) -> None:
        await harness.broker.disconnect()
        await harness.broker.connect()
        await harness.broker.connect()
        await harness.broker.get_account()
        await harness.broker.disconnect()
        await harness.broker.disconnect()

    async def test_reconnecting_keeps_orders_and_positions(
        self, harness: BrokerHarness, broker: BrokerAdapter
    ) -> None:
        filled = await self.open_position(harness)
        positions = await broker.get_positions()
        await broker.disconnect()
        await broker.connect()
        assert await broker.get_order(filled.order_id) == filled
        assert await broker.get_positions() == positions

    # Account and quotes

    async def test_new_account_is_flat(self, broker: BrokerAdapter) -> None:
        account = await broker.get_account()
        assert isinstance(account, AccountSnapshot)
        assert account.margin_used == 0
        assert await broker.get_positions() == ()

    async def test_latest_quote_is_returned(
        self, harness: BrokerHarness, broker: BrokerAdapter
    ) -> None:
        newer = make.tick(tick_id="tick-2", bid=D("2001.00"), ask=D("2001.30"))
        await harness.publish(newer)
        quote = await broker.get_quote(make.SYMBOL)
        assert (quote.bid, quote.ask) == (newer.bid, newer.ask)

    async def test_unknown_symbol_has_no_quote(self, broker: BrokerAdapter) -> None:
        with pytest.raises(QuoteUnavailableError):
            await broker.get_quote("UNKNOWN")

    # Submitting

    async def test_submitted_order_can_be_retrieved(self, broker: BrokerAdapter) -> None:
        request = make.order_request()
        order = await broker.submit_order(request)
        assert order.request == request
        assert order.status is not OrderStatus.REJECTED
        assert (await broker.get_order(order.order_id)).request == request

    async def test_different_keys_create_different_orders(self, broker: BrokerAdapter) -> None:
        first = await broker.submit_order(make.order_request())
        await broker.cancel_order(first.order_id)
        second = await broker.submit_order(make.order_request(idempotency_key="key-2"))
        assert first.order_id != second.order_id

    async def test_refused_order_is_rejected_and_recorded(self, broker: BrokerAdapter) -> None:
        request = make.order_request(
            symbol="UNKNOWN", risk_decision=make.risk_decision(symbol="UNKNOWN")
        )
        with pytest.raises(OrderRejectedError) as first:
            await broker.submit_order(request)
        rejected = first.value.order
        assert rejected.status is OrderStatus.REJECTED
        assert await broker.get_order(rejected.order_id) == rejected

        with pytest.raises(OrderRejectedError) as repeated:
            await broker.submit_order(request)
        assert repeated.value.order == rejected

    # Duplicates

    async def test_repeated_request_returns_the_same_order(
        self, harness: BrokerHarness, broker: BrokerAdapter
    ) -> None:
        first = await broker.submit_order(make.order_request())
        assert (await broker.submit_order(make.order_request())).order_id == first.order_id

        await harness.fill_open_orders()
        filled = await broker.submit_order(make.order_request())
        assert filled.order_id == first.order_id
        assert filled.status is OrderStatus.FILLED

        await harness.fill_open_orders()
        (position,) = await broker.get_positions()
        assert position.quantity == D("0.10")

    async def test_concurrent_duplicates_create_one_order(
        self, harness: BrokerHarness, broker: BrokerAdapter
    ) -> None:
        orders = await asyncio.gather(
            *(broker.submit_order(make.order_request()) for _ in range(10))
        )
        assert len({order.order_id for order in orders}) == 1
        await harness.fill_open_orders()
        (position,) = await broker.get_positions()
        assert position.quantity == D("0.10")

    async def test_key_cannot_be_reused_for_a_different_request(
        self, harness: BrokerHarness, broker: BrokerAdapter
    ) -> None:
        original = await broker.submit_order(make.order_request())
        with pytest.raises(DuplicateOrderError):
            await broker.submit_order(make.order_request(quantity=D("0.05")))
        assert (await broker.get_order(original.order_id)).request == original.request
        await harness.fill_open_orders()
        (position,) = await broker.get_positions()
        assert position.quantity == D("0.10")

    # Cancelling

    async def test_cancelled_order_never_fills(
        self, harness: BrokerHarness, broker: BrokerAdapter
    ) -> None:
        order = await broker.submit_order(make.order_request())
        assert order.status in OPEN
        cancelled = await broker.cancel_order(order.order_id)
        assert cancelled.status is OrderStatus.CANCELLED
        assert await broker.cancel_order(order.order_id) == cancelled

        await harness.fill_open_orders()
        assert await broker.get_order(order.order_id) == cancelled
        assert await broker.get_positions() == ()

    async def test_filled_order_cannot_be_cancelled(
        self, harness: BrokerHarness, broker: BrokerAdapter
    ) -> None:
        filled = await self.open_position(harness)
        with pytest.raises(OrderNotCancellableError):
            await broker.cancel_order(filled.order_id)
        assert await broker.get_order(filled.order_id) == filled

    async def test_unknown_order_is_not_found(self, broker: BrokerAdapter) -> None:
        with pytest.raises(OrderNotFoundError):
            await broker.get_order("unknown")
        with pytest.raises(OrderNotFoundError):
            await broker.cancel_order("unknown")

    # Positions

    async def test_position_matches_the_filled_order(
        self, harness: BrokerHarness, broker: BrokerAdapter
    ) -> None:
        filled = await self.open_position(harness)
        assert filled.status is OrderStatus.FILLED
        (position,) = await broker.get_positions()
        assert (position.symbol, position.side) == (make.SYMBOL, Side.BUY)
        assert position.quantity == filled.filled_quantity
        assert position.average_entry_price == filled.average_fill_price
        assert (position.stop_loss, position.take_profit) == (D("1995"), D("2010"))

    async def test_reduce_only_order_shrinks_then_closes_a_position(
        self, harness: BrokerHarness, broker: BrokerAdapter
    ) -> None:
        await self.open_position(harness)
        await broker.submit_order(close_request("close-1", D("0.04")))
        await harness.fill_open_orders()
        (position,) = await broker.get_positions()
        assert (position.side, position.quantity) == (Side.BUY, D("0.06"))

        await broker.submit_order(close_request("close-2", D("0.06")))
        await harness.fill_open_orders()
        assert await broker.get_positions() == ()

    async def test_reduce_only_order_cannot_open_a_position(
        self, harness: BrokerHarness, broker: BrokerAdapter
    ) -> None:
        with contextlib.suppress(OrderRejectedError):
            await broker.submit_order(close_request())
        await harness.fill_open_orders()
        assert await broker.get_positions() == ()

    async def test_competing_reduce_only_orders_cannot_reverse_a_position(
        self, harness: BrokerHarness, broker: BrokerAdapter
    ) -> None:
        await self.open_position(harness)
        for key in ("close-1", "close-2"):
            with contextlib.suppress(OrderRejectedError):
                await broker.submit_order(close_request(key))
        await harness.fill_open_orders()
        assert await broker.get_positions() == ()
