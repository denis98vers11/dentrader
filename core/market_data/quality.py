"""Thresholds for judging market data. The values come from configuration."""

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from core.domain.errors import DomainValidationError
from core.domain.validation import require_positive

# Sanity ceilings that catch unit mistakes, such as 1 for 1% or milliseconds for seconds.
_FRACTION_CEILING = Decimal("0.10")
_GAP_CEILING = timedelta(hours=1)


@dataclass(frozen=True, slots=True, kw_only=True)
class DataQualityLimits:
    """Limits are inclusive: only a value beyond a limit is a problem.

    stale_after: time without a tick before a live feed is stale.
    unexpected_gap: time without a tick, while the market should be open, that counts as a gap.
    maximum_spread: in price units (USD per ounce for XAUUSD).
    maximum_tick_move: change between consecutive ticks, as a fraction of the price.
    maximum_rejected_rows: fraction of rows an import may reject.
    """

    stale_after: timedelta
    unexpected_gap: timedelta
    maximum_spread: Decimal
    maximum_tick_move: Decimal
    maximum_rejected_rows: Decimal

    def __post_init__(self) -> None:
        for name in ("stale_after", "unexpected_gap"):
            value = getattr(self, name)
            if not isinstance(value, timedelta) or value <= timedelta(0):
                raise DomainValidationError(f"{name} must be a positive duration")
        if self.unexpected_gap > _GAP_CEILING:
            raise DomainValidationError(f"unexpected_gap must be at most {_GAP_CEILING}")
        if self.stale_after > self.unexpected_gap:
            raise DomainValidationError("stale_after must not exceed unexpected_gap")
        require_positive("maximum_spread", self.maximum_spread)
        for name in ("maximum_tick_move", "maximum_rejected_rows"):
            value = getattr(self, name)
            require_positive(name, value)
            if value > _FRACTION_CEILING:
                raise DomainValidationError(
                    f"{name} must be at most {_FRACTION_CEILING}, got {value}; "
                    "use a fraction, not a percent"
                )
