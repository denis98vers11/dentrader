import gzip
import tracemalloc
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from adapters.market_data.csv_ticks import CsvTickFile, Rejection, TickFileError
from core.domain.errors import DomainValidationError
from core.market_data.validator import ValidatedTick
from tests import factories as make

HEADER = "timestamp,bid,ask"
GOOD = "2027-01-04T12:00:00Z,2000.10,2000.40"
START = datetime(2027, 1, 4, 12, tzinfo=UTC)
LENIENT = {"maximum_rejected_rows": D("0.10")}


def good_rows(count: int, start: datetime = START) -> list[str]:
    return [
        f"{(start + timedelta(seconds=i)).isoformat()},2000.{i % 90 + 10},2000.{i % 90 + 10}5"
        for i in range(count)
    ]


def write(path: Path, *rows: str, header: str = HEADER) -> Path:
    path.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8", newline="")
    return path


def tick_file(path: Path, **limits: Any) -> CsvTickFile:
    return CsvTickFile(path, symbol="XAUUSD", source="test", limits=make.quality_limits(**limits))


def read_with(tmp_path: Path, bad_row: str) -> CsvTickFile:
    """Read a file in which one bad row follows twenty good ones."""
    file = tick_file(write(tmp_path / "t.csv", *good_rows(20), bad_row), **LENIENT)
    assert len(list(file.read())) == 20
    return file


# Valid files


def test_row_becomes_an_exact_traceable_tick(tmp_path: Path) -> None:
    file = tick_file(write(tmp_path / "t.csv", "2027-01-04T13:00:00.123456+01:00,2000.10,2000.40"))
    (checked,) = file.read()
    assert checked == ValidatedTick(
        make.tick(
            tick_id=f"{file.dataset_id[:12]}:2",
            timestamp=START.replace(microsecond=123456),
            bid=D("2000.10"),
            ask=D("2000.40"),
        ),
        suspect=False,
    )
    assert str(checked.tick.bid) == "2000.10"


def test_formats_of_the_same_rows_are_equivalent(tmp_path: Path) -> None:
    rows = good_rows(5)
    text = "\n".join([HEADER, *rows])
    (tmp_path / "unix.csv").write_bytes(text.encode())
    (tmp_path / "windows.csv").write_bytes(text.replace("\n", "\r\n").encode("utf-8-sig"))
    (tmp_path / "packed.csv.gz").write_bytes(gzip.compress(text.encode()))
    write(
        tmp_path / "sizes.csv",
        *(f"{row},1.5," for row in rows),
        header=f"{HEADER},bid_size,ask_size",
    )
    quotes = [
        [(c.tick.timestamp, c.tick.bid, c.tick.ask) for c in tick_file(path).read()]
        for path in sorted(tmp_path.iterdir())
    ]
    assert len(quotes) == 4
    assert all(item == quotes[0] and len(item) == 5 for item in quotes)


def test_reading_is_repeatable_and_ids_depend_on_content(tmp_path: Path) -> None:
    first = tick_file(write(tmp_path / "a.csv", *good_rows(5)))
    copy = tick_file(write(tmp_path / "b.csv", *good_rows(5)))
    other = tick_file(write(tmp_path / "c.csv", *good_rows(6)))
    assert list(first.read()) == list(first.read()) == list(copy.read())
    assert first.report == copy.report
    assert first.dataset_id == copy.dataset_id != other.dataset_id


# Bad rows


@pytest.mark.parametrize(
    ("row", "reason"),
    [
        ("2027-01-04T12:01:00Z,2000.10", Rejection.WRONG_COLUMN_COUNT),
        ("2027-01-04T12:01:00Z,2000.10,2000.40,1", Rejection.WRONG_COLUMN_COUNT),
        ("2027-01-04T12:01:00Z;2000.10;2000.40", Rejection.WRONG_COLUMN_COUNT),
        ("2027-01-04T12:01:00,2000.10,2000.40", Rejection.INVALID_TIMESTAMP),
        ("2027-02-30T12:01:00Z,2000.10,2000.40", Rejection.INVALID_TIMESTAMP),
        ("2027-01-04T12:01:00.1234567Z,2000.10,2000.40", Rejection.INVALID_TIMESTAMP),
        ("2027-W01-1T12:01:00Z,2000.10,2000.40", Rejection.INVALID_TIMESTAMP),
        ("1798977660,2000.10,2000.40", Rejection.INVALID_TIMESTAMP),
        ("2027-01-04T12:01:00Z,,2000.40", Rejection.INVALID_PRICE),
        ("2027-01-04T12:01:00Z,NaN,2000.40", Rejection.INVALID_PRICE),
        ("2027-01-04T12:01:00Z,2e3,2000.40", Rejection.INVALID_PRICE),
        ("2027-01-04T12:01:00Z,2_000,2000.40", Rejection.INVALID_PRICE),
        ("2027-01-04T12:01:00Z,\u0662000,2000.40", Rejection.INVALID_PRICE),
        ("2027-01-04T12:01:00Z,0,2000.40", Rejection.INVALID_PRICE),
        ("2027-01-04T12:01:00Z,-2000.10,2000.40", Rejection.INVALID_PRICE),
        ('2027-01-04T12:01:00Z,"2000.10,2000.40', Rejection.INVALID_PRICE),
        ("2027-01-04T12:01:00Z,2000.40,2000.10", Rejection.ASK_BELOW_BID),
        ("2027-01-04T11:59:59Z,2000.10,2000.40", Rejection.OUT_OF_ORDER),
    ],
)
def test_bad_row_is_rejected_with_its_line_and_reason(
    tmp_path: Path, row: str, reason: Rejection
) -> None:
    report = read_with(tmp_path, row).report
    assert report.rejections == {reason: 1}
    assert report.examples == [(22, reason)]


def test_undecodable_bytes_cost_only_their_own_row(tmp_path: Path) -> None:
    path = write(tmp_path / "t.csv", *good_rows(20))
    path.write_bytes(path.read_bytes() + b"2027-01-04T12:01:00Z,20\xff0.10,2000.40\n" + b"\n")
    file = tick_file(path, **LENIENT)
    assert len(list(file.read())) == 20
    assert file.report.examples == [(22, Rejection.INVALID_PRICE)]


def test_duplicates_are_dropped_without_counting_as_rejected(tmp_path: Path) -> None:
    file = tick_file(write(tmp_path / "t.csv", GOOD, GOOD, GOOD))
    assert len(list(file.read())) == 1
    assert (file.report.duplicates, file.report.rejected, file.report.rows) == (2, 0, 3)


# Report


def test_report_describes_quality(tmp_path: Path) -> None:
    rows = [
        "2027-01-04T12:00:00Z,2000.10,2000.40",
        "2027-01-04T12:00:01Z,2000.10,2002.40",  # extreme spread
        "2027-01-04T12:10:00Z,2000.10,2000.40",  # unexpected gap
        "2027-01-04T21:59:59Z,2000.10,2000.40",  # unexpected gap
        "2027-01-04T22:30:00Z,2000.10,2000.40",  # daily break
        "2027-01-04T23:00:00Z,2000.10,2000.40",  # reopening
    ]
    file = tick_file(write(tmp_path / "t.csv", *rows))
    assert len(list(file.read())) == 6
    report = file.report
    assert (report.accepted, report.suspect) == (6, 1)
    assert (report.unexpected_gaps, report.outside_trading_hours) == (2, 1)
    assert report.first_timestamp == START
    assert report.last_timestamp == datetime(2027, 1, 4, 23, tzinfo=UTC)


# Unusable files


def test_rejected_rows_may_reach_but_not_exceed_the_limit(tmp_path: Path) -> None:
    at_limit = write(tmp_path / "ok.csv", *good_rows(999), "bad")
    assert len(list(tick_file(at_limit).read())) == 999
    above = tick_file(write(tmp_path / "bad.csv", *good_rows(998), "bad", "bad"))
    with pytest.raises(TickFileError, match="2 of 1000 rows rejected"):
        list(above.read())


@pytest.mark.parametrize(
    "header", ["", GOOD, "timestamp,ask,bid", "time,bid,ask", "timestamp,bid,ask,volume"]
)
def test_wrong_header_stops_the_import(tmp_path: Path, header: str) -> None:
    file = tick_file(write(tmp_path / "t.csv", GOOD, header=header))
    with pytest.raises(TickFileError, match="must start with"):
        list(file.read())


def test_file_without_ticks_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(TickFileError, match="no valid ticks"):
        list(tick_file(write(tmp_path / "t.csv")).read())


@pytest.mark.parametrize("damage", ["truncated", "corrupt", "not-gzip"])
def test_damaged_archive_is_an_error(tmp_path: Path, damage: str) -> None:
    packed = bytearray(gzip.compress("\n".join([HEADER, *good_rows(5000)]).encode()))
    if damage == "truncated":
        packed = packed[: len(packed) // 2]
    elif damage == "corrupt":
        packed[-8] ^= 0xFF  # checksum
    else:
        packed = bytearray(b"plain text")
    path = tmp_path / "t.csv.gz"
    path.write_bytes(packed)
    with pytest.raises(TickFileError, match="damaged"):
        list(tick_file(path).read())


def test_missing_or_foreign_files_are_errors(tmp_path: Path) -> None:
    with pytest.raises(TickFileError, match="cannot read"):
        tick_file(tmp_path / "missing.csv")
    with pytest.raises(TickFileError, match=r"not a \.csv"):
        tick_file(tmp_path / "ticks.parquet")
    with pytest.raises(DomainValidationError, match="source"):
        CsvTickFile(
            write(tmp_path / "t.csv"), symbol="XAUUSD", source="", limits=make.quality_limits()
        )


def test_file_changed_while_reading_is_an_error(tmp_path: Path) -> None:
    path = write(tmp_path / "t.csv", *good_rows(5))
    file = tick_file(path)
    write(path, *good_rows(6))
    with pytest.raises(TickFileError, match="changed"):
        list(file.read())


def test_memory_use_does_not_grow_with_the_file(tmp_path: Path) -> None:
    def peak(rows: int) -> int:
        file = tick_file(write(tmp_path / f"{rows}.csv", *good_rows(rows)))
        tracemalloc.start()
        for _ in file.read():
            pass
        result = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        return result

    peak(100)  # fill caches first
    assert peak(20_000) < peak(2_000) * 1.5


# Findings of the independent review


@pytest.mark.parametrize(
    "moment",
    [
        "9999-12-31T23:59:59Z",
        "0001-01-01T00:00:00+05:00",
        "1970-01-01T00:00:00Z",
        "1989-12-31T23:59:59Z",
        "2100-01-01T00:00:00Z",
    ],
)
def test_impossible_years_only_cost_their_own_row(tmp_path: Path, moment: str) -> None:
    file = read_with(tmp_path, f"{moment},2000.10,2000.40")
    assert file.report.rejections == {Rejection.INVALID_TIMESTAMP: 1}


@pytest.mark.parametrize(
    ("header", "row"), [(f"{HEADER},bid_size,ask_size", GOOD), (HEADER, f"{GOOD},1,1")]
)
def test_rows_must_have_as_many_columns_as_the_header(
    tmp_path: Path, header: str, row: str
) -> None:
    file = tick_file(write(tmp_path / "t.csv", row, header=header))
    with pytest.raises(TickFileError, match="no valid ticks"):
        list(file.read())
    assert file.report.rejections == {Rejection.WRONG_COLUMN_COUNT: 1}


def test_report_tells_when_the_last_row_may_be_cut_off(tmp_path: Path) -> None:
    complete = tick_file(write(tmp_path / "a.csv", GOOD))
    (tmp_path / "b.csv").write_text(f"{HEADER}\n{GOOD[:-1]}", encoding="utf-8")
    cut = tick_file(tmp_path / "b.csv")
    for file in (complete, cut):
        assert len(list(file.read())) == 1
    assert (complete.report.ends_mid_line, cut.report.ends_mid_line) == (False, True)


# Wrong times in the future


def at(seconds: float, price: str = "2000.10") -> str:
    return f"{(START + timedelta(seconds=seconds)).isoformat()},{price},2000.40"


DAY = 86400


@pytest.mark.parametrize(
    ("bad_rows", "line"),
    [
        pytest.param([at(20 + 190)], 22, id="minutes-ahead"),
        pytest.param([at(20 + DAY)], 22, id="a-day-ahead"),
        pytest.param([at(DAY), at(DAY + 1)], 22, id="two-wrong-rows"),
        pytest.param([at(DAY), at(2 * DAY)], 22, id="two-wrong-jumps"),
    ],
)
def test_file_with_a_wrong_future_time_is_refused_and_names_the_row(
    tmp_path: Path, bad_rows: list[str], line: int
) -> None:
    rows = [*good_rows(20), *bad_rows, *(at(20 + i) for i in range(20))]
    file = tick_file(write(tmp_path / "t.csv", *rows), **LENIENT)
    with pytest.raises(TickFileError, match=rf"line {line} probably has a wrong time") as error:
        list(file.read())
    assert f"line {22 + len(bad_rows)} goes back" in str(error.value)


def test_wrong_future_time_in_the_first_row_is_refused(tmp_path: Path) -> None:
    file = tick_file(write(tmp_path / "t.csv", at(DAY), *good_rows(20)), **LENIENT)
    with pytest.raises(TickFileError, match="line 2 probably"):
        list(file.read())


def test_wrong_future_time_in_the_last_row_is_refused(tmp_path: Path) -> None:
    file = tick_file(write(tmp_path / "t.csv", *good_rows(20), at(366 * DAY)), **LENIENT)
    with pytest.raises(TickFileError, match=r"line 22 probably .* only row after"):
        list(file.read())


def test_real_gaps_and_closures_are_not_mistaken_for_wrong_times(tmp_path: Path) -> None:
    after_gap = [at(3600), at(3601)]
    reopening = "2027-01-04T23:00:00Z,2000.10,2000.40"
    file = tick_file(write(tmp_path / "t.csv", *good_rows(20), *after_gap, reopening))
    # The single last tick follows an unexpected gap of hours plus the break, so add one more.
    with pytest.raises(TickFileError, match="only row after"):
        list(file.read())
    more = [reopening, reopening.replace("00Z", "01Z")]
    file = tick_file(write(tmp_path / "t.csv", *good_rows(20), *after_gap, *more))
    assert len(list(file.read())) == 24
    before_break = ["2027-01-04T21:59:58Z,2000.10,2000.40", "2027-01-04T21:59:59Z,2000.10,2000.40"]
    file = tick_file(write(tmp_path / "t.csv", *before_break, reopening))
    assert len(list(file.read())) == 3


@pytest.mark.parametrize(
    "late",
    [
        pytest.param(at(3599), id="slightly-late-after-a-gap"),
        pytest.param(at(5), id="old-row-from-before-the-gap"),
    ],
)
def test_ordinary_late_rows_only_cost_themselves(tmp_path: Path, late: str) -> None:
    rows = [*good_rows(20), at(3600), late, at(3601)]
    file = tick_file(write(tmp_path / "t.csv", *rows), **LENIENT)
    assert len(list(file.read())) == 22
    assert file.report.rejections == {Rejection.OUT_OF_ORDER: 1}
