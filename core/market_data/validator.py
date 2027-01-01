"""Checks each tick against the one before it. Used unchanged for files and live feeds."""

from dataclasses import dataclass
from enum import Enum

from core.domain.market import MarketTick
from core.market_data.quality import DataQualityLimits


class TickProblem(str, Enum):
    """Why a tick was not accepted."""

    DUPLICATE = "DUPLICATE"
    OUT_OF_ORDER = "OUT_OF_ORDER"


@dataclass(frozen=True, slots=True)
class ValidatedTick:
    """An accepted tick. suspect marks an extreme spread or price move."""

    tick: MarketTick
    suspect: bool


class TickValidator:
    """Accepts ticks in time order and flags extreme ones, using only past data.

    A bad price is flagged twice: when it appears, and when the price returns to normal.
    Different quotes at the same time are kept in arrival order.
    """

    def __init__(self, symbol: str, limits: DataQualityLimits) -> None:
        self._symbol = symbol
        self._limits = limits
        self._previous: MarketTick | None = None

    def check(self, tick: MarketTick) -> ValidatedTick | TickProblem:
        if tick.symbol != self._symbol:
            raise ValueError(f"expected a {self._symbol} tick, got {tick.symbol}")
        previous = self._previous
        suspect = tick.spread > self._limits.maximum_spread
        if previous is not None:
            if tick.timestamp < previous.timestamp:
                return TickProblem.OUT_OF_ORDER
            if (tick.timestamp, tick.bid, tick.ask) == (
                previous.timestamp,
                previous.bid,
                previous.ask,
            ):
                return TickProblem.DUPLICATE
            move = abs(tick.bid - previous.bid)
            suspect = suspect or move > previous.bid * self._limits.maximum_tick_move
        self._previous = tick
        return ValidatedTick(tick, suspect)
