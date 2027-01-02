"""What happens at each tick, from market data to orders. Duties: docs/RISK_POLICY.md.

Backtests and paper trading use this same code, so a backtest shows what paper trading would do.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from enum import Enum
from typing import Protocol

from core.domain.enums import FeedStatus, OrderType, Side
from core.domain.features import MarketFeatures, MarketSnapshot
from core.domain.market import MarketTick
from core.domain.orders import Fill, Order, OrderRequest
from core.domain.portfolio import AccountSnapshot, Position
from core.domain.risk import RiskDecision, RiskLimits
from core.domain.signals import StrategyResult
from core.execution.broker import BrokerAdapter
from core.execution.errors import BrokerTimeoutError, OrderNotCancellableError, OrderRejectedError
from core.features.engine import FeatureEngine
from core.market_data.sessions import session_at
from core.market_data.validator import ValidatedTick
from core.risk.manager import RiskManager
from core.risk.state import is_paused


class ExitReason(str, Enum):
    """Why this code closed a position. Stop-loss and take-profit are the broker's own exits."""

    HOLDING_TIME = "HOLDING_TIME"
    IDEA_FAILED = "IDEA_FAILED"
    MARKET_CLOSING = "MARKET_CLOSING"


class Proposer(Protocol):
    """Proposes trades, such as the Decision Engine."""

    @property
    def signal_window(self) -> timedelta: ...

    def evaluate(self, snapshot: MarketSnapshot) -> StrategyResult: ...

    def should_exit(self, snapshot: MarketSnapshot, side: Side, strategy_id: str) -> bool:
        """Whether the idea of this strategy, which opened the position, has failed."""
        ...


class Journal(Protocol):
    """Is told about everything that was decided."""

    def on_proposal(self, result: StrategyResult) -> None:
        """Every evaluation, including those that propose nothing."""
        ...

    def on_decision(self, result: StrategyResult, decision: RiskDecision) -> None: ...

    def on_order(self, order: Order) -> None:
        """A new order, or one the broker rejected."""
        ...

    def on_exit(self, reason: ExitReason, position: Position) -> None: ...


class TradingCycle:
    """Runs one account with at most one position. Call start once, then process for each tick.

    With updates_when_idle False, the account is not read while nothing is open and nothing is
    proposed. That is much faster and changes nothing if only this code uses the account, so it is
    meant for backtests.

    process may raise BrokerTimeoutError or BrokerNotConnectedError. Nothing is lost then: call it
    again with the next tick. An order whose submission timed out may exist, so the same request is
    repeated until there is an answer, and nothing else is ordered meanwhile.
    """

    def __init__(
        self,
        *,
        broker: BrokerAdapter,
        risk: RiskManager,
        features: FeatureEngine,
        proposer: Proposer,
        limits: RiskLimits,
        journal: Journal,
        updates_when_idle: bool = True,
    ) -> None:
        self._broker = broker
        self._risk = risk
        self._features = features
        self._proposer = proposer
        self._limits = limits
        self._journal = journal
        self._updates_when_idle = updates_when_idle
        self._positions: tuple[Position, ...] = ()
        self._account: AccountSnapshot | None = None
        self._orders: dict[str, Order] = {}
        """Orders that were still open when last seen."""
        self._unconfirmed: OrderRequest | None = None
        """A request without an answer. The broker may or may not have the order."""
        self._pending_fills: list[Fill] = []
        """Fills the Risk Engine has not counted yet."""
        self._last_candle: datetime | None = None
        self._last_signal_id = ""
        self._opened_by: StrategyResult | None = None
        """The proposal behind the latest entry order; unknown after a restart."""

    @property
    def account(self) -> AccountSnapshot | None:
        """The account as last read."""
        return self._account

    @property
    def is_idle(self) -> bool:
        """Whether there is neither a position nor an open order, not even a possible one."""
        return not self._positions and not self._orders and self._unconfirmed is None

    def resume(self, recent_fills: Sequence[Fill]) -> None:
        """After a restart, count the fills that the Risk Engine had not seen when it stopped.

        A fill at the very moment of the last update is taken as seen. If that is wrong, the
        position does not match and the kill switch stops trading.
        """
        if self._risk.state is not None:
            seen_until = self._risk.state.updated_at
            self._pending_fills = [fill for fill in recent_fills if fill.timestamp > seen_until]

    async def process(self, item: ValidatedTick, fills: Sequence[Fill]) -> None:
        """Handle one tick. fills are those of this account since the previous call."""
        tick = item.tick
        if bars := self._features.add(item):
            self._last_candle = max(bar.candle.close_time for bar in bars)
        self._pending_fills += fills
        if self._unconfirmed is not None:
            await self._confirm(self._unconfirmed)
        if self._pending_fills or not self.is_idle or self._updates_when_idle:
            await self._update()
        if self._orders:
            await self._cancel_forbidden_entries(tick)
        if self._unconfirmed is not None:
            return
        if self._positions:
            await self._manage_position(tick)
        elif not self._orders and self._may_get_signal(tick):
            await self._look_for_entry(tick)

    async def _confirm(self, request: OrderRequest) -> None:
        """Repeat a request. The broker recognizes its key, so it can never become two orders."""
        order = await self._submit(request)
        expires_at = request.risk_decision.expires_at
        if order is None or request.reduce_only or order.is_terminal or expires_at is None:
            return
        if order.created_at > expires_at:
            # Only the repetition arrived, too late for the approval it is based on.
            await self._cancel(order.order_id)

    async def _update(self) -> None:
        self._account = await self._broker.get_account()
        self._positions = await self._broker.get_positions()
        self._risk.update(self._account, self._positions, tuple(self._pending_fills))
        self._pending_fills.clear()
        for order_id in tuple(self._orders):
            order = await self._broker.get_order(order_id)
            if order.is_terminal:
                del self._orders[order_id]
            else:
                self._orders[order_id] = order

    def _may_get_signal(self, tick: MarketTick) -> bool:
        return (
            self._last_candle is not None
            and tick.timestamp - self._last_candle <= self._proposer.signal_window
        )

    async def _look_for_entry(self, tick: MarketTick) -> None:
        features = self._current_features()
        result = self._proposer.evaluate(MarketSnapshot(quote=tick, features=features))
        self._journal.on_proposal(result)
        signal = result.signal
        # A signal may be assessed again at the next tick, but it can be ordered only once.
        if signal.action.side is None or signal.signal_id == self._last_signal_id:
            return
        if not self._updates_when_idle:
            await self._update()
        decision = self._risk.assess_entry(
            signal,
            now=tick.timestamp,
            features=features,
            quote=tick,
            account=self._account,
            positions=self._positions,
            open_orders=tuple(self._orders.values()),
        )
        self._journal.on_decision(result, decision)
        if not decision.approved:
            return
        self._last_signal_id = signal.signal_id
        self._opened_by = result
        await self._submit(
            OrderRequest(
                idempotency_key=signal.signal_id,
                timestamp=tick.timestamp,
                symbol=decision.symbol,
                side=decision.side,
                quantity=decision.approved_quantity,
                order_type=OrderType.MARKET,
                stop_loss=decision.stop_loss,
                take_profit=signal.take_profit,
                risk_decision=decision,
                worst_price=decision.worst_price,
            )
        )

    async def _manage_position(self, tick: MarketTick) -> None:
        (position,) = self._positions
        reason = self._reason_to_leave(position, tick)
        if reason is None or any(o.request.reduce_only for o in self._orders.values()):
            return
        for order_id in tuple(self._orders):
            if not await self._cancel(order_id):
                return  # It filled meanwhile, so the position is no longer known.
        decision = self._risk.assess_exit(
            exit_id=f"{reason.value}:{tick.tick_id}",
            now=tick.timestamp,
            symbol=position.symbol,
            side=position.side.opposite,
            quantity=position.quantity,
            positions=self._positions,
        )
        order = await self._submit(
            OrderRequest(
                idempotency_key=decision.signal_id,
                timestamp=tick.timestamp,
                symbol=decision.symbol,
                side=decision.side,
                quantity=decision.approved_quantity,
                order_type=OrderType.MARKET,
                stop_loss=None,
                take_profit=None,
                risk_decision=decision,
            )
        )
        if order is not None:
            self._journal.on_exit(reason, position)

    def _reason_to_leave(self, position: Position, tick: MarketTick) -> ExitReason | None:
        now = tick.timestamp
        # After a restart the planned time is unknown, so the position is closed at once.
        plan = self._opened_by
        holding_time = None if plan is None else plan.maximum_holding_time
        if plan is None or holding_time is None or now - position.opened_at >= holding_time:
            return ExitReason.HOLDING_TIME
        if now >= session_at(now).end - self._limits.entry_cutoff / 2:
            return ExitReason.MARKET_CLOSING
        snapshot = MarketSnapshot(quote=tick, features=self._current_features())
        if self._proposer.should_exit(snapshot, position.side, plan.signal.strategy_id):
            return ExitReason.IDEA_FAILED
        return None

    async def _cancel_forbidden_entries(self, tick: MarketTick) -> None:
        state, now = self._risk.state, tick.timestamp
        is_allowed = (
            state is not None
            and state.kill_switch is None
            and not state.daily_limit_hit
            and not is_paused(state, now)
            and self._current_features().feed_status is FeedStatus.OK
            and now < session_at(now).end - self._limits.entry_cutoff
        )
        if is_allowed:
            return
        for order_id, order in tuple(self._orders.items()):
            if not order.request.reduce_only:
                await self._cancel(order_id)

    async def _cancel(self, order_id: str) -> bool:
        """Return whether the order was cancelled and not already finished."""
        try:
            await self._broker.cancel_order(order_id)
        except OrderNotCancellableError:
            return False  # The next update sees what it became.
        del self._orders[order_id]
        return True

    async def _submit(self, request: OrderRequest) -> Order | None:
        """Return the order, or None if the broker refused it or did not answer."""
        self._unconfirmed = None
        try:
            order = await self._broker.submit_order(request)
        except OrderRejectedError as error:
            # Expected for an exit whose stop is already closing the position in parts.
            self._journal.on_order(error.order)
            return None
        except BrokerTimeoutError:
            self._unconfirmed = request
            return None
        self._orders[order.order_id] = order
        self._journal.on_order(order)
        return order

    def _current_features(self) -> MarketFeatures:
        features = self._features.snapshot()
        assert features is not None, "a tick was added before"
        return features
