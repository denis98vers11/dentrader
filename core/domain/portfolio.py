"""Position and account state."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from core.domain.enums import Side
from core.domain.errors import DomainValidationError
from core.domain.signals import require_exit_levels
from core.domain.validation import (
    require_decimal,
    require_enum,
    require_non_negative,
    require_positive,
    require_text,
    to_utc,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class Position:
    """An open net position, in lots. A flat position is represented by its absence."""

    symbol: str
    side: Side
    quantity: Decimal
    average_entry_price: Decimal
    opened_at: datetime
    updated_at: datetime
    stop_loss: Decimal | None
    take_profit: Decimal | None

    def __post_init__(self) -> None:
        require_text("symbol", self.symbol)
        require_enum("side", self.side, Side)
        require_positive("quantity", self.quantity)
        require_positive("average_entry_price", self.average_entry_price)
        object.__setattr__(self, "opened_at", to_utc("opened_at", self.opened_at))
        object.__setattr__(self, "updated_at", to_utc("updated_at", self.updated_at))
        if self.updated_at < self.opened_at:
            raise DomainValidationError("updated_at must not precede opened_at")
        require_exit_levels(self.side, self.stop_loss, self.take_profit)

    def pnl_at(self, exit_price: Decimal, contract_size: Decimal) -> Decimal:
        """Gross profit in the quote currency if the whole position closed at exit_price.

        Callers must pass the side they would really get: bid for a BUY, ask for a SELL.
        """
        require_positive("exit_price", exit_price)
        require_positive("contract_size", contract_size)
        move = exit_price - self.average_entry_price
        if self.side is Side.SELL:
            move = -move
        return move * self.quantity * contract_size


@dataclass(frozen=True, slots=True, kw_only=True)
class AccountSnapshot:
    """Account values as reported by the broker, in the account currency.

    Balance, equity and available margin may be negative after a large loss.
    """

    account_id: str
    timestamp: datetime
    currency: str
    balance: Decimal
    equity: Decimal
    margin_used: Decimal
    margin_available: Decimal

    def __post_init__(self) -> None:
        require_text("account_id", self.account_id)
        require_text("currency", self.currency)
        object.__setattr__(self, "timestamp", to_utc("timestamp", self.timestamp))
        require_decimal("balance", self.balance)
        require_decimal("equity", self.equity)
        require_non_negative("margin_used", self.margin_used)
        require_decimal("margin_available", self.margin_available)
