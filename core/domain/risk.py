"""Risk limits and the Risk Engine's verdict on one proposed order."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from core.domain.enums import Side
from core.domain.errors import DomainValidationError
from core.domain.validation import (
    ZERO,
    require_bool,
    require_enum,
    require_non_negative,
    require_positive,
    require_text,
    to_utc,
)

MAXIMUM_RISK_PER_TRADE = Decimal("0.05")
MAXIMUM_DAILY_LOSS_LIMIT = Decimal("0.20")


@dataclass(frozen=True, slots=True, kw_only=True)
class RiskDecision:
    """Approval is bound to a symbol, side, quantity and stop, so it cannot be reused for
    a different trade. maximum_loss is in the account currency.

    reduce_only approvals may only shrink an existing position and need no stop.
    """

    decision_id: str
    signal_id: str
    timestamp: datetime
    symbol: str
    side: Side
    approved: bool
    reason: str
    approved_quantity: Decimal
    maximum_loss: Decimal
    stop_loss: Decimal | None
    reduce_only: bool = False

    def __post_init__(self) -> None:
        for name in ("decision_id", "signal_id", "symbol", "reason"):
            require_text(name, getattr(self, name))
        object.__setattr__(self, "timestamp", to_utc("timestamp", self.timestamp))
        require_enum("side", self.side, Side)
        require_bool("approved", self.approved)
        require_bool("reduce_only", self.reduce_only)
        require_non_negative("approved_quantity", self.approved_quantity)
        require_non_negative("maximum_loss", self.maximum_loss)
        if self.stop_loss is not None:
            require_positive("stop_loss", self.stop_loss)
        if not self.approved:
            if self.approved_quantity != ZERO or self.maximum_loss != ZERO:
                raise DomainValidationError("a rejected decision must approve nothing")
            return
        require_positive("approved_quantity", self.approved_quantity)
        if not self.reduce_only:
            require_positive("maximum_loss", self.maximum_loss)
            if self.stop_loss is None:
                raise DomainValidationError("an approval to open a position needs a stop_loss")


@dataclass(frozen=True, slots=True, kw_only=True)
class RiskLimits:
    """Account-wide limits. Fractions of equity: 0.0025 means 0.25%.

    The ceilings are sanity checks, not recommended limits. They catch a percentage entered
    as a fraction, such as 0.25 for 0.25%.
    """

    risk_per_trade: Decimal
    daily_loss_limit: Decimal
    maximum_open_positions: int

    def __post_init__(self) -> None:
        for name, ceiling in (
            ("risk_per_trade", MAXIMUM_RISK_PER_TRADE),
            ("daily_loss_limit", MAXIMUM_DAILY_LOSS_LIMIT),
        ):
            value = getattr(self, name)
            require_positive(name, value)
            if value > ceiling:
                raise DomainValidationError(
                    f"{name} must be at most {ceiling}, got {value}; use a fraction, not a percent"
                )
        if self.risk_per_trade > self.daily_loss_limit:
            raise DomainValidationError("risk_per_trade must not exceed daily_loss_limit")
        if type(self.maximum_open_positions) is not int or self.maximum_open_positions != 1:
            raise DomainValidationError("maximum_open_positions must be 1 in this version")
