"""A BID candle together with its separately stored spread."""

from dataclasses import dataclass
from decimal import Decimal

from core.domain.errors import DomainValidationError
from core.domain.market import Candle
from core.domain.validation import (
    require_bool,
    require_non_negative,
    require_positive,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class SpreadStats:
    """Spread (ask minus bid) over the ticks of one bar. total is the sum over all ticks."""

    closing: Decimal
    minimum: Decimal
    maximum: Decimal
    total: Decimal

    def __post_init__(self) -> None:
        for name in ("closing", "minimum", "maximum", "total"):
            require_non_negative(name, getattr(self, name))
        if not self.minimum <= self.closing <= self.maximum:
            raise DomainValidationError("closing spread must lie between minimum and maximum")


@dataclass(frozen=True, slots=True, kw_only=True)
class Bar:
    """A completed candle built from BID prices, plus what the ticks say about cost and quality.

    Sums are stored instead of averages so that bars can be combined, and session VWAP
    calculated, without rounding. suspect means at least one tick was flagged as extreme.
    """

    candle: Candle
    spread: SpreadStats
    bid_total: Decimal
    suspect: bool

    def __post_init__(self) -> None:
        if not isinstance(self.candle, Candle):
            raise DomainValidationError("candle must be a Candle")
        if not isinstance(self.spread, SpreadStats):
            raise DomainValidationError("spread must be a SpreadStats")
        require_bool("suspect", self.suspect)
        require_positive("bid_total", self.bid_total)
        volume = self.candle.tick_volume
        if volume is None or volume < 1 or volume != volume.to_integral_value():
            raise DomainValidationError("a bar needs a whole tick_volume of at least 1")
        for name, total, low, high in (
            ("bid_total", self.bid_total, self.candle.low, self.candle.high),
            ("spread total", self.spread.total, self.spread.minimum, self.spread.maximum),
        ):
            if not low * volume <= total <= high * volume:
                raise DomainValidationError(f"{name} {total} is impossible for {volume} ticks")

    @property
    def tick_count(self) -> int:
        assert self.candle.tick_volume is not None
        return int(self.candle.tick_volume)

    @property
    def average_spread(self) -> Decimal:
        return self.spread.total / self.tick_count
