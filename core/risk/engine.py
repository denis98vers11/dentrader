"""Decides whether an order may be created. Rules: docs/RISK_POLICY.md.

A pure calculation: everything, including the time, is passed in, so the same input always gives
the same decision. None means that a value could not be obtained, which never permits an entry.
"""

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from core.domain.enums import RiskReason, Side
from core.domain.features import MarketFeatures
from core.domain.instrument import InstrumentSpec
from core.domain.market import MarketTick
from core.domain.orders import Order
from core.domain.portfolio import AccountSnapshot, Position
from core.domain.risk import RiskDecision, RiskLimits, RiskState
from core.domain.signals import TradingSignal
from core.domain.validation import ZERO, require_positive, to_utc
from core.market_data.sessions import is_market_open, session_at
from core.risk.consistency import account_problem, exposure_problem
from core.risk.sizing import PositionSize, size_position
from core.risk.state import is_paused, remaining_daily_loss


class RiskEngine:
    def __init__(
        self,
        *,
        limits: RiskLimits,
        instrument: InstrumentSpec,
        margin_rate: Decimal,
        maximum_spread: Decimal,
    ) -> None:
        require_positive("margin_rate", margin_rate)
        require_positive("maximum_spread", maximum_spread)
        self.limits = limits
        self.instrument = instrument
        self._margin_rate = margin_rate
        self._maximum_spread = maximum_spread

    def assess_entry(
        self,
        signal: TradingSignal,
        *,
        now: datetime,
        features: MarketFeatures,
        quote: MarketTick,
        account: AccountSnapshot | None,
        positions: Sequence[Position] | None,
        open_orders: Sequence[Order] | None,
        state: RiskState | None,
    ) -> RiskDecision:
        """Approve and size a new position, or refuse it with every reason that applies.

        state must already include this account snapshot. The reasons are RiskReason codes
        separated by commas.
        """
        now = to_utc("now", now)
        side = signal.action.side
        if side is None:
            raise ValueError("a NO_TRADE signal needs no risk decision")

        reasons = [
            *self._switch_reasons(now, account, state),
            *self._market_reasons(signal, now, features, quote),
            *self._account_reasons(now, account, positions),
            *_exposure_reasons(positions, open_orders, state),
        ]
        size: PositionSize | RiskReason | None = None
        if signal.symbol != self.instrument.symbol:
            reasons.append(RiskReason.INSTRUMENT_UNAVAILABLE)
        elif signal.stop_loss is None:
            reasons.append(RiskReason.STOP_MISSING)
        elif account is not None:
            size = size_position(
                side=side,
                stop_loss=signal.stop_loss,
                quote=quote,
                account=account,
                instrument=self.instrument,
                margin_rate=self._margin_rate,
                limits=self.limits,
            )
        if isinstance(size, RiskReason):
            reasons.append(size)
        elif (
            size is not None
            and state is not None
            and size.maximum_loss > remaining_daily_loss(state, self.limits)
        ):
            reasons.append(RiskReason.DAILY_LOSS_LIMIT)

        codes = list(dict.fromkeys(reasons))
        if codes or not isinstance(size, PositionSize):
            size = None
        return RiskDecision(
            decision_id=f"{signal.signal_id}:{now.isoformat()}",
            signal_id=signal.signal_id,
            timestamp=now,
            symbol=signal.symbol,
            side=side,
            approved=size is not None,
            reason=",".join(code.value for code in codes or [RiskReason.WITHIN_LIMITS]),
            approved_quantity=ZERO if size is None else size.quantity,
            maximum_loss=ZERO if size is None else size.maximum_loss,
            stop_loss=signal.stop_loss,
            expires_at=None if size is None else now + self.limits.decision_validity,
            worst_price=None if size is None else size.worst_price,
        )

    def assess_exit(
        self,
        *,
        exit_id: str,
        now: datetime,
        symbol: str,
        side: Side,
        quantity: Decimal,
        positions: Sequence[Position] | None,
    ) -> RiskDecision:
        """Approve reducing or closing a position. side is that of the exit order.

        Only the absence of a matching position refuses an exit. Feed, limits, pause, kill switch
        and market hours are deliberately not inputs. If the positions are unknown, the broker's
        reduce_only rule still prevents the order from opening or reversing anything.
        """
        now = to_utc("now", now)
        require_positive("quantity", quantity)
        if positions is not None:
            held = sum(
                (p.quantity for p in positions if p.symbol == symbol and p.side is side.opposite),
                ZERO,
            )
            quantity = min(quantity, held)
        is_approved = quantity > ZERO
        reason = RiskReason.EXIT if is_approved else RiskReason.NO_POSITION_TO_REDUCE
        return RiskDecision(
            decision_id=f"{exit_id}:{now.isoformat()}",
            signal_id=exit_id,
            timestamp=now,
            symbol=symbol,
            side=side,
            approved=is_approved,
            reason=reason.value,
            approved_quantity=quantity,
            maximum_loss=ZERO,
            stop_loss=None,
            expires_at=now + self.limits.decision_validity if is_approved else None,
            reduce_only=True,
        )

    def _switch_reasons(
        self, now: datetime, account: AccountSnapshot | None, state: RiskState | None
    ) -> list[RiskReason]:
        if state is None:
            return [RiskReason.RISK_STATE_UNAVAILABLE]
        reasons = []
        if state.kill_switch is not None:
            reasons.append(RiskReason.KILL_SWITCH)
        if state.daily_limit_hit:
            reasons.append(RiskReason.DAILY_LOSS_LIMIT)
        if is_paused(state, now):
            reasons.append(RiskReason.LOSS_PAUSE)
        # A state that has not seen this snapshot cannot know today's loss.
        if account is not None and (state.account_id, state.updated_at, state.last_equity) != (
            account.account_id,
            account.timestamp,
            account.equity,
        ):
            reasons.append(RiskReason.RISK_STATE_UNAVAILABLE)
        return reasons

    def _market_reasons(
        self, signal: TradingSignal, now: datetime, features: MarketFeatures, quote: MarketTick
    ) -> list[RiskReason]:
        reasons = []
        is_same_market = (features.symbol, features.tick_id) == (quote.symbol, quote.tick_id)
        is_recent = self._is_recent(features, now) and self._is_recent(quote, now)
        if not features.is_usable or not is_same_market or not is_recent:
            reasons.append(RiskReason.FEED_NOT_OK)
        if not self._is_recent(signal, now):
            reasons.append(RiskReason.SIGNAL_EXPIRED)
        if quote.spread > self._maximum_spread:
            reasons.append(RiskReason.SPREAD_TOO_WIDE)
        if not is_market_open(now):
            reasons.append(RiskReason.MARKET_CLOSED)
        elif now >= session_at(now).end - self.limits.entry_cutoff:
            reasons.append(RiskReason.MARKET_CLOSING)
        return reasons

    def _account_reasons(
        self, now: datetime, account: AccountSnapshot | None, positions: Sequence[Position] | None
    ) -> list[RiskReason]:
        if account is None or not self._is_recent(account, now):
            return [RiskReason.ACCOUNT_UNAVAILABLE]
        if account_problem(account, positions):
            return [RiskReason.ACCOUNT_INCONSISTENT]
        return []

    def _is_recent(
        self, item: TradingSignal | MarketFeatures | MarketTick | AccountSnapshot, now: datetime
    ) -> bool:
        """A time in the future is as wrong as an old one."""
        return item.timestamp <= now <= item.timestamp + self.limits.decision_validity


def _exposure_reasons(
    positions: Sequence[Position] | None,
    open_orders: Sequence[Order] | None,
    state: RiskState | None,
) -> list[RiskReason]:
    if positions is None or open_orders is None:
        return [RiskReason.EXPOSURE_UNKNOWN]
    reasons = []
    if positions:
        reasons.append(RiskReason.POSITION_ALREADY_OPEN)
    active = [order for order in open_orders if not order.is_terminal]
    if any(not order.request.reduce_only for order in active):
        reasons.append(RiskReason.ENTRY_ALREADY_PENDING)
    # A leftover exit order would start closing the new position at once.
    has_leftover_exit = not positions and any(order.request.reduce_only for order in active)
    if has_leftover_exit or (state is not None and exposure_problem(state, positions)):
        reasons.append(RiskReason.EXPOSURE_UNKNOWN)
    return reasons
