from datetime import UTC, datetime
from decimal import Decimal as D
from pathlib import Path
from zipfile import ZipFile

import pytest

from adapters.market_data.csv_ticks import CsvTickFile, Rejection, TickFileError
from adapters.market_data.histdata import convert
from scripts import convert_histdata
from tests import factories as make

ROWS = ("20260105 093000123,2650.100,2650.450,0", "20260706 093000000,2700.100,2700.450,0")


def archive(folder: Path, *rows: str, names: tuple[str, ...] = ("DAT.csv", "DAT.txt")) -> Path:
    path = folder / "ticks.zip"
    with ZipFile(path, "w") as file:
        for name in names:
            file.writestr(name, "".join(f"{row}\r\n" for row in rows))
    return path


def read(path: Path, **limits: object) -> CsvTickFile:
    quality = make.quality_limits(**limits)
    return CsvTickFile(path, symbol=make.SYMBOL, source="histdata", limits=quality)


@pytest.mark.parametrize(
    ("row", "moment"),
    [
        (ROWS[0], datetime(2026, 1, 5, 14, 30, 0, 123000, tzinfo=UTC)),
        (ROWS[1], datetime(2026, 7, 6, 14, 30, tzinfo=UTC)),
    ],
)
def test_times_are_standard_time_in_winter_and_summer(
    tmp_path: Path, row: str, moment: datetime
) -> None:
    output = tmp_path / "ticks.csv.gz"
    assert convert(archive(tmp_path, row), output) == 1
    (item,) = read(output).read()
    assert item.tick.timestamp == moment
    bid, ask = row.split(",")[1:3]
    assert (item.tick.bid, item.tick.ask) == (D(bid), D(ask))


@pytest.mark.parametrize(
    "row",
    [
        "20260105 093001,2650.1,2650.4,0",
        "2026-01-05 09:30:01,2650.1,2650.4,0",
        "20260105 093001000,2650.1,2650.4",
        "20261305 093001000,2650.1,2650.4,0",
        "20260105 093001000,,2650.4,0",
    ],
)
def test_unreadable_row_is_rejected_by_the_import(tmp_path: Path, row: str) -> None:
    output = tmp_path / "ticks.csv.gz"
    good = [f"20260105 0930{second:02}000,2650.100,2650.450,0" for second in range(20)]
    assert convert(archive(tmp_path, good[0], row, *good[1:]), output) == 21
    file = read(output, maximum_rejected_rows=D("0.1"))
    assert len(list(file.read())) == 20
    ((line, reason),) = file.report.examples
    assert line == 3
    assert reason in (Rejection.INVALID_TIMESTAMP, Rejection.INVALID_PRICE)


def test_same_input_gives_the_same_dataset(tmp_path: Path) -> None:
    source = archive(tmp_path, *ROWS)
    first, second = tmp_path / "a.csv.gz", tmp_path / "b.csv.gz"
    convert(source, first)
    convert(source, second)
    assert read(first).dataset_id == read(second).dataset_id


def test_unusable_archives_leave_nothing_behind(tmp_path: Path) -> None:
    output = tmp_path / "ticks.csv.gz"
    broken = tmp_path / "broken.zip"
    broken.write_bytes(archive(tmp_path, *ROWS).read_bytes()[:60])
    for path in (
        broken,
        tmp_path / "missing.zip",
        archive(tmp_path, *ROWS, names=("only.txt",)),
        archive(tmp_path, *ROWS, names=("a.csv", "b.csv")),
    ):
        with pytest.raises(TickFileError):
            convert(path, output)
    assert {path.suffix for path in tmp_path.iterdir()} == {".zip"}
    with pytest.raises(TickFileError, match="end in"):
        convert(archive(tmp_path, *ROWS), tmp_path / "ticks.csv")


def test_command_never_replaces_a_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = str(archive(tmp_path, *ROWS))
    assert convert_histdata.main([path]) == 0
    assert "2 rows" in capsys.readouterr().out
    assert convert_histdata.main([path]) == 1
    assert "already exists" in capsys.readouterr().err
