"""Instrument specification. Quantities throughout the system are in lots."""

from dataclasses import dataclass
from decimal import Decimal

from core.domain.errors import DomainValidationError
from core.domain.validation import require_positive, require_text


@dataclass(frozen=True, slots=True, kw_only=True)
class InstrumentSpec:
    """Broker-supplied contract details. There are deliberately no default values."""

    symbol: str
    quote_currency: str
    contract_size: Decimal
    tick_size: Decimal
    minimum_lot: Decimal
    lot_step: Decimal

    def __post_init__(self) -> None:
        require_text("symbol", self.symbol)
        require_text("quote_currency", self.quote_currency)
        for name in ("contract_size", "tick_size", "minimum_lot", "lot_step"):
            require_positive(name, getattr(self, name))
        if self.minimum_lot % self.lot_step != 0:
            raise DomainValidationError("minimum_lot must be a multiple of lot_step")

    @property
    def tick_value(self) -> Decimal:
        """Value of one tick for one lot, in the quote currency."""
        return self.contract_size * self.tick_size

    def is_valid_quantity(self, quantity: Decimal) -> bool:
        return quantity >= self.minimum_lot and quantity % self.lot_step == 0
