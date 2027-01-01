"""Simulation behaviour beyond the shared broker contract."""

import random
from datetime import timedelta
from decimal import Decimal as D
from typing import Any

import pytest

from adapters.brokers.paper import LimitedFill, PaperBroker
from core.domain.enums import FillReason, OrderStatus, Side
from core.domain.errors import DomainValidationError
from core.domain.market import MarketTick
from core.domain.orders import Order, OrderRequest
from core.execution.errors import BrokerError, OrderRejectedError
from tests import factories as make


def tick_at(seconds: int, bid: str = "2000.00", ask: str = "2000.30") -> MarketTick:
    return make.tick(
        tick_id=f"tick-{seconds}",
        timestamp=make.NOW + timedelta(seconds=seconds),
        bid=D(bid),
        ask=D(ask),
    )


def sell_request(**overrides: Any) -> OrderRequest:
    stop, target = D("2005"), D("1990")
    values: dict[str, Any] = {
        "side": Side.SELL,
        "stop_loss": stop,
        "take_profit": target,
        "risk_decision": make.risk_decision(side=Side.SELL, stop_loss=stop),
    }
    return make.order_request(**(values | overrides))


async def started(**overrides: Any) -> PaperBroker:
    broker = make.paper_broker(**overrides)
    await broker.connect()
    broker.process_tick(tick_at(0))
    return broker


async def refusal(broker: PaperBroker, request: OrderRequest) -> str | None:
    with pytest.raises(OrderRejectedError) as caught:
        await broker.submit_order(request)
    return caught.value.order.rejection_reason


# Fills


async def test_order_waits_for_a_later_tick_and_uses_its_price() -> None:
    broker = await started()
    order = await broker.submit_order(make.order_request())
    assert order.status is OrderStatus.SUBMITTED

    same_time = make.tick(tick_id="same-time", bid=D("1999.00"), ask=D("1999.30"))
    assert broker.process_tick(same_time) == ()

    (fill,) = broker.process_tick(tick_at(1, "2001.00", "2001.30"))
    assert (fill.order_id, fill.price, fill.quantity) == (order.order_id, D("2001.30"), D("0.10"))
    assert (await broker.get_order(order.order_id)).average_fill_price == D("2001.30")


async def test_order_dated_after_a_tick_is_not_filled_by_it() -> None:
    broker = await started()
    await broker.submit_order(make.order_request(timestamp=make.NOW + timedelta(seconds=5)))
    assert broker.process_tick(tick_at(5)) == ()
    assert len(broker.process_tick(tick_at(6))) == 1


async def test_partial_fills_accumulate_at_the_average_price() -> None:
    broker = await started(fill_model=LimitedFill(D("0.05")))
    order = await broker.submit_order(make.order_request())

    broker.process_tick(tick_at(1, "2000.00", "2000.20"))
    partial = await broker.get_order(order.order_id)
    assert (partial.status, partial.filled_quantity) == (OrderStatus.PARTIALLY_FILLED, D("0.05"))

    broker.process_tick(tick_at(2, "2000.20", "2000.40"))
    full = await broker.get_order(order.order_id)
    (position,) = await broker.get_positions()
    assert (full.status, full.average_fill_price) == (OrderStatus.FILLED, D("2000.30"))
    assert (position.quantity, position.average_entry_price) == (D("0.10"), D("2000.30"))


async def test_cancelling_a_partial_fill_keeps_the_filled_part() -> None:
    broker = await started(fill_model=LimitedFill(D("0.04")))
    order = await broker.submit_order(make.order_request())
    broker.process_tick(tick_at(1))
    cancelled = await broker.cancel_order(order.order_id)
    assert cancelled.filled_quantity == D("0.04")

    assert broker.process_tick(tick_at(2)) == ()
    (position,) = await broker.get_positions()
    assert position.quantity == D("0.04")


async def test_partial_fill_below_the_minimum_lot_can_still_be_closed() -> None:
    instrument = make.instrument(minimum_lot=D("0.10"))
    broker = await started(instrument=instrument, fill_model=LimitedFill(D("0.04")))
    order = await broker.submit_order(make.order_request())
    broker.process_tick(tick_at(1))
    await broker.cancel_order(order.order_id)
    await broker.submit_order(make.close_request(quantity=D("0.04")))
    broker.process_tick(tick_at(2))
    assert await broker.get_positions() == ()


async def test_market_moves_while_the_client_is_disconnected() -> None:
    broker = await started()
    order = await broker.submit_order(make.order_request())
    await broker.disconnect()
    broker.process_tick(tick_at(1))
    await broker.connect()
    assert (await broker.get_order(order.order_id)).status is OrderStatus.FILLED


@pytest.mark.parametrize("quantity", [D("-0.01"), D("0.11"), D("0.005")])
async def test_invalid_fill_model_output_changes_nothing(quantity: D) -> None:
    class Broken:
        def quantity(self, remaining: D, tick: MarketTick) -> D:
            return quantity

    broker = await started(fill_model=Broken())
    order = await broker.submit_order(make.order_request())
    with pytest.raises(ValueError, match="invalid quantity"):
        broker.process_tick(tick_at(1))
    assert await broker.get_order(order.order_id) == order
    assert broker.fills == ()


# Ticks


async def test_repeated_tick_is_ignored() -> None:
    broker = await started(fill_model=LimitedFill(D("0.04")))
    await broker.submit_order(make.order_request())
    assert len(broker.process_tick(tick_at(1))) == 1
    assert broker.process_tick(tick_at(1)) == ()


async def test_old_and_foreign_ticks_are_errors() -> None:
    broker = await started()
    broker.process_tick(tick_at(2))
    with pytest.raises(ValueError, match="older"):
        broker.process_tick(tick_at(1))
    with pytest.raises(ValueError, match="XAUUSD"):
        broker.process_tick(make.tick(symbol="EURUSD"))
    assert await broker.get_quote(make.SYMBOL) == tick_at(2)


# Account


@pytest.mark.parametrize(
    ("entry", "exit_side", "open_equity", "final_balance"),
    [
        # Buy 0.10 lots at 2000.30: marked at 2000.00, then sold at 2010.00.
        (make.order_request(), Side.SELL, D("9997"), D("10097")),
        # Sell 0.10 lots at 2000.00: marked at 2000.30, then bought at 2010.30.
        (sell_request(), Side.BUY, D("9997"), D("9897")),
    ],
    ids=["buy", "sell"],
)
async def test_round_trip_account_values(
    entry: OrderRequest, exit_side: Side, open_equity: D, final_balance: D
) -> None:
    broker = await started()
    await broker.submit_order(entry)
    broker.process_tick(tick_at(1))

    account = await broker.get_account()
    (position,) = await broker.get_positions()
    assert account.balance == D("10000")
    assert account.equity == open_equity
    assert account.margin_used == position.average_entry_price * D("0.10") * 100 * D("0.05")
    assert account.margin_available == account.equity - account.margin_used
    assert account.timestamp == make.NOW + timedelta(seconds=1)

    await broker.submit_order(make.close_request(side=exit_side))
    broker.process_tick(tick_at(2, "2010.00", "2010.30"))
    account = await broker.get_account()
    assert account.balance == account.equity == account.margin_available == final_balance
    assert account.margin_used == 0


async def test_partial_close_realises_only_the_closed_part() -> None:
    broker = await started()
    await broker.submit_order(make.order_request(take_profit=None))
    broker.process_tick(tick_at(1))
    await broker.submit_order(make.close_request(quantity=D("0.04")))
    broker.process_tick(tick_at(2, "2010.30", "2010.60"))
    account = await broker.get_account()
    assert account.balance == D("10040")  # 10.00 x 0.04 lots x 100
    assert account.equity == D("10100")


# Refusals


@pytest.mark.parametrize(
    ("request_", "reason"),
    [
        (make.order_request(quantity=D("0.005")), "INVALID_QUANTITY"),
        (make.order_request(quantity=D("0.015")), "INVALID_QUANTITY"),
        (make.close_request(), "NO_POSITION_TO_REDUCE"),
        (
            make.order_request(
                stop_loss=D("2000.00"), risk_decision=make.risk_decision(stop_loss=D("2000.00"))
            ),
            "INVALID_EXIT_LEVELS",
        ),
        (make.order_request(take_profit=D("2000.00")), "INVALID_EXIT_LEVELS"),
        (
            sell_request(
                stop_loss=D("2000.30"),
                risk_decision=make.risk_decision(side=Side.SELL, stop_loss=D("2000.30")),
            ),
            "INVALID_EXIT_LEVELS",
        ),
        (sell_request(take_profit=D("2000.30")), "INVALID_EXIT_LEVELS"),
    ],
)
async def test_invalid_orders_are_refused(request_: OrderRequest, reason: str) -> None:
    assert await refusal(await started(), request_) == reason


async def test_order_without_a_quote_is_refused() -> None:
    broker = make.paper_broker()
    await broker.connect()
    assert await refusal(broker, make.order_request()) == "NO_QUOTE"


async def test_margin_must_cover_the_order() -> None:
    required = D("2000.30") * D("0.10") * 100 * D("0.05")
    enough = await started(starting_balance=required)
    await enough.submit_order(make.order_request())
    short = await started(starting_balance=required - D("0.01"))
    assert await refusal(short, make.order_request()) == "INSUFFICIENT_MARGIN"


async def test_second_entry_is_refused_while_the_first_is_pending_or_open() -> None:
    broker = await started()
    await broker.submit_order(make.order_request())
    assert await refusal(broker, sell_request(idempotency_key="k2")) == "ENTRY_ALREADY_PENDING"
    broker.process_tick(tick_at(1))
    assert await refusal(broker, sell_request(idempotency_key="k3")) == "POSITION_ALREADY_OPEN"


async def test_pending_exits_reserve_quantity_until_cancelled() -> None:
    broker = await started()
    await broker.submit_order(make.order_request())
    broker.process_tick(tick_at(1))
    first = await broker.submit_order(make.close_request("c1", D("0.06")))
    assert await refusal(broker, make.close_request("c2", D("0.05"))) == "EXCEEDS_POSITION"
    await broker.cancel_order(first.order_id)
    await broker.submit_order(make.close_request("c3", D("0.10")))


@pytest.mark.parametrize(
    "bad",
    [
        {"currency": "EUR"},
        {"starting_balance": D(0)},
        {"margin_rate": D(0)},
        {"account_id": ""},
        {"started_at": make.NOW.replace(tzinfo=None)},
    ],
)
def test_invalid_setup_is_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        make.paper_broker(**bad)


def test_limited_fill_needs_a_positive_limit() -> None:
    with pytest.raises(DomainValidationError):
        LimitedFill(D(0))


# Whole-system properties


async def random_session(seed: int) -> PaperBroker:
    """Random orders, cancels and ticks, checking the books after every step."""
    rng = random.Random(seed)
    broker = await started(fill_model=LimitedFill(D("0.03")), costs=make.execution_costs())
    orders: list[Order] = []
    for step in range(1, 200):
        action = rng.choice(["entry", "exit", "cancel", "tick", "tick"])
        quantity = D(rng.randint(1, 10)) / 100
        side = rng.choice(list(Side))
        try:
            if action == "entry":
                make_entry = make.order_request if side is Side.BUY else sell_request
                target = D(2003) if side is Side.BUY else D(1997)
                request = make_entry(
                    idempotency_key=f"k{step}", quantity=quantity, take_profit=target
                )
                orders.append(await broker.submit_order(request))
            elif action == "exit":
                request = make.close_request(f"k{step}", quantity, side)
                orders.append(await broker.submit_order(request))
            elif action == "cancel" and orders:
                await broker.cancel_order(rng.choice(orders).order_id)
            elif action == "tick":
                # Now and then far enough to reach a stop-loss or take-profit.
                reach = 1200 if rng.random() < 0.15 else 400
                bid = D(rng.randint(200000 - reach, 200000 + reach)) / 100
                broker.process_tick(tick_at(step, str(bid), str(bid + D("0.30"))))
        except BrokerError:
            pass
        await check_books(broker, orders)
    return broker


async def check_books(broker: PaperBroker, orders: list[Order]) -> None:
    net = sum((f.quantity if f.side is Side.BUY else -f.quantity for f in broker.fills), D(0))
    cash = sum(
        (
            (-f.price if f.side is Side.BUY else f.price) * f.quantity * 100 - f.commission
            for f in broker.fills
        ),
        D(0),
    )
    signed = sum(
        (p.quantity if p.side is Side.BUY else -p.quantity for p in await broker.get_positions()),
        D(0),
    )
    assert signed == net

    quote = await broker.get_quote(make.SYMBOL)
    account = await broker.get_account()
    liquidation = net * 100 * (quote.bid if net > 0 else quote.ask)
    assert abs(account.equity - (D("10000") + cash + liquidation)) < D("1e-15")

    for submitted in orders:
        order = await broker.get_order(submitted.order_id)
        own = [f for f in broker.fills if f.order_id == order.order_id]
        filled = sum((f.quantity for f in own if f.reason is FillReason.ORDER), D(0))
        assert order.filled_quantity == filled


@pytest.mark.parametrize("seed", range(8))
async def test_books_always_balance_and_sessions_are_reproducible(seed: int) -> None:
    first, second = await random_session(seed), await random_session(seed)
    assert {fill.reason for fill in first.fills} == set(FillReason)
    assert first.fills == second.fills
    assert await first.get_account() == await second.get_account()
    assert await first.get_positions() == await second.get_positions()
