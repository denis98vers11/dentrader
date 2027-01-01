import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from core.domain.bars import Bar
from core.domain.enums import Timeframe
from core.market_data.aggregator import BarAggregator, build_bars, combine_bars, period_start
from core.market_data.validator import ValidatedTick
from tests import factories as make

NOON = make.NOW
M1, M5, M15 = Timeframe.M1, Timeframe.M5, Timeframe.M15


def tick(
    seconds: float, bid: str = "2000.00", spread: str = "0.30", suspect: bool = False
) -> ValidatedTick:
    return ValidatedTick(
        make.tick(timestamp=NOON + timedelta(seconds=seconds), bid=D(bid), ask=D(bid) + D(spread)),
        suspect,
    )


def random_ticks(seed: int, count: int = 3000) -> list[ValidatedTick]:
    """An uneven stream with quiet periods longer than the largest timeframe."""
    rng = random.Random(seed)
    seconds, cents, items = rng.uniform(0, 900), 200000, []
    for _ in range(count):
        seconds += rng.choice([0, 0.25, 1, 5, 20, rng.choice([1, 1, 1, 400, 2000])])
        cents += rng.randint(-30, 30)
        spread = D(rng.randint(10, 60)) / 100
        items.append(tick(seconds, str(D(cents) / 100), str(spread), rng.random() < 0.01))
    return items


def test_bar_summarises_bid_prices_and_keeps_spread_separate() -> None:
    (bar,) = build_bars(
        [
            tick(0, "2000.00", "0.30"),
            tick(10, "2001.50", "0.50"),
            tick(20, "1999.00", "0.20", suspect=True),
            tick(59.999999, "2000.50", "0.40"),
            tick(60),
        ],
        M1,
    )
    candle = bar.candle
    assert (candle.open_time, candle.close_time) == (NOON, NOON + timedelta(minutes=1))
    assert (candle.open, candle.high, candle.low, candle.close) == (
        D("2000.00"),
        D("2001.50"),
        D("1999.00"),
        D("2000.50"),
    )
    assert (bar.tick_count, bar.bid_total, bar.suspect) == (4, D("8001.00"), True)
    spread = bar.spread
    assert (spread.closing, spread.minimum, spread.maximum) == (D("0.40"), D("0.20"), D("0.50"))
    assert bar.average_spread == D("0.35")


def test_tick_exactly_at_the_close_belongs_to_the_next_bar() -> None:
    first, second = build_bars([tick(0), tick(60, "2005.00"), tick(120)], M1)
    assert first.candle.high == D("2000.00")
    assert (second.candle.open_time, second.candle.open) == (
        NOON + timedelta(minutes=1),
        D("2005.00"),
    )


@pytest.mark.parametrize(
    ("timeframe", "minute"), [(M1, 37), (M5, 35), (M15, 30), (Timeframe.H1, 0)]
)
def test_periods_align_to_the_utc_clock(timeframe: Timeframe, minute: int) -> None:
    moment = datetime(2027, 7, 5, 14, 37, 59, 999999, tzinfo=UTC)
    assert period_start(moment, timeframe) == datetime(2027, 7, 5, 14, minute, tzinfo=UTC)


def test_unfinished_bar_is_never_released() -> None:
    aggregator = BarAggregator(M1)
    assert aggregator.add(tick(0)) is None
    assert aggregator.add(tick(59)) is None
    assert aggregator.advance_to(NOON + timedelta(seconds=59.999999)) is None
    assert list(build_bars([tick(0), tick(59)], M1)) == []


def test_clock_can_close_a_bar_without_a_tick_and_only_once() -> None:
    aggregator = BarAggregator(M1)
    aggregator.add(tick(0))
    close = NOON + timedelta(minutes=1)
    bar = aggregator.advance_to(close)
    assert bar is not None
    assert bar.candle.close_time == close
    assert aggregator.advance_to(close) is None
    assert aggregator.add(tick(60)) is None


def test_quiet_periods_produce_no_bars() -> None:
    bars = list(build_bars([tick(0), tick(600, "2010.00"), tick(660)], M1))
    assert [bar.candle.open_time for bar in bars] == [NOON, NOON + timedelta(minutes=10)]
    assert bars[0].candle.close == D("2000.00")


def test_late_and_foreign_ticks_are_errors() -> None:
    aggregator = BarAggregator(M1)
    aggregator.add(tick(0))
    aggregator.advance_to(NOON + timedelta(minutes=1))
    with pytest.raises(ValueError, match="backwards"):
        aggregator.add(tick(59))
    with pytest.raises(ValueError, match="XAUUSD"):
        aggregator.add(ValidatedTick(make.tick(symbol="EURUSD"), suspect=False))


@pytest.mark.parametrize("seed", range(5))
@pytest.mark.parametrize("timeframe", [M5, M15])
def test_larger_bars_equal_combined_one_minute_bars(seed: int, timeframe: Timeframe) -> None:
    ticks = random_ticks(seed)
    # One completed minute in a later period proves that everything before it has closed.
    end = (ticks[-1].tick.timestamp - NOON).total_seconds() + 3600
    ticks += [tick(end), tick(end + 60)]
    direct = list(build_bars(ticks, timeframe))
    assert len(direct) > 20
    assert list(combine_bars(build_bars(ticks, M1), timeframe)) == direct


def test_combining_never_releases_a_last_bar_that_might_be_unfinished() -> None:
    one_minute = list(build_bars([tick(0), tick(60), tick(300)], M1))
    assert [bar.candle.open_time.minute for bar in one_minute] == [0, 1]
    assert list(combine_bars(one_minute, M5)) == []
    assert len(list(combine_bars(build_bars([tick(0), tick(240), tick(300)], M1), M5))) == 1


@pytest.mark.parametrize("seed", range(3))
@pytest.mark.parametrize("timeframe", [M1, M5, M15])
def test_bars_match_a_direct_calculation(seed: int, timeframe: Timeframe) -> None:
    ticks = random_ticks(seed)
    bars = list(build_bars(ticks, timeframe))
    for bar in bars:
        inside = [
            t.tick
            for t in ticks
            if bar.candle.open_time <= t.tick.timestamp < bar.candle.close_time
        ]
        bids = [t.bid for t in inside]
        assert (bar.candle.open, bar.candle.close) == (bids[0], bids[-1])
        assert (bar.candle.high, bar.candle.low) == (max(bids), min(bids))
        assert (bar.tick_count, bar.bid_total) == (len(bids), sum(bids))
        assert bar.spread.total == sum(t.ask - t.bid for t in inside)
    last_close = bars[-1].candle.close_time
    assert sum(bar.tick_count for bar in bars) == sum(t.tick.timestamp < last_close for t in ticks)


def test_incompatible_bars_cannot_be_combined() -> None:
    five: list[Bar] = list(build_bars([tick(0), tick(300)], M5))
    with pytest.raises(ValueError, match="cannot be combined"):
        list(combine_bars(five, M1))
