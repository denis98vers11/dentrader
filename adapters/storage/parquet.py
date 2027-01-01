"""Market data in local Parquet files, for one writing process at a time.

    ticks/<symbol>/<dataset id>/<UTC day>.parquet, with manifest.json
    bars/<symbol>/<timeframe>.parquet, with REBUILDING while they do not match the ticks

New data is written under a temporary name and renamed when complete, so an interrupted write is
never visible. Prices are stored as text, which keeps every Decimal exactly as it was.
"""

import json
import re
import shutil
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from itertools import groupby
from pathlib import Path
from typing import Any

import polars as pl

from core.domain.bars import Bar, SpreadStats
from core.domain.enums import Timeframe
from core.domain.market import Candle, MarketTick
from core.domain.validation import to_utc
from core.market_data.provider import HistoricalTickSource
from core.market_data.storage import StorageError
from core.market_data.validator import ValidatedTick

_UTC_TIME = pl.Datetime("us", "UTC")
_TICK_SCHEMA = pl.Schema(
    {
        "timestamp": _UTC_TIME,
        "bid": pl.String(),
        "ask": pl.String(),
        "tick_id": pl.String(),
        "source": pl.String(),
        "suspect": pl.Boolean(),
    }
)
_BAR_SCHEMA = pl.Schema(
    {
        "open_time": _UTC_TIME,
        "open": pl.String(),
        "high": pl.String(),
        "low": pl.String(),
        "close": pl.String(),
        "tick_count": pl.Int64(),
        "bid_total": pl.String(),
        "spread_closing": pl.String(),
        "spread_minimum": pl.String(),
        "spread_maximum": pl.String(),
        "spread_total": pl.String(),
        "suspect": pl.Boolean(),
        "source": pl.String(),
    }
)
_BAR_CHUNK = 50_000
_MANIFEST = "manifest.json"
_REBUILDING = "REBUILDING"


@dataclass(frozen=True, slots=True)
class _Dataset:
    path: Path
    first: datetime
    last: datetime
    days: dict[str, int]
    """Tick count of each day file, to notice missing or incomplete files."""


class ParquetTickStore:
    """Implements TickStore."""

    def __init__(self, root: Path) -> None:
        self._root = root / "ticks"

    def add(self, source: HistoricalTickSource) -> bool:
        if not re.fullmatch(r"[0-9a-f]{64}", source.dataset_id):
            raise StorageError("a dataset ID must be a SHA-256 hash")
        folder = self._folder(source.symbol)
        final = folder / source.dataset_id
        if final.exists():
            return False
        temporary = folder / f".partial-{source.dataset_id}"
        # Only ever left behind by an interrupted import of this same dataset.
        shutil.rmtree(temporary, ignore_errors=True)
        temporary.mkdir(parents=True)
        try:
            first, last, days = self._write(source, temporary)
            self._require_no_overlap(source.symbol, first, last)
            manifest = {"first": first.isoformat(), "last": last.isoformat(), "days": days}
            (temporary / _MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")
            temporary.rename(final)
        finally:
            shutil.rmtree(temporary, ignore_errors=True)
        return True

    def read(
        self, symbol: str, start: datetime | None = None, end: datetime | None = None
    ) -> Iterator[ValidatedTick]:
        start, end = _bounds(start, end)
        for dataset in self._datasets(symbol):
            for day, count in sorted(dataset.days.items()):
                if not _day_in_range(date.fromisoformat(day), start, end):
                    continue
                path = dataset.path / f"{day}.parquet"
                frame = _load(path, _TICK_SCHEMA)
                if frame.height != count:
                    raise StorageError(f"{path.name} has {frame.height} ticks instead of {count}")
                frame = _within(frame, "timestamp", start, end)
                for timestamp, bid, ask, tick_id, source, suspect in frame.iter_rows():
                    tick = MarketTick(
                        tick_id=tick_id,
                        symbol=symbol,
                        timestamp=timestamp,
                        bid=Decimal(bid),
                        ask=Decimal(ask),
                        source=source,
                    )
                    yield ValidatedTick(tick, suspect)

    def _folder(self, symbol: str) -> Path:
        return self._root / _safe(symbol)

    def _write(
        self, source: HistoricalTickSource, folder: Path
    ) -> tuple[datetime, datetime, dict[str, int]]:
        """Write one file per UTC day, holding at most one day in memory."""
        first: datetime | None = None
        last: datetime | None = None
        days: dict[str, int] = {}
        for day, group in groupby(source.read(), key=lambda item: item.tick.timestamp.date()):
            rows = []
            for item in group:
                tick = item.tick
                if tick.symbol != source.symbol:
                    raise StorageError(f"dataset {source.symbol} contains a {tick.symbol} tick")
                if last is not None and tick.timestamp < last:
                    raise StorageError("ticks must be in time order")
                first, last = first or tick.timestamp, tick.timestamp
                rows.append(
                    (
                        tick.timestamp,
                        str(tick.bid),
                        str(tick.ask),
                        tick.tick_id,
                        tick.source,
                        item.suspect,
                    )
                )
            days[day.isoformat()] = len(rows)
            frame = pl.DataFrame(rows, schema=_TICK_SCHEMA, orient="row")
            frame.write_parquet(folder / f"{day.isoformat()}.parquet")
        if first is None or last is None:
            raise StorageError("a dataset must contain at least one tick")
        return first, last, days

    def _datasets(self, symbol: str) -> list[_Dataset]:
        """Return complete datasets, oldest first."""
        datasets = []
        for path in self._folder(symbol).glob("*"):
            if path.name.startswith(".") or not path.is_dir():
                continue
            manifest = path / _MANIFEST
            try:
                values = json.loads(manifest.read_text(encoding="utf-8"))
                first = to_utc("first", datetime.fromisoformat(values["first"]))
                last = to_utc("last", datetime.fromisoformat(values["last"]))
                days = {
                    date.fromisoformat(day).isoformat(): int(count)
                    for day, count in values["days"].items()
                }
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
                raise StorageError(f"unreadable manifest in {path.name}") from error
            datasets.append(_Dataset(path, first, last, days))
        return sorted(datasets, key=lambda item: (item.first, item.last))

    def _require_no_overlap(self, symbol: str, first: datetime, last: datetime) -> None:
        for other in self._datasets(symbol):
            if first <= other.last and last >= other.first:
                raise StorageError(
                    f"time range overlaps dataset {other.path.name[:12]} "
                    f"({other.first.isoformat()} to {other.last.isoformat()})"
                )


class ParquetBarStore:
    """Implements BarStore."""

    def __init__(self, root: Path) -> None:
        self._root = root / "bars"
        self._rebuilding: set[str] = set()

    def begin_rebuild(self, symbol: str) -> bool:
        marker = self._marker(symbol)
        was_unfinished = marker.exists()
        try:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.touch()
        except OSError as error:
            raise StorageError(f"cannot write to {marker.parent}: {error.strerror}") from error
        self._rebuilding.add(symbol)
        return was_unfinished

    def finish_rebuild(self, symbol: str) -> None:
        try:
            self._marker(symbol).unlink(missing_ok=True)
        except OSError as error:
            raise StorageError(f"cannot finish the candle rebuild: {error.strerror}") from error
        self._rebuilding.discard(symbol)

    def replace(self, symbol: str, timeframe: Timeframe, bars: Iterable[Bar]) -> int:
        path = self._path(symbol, timeframe)
        frames = [_BAR_SCHEMA.to_frame()]
        rows: list[tuple[Any, ...]] = []
        previous: datetime | None = None
        for bar in bars:
            candle = bar.candle
            if (candle.symbol, candle.timeframe) != (symbol, timeframe):
                raise StorageError(f"bar does not belong to {symbol} {timeframe.value}")
            if previous is not None and candle.open_time <= previous:
                raise StorageError("bars must be in time order without repeats")
            previous = candle.open_time
            rows.append(_bar_row(bar))
            if len(rows) == _BAR_CHUNK:
                frames.append(pl.DataFrame(rows, schema=_BAR_SCHEMA, orient="row"))
                rows = []
        frames.append(pl.DataFrame(rows, schema=_BAR_SCHEMA, orient="row"))
        series = pl.concat(frames)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".partial")
        try:
            series.write_parquet(temporary)
            temporary.replace(path)
        except (OSError, pl.exceptions.PolarsError) as error:
            raise StorageError(
                f"cannot replace {path.name}; it may be open in another program"
            ) from error
        finally:
            temporary.unlink(missing_ok=True)
        return series.height

    def read(
        self,
        symbol: str,
        timeframe: Timeframe,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> Iterator[Bar]:
        start, end = _bounds(start, end)
        path = self._path(symbol, timeframe)
        if symbol not in self._rebuilding and self._marker(symbol).exists():
            raise StorageError("the candles are outdated; run the last import again")
        if path.exists():
            frame = _within(_load(path, _BAR_SCHEMA), "open_time", start, end)
            for row in frame.iter_rows(named=True):
                yield _bar(symbol, timeframe, row)

    def _path(self, symbol: str, timeframe: Timeframe) -> Path:
        return self._root / _safe(symbol) / f"{timeframe.value}.parquet"

    def _marker(self, symbol: str) -> Path:
        return self._root / _safe(symbol) / _REBUILDING


def _bar_row(bar: Bar) -> tuple[Any, ...]:
    candle, spread = bar.candle, bar.spread
    return (
        candle.open_time,
        str(candle.open),
        str(candle.high),
        str(candle.low),
        str(candle.close),
        bar.tick_count,
        str(bar.bid_total),
        str(spread.closing),
        str(spread.minimum),
        str(spread.maximum),
        str(spread.total),
        bar.suspect,
        candle.source,
    )


def _bar(symbol: str, timeframe: Timeframe, row: dict[str, Any]) -> Bar:
    return Bar(
        candle=Candle(
            symbol=symbol,
            timeframe=timeframe,
            open_time=row["open_time"],
            close_time=row["open_time"] + timeframe.duration,
            open=Decimal(row["open"]),
            high=Decimal(row["high"]),
            low=Decimal(row["low"]),
            close=Decimal(row["close"]),
            source=row["source"],
            tick_volume=Decimal(row["tick_count"]),
        ),
        spread=SpreadStats(
            closing=Decimal(row["spread_closing"]),
            minimum=Decimal(row["spread_minimum"]),
            maximum=Decimal(row["spread_maximum"]),
            total=Decimal(row["spread_total"]),
        ),
        bid_total=Decimal(row["bid_total"]),
        suspect=row["suspect"],
    )


def _safe(symbol: str) -> str:
    """Symbols become folder names, so nothing that could leave the data folder is allowed."""
    if not re.fullmatch(r"[A-Z0-9]{1,20}", symbol):
        raise StorageError(f"symbol {symbol!r} cannot be stored")
    return symbol


def _bounds(
    start: datetime | None, end: datetime | None
) -> tuple[datetime | None, datetime | None]:
    return (
        None if start is None else to_utc("start", start),
        None if end is None else to_utc("end", end),
    )


def _day_in_range(day: date, start: datetime | None, end: datetime | None) -> bool:
    return (start is None or day >= start.date()) and (end is None or day <= end.date())


def _load(path: Path, schema: pl.Schema) -> pl.DataFrame:
    try:
        frame = pl.read_parquet(path)
    except (OSError, pl.exceptions.PolarsError) as error:
        raise StorageError(f"cannot read {path.name}") from error
    if frame.schema != schema:
        raise StorageError(f"{path.name} has an unexpected layout")
    return frame


def _within(
    frame: pl.DataFrame, time_column: str, start: datetime | None, end: datetime | None
) -> pl.DataFrame:
    if start is not None:
        frame = frame.filter(pl.col(time_column) >= start.astimezone(UTC))
    if end is not None:
        frame = frame.filter(pl.col(time_column) < end.astimezone(UTC))
    return frame
