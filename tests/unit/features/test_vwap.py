import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from core.domain.enums import Timeframe
from core.domain.errors import DomainValidationError
from core.features.vwap import SessionVwap
from core.market_data.aggregator import build_bars
from core.market_data.sessions import NEW_YORK
from core.market_data.validator import ValidatedTick
from tests import factories as make

TICK = timedelta(microseconds=1)


def test_every_tick_counts_once() -> None:
    vwap = SessionVwap()
    for bid in ("2000.00", "2001.00", "2004.00", "2001.00"):
        vwap.add(make.NOW, D(bid))
    assert vwap.value_at(make.NOW) == D("2001.50")


@pytest.mark.parametrize(
    ("boundary", "utc_hour"),
    [
        ("2027-01-05 17:00", 22),  # winter
        ("2027-07-06 17:00", 21),  # summer
        ("2027-03-14 17:00", 21),  # the day clocks go forward
        ("2027-11-07 17:00", 22),  # the day clocks go back
    ],
)
def test_resets_exactly_at_17_00_new_york(boundary: str, utc_hour: int) -> None:
    start = datetime.fromisoformat(boundary).replace(tzinfo=NEW_YORK).astimezone(UTC)
    assert start.hour == utc_hour
    vwap = SessionVwap()
    vwap.add(start - TICK, D("1000"))
    assert vwap.value_at(start - TICK) == D("1000")
    assert vwap.value_at(start) is None
    vwap.add(start, D("2000"))
    assert vwap.value_at(start) == D("2000")


def test_has_no_value_before_the_first_tick_or_after_its_session() -> None:
    vwap = SessionVwap()
    assert vwap.value_at(make.NOW) is None
    vwap.add(make.NOW, D("2000"))
    assert vwap.value_at(make.NOW + timedelta(hours=1)) == D("2000")
    assert vwap.value_at(make.NOW + timedelta(days=1)) is None


@pytest.mark.parametrize("timeframe", [Timeframe.M1, Timeframe.M5, Timeframe.M15])
def test_completed_bars_give_exactly_the_same_value_as_ticks(timeframe: Timeframe) -> None:
    rng = random.Random(1)
    moment, ticks = datetime(2027, 1, 4, 20, tzinfo=UTC), []
    for _ in range(3000):
        moment += timedelta(seconds=rng.randint(0, 10))
        bid = D(rng.randint(199000, 201000)) / 100
        item = make.tick(timestamp=moment, bid=bid, ask=bid + 1)
        ticks.append(ValidatedTick(item, suspect=False))
    from_bars, from_ticks, position, compared = SessionVwap(), SessionVwap(), 0, 0
    for bar in build_bars(ticks, timeframe):
        from_bars.add(bar.candle.open_time, bar.bid_total, bar.tick_count)
        while ticks[position].tick.timestamp < bar.candle.close_time:
            from_ticks.add(ticks[position].tick.timestamp, ticks[position].tick.bid)
            position += 1
        just_before_close = bar.candle.close_time - TICK
        assert from_bars.value_at(just_before_close) == from_ticks.value_at(just_before_close)
        compared += 1
    assert compared > 10


def test_invalid_use_is_rejected() -> None:
    vwap = SessionVwap()
    vwap.add(make.NOW, D("2000"))
    with pytest.raises(ValueError, match="backwards"):
        vwap.add(make.NOW - TICK, D("2000"))
    with pytest.raises(ValueError, match="later data"):
        vwap.value_at(make.NOW - TICK)
    with pytest.raises(DomainValidationError, match="tick_count"):
        vwap.add(make.NOW, D("2000"), 0)
    with pytest.raises(DomainValidationError, match="bid_total"):
        vwap.add(make.NOW, D(0))
