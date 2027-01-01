"""The source of market data, independent of where it comes from."""

from collections.abc import Iterator
from typing import Protocol

from core.market_data.validator import ValidatedTick


class HistoricalTickSource(Protocol):
    """A fixed set of past ticks."""

    @property
    def dataset_id(self) -> str:
        """Identifies the exact content, so results can be traced and repeated."""
        ...

    @property
    def symbol(self) -> str: ...

    def read(self) -> Iterator[ValidatedTick]:
        """Yield accepted ticks in time order.

        May raise after the last tick if the data as a whole is unacceptable. Consumers must
        therefore keep nothing until the iterator has finished.
        """
        ...
