"""What the simulated broker must remember across a restart."""

from dataclasses import dataclass
from decimal import Decimal

from core.domain.orders import Fill
from core.domain.portfolio import Position
from core.domain.validation import require_decimal, require_text


@dataclass(frozen=True, slots=True, kw_only=True)
class PaperAccount:
    """The simulated account. Open orders are missing on purpose: a restart cancels them.

    recent_keys are idempotency keys that must not be used again. recent_fills let the application
    count fills that it had not yet processed when it stopped. Both are limited to the latest ones.
    """

    account_id: str
    balance: Decimal
    position: Position | None
    entry_order_id: str
    is_stop_triggered: bool
    order_count: int
    fill_count: int
    recent_keys: tuple[str, ...]
    recent_fills: tuple[Fill, ...]

    def __post_init__(self) -> None:
        require_text("account_id", self.account_id)
        require_decimal("balance", self.balance)
        if self.position is not None:
            require_text("entry_order_id", self.entry_order_id)
