"""Stop-loss and take-profit, checked against results calculated by hand."""

from datetime import timedelta
from decimal import Decimal as D
from typing import Any

import pytest

from adapters.brokers.paper import FullFill, LimitedFill, PaperBroker
from core.domain.enums import FillReason, OrderStatus, Side
from core.domain.market import MarketTick
from core.domain.orders import Fill, Order, OrderRequest
from core.execution.errors import OrderRejectedError
from tests import factories as make


def tick_at(second: int, bid: str = "2000.00") -> MarketTick:
    return make.tick(
        tick_id=f"tick-{second}",
        timestamp=make.NOW + timedelta(seconds=second),
        bid=D(bid),
        ask=D(bid) + D("0.30"),
    )


def entry(side: Side = Side.BUY) -> OrderRequest:
    """0.10 lot with the stop 5 USD and the target 10 USD away."""
    stop, target = (D(1995), D(2010)) if side is Side.BUY else (D(2005), D(1990))
    return make.order_request(
        side=side,
        stop_loss=stop,
        take_profit=target,
        risk_decision=make.risk_decision(side=side, stop_loss=stop),
    )


def leave(second: int, quantity: str = "0.10") -> OrderRequest:
    moment = make.NOW + timedelta(seconds=second)
    return make.close_request(f"close-{second}", D(quantity), timestamp=moment)


async def holding(side: Side = Side.BUY, **overrides: Any) -> tuple[PaperBroker, Order]:
    """A broker whose entry filled at second 1: a buy at 2000.40 or a sell at 1999.90."""
    broker = make.paper_broker(**({"costs": make.execution_costs()} | overrides))
    await broker.connect()
    broker.process_tick(tick_at(0))
    order = await broker.submit_order(entry(side))
    assert broker.process_tick(tick_at(1))
    return broker, order


def summary(fills: tuple[Fill, ...]) -> list[tuple[FillReason, D, D]]:
    return [(fill.reason, fill.quantity, fill.price) for fill in fills]


@pytest.mark.parametrize(
    ("side", "untouched", "trigger", "reason", "price", "balance"),
    [
        # Stop: the market price 0.20 worse. (1994.80 - 2000.40) x 10 - 0.70 = -56.70.
        (Side.BUY, "1995.01", "1995.00", FillReason.STOP_LOSS, "1994.80", "9943.30"),
        # A jump through the stop fills at the market, not at the stop.
        (Side.BUY, "1995.01", "1990.00", FillReason.STOP_LOSS, "1989.80", "9893.30"),
        # A sell closes at the ask: 2004.70 + 0.30. (1999.90 - 2005.20) x 10 - 0.70 = -53.70.
        (Side.SELL, "2004.69", "2004.70", FillReason.STOP_LOSS, "2005.20", "9946.30"),
        # Target: exactly its price. (2010 - 2000.40) x 10 - 0.70 = 95.30.
        (Side.BUY, "2009.99", "2010.00", FillReason.TAKE_PROFIT, "2010", "10095.30"),
        (Side.BUY, "2009.99", "2020.00", FillReason.TAKE_PROFIT, "2010", "10095.30"),
        # (1999.90 - 1990) x 10 - 0.70 = 98.30.
        (Side.SELL, "1989.71", "1989.70", FillReason.TAKE_PROFIT, "1990", "10098.30"),
        (Side.SELL, "1989.71", "1980.00", FillReason.TAKE_PROFIT, "1990", "10098.30"),
    ],
)
async def test_exit_triggers_exactly_at_its_price(
    side: Side, untouched: str, trigger: str, reason: FillReason, price: str, balance: str
) -> None:
    broker, order = await holding(side)
    assert broker.process_tick(tick_at(2, untouched)) == ()
    (fill,) = broker.process_tick(tick_at(3, trigger))
    assert (fill.reason, fill.price, fill.quantity) == (reason, D(price), D("0.10"))
    assert (fill.side, fill.order_id) == (side.opposite, order.order_id)
    assert (fill.commission, fill.timestamp) == (D("0.35"), tick_at(3).timestamp)
    assert await broker.get_positions() == ()
    account = await broker.get_account()
    assert account.balance == account.equity == D(balance)
    assert (await broker.get_order(order.order_id)).filled_quantity == D("0.10")
    assert broker.process_tick(tick_at(4, trigger)) == ()


async def test_position_without_exits_stays_open() -> None:
    broker = make.paper_broker()
    await broker.connect()
    broker.process_tick(tick_at(0))
    await broker.submit_order(make.order_request(take_profit=None))
    broker.process_tick(tick_at(1))
    assert broker.process_tick(tick_at(2, "2500.00")) == ()


async def test_triggered_stop_closes_everything_even_if_the_price_recovers() -> None:
    broker, _ = await holding()
    broker._fill_model = LimitedFill(D("0.04"))
    first = broker.process_tick(tick_at(2, "1995.00"))
    second = broker.process_tick(tick_at(3, "2012.00"))  # even beyond the target
    third = broker.process_tick(tick_at(4, "2000.00"))
    assert summary(first + second + third) == [
        (FillReason.STOP_LOSS, D("0.04"), D("1994.80")),
        (FillReason.STOP_LOSS, D("0.04"), D(2010)),  # no better than the target
        (FillReason.STOP_LOSS, D("0.02"), D("1999.80")),
    ]
    assert await broker.get_positions() == ()


async def test_late_stop_of_a_sell_is_no_better_than_its_target() -> None:
    broker, _ = await holding(Side.SELL)
    broker._fill_model = LimitedFill(D("0.04"))
    broker.process_tick(tick_at(2, "2004.70"))
    (late,) = broker.process_tick(tick_at(3, "1980.00"))
    assert (late.reason, late.price) == (FillReason.STOP_LOSS, D(1990))


class NoLiquidity:
    def quantity(self, remaining: D, tick: MarketTick) -> D:
        return D(0)


async def test_exits_without_liquidity_wait() -> None:
    broker, _ = await holding()
    pending = await broker.submit_order(leave(1))
    broker._fill_model = NoLiquidity()
    assert broker.process_tick(tick_at(2, "2010.00")) == ()  # the target did not fill
    assert not (await broker.get_order(pending.order_id)).is_terminal
    assert broker.process_tick(tick_at(3, "1995.00")) == ()  # the stop triggered
    assert (await broker.get_order(pending.order_id)).status is OrderStatus.CANCELLED
    broker._fill_model = FullFill()
    assert summary(broker.process_tick(tick_at(4, "1996.00"))) == [
        (FillReason.STOP_LOSS, D("0.10"), D("1995.80"))
    ]


async def test_partly_filled_target_waits_and_the_stop_still_protects_the_rest() -> None:
    broker, _ = await holding()
    broker._fill_model = LimitedFill(D("0.06"))
    assert summary(broker.process_tick(tick_at(2, "2010.00"))) == [
        (FillReason.TAKE_PROFIT, D("0.06"), D(2010))
    ]
    assert broker.process_tick(tick_at(3, "2009.00")) == ()
    assert summary(broker.process_tick(tick_at(4, "1995.00"))) == [
        (FillReason.STOP_LOSS, D("0.04"), D("1994.80"))
    ]


@pytest.mark.parametrize("bid", ["1995.00", "2010.00"])
async def test_rest_of_the_entry_is_cancelled_and_cannot_reopen_the_position(bid: str) -> None:
    broker, order = await holding(fill_model=LimitedFill(D("0.04")))
    (fill,) = broker.process_tick(tick_at(2, bid))
    assert (fill.reason is FillReason.ORDER, fill.quantity) == (False, D("0.04"))
    cancelled = await broker.get_order(order.order_id)
    assert (cancelled.status, cancelled.filled_quantity) == (OrderStatus.CANCELLED, D("0.04"))
    assert broker.process_tick(tick_at(3)) == ()
    assert await broker.get_positions() == ()


@pytest.mark.parametrize("bid", ["1995.00", "2010.00"])
@pytest.mark.parametrize("limit", ["0.10", "0.04"])
async def test_pending_exit_is_cancelled_when_an_attached_exit_fills(bid: str, limit: str) -> None:
    broker, _ = await holding()
    broker._fill_model = LimitedFill(D(limit))
    pending = await broker.submit_order(leave(1))
    (fill,) = broker.process_tick(tick_at(2, bid))
    assert fill.reason is not FillReason.ORDER
    assert (await broker.get_order(pending.order_id)).status is OrderStatus.CANCELLED
    remaining = sum((p.quantity for p in await broker.get_positions()), D(0))
    assert remaining == D("0.10") - D(limit)


async def test_no_second_exit_while_a_stop_is_closing_the_position() -> None:
    broker, _ = await holding()
    broker._fill_model = LimitedFill(D("0.04"))
    broker.process_tick(tick_at(2, "1995.00"))
    with pytest.raises(OrderRejectedError, match="STOP_ALREADY_TRIGGERED"):
        await broker.submit_order(leave(2, "0.02"))


async def test_position_that_opens_beyond_its_stop_is_closed_on_the_next_tick() -> None:
    broker = make.paper_broker(costs=make.execution_costs(), fill_model=LimitedFill(D("0.06")))
    await broker.connect()
    broker.process_tick(tick_at(0))
    order = await broker.submit_order(entry())
    (opened,) = broker.process_tick(tick_at(1, "1990.00"))
    assert opened.reason is FillReason.ORDER
    assert (await broker.get_order(order.order_id)).status is OrderStatus.CANCELLED
    assert summary(broker.process_tick(tick_at(2, "1996.00"))) == [
        (FillReason.STOP_LOSS, D("0.06"), D("1995.80"))
    ]


async def test_next_position_starts_with_an_untriggered_stop() -> None:
    broker, _ = await holding()
    broker.process_tick(tick_at(2, "1995.00"))
    broker.process_tick(tick_at(3))
    moment = make.NOW + timedelta(seconds=3)
    await broker.submit_order(
        make.order_request(
            idempotency_key="second",
            timestamp=moment,
            risk_decision=make.risk_decision(timestamp=moment),
        )
    )
    broker.process_tick(tick_at(4))
    assert broker.process_tick(tick_at(5)) == ()
    assert len(await broker.get_positions()) == 1


async def test_exits_work_while_the_client_is_disconnected() -> None:
    broker, _ = await holding()
    await broker.disconnect()
    assert len(broker.process_tick(tick_at(2, "1995.00"))) == 1
    await broker.connect()
    assert await broker.get_positions() == ()
