"""Inputs for strategies and models, calculated only from data available at the time.

Indicators are statistics, so they are floats. They must never be used as order prices
without an explicit, rounded conversion. None means there is not enough history yet.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from core.domain.enums import FeedStatus, Timeframe
from core.domain.errors import DomainValidationError
from core.domain.validation import (
    require_enum,
    require_finite_float,
    require_non_negative,
    require_positive,
    require_text,
    to_utc,
)

_RATIOS = ("body_ratio", "upper_wick_ratio", "lower_wick_ratio")
_OPTIONAL = (
    "ema_9",
    "ema_20",
    "ema_50",
    "rsi_14",
    "atr_14",
    "bollinger_lower",
    "bollinger_middle",
    "bollinger_upper",
    "macd_line",
    "macd_signal",
    "macd_histogram",
    "donchian_lower",
    "donchian_upper",
    "volatility_20",
    "momentum_10",
    "return_1",
    "return_5",
    "return_15",
)
# Parts of one indicator become available together.
_GROUPS = (
    ("bollinger_lower", "bollinger_middle", "bollinger_upper"),
    ("macd_line", "macd_signal", "macd_histogram"),
    ("donchian_lower", "donchian_upper"),
)
# Bands that must not cross, lowest first.
_ORDERED = (_GROUPS[0], _GROUPS[2])


@dataclass(frozen=True, slots=True, kw_only=True)
class TimeframeFeatures:
    """Indicators as of the most recent completed candle of one timeframe."""

    timeframe: Timeframe
    candle_close_time: datetime
    body_ratio: float
    upper_wick_ratio: float
    lower_wick_ratio: float
    ema_9: float | None = None
    ema_20: float | None = None
    ema_50: float | None = None
    rsi_14: float | None = None
    atr_14: float | None = None
    bollinger_lower: float | None = None
    bollinger_middle: float | None = None
    bollinger_upper: float | None = None
    macd_line: float | None = None
    macd_signal: float | None = None
    macd_histogram: float | None = None
    donchian_lower: float | None = None
    donchian_upper: float | None = None
    volatility_20: float | None = None
    momentum_10: float | None = None
    return_1: float | None = None
    return_5: float | None = None
    return_15: float | None = None

    def __post_init__(self) -> None:
        require_enum("timeframe", self.timeframe, Timeframe)
        object.__setattr__(
            self, "candle_close_time", to_utc("candle_close_time", self.candle_close_time)
        )
        for name in _RATIOS:
            value = getattr(self, name)
            require_finite_float(name, value)
            if not 0 <= value <= 1:
                raise DomainValidationError(f"{name} must be between 0 and 1, got {value}")
        for name in _OPTIONAL:
            if getattr(self, name) is not None:
                require_finite_float(name, getattr(self, name))
        for group in _GROUPS:
            if len({getattr(self, name) is None for name in group}) != 1:
                raise DomainValidationError(f"{', '.join(group)} must be set together")
        for group in _ORDERED:
            values = [getattr(self, name) for name in group]
            if values[0] is not None and values != sorted(values):
                raise DomainValidationError(f"{', '.join(group)} must not cross")
        if self.rsi_14 is not None and not 0 <= self.rsi_14 <= 100:
            raise DomainValidationError(f"rsi_14 must be between 0 and 100, got {self.rsi_14}")
        for name in ("atr_14", "volatility_20"):
            value = getattr(self, name)
            if value is not None and value < 0:
                raise DomainValidationError(f"{name} must not be negative, got {value}")


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketFeatures:
    """Everything known at one decision time.

    session_vwap is an approximation: spot gold has no central volume, so it is the average
    BID of the session with every tick counted once. A timeframe is absent until its first
    candle completes.
    """

    symbol: str
    timestamp: datetime
    tick_id: str
    feed_status: FeedStatus
    spread: Decimal
    session_vwap: Decimal | None
    timeframes: tuple[TimeframeFeatures, ...]

    def __post_init__(self) -> None:
        require_text("symbol", self.symbol)
        require_text("tick_id", self.tick_id)
        object.__setattr__(self, "timestamp", to_utc("timestamp", self.timestamp))
        require_enum("feed_status", self.feed_status, FeedStatus)
        require_non_negative("spread", self.spread)
        if self.session_vwap is not None:
            require_positive("session_vwap", self.session_vwap)
        if not isinstance(self.timeframes, tuple) or not all(
            isinstance(item, TimeframeFeatures) for item in self.timeframes
        ):
            raise DomainValidationError("timeframes must be a tuple of TimeframeFeatures")
        if len({item.timeframe for item in self.timeframes}) != len(self.timeframes):
            raise DomainValidationError("each timeframe may appear only once")
        for item in self.timeframes:
            if item.candle_close_time > self.timestamp:
                raise DomainValidationError(
                    f"{item.timeframe.value} features come from after the decision time"
                )

    @property
    def is_usable(self) -> bool:
        """Whether the feed is healthy enough to open a trade. Says nothing about warm-up."""
        return self.feed_status is FeedStatus.OK

    def for_timeframe(self, timeframe: Timeframe) -> TimeframeFeatures | None:
        return next((item for item in self.timeframes if item.timeframe is timeframe), None)
