"""Runs proposers over recorded ticks, with the same cycle and broker as paper trading."""

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Self

from adapters.brokers.paper import FillModel, FullFill, PaperBroker
from core.config.settings import Settings
from core.domain.bars import Bar
from core.domain.costs import ExecutionCosts
from core.domain.enums import FillReason, MarketRegime, OrderStatus, Side
from core.domain.features import MarketFeatures, MarketSnapshot
from core.domain.instrument import InstrumentSpec
from core.domain.market import MarketTick
from core.domain.orders import Fill, Order
from core.domain.portfolio import ClosedTrade, OpenTrade, Position
from core.domain.risk import RiskDecision, RiskLimits, RiskState
from core.domain.signals import StrategyResult
from core.domain.validation import ZERO
from core.execution.cycle import ExitReason, Proposer, TradingCycle
from core.features.engine import FeatureEngine
from core.market_data.quality import DataQualityLimits
from core.market_data.sessions import NEW_YORK, session_at
from core.market_data.validator import ValidatedTick
from core.portfolio.trades import apply_fill
from core.risk.engine import RiskEngine
from core.risk.manager import RiskManager
from core.strategies.base import DISTANCE_REASONS, Strategy


@dataclass(frozen=True, slots=True, kw_only=True)
class BacktestSetup:
    """Everything besides the ticks and the proposer that influences a result."""

    starting_balance: Decimal
    limits: RiskLimits
    instrument: InstrumentSpec
    margin_rate: Decimal
    costs: ExecutionCosts
    quality: DataQualityLimits

    @classmethod
    def from_settings(cls, settings: Settings, starting_balance: Decimal) -> Self:
        return cls(
            starting_balance=starting_balance,
            limits=settings.risk_limits,
            instrument=settings.instrument,
            margin_rate=settings.margin_rate,
            costs=settings.execution_costs,
            quality=settings.data_quality_limits,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class TradeRecord:
    """A completed trade and why it began and ended.

    exit_reason is a FillReason for the broker's exits and an ExitReason for ours. slippage is what
    slippage cost in the account currency. It is already part of the result.
    """

    trade: ClosedTrade
    strategy_id: str
    signal_id: str
    exit_reason: str
    regime: MarketRegime | None
    planned_loss: Decimal
    slippage: Decimal


@dataclass(frozen=True, slots=True, kw_only=True)
class BacktestResult:
    """What happened. daily_equity holds the equity at the end of each trading day.

    maximum_drawdown is the largest fall from an earlier peak, judged at every tick and including
    the open position; maximum_drawdown_rate is the largest as a fraction of its peak. An open
    position at the end counts in final_equity, but not in trades.
    """

    starting_balance: Decimal
    final_equity: Decimal
    started_at: datetime
    ended_at: datetime
    ticks: int
    trades: tuple[TradeRecord, ...]
    daily_equity: tuple[tuple[date, Decimal], ...]
    maximum_drawdown: Decimal
    maximum_drawdown_rate: Decimal
    proposals: int
    approvals: int
    refusals: Counter[str]
    unfilled_entries: int
    is_open_at_end: bool
    kill_switch: str | None


async def run_backtest(
    ticks: Iterable[ValidatedTick],
    proposer: Proposer,
    setup: BacktestSetup,
    *,
    fill_model: FillModel | None = None,
    updates_when_idle: bool = False,
    warm_up_until: datetime | None = None,
) -> BacktestResult:
    """Replay the ticks once. The same input always gives the same result.

    Ticks before warm_up_until only build the indicators. They are not part of the result.
    updates_when_idle only makes it slower; tests use it to prove that it changes nothing.
    """
    results = await run_backtests(
        ticks,
        {"": proposer},
        setup,
        fill_model=fill_model,
        updates_when_idle=updates_when_idle,
        warm_up_until=warm_up_until,
    )
    return results[""]


async def run_backtests(
    ticks: Iterable[ValidatedTick],
    proposers: Mapping[str, Proposer],
    setup: BacktestSetup,
    *,
    fill_model: FillModel | None = None,
    updates_when_idle: bool = False,
    warm_up_until: datetime | None = None,
    strategies: Mapping[str, Strategy] | None = None,
) -> dict[str, BacktestResult]:
    """Test several proposers in one pass, each with its own account and risk state.

    The results are the same as from separate runs, but the ticks are read and the indicators
    calculated only once. An account that has nothing open is skipped while no signal is possible.

    strategies may name, for a proposer, a strategy with the same entry rules. Several variants that
    differ only in stop, reward and holding time can share one. Then the rules are judged only once.
    """
    features = _SharedFeatures(FeatureEngine(setup.instrument.symbol, setup.quality))
    window = max(proposer.signal_window for proposer in proposers.values())
    runs: dict[str, _Run] = {}
    last_bar: datetime | None = None
    day_end: datetime | None = None
    count = 0
    last: ValidatedTick | None = None
    shared = strategies or {}
    for item in ticks:
        now = item.tick.timestamp
        if bars := features.add(item):
            last_bar = max(bar.candle.close_time for bar in bars)
        if warm_up_until is not None and now < warm_up_until:
            continue
        if not runs:
            for name, proposer in proposers.items():
                runs[name] = await _Run.start(
                    setup, proposer, features, item, fill_model, updates_when_idle
                )
        # Every cycle must see each new candle.
        needs_all = updates_when_idle or day_end is None or now >= day_end or bool(bars)
        may_signal = last_bar is not None and now - last_bar <= window
        judged: dict[Strategy, bool] = {}
        if day_end is None or now >= day_end:
            day_end = session_at(now).end
        for name, run in runs.items():
            if not needs_all and run.is_idle:
                if not may_signal:
                    continue
                if (strategy := shared.get(name)) is not None:
                    if strategy not in judged:
                        judged[strategy] = _has_setup(strategy, item.tick, features)
                    if not judged[strategy]:
                        continue
            await run.step(item)
        count += 1
        last = item
    if last is None:
        raise ValueError("a backtest needs at least one tick")
    return {name: await run.finish(last.tick, count) for name, run in runs.items()}


def _has_setup(strategy: Strategy, tick: MarketTick, engine: FeatureEngine) -> bool:
    """Whether the entry rules are met, even if the distances of this variant forbid the trade."""
    features = engine.snapshot()
    if features is None:
        return True
    result = strategy.evaluate(MarketSnapshot(quote=tick, features=features))
    return result.signal.action.side is not None or result.reason_codes[0] in DISTANCE_REASONS


class _SharedFeatures(FeatureEngine):
    """Lets several cycles use one engine: a tick counts once, however many of them add it."""

    def __init__(self, engine: FeatureEngine) -> None:
        self._engine = engine
        self._item: ValidatedTick | None = None
        self._bars: tuple[Bar, ...] = ()
        self._snapshot: MarketFeatures | None = None

    def add(self, item: ValidatedTick) -> tuple[Bar, ...]:
        if item is not self._item:
            self._item = item
            self._bars = tuple(self._engine.add(item))
            self._snapshot = None
        return self._bars

    def snapshot(self) -> MarketFeatures | None:
        if self._snapshot is None:
            self._snapshot = self._engine.snapshot()
        return self._snapshot


class _Run:
    """One account during a backtest."""

    def __init__(
        self, broker: PaperBroker, risk: RiskManager, cycle: TradingCycle, recorder: "_Recorder"
    ) -> None:
        self._broker = broker
        self._risk = risk
        self._cycle = cycle
        self._recorder = recorder

    @classmethod
    async def start(
        cls,
        setup: BacktestSetup,
        proposer: Proposer,
        features: FeatureEngine,
        first: ValidatedTick,
        fill_model: FillModel | None,
        updates_when_idle: bool,
    ) -> "_Run":
        broker = PaperBroker(
            instrument=setup.instrument,
            account_id="backtest",
            currency=setup.instrument.quote_currency,
            starting_balance=setup.starting_balance,
            margin_rate=setup.margin_rate,
            costs=setup.costs,
            started_at=first.tick.timestamp,
            fill_model=fill_model or FullFill(),
        )
        await broker.connect()
        engine = RiskEngine(
            limits=setup.limits,
            instrument=setup.instrument,
            margin_rate=setup.margin_rate,
            maximum_spread=setup.quality.maximum_spread,
        )
        risk = RiskManager(engine, _MemoryStore())
        risk.start(await broker.get_account(), (), ())
        recorder = _Recorder(setup)
        cycle = TradingCycle(
            broker=broker,
            risk=risk,
            features=features,
            proposer=proposer,
            limits=setup.limits,
            journal=recorder,
            updates_when_idle=updates_when_idle,
        )
        return cls(broker, risk, cycle, recorder)

    @property
    def is_idle(self) -> bool:
        return self._cycle.is_idle

    async def step(self, item: ValidatedTick) -> None:
        was_idle = self._cycle.is_idle
        fills = self._broker.process_tick(item.tick)
        self._recorder.include(item.tick, fills)
        await self._cycle.process(item, fills)
        # Without a position the equity cannot change.
        if not was_idle and self._cycle.account is not None:
            self._recorder.observe_equity(self._cycle.account.equity)

    async def finish(self, last: MarketTick, ticks: int) -> BacktestResult:
        state = self._risk.state
        killed = None if state is None or state.kill_switch is None else state.kill_switch.reason
        return await self._recorder.finish(self._broker, last, ticks, killed)


class _MemoryStore:
    """A backtest has nothing to remember after it ends."""

    def load(self) -> RiskState | None:
        return None

    def save(self, state: RiskState) -> None:
        pass


class _Recorder:
    """Turns what the cycle and the broker report into a result."""

    def __init__(self, setup: BacktestSetup) -> None:
        self._contract_size = setup.instrument.contract_size
        self._starting_balance = setup.starting_balance
        self._peak = self._equity = setup.starting_balance
        self._drawdown = self._drawdown_rate = ZERO
        self._proposals = self._approvals = 0
        self._refusals: Counter[str] = Counter()
        self._started_at: datetime | None = None
        self._day_end: datetime | None = None
        self._daily: dict[date, Decimal] = {}
        self._entries: dict[str, tuple[StrategyResult, RiskDecision]] = {}
        self._entry_order_ids: list[str] = []
        self._approved: tuple[StrategyResult, RiskDecision] | None = None
        self._open: OpenTrade | None = None
        self._open_order_id = ""
        self._slippage = ZERO
        self._planned_exit: ExitReason | None = None
        self._trades: list[TradeRecord] = []

    # Journal

    def on_proposal(self, result: StrategyResult) -> None:
        if result.signal.action.side is not None:
            self._proposals += 1

    def on_decision(self, result: StrategyResult, decision: RiskDecision) -> None:
        if decision.approved:
            self._approvals += 1
            self._approved = result, decision
        else:
            self._refusals.update(decision.reason.split(","))

    def on_order(self, order: Order) -> None:
        if order.request.reduce_only:
            return
        if order.status is OrderStatus.REJECTED:
            self._refusals[f"BROKER_{order.rejection_reason}"] += 1
            return
        assert self._approved is not None
        self._entries[order.order_id] = self._approved
        self._entry_order_ids.append(order.order_id)

    def on_exit(self, reason: ExitReason, position: Position) -> None:
        self._planned_exit = reason

    # Market

    def include(self, tick: MarketTick, fills: Sequence[Fill]) -> None:
        if self._started_at is None:
            self._started_at = tick.timestamp
        self._close_days(tick.timestamp)
        for fill in fills:
            self._add(tick, fill)

    def observe_equity(self, equity: Decimal) -> None:
        self._equity = equity
        self._peak = max(self._peak, equity)
        fall = self._peak - equity
        self._drawdown = max(self._drawdown, fall)
        self._drawdown_rate = max(self._drawdown_rate, fall / self._peak)

    async def finish(
        self, broker: PaperBroker, tick: MarketTick, ticks: int, kill_switch: str | None
    ) -> BacktestResult:
        account = await broker.get_account()
        self.observe_equity(account.equity)
        self._daily[_trading_day(tick.timestamp)] = account.equity
        orders = [await broker.get_order(order_id) for order_id in self._entry_order_ids]
        assert self._started_at is not None
        return BacktestResult(
            starting_balance=self._starting_balance,
            final_equity=account.equity,
            started_at=self._started_at,
            ended_at=tick.timestamp,
            ticks=ticks,
            trades=tuple(self._trades),
            daily_equity=tuple(self._daily.items()),
            maximum_drawdown=self._drawdown,
            maximum_drawdown_rate=self._drawdown_rate,
            proposals=self._proposals,
            approvals=self._approvals,
            refusals=self._refusals,
            unfilled_entries=sum(order.filled_quantity == ZERO for order in orders),
            is_open_at_end=self._open is not None,
            kill_switch=kill_switch,
        )

    def _close_days(self, now: datetime) -> None:
        """Record the last known equity of a day once the next one begins."""
        if self._day_end is None or now >= self._day_end:
            if self._day_end is not None:
                self._daily[_trading_day(self._day_end - timedelta(hours=1))] = self._equity
            self._day_end = session_at(now).end

    def _add(self, tick: MarketTick, fill: Fill) -> None:
        if self._open is None:
            self._open_order_id, self._slippage, self._planned_exit = fill.order_id, ZERO, None
        if fill.reason is not FillReason.TAKE_PROFIT:
            quoted, sign = (tick.ask, 1) if fill.side is Side.BUY else (tick.bid, -1)
            self._slippage += (fill.price - quoted) * sign * fill.quantity * self._contract_size
        trade = apply_fill(self._open, fill, self._contract_size)
        if isinstance(trade, OpenTrade):
            self._open = trade
            return
        self._open = None
        result, decision = self._entries[self._open_order_id]
        reason: str = fill.reason.value
        if fill.reason is FillReason.ORDER:
            assert self._planned_exit is not None
            reason = self._planned_exit.value
        self._trades.append(
            TradeRecord(
                trade=trade,
                strategy_id=result.signal.strategy_id,
                signal_id=result.signal.signal_id,
                exit_reason=reason,
                regime=result.regime,
                planned_loss=decision.maximum_loss,
                slippage=self._slippage,
            )
        )


def _trading_day(moment: datetime) -> date:
    """A trading day is named after the New York date on which it ends, at 17:00."""
    return session_at(moment).end.astimezone(NEW_YORK).date()
