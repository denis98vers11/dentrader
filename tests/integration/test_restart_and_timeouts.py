"""Stops and restarts the whole system at bad moments, and lets broker calls fail."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from adapters.brokers.paper import FillModel, FullFill, LimitedFill, PaperBroker
from adapters.storage.paper_account import PaperAccountFile
from adapters.storage.risk_state import RiskStateFile
from core.domain.enums import FillReason, OrderStatus, Side
from core.domain.orders import Fill, Order, OrderRequest
from core.domain.portfolio import Position
from core.domain.risk import RiskDecision
from core.domain.signals import StrategyResult
from core.execution.cycle import ExitReason, TradingCycle
from core.execution.errors import BrokerTimeoutError, DuplicateOrderError
from core.features.engine import FeatureEngine
from core.market_data.validator import TickValidator, ValidatedTick
from tests import factories as make
from tests.integration.paper_system import new_manager, quote
from tests.unit.backtesting.test_backtest import Scripted

START = datetime(2027, 1, 4, 14, tzinfo=UTC)
STEP = timedelta(seconds=5)
Prices = Callable[[datetime], str]


def flat(moment: datetime) -> str:
    return "2000.00"


class UnreliableBroker(PaperBroker):
    """Fails the named calls. before loses the request, after only the answer."""

    def __init__(self, **arguments: Any) -> None:
        super().__init__(**arguments)
        self.failures: dict[str, list[str]] = {}

    def _fails(self, call: str, when: str) -> None:
        planned = self.failures.get(call, [])
        if planned and planned[0] == when:
            planned.pop(0)
            raise BrokerTimeoutError(f"{call} did not answer")

    async def submit_order(self, request: OrderRequest) -> Order:
        self._fails("submit", "before")
        order = await super().submit_order(request)
        self._fails("submit", "after")
        return order

    async def get_positions(self) -> tuple[Position, ...]:
        self._fails("positions", "before")
        return await super().get_positions()


class Recorder:
    def __init__(self) -> None:
        self.orders: list[Order] = []
        self.exits: list[ExitReason] = []

    def on_proposal(self, result: StrategyResult) -> None: ...

    def on_decision(self, result: StrategyResult, decision: RiskDecision) -> None: ...

    def on_order(self, order: Order) -> None:
        self.orders.append(order)

    def on_exit(self, reason: ExitReason, position: Position) -> None:
        self.exits.append(reason)


class Desk:
    """One process: everything in memory is new, only the two files remain."""

    def __init__(
        self,
        folder: Path,
        now: datetime = START,
        proposer: Scripted | None = None,
        fill_model: FillModel | None = None,
    ) -> None:
        self.now = now
        self.file = PaperAccountFile(folder / "account.json")
        self.broker = UnreliableBroker(
            instrument=make.instrument(),
            account_id="paper",
            currency="USD",
            starting_balance=D(10000),
            margin_rate=D("0.05"),
            costs=make.execution_costs(),
            started_at=now,
            fill_model=fill_model or FullFill(),
            restored=self.file.load(),
        )
        self.risk = new_manager(RiskStateFile(folder / "risk.json"))
        limits = make.quality_limits(stale_after=timedelta(seconds=20))
        self.validator = TickValidator(make.SYMBOL, limits)
        self.journal = Recorder()
        self.cycle = TradingCycle(
            broker=self.broker,
            risk=self.risk,
            features=FeatureEngine(make.SYMBOL, limits),
            proposer=proposer or Scripted(),
            limits=make.risk_limits(maximum_entry_deviation=D("0.30")),
            journal=self.journal,
        )
        self.cycle.resume(self.broker.fills)
        self.timeouts = 0

    async def step(self, prices: Prices = flat, *, dies_after_broker: bool = False) -> None:
        self.now += STEP
        item = self.validator.check(quote(self.now, prices(self.now)))
        assert isinstance(item, ValidatedTick)
        fills = self.broker.process_tick(item.tick)
        if self.risk.state is None:
            account = await self.broker.get_account()
            self.risk.start(account, (), ())
        self.file.save(self.broker.account_state())
        if dies_after_broker:
            return
        try:
            await self.cycle.process(item, fills)
        except BrokerTimeoutError:
            self.timeouts += 1

    async def run(self, until: Callable[[], bool], prices: Prices = flat) -> None:
        for _ in range(200):
            await self.step(prices)
            if until():
                return
        raise AssertionError("it never happened")

    @property
    def fills(self) -> tuple[Fill, ...]:
        return self.broker.fills


async def opened(folder: Path, **arguments: Any) -> Desk:
    desk = Desk(folder, **arguments)
    await desk.broker.connect()
    await desk.run(lambda: bool(desk.fills))
    return desk


async def restarted(old: Desk, folder: Path, **arguments: Any) -> Desk:
    desk = Desk(folder, now=old.now, **arguments)
    await desk.broker.connect()
    return desk


def assert_closed_once(desk: Desk) -> None:
    entry, leave = desk.fills
    assert (entry.side, leave.side) == (Side.BUY, Side.SELL)
    assert entry.quantity == leave.quantity
    assert entry.fill_id != leave.fill_id
    result = (leave.price - entry.price) * entry.quantity * 100
    balance = desk.broker.account_state().balance
    assert balance == 10000 + result - entry.commission - leave.commission
    state = desk.risk.state
    assert state is not None
    assert state.kill_switch is None
    assert state.open_trade is None
    assert state.consecutive_losses == 1


async def test_restart_with_an_open_position(tmp_path: Path) -> None:
    desk = await restarted(await opened(tmp_path), tmp_path)
    await desk.run(lambda: len(desk.fills) == 2)
    assert desk.journal.exits == [ExitReason.HOLDING_TIME]  # the plan is unknown, so it leaves
    assert_closed_once(desk)
    assert desk.journal.orders[0].order_id == "paper-order-2"


async def test_fill_just_before_a_crash_is_counted_after_it(tmp_path: Path) -> None:
    first = Desk(tmp_path)
    await first.broker.connect()
    await first.run(lambda: bool(first.journal.orders))
    await first.step(dies_after_broker=True)
    assert len(first.fills) == 1
    assert first.risk.state is not None
    assert first.risk.state.open_trade is None  # not counted yet
    desk = await restarted(first, tmp_path)
    await desk.run(lambda: len(desk.fills) == 2)
    assert_closed_once(desk)


async def test_position_that_closed_during_a_crash(tmp_path: Path) -> None:
    def fallen(moment: datetime) -> str:
        return "1990.00"

    first = await opened(tmp_path)
    await first.step(fallen, dies_after_broker=True)
    assert first.fills[-1].reason is FillReason.STOP_LOSS
    desk = await restarted(first, tmp_path)
    await desk.step(fallen)
    assert_closed_once(desk)


async def test_restart_cancels_a_waiting_entry(tmp_path: Path) -> None:
    first = Desk(tmp_path)
    await first.broker.connect()
    await first.run(lambda: bool(first.journal.orders))
    first.file.save(first.broker.account_state())
    desk = await restarted(first, tmp_path)
    await desk.step()
    assert not desk.fills
    with pytest.raises(DuplicateOrderError):
        await desk.broker.submit_order(first.journal.orders[0].request)


async def test_triggered_stop_goes_on_after_a_restart(tmp_path: Path) -> None:
    """The price recovers, but a triggered stop must still close the rest."""
    slow = LimitedFill(D("0.05"))
    first = await opened(tmp_path)
    await first.step()
    half = await restarted(first, tmp_path, fill_model=slow)
    await half.step(lambda moment: "1990.00", dies_after_broker=True)
    assert half.broker.account_state().is_stop_triggered
    assert half.broker.account_state().position is not None
    desk = await restarted(half, tmp_path, fill_model=slow)
    await desk.run(lambda: desk.broker.account_state().position is None)
    assert {fill.reason for fill in desk.fills[1:]} == {FillReason.STOP_LOSS}
    assert desk.risk.state is not None
    assert desk.risk.state.kill_switch is None


@pytest.mark.parametrize("failures", [["before"], ["after"], ["before", "before", "after"]])
async def test_entry_without_an_answer_becomes_one_order(
    tmp_path: Path, failures: list[str]
) -> None:
    desk = Desk(tmp_path)
    await desk.broker.connect()
    desk.broker.failures["submit"] = failures
    await desk.run(lambda: bool(desk.fills))
    await desk.step()
    assert failures == []
    assert desk.broker.account_state().order_count == 1
    assert len(desk.fills) == 1
    assert desk.risk.state is not None
    assert desk.risk.state.kill_switch is None


async def test_entry_that_arrives_too_late_is_cancelled(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    await desk.broker.connect()
    desk.broker.failures["submit"] = ["before"] * 20
    await desk.run(lambda: bool(desk.journal.orders))
    for _ in range(3):
        await desk.step()
    (order,) = desk.journal.orders
    assert (await desk.broker.get_order(order.order_id)).status is OrderStatus.CANCELLED
    assert not desk.fills


@pytest.mark.parametrize("failures", [["before"], ["after"], ["before", "before", "after"]])
async def test_exit_without_an_answer_becomes_one_order(
    tmp_path: Path, failures: list[str]
) -> None:
    desk = Desk(tmp_path, proposer=Scripted(leave_at=START))
    await desk.broker.connect()
    await desk.run(lambda: bool(desk.journal.orders))
    desk.broker.failures["submit"] = failures
    await desk.run(lambda: len(desk.fills) == 2)
    await desk.step()
    assert failures == []
    assert desk.broker.account_state().order_count == 2
    assert_closed_once(desk)


async def test_fills_wait_while_the_account_cannot_be_read(tmp_path: Path) -> None:
    desk = Desk(tmp_path)
    await desk.broker.connect()
    await desk.run(lambda: bool(desk.journal.orders))
    desk.broker.failures["positions"] = ["before", "before"]
    await desk.step()
    assert desk.timeouts == 1
    assert desk.risk.state is not None
    trades = [desk.risk.state.open_trade]
    assert trades == [None]
    for _ in range(2):
        await desk.step()
    assert desk.timeouts == 2
    state = desk.risk.state
    assert state.open_trade is not None
    assert state.kill_switch is None


def test_another_account_is_refused(tmp_path: Path) -> None:
    desk = asyncio.run(opened(tmp_path))
    with pytest.raises(ValueError, match="belongs to account paper"):
        PaperBroker(
            instrument=make.instrument(),
            account_id="other",
            currency="USD",
            starting_balance=D(10000),
            margin_rate=D("0.05"),
            costs=make.execution_costs(),
            started_at=START,
            restored=desk.broker.account_state(),
        )
