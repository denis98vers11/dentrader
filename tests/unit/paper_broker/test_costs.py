"""Slippage, commission and latency, checked against results calculated by hand."""

from datetime import timedelta
from decimal import Decimal as D
from typing import Any

import pytest

from adapters.brokers.paper import LimitedFill, PaperBroker
from core.domain.enums import Side
from core.domain.market import MarketTick
from core.domain.orders import Fill, OrderRequest
from core.execution.errors import OrderRejectedError
from tests import factories as make


def tick_at(milliseconds: int, bid: str = "2000.00") -> MarketTick:
    return make.tick(
        tick_id=f"tick-{milliseconds}",
        timestamp=make.NOW + timedelta(milliseconds=milliseconds),
        bid=D(bid),
        ask=D(bid) + D("0.30"),
    )


async def started(**overrides: Any) -> PaperBroker:
    broker = make.paper_broker(**({"costs": make.execution_costs()} | overrides))
    await broker.connect()
    broker.process_tick(tick_at(0))
    return broker


def entry(side: Side) -> OrderRequest:
    stop = D(1995) if side is Side.BUY else D(2005)
    return make.order_request(
        side=side,
        stop_loss=stop,
        take_profit=None,
        risk_decision=make.risk_decision(side=side, stop_loss=stop),
    )


@pytest.mark.parametrize(
    ("side", "entry_price", "open_equity", "exit_bid", "exit_price", "balance"),
    [
        # 0.10 lot is 10 ounces; each side costs 0.35 USD commission.
        # Buy at 2000.30 + 0.10, sell at 2010.00 - 0.10: 9.50 x 10 - 0.70 = 94.30.
        (Side.BUY, "2000.40", "9995.65", "2010.00", "2009.90", "10094.30"),
        # Sell at 2000.00 - 0.10, buy at 1990.30 + 0.10: 9.50 x 10 - 0.70 = 94.30.
        (Side.SELL, "1999.90", "9995.65", "1990.00", "1990.40", "10094.30"),
        (Side.BUY, "2000.40", "9995.65", "1998.00", "1997.90", "9974.30"),
    ],
)
async def test_round_trip_matches_the_hand_calculation(
    side: Side, entry_price: str, open_equity: str, exit_bid: str, exit_price: str, balance: str
) -> None:
    broker = await started()
    await broker.submit_order(entry(side))
    (opened,) = broker.process_tick(tick_at(1000))
    assert (opened.price, opened.commission) == (D(entry_price), D("0.35"))
    account = await broker.get_account()
    assert (account.balance, account.equity) == (D("9999.65"), D(open_equity))

    close = make.close_request(side=side.opposite, timestamp=make.NOW + timedelta(seconds=1))
    await broker.submit_order(close)
    (closed,) = broker.process_tick(tick_at(2000, exit_bid))
    assert (closed.price, closed.commission) == (D(exit_price), D("0.35"))
    account = await broker.get_account()
    assert account.balance == account.equity == D(balance)


async def test_partial_fills_pay_the_same_commission_together() -> None:
    broker = await started(fill_model=LimitedFill(D("0.03")))
    await broker.submit_order(entry(Side.BUY))
    fills: list[Fill] = []
    for second in range(1, 5):
        fills += broker.process_tick(tick_at(second * 1000))
    assert [fill.commission for fill in fills] == [D("0.105"), D("0.105"), D("0.105"), D("0.035")]
    assert (await broker.get_account()).balance == D("9999.65")


async def test_order_fills_at_the_first_tick_after_the_latency() -> None:
    broker = await started()
    await broker.submit_order(entry(Side.BUY))
    assert broker.process_tick(tick_at(499, "1999.00")) == ()
    (fill,) = broker.process_tick(tick_at(500, "2003.00"))
    assert fill.price == D("2003.40")  # the market moved on while the order was travelling


async def test_latency_applies_to_exits_too() -> None:
    broker = await started()
    await broker.submit_order(entry(Side.BUY))
    broker.process_tick(tick_at(500))
    await broker.submit_order(make.close_request(timestamp=make.NOW + timedelta(milliseconds=600)))
    assert broker.process_tick(tick_at(1099)) == ()
    assert len(broker.process_tick(tick_at(1100))) == 1


async def test_order_can_be_cancelled_while_it_travels() -> None:
    broker = await started()
    order = await broker.submit_order(entry(Side.BUY))
    broker.process_tick(tick_at(100))
    await broker.cancel_order(order.order_id)
    assert broker.process_tick(tick_at(1000)) == ()
    assert (await broker.get_account()).balance == D(10000)


async def test_margin_check_includes_the_slippage() -> None:
    # 2000.40 x 10 ounces x 5% = 1000.20, while the quoted price alone would need 1000.15.
    with pytest.raises(OrderRejectedError, match="INSUFFICIENT_MARGIN"):
        await (await started(starting_balance=D("1000.19"))).submit_order(entry(Side.BUY))
    await (await started(starting_balance=D("1000.20"))).submit_order(entry(Side.BUY))
