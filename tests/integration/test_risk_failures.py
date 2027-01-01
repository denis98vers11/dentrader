"""The failure scenarios of spec section 19, with the Risk Engine and the paper broker together."""

from datetime import timedelta
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from adapters.brokers.paper import LimitedFill, PaperBroker
from adapters.storage.risk_state import RiskStateFile
from core.domain.enums import OrderStatus, Side
from core.domain.errors import DomainValidationError
from core.domain.orders import Order, OrderRequest
from core.execution.errors import BrokerTimeoutError, OrderRejectedError
from tests import factories as make
from tests.integration.paper_system import MemoryStore, PaperSystem, quote, request_for


class Scenario:
    """A system at 12:00 UTC on a Monday that moves one second per tick."""

    def __init__(self, store: Any = None, **broker: Any) -> None:
        self.system = PaperSystem(
            make.paper_broker(**({"costs": make.execution_costs()} | broker)),
            store or MemoryStore(),
        )
        self.seconds = 0

    async def begin(self) -> PaperSystem:
        await self.system.start(quote(make.NOW, "2000.00"))
        return self.system

    async def move(self, bid: str = "2000.00", seconds: int = 1, **options: Any) -> None:
        self.seconds += seconds
        spread = options.pop("spread", "0.30")
        moment = make.NOW + timedelta(seconds=self.seconds)
        await self.system.process(quote(moment, bid, spread), **options)

    async def buy(self) -> Order:
        decision = await self.system.assess(Side.BUY, f"signal-{self.seconds}")
        assert decision.approved, decision.reason
        return await self.system.submit(decision)


async def reason(system: PaperSystem) -> str:
    return (await system.assess(Side.BUY, "probe")).reason


def kill_reason(system: PaperSystem) -> str | None:
    state = system.risk.state
    assert state is not None
    return None if state.kill_switch is None else state.kill_switch.reason


async def test_feed_loss_blocks_entries_but_the_position_can_be_closed() -> None:
    scenario = Scenario()
    system = await scenario.begin()
    await scenario.buy()
    await scenario.move()
    assert system.positions
    system.features.disconnect()
    assert "FEED_NOT_OK" in await reason(system)
    await system.leave("manual")
    await scenario.move()
    assert system.positions == ()


async def test_stale_feed_blocks_entries() -> None:
    system = await Scenario().begin()
    system.features.advance_to(make.NOW + timedelta(seconds=6))
    assert await reason(system) == "FEED_NOT_OK"


async def test_extreme_spread_blocks_entries() -> None:
    scenario = Scenario()
    system = await scenario.begin()
    await scenario.move(spread="1.01")
    assert await reason(system) == "FEED_NOT_OK,SPREAD_TOO_WIDE"


async def test_broker_timeout_and_repetition_create_one_order() -> None:
    class SlowBroker(PaperBroker):
        """Accepts the first order but its answer is lost."""

        answers = 0

        async def submit_order(self, request: OrderRequest) -> Order:
            order = await super().submit_order(request)
            self.answers += 1
            if self.answers == 1:
                raise BrokerTimeoutError("no answer", idempotency_key=request.idempotency_key)
            return order

    broker = SlowBroker(
        instrument=make.instrument(),
        account_id="paper",
        currency="USD",
        starting_balance=D(10000),
        margin_rate=D("0.05"),
        costs=make.execution_costs(),
        started_at=make.NOW,
    )
    scenario = Scenario()
    scenario.system = PaperSystem(broker, MemoryStore())
    system = await scenario.begin()
    decision = await system.assess(Side.BUY, "signal")
    with pytest.raises(BrokerTimeoutError):
        await system.submit(decision)
    await system.submit(decision)
    await scenario.move()
    assert len(system.fills) == 1
    assert system.positions[0].quantity == decision.approved_quantity
    assert kill_reason(system) is None


async def test_two_approvals_for_one_signal_still_make_one_order() -> None:
    scenario = Scenario()
    system = await scenario.begin()
    first, second = [await system.assess(Side.BUY, "signal") for _ in range(2)]
    assert first.approved
    assert second.approved
    assert await system.submit(first) == await system.submit(second)
    other = await system.assess(Side.BUY, "other signal")
    assert other.reason == "ENTRY_ALREADY_PENDING"


async def test_broker_rejection_leaves_the_state_intact() -> None:
    scenario = Scenario(margin_rate=D(1))  # the broker demands far more margin than configured
    system = await scenario.begin()
    with pytest.raises(OrderRejectedError, match="INSUFFICIENT_MARGIN"):
        await system.submit(await system.assess(Side.BUY, "signal"))
    await scenario.move()
    assert (system.positions, kill_reason(system)) == ((), None)
    assert await reason(system) == "WITHIN_LIMITS"


async def test_order_larger_than_approved_is_impossible() -> None:
    system = await Scenario().begin()
    decision = await system.assess(Side.BUY, "signal")
    request = request_for(decision)
    with pytest.raises(DomainValidationError, match="exceeds approved"):
        make.order_request(
            timestamp=decision.timestamp,
            quantity=request.quantity + D("0.01"),
            stop_loss=decision.stop_loss,
            take_profit=None,
            risk_decision=decision,
        )


async def test_kill_switch_stops_a_partly_filled_entry_and_allows_the_exit() -> None:
    scenario = Scenario(fill_model=LimitedFill(D("0.03")))
    system = await scenario.begin()
    order = await scenario.buy()
    await scenario.move()
    system.risk.activate_kill_switch("manual", system.tick.timestamp)
    await scenario.move()  # one more part fills before the cancellation reaches the broker
    cancelled = await system.broker.get_order(order.order_id)
    assert (cancelled.status, cancelled.filled_quantity) == (OrderStatus.CANCELLED, D("0.06"))
    assert kill_reason(system) == "manual"
    await system.leave("manual")
    for _ in range(3):
        await scenario.move()
    assert system.positions == ()
    assert await reason(system) == "KILL_SWITCH"


async def test_daily_limit_stays_hit_after_the_price_recovers() -> None:
    scenario = Scenario()
    system = await scenario.begin()
    await scenario.buy()
    await scenario.move()
    await scenario.move("1982.00")  # far through the stop: more than 1% lost for a moment
    assert system.account.equity < D(9900)
    await scenario.move()  # the exit fills at the old price
    assert system.positions == ()
    assert system.account.equity > D(9980)
    assert kill_reason(system) is None
    assert await reason(system) == "DAILY_LOSS_LIMIT"


async def test_partly_filled_entry_is_cancelled_when_the_feed_turns_bad() -> None:
    scenario = Scenario(fill_model=LimitedFill(D("0.03")))
    system = await scenario.begin()
    order = await scenario.buy()
    await scenario.move()
    await scenario.move(spread="1.01")
    cancelled = await system.broker.get_order(order.order_id)
    assert (cancelled.status, cancelled.filled_quantity) == (OrderStatus.CANCELLED, D("0.06"))
    await scenario.move()
    assert system.positions[0].quantity == D("0.06")


async def test_lost_fill_stops_entries_until_a_person_has_checked() -> None:
    scenario = Scenario()
    system = await scenario.begin()
    await scenario.buy()
    await scenario.move(lose_fills=True)
    assert str(kill_reason(system)).startswith("UNKNOWN_POSITION")
    await system.leave("manual")
    await scenario.move(lose_fills=True)
    assert system.positions == ()
    assert "KILL_SWITCH" in await reason(system)
    system.risk.reset_kill_switch(
        reason="position closed by hand", account=system.account, positions=system.positions
    )
    await scenario.move()
    assert await reason(system) == "WITHIN_LIMITS"


async def test_restart_with_an_open_position_keeps_managing_it(tmp_path: Path) -> None:
    scenario = Scenario(RiskStateFile(tmp_path / "risk.json"))
    system = await scenario.begin()
    await scenario.buy()
    await scenario.move()
    system.restart_risk()
    await scenario.move("1997.90")  # through the stop
    await scenario.move("1997.90")
    assert system.positions == ()
    assert kill_reason(system) is None
    assert system.risk.state is not None
    assert system.risk.state.consecutive_losses == 1


async def test_damaged_state_file_blocks_entries_after_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "risk.json"
    scenario = Scenario(RiskStateFile(path))
    system = await scenario.begin()
    await scenario.buy()
    await scenario.move()
    path.write_text("{", encoding="utf-8")
    system.restart_risk()
    assert "RISK_STATE_UNAVAILABLE" in await reason(system)
    await system.leave("manual")
    await scenario.move()
    assert system.positions == ()
    assert path.read_text(encoding="utf-8") == "{"
