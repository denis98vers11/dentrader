"""Reads historical bid/ask ticks from .csv or .csv.gz files. Format: docs/MARKET_DATA.md."""

import gzip
import hashlib
import re
import zlib
from bisect import bisect_right
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from enum import Enum
from io import TextIOWrapper
from pathlib import Path

from core.domain.market import MarketTick
from core.domain.validation import require_text
from core.market_data.quality import DataQualityLimits
from core.market_data.sessions import GapKind, classify_gap, is_market_open
from core.market_data.validator import TickProblem, TickValidator, ValidatedTick

_REQUIRED_HEADER = "timestamp,bid,ask"
_HEADERS = {_REQUIRED_HEADER, f"{_REQUIRED_HEADER},bid_size,ask_size"}
# Strict on purpose: Python's own parsers also accept week dates, "1e5" and "1_000", and
# silently cut nanoseconds.
_TIMESTAMP = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(\.\d{1,6})?(Z|[+-]\d\d:\d\d)", re.ASCII)
_PRICE = re.compile(r"-?\d{1,9}(\.\d{1,9})?", re.ASCII)
# Years outside this range are errors, such as 1970 for a missing time. They would also block
# later imports, because the stored period would overlap everything.
_YEARS = range(1990, 2100)
_MAXIMUM_EXAMPLES = 1000
_LARGE_JUMP = timedelta(minutes=1)
"""Rows that are merely out of order are late by much less than this."""


class TickFileError(Exception):
    """The file cannot be used. Nothing from it may be kept."""


class Rejection(str, Enum):
    WRONG_COLUMN_COUNT = "WRONG_COLUMN_COUNT"
    INVALID_TIMESTAMP = "INVALID_TIMESTAMP"
    INVALID_PRICE = "INVALID_PRICE"
    ASK_BELOW_BID = "ASK_BELOW_BID"
    OUT_OF_ORDER = "OUT_OF_ORDER"


@dataclass(slots=True)
class ImportReport:
    """What happened to every row. Complete only once the file has been read to the end."""

    accepted: int = 0
    duplicates: int = 0
    suspect: int = 0
    unexpected_gaps: int = 0
    outside_trading_hours: int = 0
    first_timestamp: datetime | None = None
    last_timestamp: datetime | None = None
    rejections: Counter[Rejection] = field(default_factory=Counter)
    examples: list[tuple[int, Rejection]] = field(default_factory=list)
    """Line number and reason of the first rejected rows; the counts cover all of them."""
    ends_mid_line: bool = False
    """The last row has no line ending, so the file may have been cut off."""

    @property
    def rejected(self) -> int:
        return self.rejections.total()

    @property
    def rows(self) -> int:
        return self.accepted + self.duplicates + self.rejected


class _FutureTimeCheck:
    """Finds an accepted row whose wrong time lies in the future.

    Such a row jumps ahead, and the correct rows after it then seem to be out of order. They fit
    exactly into the time that it skipped, which an ordinary late row does not.
    """

    def __init__(self) -> None:
        self._starts: list[datetime] = []
        self._jumps: list[tuple[int, datetime]] = []
        self._first: tuple[int, datetime] | None = None
        self._last: tuple[int, datetime] | None = None
        self._accepted = 0

    def accept(self, line_number: int, moment: datetime) -> None:
        current = (line_number, moment)
        if self._last is None:
            self._first = current
        elif moment - self._last[1] > _LARGE_JUMP:
            self._starts.append(self._last[1])
            self._jumps.append(current)
        self._last = current
        self._accepted += 1

    def cause_of(self, late: datetime) -> tuple[int, datetime] | None:
        """Return the row that wrongly made this one look out of order, if there is one."""
        if self._last is None or self._last[1] - late <= _LARGE_JUMP:
            return None
        if self._accepted == 1:
            return self._first
        index = bisect_right(self._starts, late) - 1
        if index >= 0 and late < self._jumps[index][1]:
            return self._jumps[index]
        return None

    def lone_last_row(self, limit: timedelta) -> tuple[int, datetime] | None:
        """Return the last row if it alone follows an unexpected gap."""
        if self._last is None or not self._jumps or self._jumps[-1] != self._last:
            return None
        kind = classify_gap(self._starts[-1], self._last[1], limit=limit)
        return self._last if kind is GapKind.UNEXPECTED else None


class CsvTickFile:
    """One tick file. Implements HistoricalTickSource."""

    def __init__(self, path: Path, *, symbol: str, source: str, limits: DataQualityLimits) -> None:
        require_text("symbol", symbol)
        require_text("source", source)
        if not path.name.endswith((".csv", ".csv.gz")):
            raise TickFileError(f"{path.name} is not a .csv or .csv.gz file")
        self._path = path
        self._symbol = symbol
        self._source = source
        self._limits = limits
        self._dataset_id = self._hash()
        self.report = ImportReport()

    @property
    def dataset_id(self) -> str:
        """SHA-256 of the file as stored, so a compressed copy has a different ID."""
        return self._dataset_id

    @property
    def symbol(self) -> str:
        return self._symbol

    def read(self) -> Iterator[ValidatedTick]:
        """Yield accepted ticks one at a time, without loading the file into memory."""
        self.report = report = ImportReport()
        validator = TickValidator(self._symbol, self._limits)
        times = _FutureTimeCheck()
        for line_number, line, columns in self._lines(report):
            outcome = self._parse(line_number, line, columns)
            if isinstance(outcome, MarketTick):
                checked = validator.check(outcome)
                if checked is TickProblem.DUPLICATE:
                    report.duplicates += 1
                    continue
                if isinstance(checked, ValidatedTick):
                    times.accept(line_number, outcome.timestamp)
                    self._count(report, checked)
                    yield checked
                    continue
                if cause := times.cause_of(outcome.timestamp):
                    raise self._future_time(
                        cause, f"line {line_number} goes back to {outcome.timestamp.isoformat()}"
                    )
                outcome = Rejection.OUT_OF_ORDER
            report.rejections[outcome] += 1
            if len(report.examples) < _MAXIMUM_EXAMPLES:
                report.examples.append((line_number, outcome))
        if cause := times.lone_last_row(self._limits.unexpected_gap):
            raise self._future_time(cause, "it is the only row after an unexpected gap")
        self._check_result(report)

    def _future_time(self, row: tuple[int, datetime], reason: str) -> TickFileError:
        line_number, moment = row
        return TickFileError(
            f"{self._path.name}: line {line_number} probably has a wrong time in the future, "
            f"{moment.isoformat()}, because {reason}. Correct or remove that row and import again"
        )

    def _hash(self) -> str:
        try:
            with self._path.open("rb") as file:
                return hashlib.file_digest(file, "sha256").hexdigest()
        except OSError as error:
            raise TickFileError(f"cannot read {self._path.name}: {error.strerror}") from error

    def _lines(self, report: ImportReport) -> Iterator[tuple[int, str, int]]:
        """Yield line number, text and expected column count of each data row.

        The header is line 1; blank lines are skipped.
        """
        is_compressed = self._path.suffix == ".gz"
        try:
            with (
                gzip.open(self._path, "rb") if is_compressed else self._path.open("rb") as raw,
                # Undecodable bytes become an invalid field, so they only cost their own row.
                TextIOWrapper(raw, encoding="utf-8-sig", errors="replace") as text,
            ):
                header = text.readline().strip()
                if header not in _HEADERS:
                    raise TickFileError(f"{self._path.name} must start with {_REQUIRED_HEADER}")
                columns = header.count(",") + 1
                for line_number, line in enumerate(text, start=2):
                    report.ends_mid_line = not line.endswith("\n")
                    if stripped := line.strip():
                        yield line_number, stripped, columns
        except (OSError, EOFError, zlib.error) as error:
            raise TickFileError(f"{self._path.name} is damaged or unreadable: {error}") from error

    def _parse(self, line_number: int, line: str, columns: int) -> MarketTick | Rejection:
        fields = line.split(",")
        if len(fields) != columns:
            return Rejection.WRONG_COLUMN_COUNT
        timestamp_text, bid_text, ask_text = fields[:3]
        if not _TIMESTAMP.fullmatch(timestamp_text):
            return Rejection.INVALID_TIMESTAMP
        try:
            timestamp = datetime.fromisoformat(timestamp_text)
        except ValueError:
            return Rejection.INVALID_TIMESTAMP
        if timestamp.year not in _YEARS:
            return Rejection.INVALID_TIMESTAMP
        if not _PRICE.fullmatch(bid_text) or not _PRICE.fullmatch(ask_text):
            return Rejection.INVALID_PRICE
        bid, ask = Decimal(bid_text), Decimal(ask_text)
        if bid <= 0 or ask <= 0:
            return Rejection.INVALID_PRICE
        if ask < bid:
            return Rejection.ASK_BELOW_BID
        return MarketTick(
            tick_id=f"{self._dataset_id[:12]}:{line_number}",
            symbol=self._symbol,
            timestamp=timestamp,
            bid=bid,
            ask=ask,
            source=self._source,
        )

    def _count(self, report: ImportReport, checked: ValidatedTick) -> None:
        moment, previous = checked.tick.timestamp, report.last_timestamp
        report.accepted += 1
        report.suspect += checked.suspect
        report.outside_trading_hours += not is_market_open(moment)
        if previous is None:
            report.first_timestamp = moment
        elif moment - previous > self._limits.unexpected_gap:
            kind = classify_gap(previous, moment, limit=self._limits.unexpected_gap)
            report.unexpected_gaps += kind is GapKind.UNEXPECTED
        report.last_timestamp = moment

    def _check_result(self, report: ImportReport) -> None:
        if report.accepted == 0:
            raise TickFileError(f"{self._path.name} contains no valid ticks")
        if report.rejected > report.rows * self._limits.maximum_rejected_rows:
            raise TickFileError(
                f"{self._path.name}: {report.rejected} of {report.rows} rows rejected "
                f"({', '.join(f'{reason.value} {n}' for reason, n in report.rejections.items())})"
            )
        if self._hash() != self._dataset_id:
            raise TickFileError(f"{self._path.name} changed while it was being read")
