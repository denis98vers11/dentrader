"""Decides how much of an order or exit one tick fills. The broker decides the price."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from core.domain.market import MarketTick
from core.domain.validation import require_positive


class FillModel(Protocol):
    def quantity(self, remaining: Decimal, tick: MarketTick) -> Decimal:
        """Return lots to fill now, from zero up to what remains."""
        ...


@dataclass(frozen=True, slots=True)
class FullFill:
    """Fills everything on the first eligible tick. Optimistic: ignores available liquidity."""

    def quantity(self, remaining: Decimal, tick: MarketTick) -> Decimal:
        return remaining


@dataclass(frozen=True, slots=True)
class LimitedFill:
    """Fills at most a fixed number of lots per order on each tick."""

    maximum_per_tick: Decimal

    def __post_init__(self) -> None:
        require_positive("maximum_per_tick", self.maximum_per_tick)

    def quantity(self, remaining: Decimal, tick: MarketTick) -> Decimal:
        return min(remaining, self.maximum_per_tick)
