"""The XAU/USD trading week, sessions, and the difference between a closure and a gap.

All rules are in New York local time, so they move with its clock changes. Durations are always
calculated in UTC: subtracting two New York datetimes would ignore a clock change.

Holidays and early closes are not modelled. They appear as unexpected gaps.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from enum import Enum
from functools import lru_cache
from zoneinfo import ZoneInfo

from core.domain.errors import DomainValidationError
from core.domain.validation import to_utc

NEW_YORK = ZoneInfo("America/New_York")
SESSION_START = time(17)
"""Sessions, and with them VWAP, start here. Trading also stops here each day."""
REOPENING = time(18)
"""Trading resumes here after the daily break and after the weekend."""

_ONE_DAY = timedelta(days=1)
_FRIDAY, _SATURDAY, _SUNDAY = 4, 5, 6


class GapKind(str, Enum):
    NONE = "NONE"
    EXPECTED_CLOSURE = "EXPECTED_CLOSURE"
    UNEXPECTED = "UNEXPECTED"


@dataclass(frozen=True, slots=True, kw_only=True)
class Session:
    """One 17:00 to 17:00 New York period, as UTC times covering [start, end).

    It lasts 23 or 25 hours when it contains a clock change.
    """

    start: datetime
    end: datetime

    def contains(self, moment: datetime) -> bool:
        return self.start <= moment < self.end


def session_at(moment: datetime) -> Session:
    """Return the session containing this moment. Weekend sessions exist but have no trading."""
    moment = to_utc("moment", moment)
    return _session_of_hour(moment.replace(minute=0, second=0, microsecond=0))


@lru_cache(maxsize=1024)
def _session_of_hour(hour: datetime) -> Session:
    """Sessions begin and end on full hours, so one answer fits the whole hour."""
    local = hour.astimezone(NEW_YORK)
    day = local.date() if local.time() >= SESSION_START else local.date() - _ONE_DAY
    return Session(
        start=_new_york(day, SESSION_START), end=_new_york(day + _ONE_DAY, SESSION_START)
    )


def is_market_open(moment: datetime) -> bool:
    """Whether trading is scheduled: Sunday 18:00 to Friday 17:00, except 17:00 to 18:00 daily."""
    local = to_utc("moment", moment).astimezone(NEW_YORK)
    weekday, clock = local.weekday(), local.time()
    if weekday == _SATURDAY:
        return False
    if weekday == _SUNDAY:
        return clock >= REOPENING
    if weekday == _FRIDAY:
        return clock < SESSION_START
    return clock < SESSION_START or clock >= REOPENING


def scheduled_open_time(start: datetime, end: datetime) -> timedelta:
    """Return how long the market was scheduled to be open within [start, end)."""
    start, end = to_utc("start", start), to_utc("end", end)
    if end < start:
        raise DomainValidationError("end must not precede start")
    total = timedelta(0)
    # Trading that began the evening before can still be running at the start.
    day = start.astimezone(NEW_YORK).date() - _ONE_DAY
    last = end.astimezone(NEW_YORK).date()
    while day <= last:
        if day.weekday() not in (_FRIDAY, _SATURDAY):
            opens = _new_york(day, REOPENING)
            closes = _new_york(day + _ONE_DAY, SESSION_START)
            total += max(timedelta(0), min(end, closes) - max(start, opens))
        day += _ONE_DAY
    return total


def classify_gap(previous: datetime, current: datetime, *, limit: timedelta) -> GapKind:
    """Judge the silence between two consecutive ticks.

    Only scheduled open time counts towards the limit, which is inclusive. Silence just before
    and just after a closure is therefore added together.
    """
    if limit <= timedelta(0):
        raise DomainValidationError("limit must be positive")
    previous, current = to_utc("previous", previous), to_utc("current", current)
    if scheduled_open_time(previous, current) > limit:
        return GapKind.UNEXPECTED
    return GapKind.EXPECTED_CLOSURE if current - previous > limit else GapKind.NONE


def _new_york(day: date, clock: time) -> datetime:
    return datetime.combine(day, clock, NEW_YORK).astimezone(UTC)
