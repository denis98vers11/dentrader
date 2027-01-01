"""Windows has no timezone database of its own, so this guards the tzdata dependency."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

NEW_YORK = ZoneInfo("America/New_York")


@pytest.mark.parametrize(
    ("day", "utc_hour"),
    [
        (datetime(2027, 1, 4), 22),  # noqa: DTZ001
        (datetime(2027, 7, 5), 21),  # noqa: DTZ001
        (datetime(2027, 3, 12), 22),  # noqa: DTZ001 - last Friday before clocks go forward
        (datetime(2027, 3, 14), 21),  # noqa: DTZ001 - clocks went forward this morning
        (datetime(2027, 11, 5), 21),  # noqa: DTZ001 - last Friday before clocks go back
        (datetime(2027, 11, 7), 22),  # noqa: DTZ001 - clocks went back this morning
    ],
)
def test_new_york_session_start_in_utc(day: datetime, utc_hour: int) -> None:
    start = day.replace(hour=17, tzinfo=NEW_YORK).astimezone(UTC)
    assert (start.date(), start.hour) == (day.date(), utc_hour)
