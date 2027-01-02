"""Converts tick files from HistData.com ("Generic ASCII", tick data) into our own format.

Their rows look like 20120201 000003660,1.306600,1.306770,0: time with milliseconds, bid, ask and an
unused volume. Times are Eastern Standard Time all year, without daylight saving.
"""

import gzip
import re
import zlib
from collections.abc import Iterable, Iterator
from io import TextIOWrapper
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from adapters.market_data.csv_ticks import TickFileError

_ROW = re.compile(r"(\d{4})(\d\d)(\d\d) (\d\d)(\d\d)(\d\d)(\d{3}),([^,]*),([^,]*),[^,]*", re.ASCII)
_LARGEST_FILE = 4 * 1024**3
"""Bytes after unpacking. A month of ticks is far smaller; this only stops a harmful archive."""


def convert(archive: Path, output: Path) -> int:
    """Write a .csv.gz file for the import and return its number of rows.

    Every row is kept, so line numbers stay comparable. A row that cannot be understood becomes one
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
                count = _write(temporary, _converted(text))
        temporary.rename(output)
    except (OSError, EOFError, BadZipFile, zlib.error, NotImplementedError, RuntimeError) as error:
        raise TickFileError(f"{archive.name} cannot be converted: {error}") from error
    finally:
        temporary.unlink(missing_ok=True)
    return count


def _converted(lines: Iterable[str]) -> Iterator[str]:
    for line in lines:
        if not (text := line.strip()):
            continue
        if (match := _ROW.fullmatch(text)) is None:
            yield "unreadable,,\n"
            continue
        year, month, day, hour, minute, second, milliseconds, bid, ask = match.groups()
        moment = f"{year}-{month}-{day}T{hour}:{minute}:{second}.{milliseconds}-05:00"
        yield f"{moment},{bid},{ask}\n"


def _write(path: Path, rows: Iterable[str]) -> int:
    count = 0
    # Without a name and time inside, the same input always gives the same file and dataset ID.
    with (
        path.open("wb") as file,
        gzip.GzipFile("", "wb", compresslevel=6, fileobj=file, mtime=0) as packed,
        TextIOWrapper(packed, encoding="utf-8", newline="\n") as text,
    ):
        text.write("timestamp,bid,ask\n")
        for row in rows:
            text.write(row)
            count += 1
    return count
