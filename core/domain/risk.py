"""Risk limits, the state they are judged against, and the verdict on one proposed order."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from core.domain.enums import Side
from core.domain.errors import DomainValidationError
from core.domain.portfolio import OpenTrade
from core.domain.validation import (
    ZERO,
    require_bool,
    require_decimal,
    require_enum,
    require_non_negative,
    require_positive,
    require_text,
    to_utc,
)

MAXIMUM_RISK_PER_TRADE = Decimal("0.05")
MAXIMUM_DAILY_LOSS_LIMIT = Decimal("0.20")
MAXIMUM_CONSECUTIVE_LOSSES = 20
_DURATION_CEILINGS = {
    "loss_pause": timedelta(hours=24),
    "decision_validity": timedelta(minutes=1),
    "entry_cutoff": timedelta(hours=4),
}


@dataclass(frozen=True, slots=True, kw_only=True)
class RiskDecision:
    """Approval is bound to a symbol, side, quantity and stop, so it cannot be reused for
    a different trade. maximum_loss is in the account currency.

    reduce_only approvals may only shrink an existing position and need no stop.
    worst_price is the worst price at which the entry may fill. None means no such protection,
    so the loss can then exceed maximum_loss. Exits never have one, as they must always fill.

    An approval is valid up to and including expires_at; a rejection has none.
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
    expires_at: datetime | None
    reduce_only: bool = False
    worst_price: Decimal | None = None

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
        if self.worst_price is not None:
            require_positive("worst_price", self.worst_price)
            if self.reduce_only or not self.approved:
                raise DomainValidationError("only an approved entry may have a worst_price")
        if not self.approved:
            if self.approved_quantity != ZERO or self.maximum_loss != ZERO:
                raise DomainValidationError("a rejected decision must approve nothing")
            if self.expires_at is not None:
                raise DomainValidationError("a rejected decision must not have expires_at")
            return
        object.__setattr__(self, "expires_at", to_utc("expires_at", self.expires_at))
        if self.expires_at is None or self.expires_at <= self.timestamp:
            raise DomainValidationError("expires_at must be later than the decision")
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

    minimum_stop_distance and slippage_allowance are in price units (USD per ounce for XAUUSD).
    The slippage allowance covers entry and exit together, as does commission_per_lot, which is
    in the account currency. maximum_entry_deviation, also in price units, is how much worse than
    the quote an entry may fill, including its slippage; None means any price. entry_cutoff is the
    time before a scheduled closure in which no position may be opened. decision_validity applies
    to signals and to approvals.
    """

    risk_per_trade: Decimal
    daily_loss_limit: Decimal
    maximum_open_positions: int
    maximum_consecutive_losses: int
    loss_pause: timedelta
    minimum_stop_distance: Decimal
    maximum_lots: Decimal
    slippage_allowance: Decimal
    commission_per_lot: Decimal
    decision_validity: timedelta
    entry_cutoff: timedelta
    maximum_entry_deviation: Decimal | None = None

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
        losses = self.maximum_consecutive_losses
        if type(losses) is not int or not 1 <= losses <= MAXIMUM_CONSECUTIVE_LOSSES:
            raise DomainValidationError(
                f"maximum_consecutive_losses must be 1 to {MAXIMUM_CONSECUTIVE_LOSSES}"
            )
        for name in ("minimum_stop_distance", "maximum_lots", "slippage_allowance"):
            require_positive(name, getattr(self, name))
        require_non_negative("commission_per_lot", self.commission_per_lot)
        if self.maximum_entry_deviation is not None:
            require_positive("maximum_entry_deviation", self.maximum_entry_deviation)
        for name, longest in _DURATION_CEILINGS.items():
            duration = getattr(self, name)
            if not isinstance(duration, timedelta) or not timedelta(0) < duration <= longest:
                raise DomainValidationError(f"{name} must be above zero and at most {longest}")


@dataclass(frozen=True, slots=True, kw_only=True)
class KillSwitch:
    """An active kill switch. It stays active until someone switches it off."""

    activated_at: datetime
    reason: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "activated_at", to_utc("activated_at", self.activated_at))
        require_text("reason", self.reason)


@dataclass(frozen=True, slots=True, kw_only=True)
class RiskState:
    """What the Risk Engine must remember between decisions and across restarts.

    starting_equity is the equity at session_start, including any open position. Once
    daily_limit_hit is set, it stays set until the next session, even if equity recovers.
    last_equity is the account equity at updated_at. open_trade must match the broker's position.
    """

    account_id: str
    updated_at: datetime
    last_equity: Decimal
    session_start: datetime
    starting_equity: Decimal
    daily_limit_hit: bool
    consecutive_losses: int
    paused_until: datetime | None
    kill_switch: KillSwitch | None
    open_trade: OpenTrade | None

    def __post_init__(self) -> None:
        require_text("account_id", self.account_id)
        object.__setattr__(self, "updated_at", to_utc("updated_at", self.updated_at))
        require_decimal("last_equity", self.last_equity)
        object.__setattr__(self, "session_start", to_utc("session_start", self.session_start))
        if self.updated_at < self.session_start:
            raise DomainValidationError("updated_at must not precede session_start")
        require_positive("starting_equity", self.starting_equity)
        require_bool("daily_limit_hit", self.daily_limit_hit)
        if type(self.consecutive_losses) is not int or self.consecutive_losses < 0:
            raise DomainValidationError("consecutive_losses must be a non-negative int")
        if self.paused_until is not None:
            object.__setattr__(self, "paused_until", to_utc("paused_until", self.paused_until))
        if self.kill_switch is not None and not isinstance(self.kill_switch, KillSwitch):
            raise DomainValidationError("kill_switch must be a KillSwitch or None")
        if self.open_trade is not None and not isinstance(self.open_trade, OpenTrade):
            raise DomainValidationError("open_trade must be an OpenTrade or None")
