"""The daily state following a paper account through many partly filled trades."""

import random
from datetime import timedelta
from decimal import Decimal as D

import pytest

from adapters.brokers.paper import LimitedFill
from core.domain.enums import Side
from core.domain.portfolio import ClosedTrade, OpenTrade
from core.portfolio.trades import apply_fill
from core.risk.state import start_state, update_state
from tests import factories as make


@pytest.mark.parametrize("seed", range(5))
async def test_state_agrees_with_the_broker_after_every_tick(seed: int) -> None:
    rng, limits = random.Random(seed), make.risk_limits()
    broker = make.paper_broker(fill_model=LimitedFill(D("0.03")))
    await broker.connect()
    broker.process_tick(make.tick(tick_id="0"))
    state = start_state(await broker.get_account())
    lowest, results, trade, cents = D(10000), [], None, 200000
    seen = {"limit": False, "pause": False}
    for second in range(1, 1500):
        cents += rng.randint(-60, 57)
        moment, bid = make.NOW + timedelta(seconds=second), D(cents) / 100
        fills = broker.process_tick(
            make.tick(tick_id=str(second), timestamp=moment, bid=bid, ask=bid + D("0.30"))
        )
        account = await broker.get_account()
        state = update_state(
            state, account=account, fills=fills, contract_size=D(100), limits=limits
        )

        positions = await broker.get_positions()
        held = state.open_trade
        assert (held is None) == (not positions)
        if held is not None:
            assert (held.side, held.quantity) == (positions[0].side, positions[0].quantity)
        lowest = min(lowest, account.equity)
        assert state.daily_limit_hit == (lowest <= D(9900))
        for item in fills:
            result = apply_fill(trade, item, D(100))
            trade = result if isinstance(result, OpenTrade) else None
            if isinstance(result, ClosedTrade):
                results.append(result.net_result)
        if not positions:
            # The broker rounds average prices, so compare to far below a cent.
            assert account.balance == pytest.approx(D(10000) + sum(results), abs=D("1e-15"))
        seen["limit"] |= state.daily_limit_hit
        seen["pause"] |= state.paused_until is not None

        if second % 20 == 0 and not positions:
            side = rng.choice(list(Side))
            stop = bid - 100 if side is Side.BUY else bid + 100
            decision = make.risk_decision(side=side, stop_loss=stop, timestamp=moment)
            await broker.submit_order(
                make.order_request(
                    idempotency_key=f"in-{second}",
                    timestamp=moment,
                    side=side,
                    stop_loss=stop,
                    take_profit=None,
                    risk_decision=decision,
                )
            )
        elif second % 20 == 10 and positions:
            await broker.submit_order(
                make.close_request(
                    f"out-{second}",
                    positions[0].quantity,
                    positions[0].side.opposite,
                    timestamp=moment,
                )
            )
    assert len(results) > 50
    assert seen == {"limit": True, "pause": True}
