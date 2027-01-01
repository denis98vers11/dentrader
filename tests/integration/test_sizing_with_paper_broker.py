"""The planned maximum loss compared with what the paper broker really books."""

from datetime import timedelta
from decimal import Decimal as D

import pytest

from core.domain.enums import Side
from core.risk.sizing import PositionSize, size_position
from tests import factories as make


@pytest.mark.parametrize("drift", [D(0), D("0.50")])
@pytest.mark.parametrize("side", list(Side))
async def test_stopped_trade_loses_the_plan_plus_the_move_before_the_entry(
    side: Side, drift: D
) -> None:
    """With all slippage used. The drift is a known limit: the plan cannot foresee it."""
    limits = make.risk_limits()
    half = limits.slippage_allowance / 2
    costs = make.execution_costs(market_slippage=half, stop_slippage=half)
    broker = make.paper_broker(starting_balance=D("10000"), costs=costs)
    await broker.connect()
    quote = make.tick(tick_id="1", timestamp=make.NOW, bid=D("2000.00"), ask=D("2000.30"))
    broker.process_tick(quote)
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
    move(1, D(2000) + (drift if side is Side.BUY else -drift))  # entry fills 0.20 worse
    if not drift:
        assert (await broker.get_account()).margin_used <= plan.margin

    move(2, stop if side is Side.BUY else stop - D("0.30"))  # the stop fills 0.20 beyond its price

    loss = D("10000") - (await broker.get_account()).balance
    assert loss == plan.maximum_loss + drift * plan.quantity * 100
    assert plan.maximum_loss <= D("10000") * limits.risk_per_trade
