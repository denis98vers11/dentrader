"""Names the current state of the market with fixed rules. Rules: docs/TRADING_SPEC.md."""

import math
from dataclasses import dataclass
from typing import Protocol

from core.domain.enums import MarketRegime, Timeframe
from core.domain.errors import DomainValidationError
from core.domain.features import MarketFeatures
from core.domain.validation import require_confidence, require_enum, require_finite_float


@dataclass(frozen=True, slots=True, kw_only=True)
class RegimeAssessment:
    """confidence says how clearly the rule applies, from 0 to 1. It is not a probability."""

    regime: MarketRegime
    confidence: float

    def __post_init__(self) -> None:
        require_enum("regime", self.regime, MarketRegime)
        require_confidence("confidence", self.confidence)


class RegimeClassifier(Protocol):
    """Judges one moment from the features alone. A later model can replace the rules."""

    def classify(self, features: MarketFeatures) -> RegimeAssessment: ...


UNKNOWN = RegimeAssessment(regime=MarketRegime.UNKNOWN, confidence=0.0)


@dataclass(frozen=True, slots=True, kw_only=True)
class RegimeParameters:
    """Untested starting points.

    The volatility ratio compares the last 20 minutes with the last 100. trend_slope is the change
    of the 5-minute EMA 20 over one candle, in ATR.
    """

    high_volatility: float = 1.8
    low_volatility: float = 0.6
    trend_slope: float = 0.15

    def __post_init__(self) -> None:
        for name in ("high_volatility", "low_volatility", "trend_slope"):
            require_finite_float(name, getattr(self, name))
        if not 0 < self.low_volatility < self.high_volatility:
            raise DomainValidationError("low_volatility must be positive and below high_volatility")
        if self.trend_slope <= 0:
            raise DomainValidationError("trend_slope must be positive")


class RuleBasedClassifier:
    """Applies the rules in a fixed order, so overlapping states always give the same answer.

    Dangerous states come first: unknown, high volatility, breakout, trend, low volatility. What is
    left is ranging.
    """

    def __init__(self, parameters: RegimeParameters | None = None) -> None:
        self._parameters = parameters or RegimeParameters()

    def classify(self, features: MarketFeatures) -> RegimeAssessment:
        minute = features.for_timeframe(Timeframe.M1)
        wider, before = (
            features.for_timeframe(Timeframe.M5),
            features.previous_for(Timeframe.M5),
        )
        if not features.is_usable or minute is None or wider is None or before is None:
            return UNKNOWN
        recent, usual = minute.volatility_20, wider.volatility_20
        atr, fast, slow, slow_before = wider.atr_14, wider.ema_9, wider.ema_20, before.ema_20
        lower, upper = wider.donchian_lower, wider.donchian_upper
        if (
            recent is None
            or usual is None
            or atr is None
            or fast is None
            or slow is None
            or slow_before is None
            or lower is None
            or upper is None
            or usual <= 0
            or atr <= 0
        ):
            return UNKNOWN
        rules = self._parameters
        # Volatility grows with the square root of time.
        ratio = recent * math.sqrt(5) / usual
        slope = (slow - slow_before) / atr
        if ratio >= rules.high_volatility:
            return _found(MarketRegime.HIGH_VOLATILITY, ratio / rules.high_volatility)
        if not lower <= wider.close <= upper:
            distance = max(lower - wider.close, wider.close - upper) / atr
            return _found(MarketRegime.BREAKOUT, 1 + distance)
        if slope >= rules.trend_slope and wider.close > slow and fast > slow:
            return _found(MarketRegime.TRENDING_UP, slope / rules.trend_slope)
        if slope <= -rules.trend_slope and wider.close < slow and fast < slow:
            return _found(MarketRegime.TRENDING_DOWN, -slope / rules.trend_slope)
        if ratio <= rules.low_volatility:
            return _found(MarketRegime.LOW_VOLATILITY, rules.low_volatility / max(ratio, 0.01))
        return _found(MarketRegime.RANGING, 2 - min(abs(slope) / rules.trend_slope, 1))


def _found(regime: MarketRegime, strength: float) -> RegimeAssessment:
    """strength is 1 at the edge of the rule and 2 or more when it clearly applies."""
    return RegimeAssessment(regime=regime, confidence=min(max(strength / 2, 0.0), 1.0))
