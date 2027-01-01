"""Market data models."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from core.domain.enums import Timeframe
from core.domain.errors import DomainValidationError
from core.domain.validation import (
    require_enum,
    require_non_negative,
    require_positive,
    require_text,
    to_utc,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketTick:
    """One bid/ask quote. Stale, duplicate and out-of-order checks belong to the data engine."""

    tick_id: str
    symbol: str
    timestamp: datetime
    bid: Decimal
    ask: Decimal
    source: str

    def __post_init__(self) -> None:
        require_text("tick_id", self.tick_id)
        require_text("symbol", self.symbol)
        require_text("source", self.source)
        object.__setattr__(self, "timestamp", to_utc("timestamp", self.timestamp))
        require_positive("bid", self.bid)
        require_positive("ask", self.ask)
        if self.ask < self.bid:
            raise DomainValidationError(f"ask {self.ask} must not be below bid {self.bid}")

    @property
    def spread(self) -> Decimal:
        return self.ask - self.bid


@dataclass(frozen=True, slots=True, kw_only=True)
class Candle:
    """An OHLC bar covering [open_time, close_time). It is known only from close_time on."""

    symbol: str
    timeframe: Timeframe
    open_time: datetime
    close_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    source: str
    tick_volume: Decimal | None = None

    def __post_init__(self) -> None:
        require_text("symbol", self.symbol)
        require_text("source", self.source)
        require_enum("timeframe", self.timeframe, Timeframe)
        object.__setattr__(self, "open_time", to_utc("open_time", self.open_time))
        object.__setattr__(self, "close_time", to_utc("close_time", self.close_time))
        if self.close_time - self.open_time != self.timeframe.duration:
            raise DomainValidationError(f"candle must span exactly {self.timeframe.value}")
        for name in ("open", "high", "low", "close"):
            require_positive(name, getattr(self, name))
        if self.high < max(self.open, self.close, self.low):
            raise DomainValidationError("high must be the highest price")
        if self.low > min(self.open, self.close):
            raise DomainValidationError("low must be the lowest price")
        if self.tick_volume is not None:
            require_non_negative("tick_volume", self.tick_volume)
