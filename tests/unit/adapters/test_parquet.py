from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path

import polars as pl
import pytest

from adapters.storage.parquet import ParquetBarStore, ParquetTickStore
from core.domain.bars import Bar
from core.domain.enums import Timeframe
from core.market_data.storage import StorageError
from core.market_data.validator import ValidatedTick
from tests import factories as make

MINUTE = timedelta(minutes=1)
MIDNIGHT = datetime(2027, 1, 5, tzinfo=UTC)


@dataclass
class Dataset:
    """An in-memory HistoricalTickSource that can fail after its last tick."""

    ticks: list[ValidatedTick]
    dataset_id: str = "a" * 64
    symbol: str = make.SYMBOL
    error: Exception | None = None

    def read(self) -> Iterator[ValidatedTick]:
        yield from self.ticks
        if self.error is not None:
            raise self.error


def ticks(start: datetime, count: int, step: timedelta = MINUTE) -> list[ValidatedTick]:
    return [
        ValidatedTick(
            make.tick(tick_id=f"{start.isoformat()}:{i}", timestamp=start + i * step),
            suspect=i % 2 == 1,
        )
        for i in range(count)
    ]


def bars(count: int, start: datetime = make.NOW) -> list[Bar]:
    return [
        make.bar(
            candle=make.candle(
                open_time=start + i * MINUTE, close_time=start + (i + 1) * MINUTE, tick_volume=D(4)
            ),
            suspect=i % 2 == 1,
        )
        for i in range(count)
    ]


def files(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


# Ticks


def test_ticks_round_trip_exactly(tmp_path: Path) -> None:
    exact = ValidatedTick(
        make.tick(
            timestamp=make.NOW.replace(microsecond=123456),
            bid=D("2000.100"),
            ask=D("2000.123456789"),
        ),
        suspect=True,
    )
    store = ParquetTickStore(tmp_path)
    assert store.add(Dataset([exact]))
    (loaded,) = store.read(make.SYMBOL)
    assert loaded == exact
    assert str(loaded.tick.bid) == "2000.100"
    assert loaded.tick.timestamp.tzinfo is UTC


def test_ticks_are_split_by_utc_day_and_read_by_range(tmp_path: Path) -> None:
    data = ticks(MIDNIGHT - 2 * MINUTE, 4)
    store = ParquetTickStore(tmp_path)
    store.add(Dataset(data))
    names = [Path(name).name for name in files(tmp_path)]
    assert names == ["2027-01-04.parquet", "2027-01-05.parquet", "manifest.json"]
    assert list(store.read(make.SYMBOL)) == data
    assert list(store.read(make.SYMBOL, start=MIDNIGHT)) == data[2:]
    assert list(store.read(make.SYMBOL, end=MIDNIGHT)) == data[:2]
    assert list(store.read(make.SYMBOL, MIDNIGHT - MINUTE, MIDNIGHT + MINUTE)) == data[1:3]


def test_same_dataset_is_stored_once(tmp_path: Path) -> None:
    store = ParquetTickStore(tmp_path)
    assert store.add(Dataset(ticks(make.NOW, 3)))
    before = files(tmp_path)
    assert not store.add(Dataset(ticks(make.NOW, 3)))
    assert files(tmp_path) == before
    assert len(list(store.read(make.SYMBOL))) == 3


def test_datasets_are_read_in_time_order_whatever_the_import_order(tmp_path: Path) -> None:
    early, late = ticks(make.NOW, 3), ticks(MIDNIGHT, 3)
    store = ParquetTickStore(tmp_path)
    store.add(Dataset(late, "a" * 64))
    store.add(Dataset(early, "b" * 64))
    assert list(store.read(make.SYMBOL)) == early + late


@pytest.mark.parametrize("offset", [-2, 0, 1, 2])
def test_overlapping_datasets_are_refused(tmp_path: Path, offset: int) -> None:
    store = ParquetTickStore(tmp_path)
    store.add(Dataset(ticks(make.NOW, 3)))
    with pytest.raises(StorageError, match="overlaps"):
        store.add(Dataset(ticks(make.NOW + offset * MINUTE, 3), "b" * 64))
    assert len(list(store.read(make.SYMBOL))) == 3


def test_failed_import_stores_nothing_and_can_be_retried(tmp_path: Path) -> None:
    store = ParquetTickStore(tmp_path)
    data = ticks(MIDNIGHT - MINUTE, 3)
    with pytest.raises(RuntimeError, match="too many bad rows"):
        store.add(Dataset(data, error=RuntimeError("too many bad rows")))
    assert files(tmp_path) == []
    assert list(store.read(make.SYMBOL)) == []
    assert store.add(Dataset(data))


def test_leftovers_of_a_killed_import_are_invisible_and_replaced(tmp_path: Path) -> None:
    store = ParquetTickStore(tmp_path)
    store.add(Dataset(ticks(make.NOW, 3)))
    folder = tmp_path / "ticks" / make.SYMBOL
    (folder / ("a" * 64)).rename(folder / f".partial-{'a' * 64}")
    assert list(store.read(make.SYMBOL)) == []
    assert store.add(Dataset(ticks(make.NOW, 3)))
    assert len(list(store.read(make.SYMBOL))) == 3


def test_invalid_datasets_are_refused(tmp_path: Path) -> None:
    store = ParquetTickStore(tmp_path)
    data = ticks(make.NOW, 2)
    for dataset, message in [
        (Dataset([]), "at least one"),
        (Dataset(data[::-1]), "time order"),
        (Dataset(data, dataset_id="../escape"), "SHA-256"),
        (Dataset(data, symbol="EURUSD"), "contains a XAUUSD"),
        (Dataset(data, symbol="../XAU"), "cannot be stored"),
    ]:
        with pytest.raises(StorageError, match=message):
            store.add(dataset)
    assert files(tmp_path) == []


def test_damaged_storage_is_reported(tmp_path: Path) -> None:
    store = ParquetTickStore(tmp_path)
    store.add(Dataset(ticks(make.NOW, 2)))
    (data_file,) = tmp_path.rglob("*.parquet")
    data_file.write_bytes(b"damaged")
    with pytest.raises(StorageError, match="cannot read"):
        list(store.read(make.SYMBOL))
    (manifest,) = tmp_path.rglob("manifest.json")
    manifest.write_text("{}", encoding="utf-8")
    with pytest.raises(StorageError, match="manifest"):
        list(store.read(make.SYMBOL))


def test_missing_or_shortened_day_files_are_reported(tmp_path: Path) -> None:
    store = ParquetTickStore(tmp_path)
    store.add(Dataset(ticks(MIDNIGHT - 2 * MINUTE, 4)))
    path = next(tmp_path.rglob("2027-01-05.parquet"))
    pl.read_parquet(path).head(1).write_parquet(path)
    with pytest.raises(StorageError, match="1 ticks instead of 2"):
        list(store.read(make.SYMBOL))
    path.unlink()
    with pytest.raises(StorageError, match="cannot read"):
        list(store.read(make.SYMBOL))


def test_dataset_without_manifest_is_reported(tmp_path: Path) -> None:
    store = ParquetTickStore(tmp_path)
    store.add(Dataset(ticks(make.NOW, 2)))
    next(tmp_path.rglob("manifest.json")).unlink()
    with pytest.raises(StorageError, match="manifest"):
        list(store.read(make.SYMBOL))


def test_files_with_another_layout_are_reported(tmp_path: Path) -> None:
    store = ParquetTickStore(tmp_path)
    store.add(Dataset(ticks(make.NOW, 2)))
    path = next(tmp_path.rglob("*.parquet"))
    pl.read_parquet(path).rename({"bid": "ask", "ask": "bid"}).write_parquet(path)
    with pytest.raises(StorageError, match="layout"):
        list(store.read(make.SYMBOL))


# Bars


def test_bars_round_trip_exactly_and_by_range(tmp_path: Path) -> None:
    store, data = ParquetBarStore(tmp_path), bars(4)
    assert store.replace(make.SYMBOL, Timeframe.M1, data) == 4
    assert list(store.read(make.SYMBOL, Timeframe.M1)) == data
    between = store.read(make.SYMBOL, Timeframe.M1, make.NOW + MINUTE, make.NOW + 3 * MINUTE)
    assert list(between) == data[1:3]


def test_bars_are_replaced_as_a_whole(tmp_path: Path) -> None:
    store = ParquetBarStore(tmp_path)
    store.replace(make.SYMBOL, Timeframe.M1, bars(4))
    store.replace(make.SYMBOL, Timeframe.M1, bars(2))
    assert list(store.read(make.SYMBOL, Timeframe.M1)) == bars(2)
    assert list(store.read(make.SYMBOL, Timeframe.M5)) == []


def test_failed_replacement_keeps_the_old_bars(tmp_path: Path) -> None:
    def failing() -> Iterator[Bar]:
        yield from bars(1)
        raise RuntimeError("stopped")

    store = ParquetBarStore(tmp_path)
    store.replace(make.SYMBOL, Timeframe.M1, bars(4))
    before = files(tmp_path)
    with pytest.raises(RuntimeError, match="stopped"):
        store.replace(make.SYMBOL, Timeframe.M1, failing())
    assert files(tmp_path) == before
    assert list(store.read(make.SYMBOL, Timeframe.M1)) == bars(4)


def test_invalid_bars_are_refused(tmp_path: Path) -> None:
    store = ParquetBarStore(tmp_path)
    with pytest.raises(StorageError, match="order"):
        store.replace(make.SYMBOL, Timeframe.M1, [*bars(1), *bars(1)])
    with pytest.raises(StorageError, match="belong"):
        store.replace(make.SYMBOL, Timeframe.M5, bars(1))


def test_write_that_stops_half_way_keeps_the_old_bars(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def half_written(frame: pl.DataFrame, path: Path) -> None:
        path.write_bytes(b"half")
        raise OSError("disk full")

    store = ParquetBarStore(tmp_path)
    store.replace(make.SYMBOL, Timeframe.M1, bars(4))
    before = files(tmp_path)
    monkeypatch.setattr(pl.DataFrame, "write_parquet", half_written)
    with pytest.raises(StorageError, match="cannot replace M1"):
        store.replace(make.SYMBOL, Timeframe.M1, bars(2))
    assert files(tmp_path) == before
    assert list(store.read(make.SYMBOL, Timeframe.M1)) == bars(4)


def test_bars_cannot_be_read_elsewhere_during_a_rebuild(tmp_path: Path) -> None:
    store, other = ParquetBarStore(tmp_path), ParquetBarStore(tmp_path)
    store.replace(make.SYMBOL, Timeframe.M1, bars(2))
    assert not store.begin_rebuild(make.SYMBOL)
    assert list(store.read(make.SYMBOL, Timeframe.M1)) == bars(2)
    with pytest.raises(StorageError, match="outdated"):
        list(other.read(make.SYMBOL, Timeframe.M1))
    assert other.begin_rebuild(make.SYMBOL)
    other.finish_rebuild(make.SYMBOL)
    assert list(ParquetBarStore(tmp_path).read(make.SYMBOL, Timeframe.M1)) == bars(2)
