"""Converts tick files from HistData.com ("Generic ASCII", tick data) into our own format.

Their rows look like 20120201 000003660,1.306600,1.306770,0: time with milliseconds, bid, ask and an
unused volume.

HistData describes the times as Eastern Standard Time all year. The daily trading break in the files
of 2026 shows something else: the clock is five hours behind London and follows the European clock
changes. Without this correction, seven months would be wrong by one hour.
"""

import gzip
import re
import zlib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import cache
from io import TextIOWrapper
from pathlib import Path
from zipfile import BadZipFile, ZipFile
from zoneinfo import ZoneInfo

from adapters.market_data.csv_ticks import TickFileError

_ROW = re.compile(r"(\d{4})(\d\d)(\d\d) (\d\d)(\d\d)(\d\d)(\d{3}),([^,]*),([^,]*),[^,]*", re.ASCII)
_LONDON = ZoneInfo("Europe/London")
_SECOND = timedelta(seconds=1)
_LARGEST_FILE = 4 * 1024**3
"""Bytes after unpacking. A month of ticks is far smaller; this only stops a harmful archive."""


@dataclass(slots=True)
class Conversion:
    """read counts the rows of the archive and written those of the new file.

    delayed rows were up to one second older than the row before. Newer files have whole seconds
    only, so their order within a second is uncertain. They get the time of the row before, which
    can make information later but never earlier.

    repeated rows were left out. On the Sunday when the clock goes back, the files contain one hour
    twice, word for word.
    """

    read: int = 0
    written: int = 0
    delayed: int = 0
    repeated: int = 0


def convert(archive: Path, output: Path, *, one_per_second: bool = False) -> Conversion:
    """Write a .csv.gz file for the import.

    one_per_second keeps only the last quote of each second, which makes backtests much faster but
    hides price peaks within a second. A row that cannot be understood becomes one
    that the import rejects and counts. Raises TickFileError, and never replaces an existing file.
    """
    if not output.name.endswith(".csv.gz"):
        raise TickFileError(f"{output.name} must end in .csv.gz")
    if output.exists():
        raise TickFileError(f"{output} already exists")
    temporary = output.with_name(f"{output.name}.partial")
    try:
        with ZipFile(archive) as content:
            members = [item for item in content.infolist() if item.filename.endswith(".csv")]
            if len(members) != 1:
                raise TickFileError(f"{archive.name} must contain exactly one .csv file")
            if members[0].file_size > _LARGEST_FILE:
                raise TickFileError(f"{archive.name} is too large")
            with (
                content.open(members[0]) as raw,
                TextIOWrapper(raw, encoding="utf-8", errors="replace") as text,
            ):
                result = Conversion()
                rows = _converted(text, result)
                _write(temporary, _last_of_each_second(rows) if one_per_second else rows, result)
        temporary.rename(output)
    except (OSError, EOFError, BadZipFile, zlib.error, NotImplementedError, RuntimeError) as error:
        raise TickFileError(f"{archive.name} cannot be converted: {error}") from error
    finally:
        temporary.unlink(missing_ok=True)
    return result


def _converted(lines: Iterable[str], result: Conversion) -> Iterator[tuple[datetime | None, str]]:
    """Yield time and prices; the time is None if the row is unreadable."""
    previous: datetime | None = None
    hour, rows_of_hour, is_repeating = "", set[str](), False
    for line in lines:
        if not (text := line.strip()):
            continue
        result.read += 1
        if (match := _ROW.fullmatch(text)) is None:
            yield None, ","
            continue
        if text[:11] != hour:
            hour, rows_of_hour = text[:11], set()
        *numbers, bid, ask = match.groups()
        try:
            year, month, day, hours, minute, second, milliseconds = map(int, numbers)
            moment = datetime(
                year,
                month,
                day,
                hours,
                minute,
                second,
                milliseconds * 1000,
                _offset(year, month, day),
            )
        except ValueError:
            yield None, ","
            continue
        if previous is not None:
            is_repeating = (
                text in rows_of_hour
                and moment <= previous
                and (is_repeating or previous - moment > _SECOND)
            )
            if is_repeating:
                result.repeated += 1
                continue
            if timedelta(0) < previous - moment <= _SECOND:
                result.delayed += 1
                moment = previous
        rows_of_hour.add(text)
        previous = moment
        yield moment, f"{bid},{ask}"


@cache
def _offset(year: int, month: int, day: int) -> timezone:
    """The clock changes on Sunday mornings, before trading begins, so a day has one offset."""
    london = datetime(year, month, day, 12, tzinfo=_LONDON).utcoffset()
    assert london is not None
    return timezone(london - timedelta(hours=5))


def _last_of_each_second(
    rows: Iterable[tuple[datetime | None, str]],
) -> Iterator[tuple[datetime | None, str]]:
    waiting: tuple[datetime, str] | None = None
    for moment, prices in rows:
        if moment is None:
            yield moment, prices
            continue
        if waiting is not None and waiting[0].replace(microsecond=0) != moment.replace(
            microsecond=0
        ):
            yield waiting
        waiting = moment, prices
    if waiting is not None:
        yield waiting


def _write(path: Path, rows: Iterable[tuple[datetime | None, str]], result: Conversion) -> None:
    # Without a name and time inside, the same input always gives the same file and dataset ID.
    with (
        path.open("wb") as file,
        gzip.GzipFile("", "wb", compresslevel=6, fileobj=file, mtime=0) as packed,
        TextIOWrapper(packed, encoding="utf-8", newline="\n") as text,
    ):
        text.write("timestamp,bid,ask\n")
        for moment, prices in rows:
            name = "unreadable" if moment is None else moment.isoformat(timespec="milliseconds")
            text.write(f"{name},{prices}\n")
            result.written += 1
