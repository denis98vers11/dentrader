"""The costs and delay of simulated order execution."""

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from core.domain.errors import DomainValidationError
from core.domain.validation import require_non_negative

MAXIMUM_LATENCY = timedelta(seconds=10)


@dataclass(frozen=True, slots=True, kw_only=True)
class ExecutionCosts:
    """Slippage is in price units (USD per ounce for XAUUSD) and always against the trader.

    market_slippage applies to each market order, stop_slippage to a stop-loss. A take-profit has
    none. commission_per_lot covers entry and exit together, in the account currency. latency is
    the time between creating an order and its earliest possible fill.
    """

    market_slippage: Decimal
    stop_slippage: Decimal
    commission_per_lot: Decimal
    latency: timedelta

    def __post_init__(self) -> None:
        for name in ("market_slippage", "stop_slippage", "commission_per_lot"):
            require_non_negative(name, getattr(self, name))
        if (
            not isinstance(self.latency, timedelta)
            or not timedelta(0) <= self.latency <= MAXIMUM_LATENCY
        ):
            raise DomainValidationError(f"latency must be zero to {MAXIMUM_LATENCY}")

    @property
    def largest_round_trip_slippage(self) -> Decimal:
        """An entry at market, then the more expensive kind of exit."""
        return self.market_slippage + max(self.market_slippage, self.stop_slippage)
