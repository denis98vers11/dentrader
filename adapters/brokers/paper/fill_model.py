"""Decides how much of an order one tick fills. The broker decides the price."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from core.domain.market import MarketTick
from core.domain.orders import Order
from core.domain.validation import require_positive


class FillModel(Protocol):
    def quantity(self, order: Order, tick: MarketTick) -> Decimal:
        """Return lots to fill now, from zero up to the order's remaining quantity."""
        ...


@dataclass(frozen=True, slots=True)
class FullFill:
    """Fills everything on the first eligible tick. Optimistic: ignores available liquidity."""

    def quantity(self, order: Order, tick: MarketTick) -> Decimal:
        return order.remaining_quantity


@dataclass(frozen=True, slots=True)
class LimitedFill:
    """Fills at most a fixed number of lots per order on each tick."""

    maximum_per_tick: Decimal

    def __post_init__(self) -> None:
        require_positive("maximum_per_tick", self.maximum_per_tick)

    def quantity(self, order: Order, tick: MarketTick) -> Decimal:
        return min(order.remaining_quantity, self.maximum_per_tick)
