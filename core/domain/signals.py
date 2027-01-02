"""Strategy output. Nothing here can reach a broker without a risk decision."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from core.domain.enums import MarketRegime, Side, SignalAction
from core.domain.errors import DomainValidationError
from core.domain.validation import (
    require_confidence,
    require_enum,
    require_finite_float,
    require_positive,
    require_text,
    to_utc,
)


def require_exit_levels(side: Side, stop_loss: Decimal | None, take_profit: Decimal | None) -> None:
    """Check that the exits given are positive and on the correct sides of each other."""
    if stop_loss is not None:
        require_positive("stop_loss", stop_loss)
    if take_profit is not None:
        require_positive("take_profit", take_profit)
    if stop_loss is None or take_profit is None:
        return
    ordered = stop_loss < take_profit if side is Side.BUY else take_profit < stop_loss
    if not ordered:
        raise DomainValidationError(
            f"stop_loss {stop_loss} and take_profit {take_profit} are reversed for {side.value}"
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class TradingSignal:
    """A proposed action. Confidence is a score and must not be read as a probability."""

    signal_id: str
    tick_id: str
    symbol: str
    timestamp: datetime
    action: SignalAction
    strategy_id: str
    confidence: float
    stop_loss: Decimal | None
    take_profit: Decimal | None
    model_version: str | None

    def __post_init__(self) -> None:
        for name in ("signal_id", "tick_id", "symbol", "strategy_id"):
            require_text(name, getattr(self, name))
        if self.model_version is not None:
            require_text("model_version", self.model_version)
        object.__setattr__(self, "timestamp", to_utc("timestamp", self.timestamp))
        require_enum("action", self.action, SignalAction)
        require_confidence("confidence", self.confidence)
        side = self.action.side
        if side is not None:
            require_exit_levels(side, self.stop_loss, self.take_profit)
        elif self.stop_loss is not None or self.take_profit is not None:
            raise DomainValidationError("a NO_TRADE signal must not have exit levels")


@dataclass(frozen=True, slots=True, kw_only=True)
class StrategyResult:
    """What a strategy returns: its proposed signal, why, and how long it may be held.

    regime and expected_edge are added by the Decision Engine. The edge is an estimate per ounce in
    price units after all costs, based on assumptions that have not been validated.
    """

    signal: TradingSignal
    reason_codes: tuple[str, ...]
    maximum_holding_time: timedelta | None
    regime: MarketRegime | None = None
    expected_edge: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.signal, TradingSignal):
            raise DomainValidationError("signal must be a TradingSignal")
        if not isinstance(self.reason_codes, tuple) or not self.reason_codes:
            raise DomainValidationError("reason_codes must be a non-empty tuple")
        for code in self.reason_codes:
            require_text("reason code", code)
        if self.regime is not None:
            require_enum("regime", self.regime, MarketRegime)
        if self.expected_edge is not None:
            require_finite_float("expected_edge", self.expected_edge)
        if self.signal.action is SignalAction.NO_TRADE:
            if self.maximum_holding_time is not None:
                raise DomainValidationError("a NO_TRADE result must not have a holding time")
        elif not isinstance(
            self.maximum_holding_time, timedelta
        ) or self.maximum_holding_time <= timedelta(0):
            raise DomainValidationError("a trade needs a positive maximum_holding_time")
