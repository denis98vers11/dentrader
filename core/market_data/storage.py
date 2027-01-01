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
    """Keeps one series of bars per symbol and timeframe. Bars can be rebuilt from ticks.

    Bars are outdated from the moment new ticks are stored until every timeframe is rebuilt.
    Between begin_rebuild and finish_rebuild only the rebuilding store itself may read them.
    """

    def begin_rebuild(self, symbol: str) -> bool:
        """Mark the bars as outdated. Returns True if an earlier rebuild was never finished."""
        ...

    def finish_rebuild(self, symbol: str) -> None:
        """Mark the bars as complete again."""
        ...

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
