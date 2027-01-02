"""The whole paper trading system, fed one tick at a time. It is never connected to a broker."""

import logging
from collections import Counter, deque
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from adapters.brokers.paper import PaperBroker
from adapters.brokers.paper.account import PaperAccount
from adapters.storage.commands import Command, CommandFolder, CommandKind
from adapters.storage.journal import JsonJournal
from adapters.storage.paper_account import PaperAccountFile
from adapters.storage.risk_state import RiskStateFile
from apps.folders import RuntimeFolder
from core.config.settings import Settings
from core.decision.edge import AssumedAdvantage
from core.decision.engine import DecisionEngine
from core.domain.market import MarketTick
from core.domain.orders import Fill, Order
from core.domain.portfolio import Position
from core.domain.risk import RiskDecision
from core.domain.signals import StrategyResult
from core.execution.cycle import ExitReason, Proposer, TradingCycle
from core.execution.errors import BrokerNotConnectedError, BrokerTimeoutError
from core.features.engine import FeatureEngine
from core.market_data.validator import TickProblem, TickValidator
from core.regime.classifier import RuleBasedClassifier
from core.risk.engine import RiskEngine
from core.risk.manager import RiskManager, RiskStateError
from core.strategies.catalogue import all_strategies

ACCOUNT_ID = "paper"
_HISTORY = 720
"""Points kept for charts, one per minute of market time."""

_log = logging.getLogger(__name__)


class StartError(RuntimeError):
    """The saved data does not permit a safe start."""


class PaperDesk:
    """Create it with the folder locked, then call process for each tick, one after another."""

    def __init__(
        self,
        settings: Settings,
        folder: RuntimeFolder,
        *,
        starting_balance: Decimal,
        proposer: Proposer | None = None,
    ) -> None:
        self._settings = settings
        self._classifier = RuleBasedClassifier()
        self._proposer = proposer or DecisionEngine(
            strategies=all_strategies(settings.tick_size),
            classifier=self._classifier,
            estimator=AssumedAdvantage(),
            costs=settings.execution_costs,
            instrument=settings.instrument,
        )
        self._starting_balance = starting_balance
        self._file = PaperAccountFile(folder.account)
        self._saved = self._file.load()
        self._commands = CommandFolder(folder.commands)
        self._events = JsonJournal(folder.journal, settings.symbol)
        quality = settings.data_quality_limits
        self._validator = TickValidator(settings.symbol, quality)
        self._features = FeatureEngine(settings.symbol, quality)
        engine = RiskEngine(
            limits=settings.risk_limits,
            instrument=settings.instrument,
            margin_rate=settings.margin_rate,
            maximum_spread=quality.maximum_spread,
        )
        self._risk = RiskManager(engine, RiskStateFile(folder.risk))
        self._require_matching_files(folder)
        self._broker: PaperBroker | None = None
        self._cycle: TradingCycle | None = None
        self._tick: MarketTick | None = None
        self._counts: Counter[str] = Counter()
        self._history: deque[tuple[str, str, str]] = deque(maxlen=_HISTORY)
        self._last_proposal: tuple[object, ...] = ()
        self._last_decision: tuple[object, ...] = ()

    @property
    def last_activity(self) -> datetime | None:
        """The latest market time in the saved data. New ticks must not be older."""
        return None if self._risk.state is None else self._risk.state.updated_at

    async def process(self, tick: MarketTick) -> None:
        """Handle one tick. A faulty one is counted and ignored."""
        item = self._validator.check(tick)
        if isinstance(item, TickProblem):
            self._counts[f"tick:{item.value}"] += 1
            return
        self._counts["ticks"] += 1
        self._tick = tick
        if self._broker is None or self._cycle is None:
            self._broker, self._cycle = await self._start(tick)
        fills = self._broker.process_tick(tick)
        if self._risk.state is None:
            await self._start_risk(self._broker)
        # Saved before the Risk Engine counts the fills, so after a crash none is ever missed.
        self._save(self._broker)
        for fill in fills:
            self._log_fill(fill)
        try:
            await self._cycle.process(item, fills)
        except (BrokerTimeoutError, BrokerNotConnectedError) as error:
            _log.warning("the broker did not answer, trying again at the next tick: %s", error)
            self._counts["broker_errors"] += 1
        self._save(self._broker)
        self._remember(tick)

    async def carry_out_commands(self) -> None:
        """Use the kill switch if asked to. Call it regularly, also when no tick arrives."""
        for command in self._commands.waiting():
            if command.kind is CommandKind.ACTIVATE:
                self._activate(command)
            elif self._broker is not None:
                # Without a tick the account cannot be judged, so a reset waits.
                await self._reset(command, self._broker)

    async def status(self) -> dict[str, Any]:
        """Return the current state as JSON values. Amounts are text."""
        state, features = self._risk.state, self._features.snapshot()
        broker, tick = self._broker, self._tick
        account = None if broker is None else await broker.get_account()
        positions = () if broker is None else await broker.get_positions()
        return {
            "mode": "paper",
            "tick": None
            if tick is None
            else {
                "timestamp": tick.timestamp.isoformat(),
                "bid": str(tick.bid),
                "ask": str(tick.ask),
                "spread": str(tick.spread),
            },
            "feed_status": None if features is None else features.feed_status.value,
            "regime": None
            if features is None
            else self._classifier.classify(features).regime.value,
            "account": None
            if account is None
            else {
                "currency": account.currency,
                "balance": str(account.balance),
                "equity": str(account.equity),
                "unrealized": str(account.equity - account.balance),
            },
            "position": _describe(positions[0]) if positions else None,
            "risk": None
            if state is None
            else {
                "session_start": state.session_start.isoformat(),
                "result_today": str(state.last_equity - state.starting_equity),
                "loss_limit_today": str(
                    state.starting_equity * self._settings.risk_limits.daily_loss_limit
                ),
                "daily_limit_hit": state.daily_limit_hit,
                "consecutive_losses": state.consecutive_losses,
                "paused_until": None
                if state.paused_until is None
                else state.paused_until.isoformat(),
                "kill_switch": None
                if state.kill_switch is None
                else {
                    "reason": state.kill_switch.reason,
                    "activated_at": state.kill_switch.activated_at.isoformat(),
                },
            },
            "counts": dict(self._counts),
            "history": [list(point) for point in self._history],
        }

    def log(self, event_type: str, reason: str) -> None:
        """Record an event of the application itself."""
        self._write(event_type, component="worker", reason=reason)

    # Journal interface

    def on_proposal(self, result: StrategyResult) -> None:
        # The same candle is judged at several ticks; only a different outcome is worth a line.
        current = (self._minute(), result.signal.action, result.reason_codes)
        if current == self._last_proposal:
            return
        self._last_proposal = current
        signal = result.signal
        self._counts["proposals"] += signal.action.side is not None
        self._write(
            "proposal",
            component="decision",
            strategy_id=signal.strategy_id,
            model_version=signal.model_version,
            correlation_id=signal.signal_id,
            decision=signal.action.value,
            reason=", ".join(result.reason_codes),
            details={
                "regime": None if result.regime is None else result.regime.value,
                "expected_edge": result.expected_edge,
                "score": signal.confidence,
            },
        )

    def on_decision(self, result: StrategyResult, decision: RiskDecision) -> None:
        # A refused signal is judged again at the next tick, usually with the same answer.
        current = (decision.signal_id, decision.approved, decision.reason)
        if current == self._last_decision:
            return
        self._last_decision = current
        self._counts["approved" if decision.approved else "rejected"] += 1
        self._write(
            "risk_decision",
            component="risk",
            strategy_id=result.signal.strategy_id,
            model_version=result.signal.model_version,
            correlation_id=decision.signal_id,
            decision="APPROVED" if decision.approved else "REJECTED",
            reason=decision.reason,
            details={"quantity": decision.approved_quantity},
        )

    def on_order(self, order: Order) -> None:
        self._counts["orders"] += 1
        self._write(
            "order",
            component="execution",
            correlation_id=order.request.idempotency_key,
            decision=order.request.side.value,
            reason=order.rejection_reason,
            execution_status=order.status.value,
            details={"order_id": order.order_id, "quantity": order.request.quantity},
        )

    def on_exit(self, reason: ExitReason, position: Position) -> None:
        self._write(
            "exit",
            component="execution",
            decision=position.side.opposite.value,
            reason=reason.value,
        )

    # Internals

    def _require_matching_files(self, folder: RuntimeFolder) -> None:
        has_traded = self._saved is not None and self._saved.order_count > 0
        if self._risk.state is None and (has_traded or folder.risk.exists()):
            raise StartError(f"{folder.risk} is missing or damaged, so past losses are unknown")
        if self._risk.state is not None and self._saved is None:
            raise StartError(f"{folder.account} is missing, but the risk state is not")

    async def _start(self, tick: MarketTick) -> tuple[PaperBroker, TradingCycle]:
        settings = self._settings
        broker = PaperBroker(
            instrument=settings.instrument,
            account_id=ACCOUNT_ID,
            currency=settings.instrument.quote_currency,
            starting_balance=self._starting_balance,
            margin_rate=settings.margin_rate,
            costs=settings.execution_costs,
            started_at=tick.timestamp,
            restored=self._saved,
        )
        await broker.connect()
        cycle = TradingCycle(
            broker=broker,
            risk=self._risk,
            features=self._features,
            proposer=self._proposer,
            limits=settings.risk_limits,
            journal=self,
        )
        cycle.resume(broker.fills)
        return broker, cycle

    async def _start_risk(self, broker: PaperBroker) -> None:
        # The account file comes first: together with a missing risk file it means "unused".
        self._save(broker)
        self._risk.start(await broker.get_account(), await broker.get_positions(), ())

    def _save(self, broker: PaperBroker) -> None:
        current: PaperAccount = broker.account_state()
        if current != self._saved:
            self._file.save(current)
            self._saved = current

    def _activate(self, command: Command) -> None:
        try:
            self._risk.activate_kill_switch(command.reason, self._now())
        except RiskStateError as error:
            # It is active now. The command stays, so it is repeated until it is saved.
            _log.critical("%s", error)
            return
        self._commands.remove(command.kind)
        self._write("kill_switch", component="risk", decision="ACTIVATED", reason=command.reason)

    async def _reset(self, command: Command, broker: PaperBroker) -> None:
        self._commands.remove(command.kind)
        try:
            self._risk.reset_kill_switch(
                reason=command.reason,
                account=await broker.get_account(),
                positions=await broker.get_positions(),
            )
        except (RiskStateError, ValueError) as error:
            self._write(
                "kill_switch", component="risk", decision="RESET_REFUSED", reason=str(error)
            )
            return
        self._write("kill_switch", component="risk", decision="RESET", reason=command.reason)

    def _log_fill(self, fill: Fill) -> None:
        self._counts["fills"] += 1
        self._write(
            "fill",
            component="execution",
            correlation_id=fill.order_id,
            decision=fill.side.value,
            reason=fill.reason.value,
            execution_status="FILLED",
            details={
                "fill_id": fill.fill_id,
                "quantity": fill.quantity,
                "price": fill.price,
                "commission": fill.commission,
            },
        )

    def _write(self, event_type: str, **values: Any) -> None:
        self._events.write(event_type, timestamp=self._now(), **values)

    def _now(self) -> datetime:
        return datetime.now(UTC) if self._tick is None else self._tick.timestamp

    def _minute(self) -> datetime:
        return self._now().replace(second=0, microsecond=0)

    def _remember(self, tick: MarketTick) -> None:
        account = None if self._cycle is None else self._cycle.account
        minute = self._minute().isoformat()
        if account is None or (self._history and self._history[-1][0] == minute):
            return
        self._history.append((minute, str(tick.bid), str(account.equity)))


def _describe(position: Position) -> dict[str, Any]:
    return {
        "side": position.side.value,
        "quantity": str(position.quantity),
        "entry_price": str(position.average_entry_price.quantize(Decimal("0.01"))),
        "opened_at": position.opened_at.isoformat(),
        "stop_loss": None if position.stop_loss is None else str(position.stop_loss),
        "take_profit": None if position.take_profit is None else str(position.take_profit),
    }


def next_start(desk: PaperDesk, now: datetime) -> datetime:
    """Return when simulated time may begin: now, or after the saved data if that is later."""
    last = desk.last_activity
    return now if last is None else max(now, last + timedelta(seconds=1))
