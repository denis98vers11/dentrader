"""The planned maximum loss compared with what the paper broker really books."""

from datetime import timedelta
from decimal import Decimal as D

import pytest

from core.domain.enums import Side
from core.risk.sizing import PositionSize, size_position
from tests import factories as make


@pytest.mark.parametrize("side", list(Side))
async def test_stopped_trade_loses_exactly_the_plan_when_all_slippage_is_used(side: Side) -> None:
    limits = make.risk_limits()
    broker = make.paper_broker(starting_balance=D("10000"))
    await broker.connect()
    quote = make.tick(tick_id="1", timestamp=make.NOW, bid=D("2000.00"), ask=D("2000.30"))
    broker.process_tick(quote)
    sign = 1 if side is Side.BUY else -1
    stop = D("1998.00") if side is Side.BUY else D("2002.30")
    plan = size_position(
        side=side,
        stop_loss=stop,
        quote=quote,
        account=await broker.get_account(),
        instrument=make.instrument(),
        margin_rate=D("0.05"),
        limits=limits,
    )
    assert isinstance(plan, PositionSize)

    def move(seconds: int, bid: D) -> None:
        moment = make.NOW + timedelta(seconds=seconds)
        tick = make.tick(tick_id=f"t{seconds}", timestamp=moment, bid=bid, ask=bid + D("0.30"))
        broker.process_tick(tick)

    decision = make.risk_decision(
        side=side,
        approved_quantity=plan.quantity,
        maximum_loss=plan.maximum_loss,
        stop_loss=stop,
    )
    await broker.submit_order(
        make.order_request(
            side=side,
            quantity=plan.quantity,
            stop_loss=stop,
            take_profit=None,
            risk_decision=decision,
        )
    )
    half = sign * limits.slippage_allowance / 2
    move(1, D("2000.00") + half)  # entry fills 0.20 worse
    assert (await broker.get_account()).margin_used <= plan.margin

    close = make.close_request(
        quantity=plan.quantity, side=side.opposite, timestamp=make.NOW + timedelta(seconds=2)
    )
    await broker.submit_order(close)
    exit_bid = (stop if side is Side.BUY else stop - D("0.30")) - half
    move(3, exit_bid)  # exit fills 0.20 beyond the stop

    loss = D("10000") - (await broker.get_account()).balance
    commission = plan.quantity * limits.commission_per_lot  # not simulated until GOLD-019
    assert loss + commission == plan.maximum_loss
    assert plan.maximum_loss <= D("10000") * limits.risk_per_trade
