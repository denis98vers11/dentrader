"""Storage interfaces for market data. Implementations live in adapters/storage."""

from collections.abc import Iterable, Iterator
from datetime import datetime
from typing import Protocol

from core.domain.bars import Bar
from core.domain.enums import Timeframe
from core.market_data.provider import HistoricalTickSource
from core.market_data.validator import ValidatedTick


class StorageError(Exception):
    """Stored market data could not be written or read safely."""


class TickStore(Protocol):
    """Keeps imported datasets. Within one symbol their time ranges must not overlap."""

    def add(self, source: HistoricalTickSource) -> bool:
        """Store a whole dataset or nothing. Returns False if it is already stored."""
        ...

    def read(
        self, symbol: str, start: datetime | None = None, end: datetime | None = None
    ) -> Iterator[ValidatedTick]:
        """Yield ticks within [start, end) in time order."""
        ...


class BarStore(Protocol):
    """Keeps one series of bars per symbol and timeframe. Bars can be rebuilt from ticks."""

    def replace(self, symbol: str, timeframe: Timeframe, bars: Iterable[Bar]) -> int:
        """Replace the whole series, or keep the old one on failure. Returns the bar count."""
        ...

    def read(
        self,
        symbol: str,
        timeframe: Timeframe,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> Iterator[Bar]:
        """Yield bars that open within [start, end) in time order."""
        ...
