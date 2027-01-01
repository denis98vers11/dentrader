"""New York clocks go forward on 14 March 2027 and back on 7 November 2027."""

import random
from datetime import UTC, datetime, timedelta

import pytest

from core.domain.errors import DomainValidationError
from core.market_data.sessions import (
    NEW_YORK,
    GapKind,
    classify_gap,
    is_market_open,
    scheduled_open_time,
    session_at,
)

LIMIT = timedelta(minutes=5)
TICK = timedelta(microseconds=1)


def ny(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=NEW_YORK)


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


# Sessions


@pytest.mark.parametrize(
    ("moment", "start", "end", "hours"),
    [
        ("2027-01-05 12:00", "2027-01-04 22:00", "2027-01-05 22:00", 24),
        ("2027-07-06 12:00", "2027-07-05 21:00", "2027-07-06 21:00", 24),
        ("2027-03-14 12:00", "2027-03-13 22:00", "2027-03-14 21:00", 23),
        ("2027-11-07 12:00", "2027-11-06 21:00", "2027-11-07 22:00", 25),
        ("2027-01-01 01:00", "2026-12-31 22:00", "2027-01-01 22:00", 24),
    ],
    ids=["winter", "summer", "clocks-forward", "clocks-back", "new-year"],
)
def test_session_boundaries_in_utc(moment: str, start: str, end: str, hours: int) -> None:
    session = session_at(utc(moment))
    assert (session.start, session.end) == (utc(start), utc(end))
    assert session.end - session.start == timedelta(hours=hours)
    assert session.start.tzinfo is UTC


@pytest.mark.parametrize("day", ["2027-01-05", "2027-07-06", "2027-03-14", "2027-11-07"])
def test_a_new_session_starts_exactly_at_17_00_new_york(day: str) -> None:
    boundary = ny(f"{day} 17:00").astimezone(UTC)
    before, after = session_at(boundary - TICK), session_at(boundary)
    assert before.end == after.start == boundary
    assert before.contains(boundary - TICK)
    assert not before.contains(boundary)
    assert after.contains(boundary)


def test_sessions_cover_a_whole_year_without_gaps_or_overlaps() -> None:
    session = session_at(utc("2027-01-01 12:00"))
    lengths = []
    for _ in range(365):
        following = session_at(session.end)
        assert following.start == session.end
        lengths.append((session.end - session.start) / timedelta(hours=1))
        session = following
    assert (lengths.count(23), lengths.count(24), lengths.count(25)) == (1, 363, 1)


def test_input_timezone_does_not_matter() -> None:
    assert session_at(ny("2027-07-06 08:00")) == session_at(utc("2027-07-06 12:00"))


# Opening hours


@pytest.mark.parametrize(
    ("moment", "is_open"),
    [
        ("2027-01-03 17:59", False),  # Sunday
        ("2027-01-03 18:00", True),
        ("2027-01-04 00:00", True),  # Monday
        ("2027-01-04 16:59", True),
        ("2027-01-04 17:00", False),
        ("2027-01-04 17:59", False),
        ("2027-01-04 18:00", True),
        ("2027-01-07 18:00", True),  # Thursday evening
        ("2027-01-08 16:59", True),  # Friday
        ("2027-01-08 17:00", False),
        ("2027-01-08 18:00", False),
        ("2027-01-09 12:00", False),  # Saturday
        ("2027-03-14 18:00", True),  # Sunday after clocks go forward
        ("2027-11-07 17:59", False),  # Sunday after clocks go back
    ],
)
def test_opening_hours(moment: str, is_open: bool) -> None:
    assert is_market_open(ny(moment)) is is_open


@pytest.mark.parametrize("start", ["2027-01-03", "2027-03-07", "2027-03-14", "2027-10-31"])
def test_a_week_has_115_open_hours_even_when_clocks_change(start: str) -> None:
    begin = ny(f"{start} 17:00")
    end = datetime.combine(begin.date() + timedelta(days=7), begin.time(), NEW_YORK)
    assert scheduled_open_time(begin, end) == timedelta(hours=115)


@pytest.mark.parametrize("week", ["2027-01-04", "2027-03-11", "2027-07-05", "2027-11-04"])
def test_open_time_agrees_with_opening_hours_minute_by_minute(week: str) -> None:
    """The two functions are written differently, so each checks the other."""
    minute = timedelta(minutes=1)
    first = utc(f"{week} 00:00")
    open_minutes = [is_market_open(first + i * minute) for i in range(5 * 24 * 60)]
    rng = random.Random(week)
    for _ in range(50):
        a, b = sorted(rng.sample(range(len(open_minutes)), 2))
        expected = sum(open_minutes[a:b]) * minute
        assert scheduled_open_time(first + a * minute, first + b * minute) == expected


# Gaps


@pytest.mark.parametrize(
    ("previous", "current", "expected"),
    [
        ("2027-01-05 10:00:00", "2027-01-05 10:00:01", GapKind.NONE),
        ("2027-01-05 10:00:00", "2027-01-05 10:00:00", GapKind.NONE),
        ("2027-01-05 10:00:00", "2027-01-05 10:05:00", GapKind.NONE),
        ("2027-01-05 10:00:00", "2027-01-05 10:05:01", GapKind.UNEXPECTED),
        # Daily break
        ("2027-01-05 16:59:59", "2027-01-05 18:00:01", GapKind.EXPECTED_CLOSURE),
        ("2027-01-05 16:57:00", "2027-01-05 18:02:00", GapKind.EXPECTED_CLOSURE),
        ("2027-01-05 16:57:00", "2027-01-05 18:02:01", GapKind.UNEXPECTED),
        # Weekend, including both clock changes
        ("2027-01-08 16:59:59", "2027-01-10 18:00:01", GapKind.EXPECTED_CLOSURE),
        ("2027-03-12 16:59:59", "2027-03-14 18:00:01", GapKind.EXPECTED_CLOSURE),
        ("2027-11-05 16:59:59", "2027-11-07 18:00:01", GapKind.EXPECTED_CLOSURE),
        ("2027-01-08 16:59:59", "2027-01-10 18:30:00", GapKind.UNEXPECTED),
        ("2027-01-08 12:00:00", "2027-01-10 18:00:01", GapKind.UNEXPECTED),
        # A holiday is not in the calendar
        ("2026-12-24 13:45:00", "2026-12-27 18:00:00", GapKind.UNEXPECTED),
    ],
)
def test_gap_classification(previous: str, current: str, expected: GapKind) -> None:
    assert classify_gap(ny(previous), ny(current), limit=LIMIT) is expected


# Invalid input


def test_invalid_input_is_rejected() -> None:
    naive = datetime(2027, 1, 5, 12)  # noqa: DTZ001
    aware = naive.replace(tzinfo=UTC)
    with pytest.raises(DomainValidationError, match="timezone-aware"):
        session_at(naive)
    with pytest.raises(DomainValidationError, match="timezone-aware"):
        is_market_open(naive)
    with pytest.raises(DomainValidationError, match="precede"):
        scheduled_open_time(aware, aware - TICK)
    with pytest.raises(DomainValidationError, match="precede"):
        classify_gap(aware, aware - TICK, limit=LIMIT)
    with pytest.raises(DomainValidationError, match="limit"):
        classify_gap(aware, aware, limit=timedelta(0))


def test_gap_length_is_real_time_when_clocks_go_back() -> None:
    """01:30 happens twice on this night, one real hour apart."""
    first = ny("2027-11-07 01:30")
    second = first.replace(fold=1)
    assert classify_gap(first, second, limit=LIMIT) is GapKind.EXPECTED_CLOSURE
