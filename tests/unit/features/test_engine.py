import random
from datetime import datetime, timedelta
from decimal import Decimal as D

import pytest

from core.domain.enums import FeedStatus, Timeframe
from core.domain.features import MarketFeatures, TimeframeFeatures
from core.features.engine import DEFAULT_TIMEFRAMES, FeatureEngine
from core.features.indicators import TimeframeIndicators
from core.features.vwap import SessionVwap
from core.market_data.aggregator import build_bars
from core.market_data.sessions import NEW_YORK
from core.market_data.validator import ValidatedTick
from tests import factories as make

M1, M5, M15 = DEFAULT_TIMEFRAMES
SECOND = timedelta(seconds=1)
MINUTE = timedelta(minutes=1)


def tick(moment: datetime, bid: str = "2000.00", suspect: bool = False) -> ValidatedTick:
    return ValidatedTick(
        make.tick(tick_id=moment.isoformat(), timestamp=moment, bid=D(bid), ask=D(bid) + D("0.30")),
        suspect,
    )


def steady(start: datetime, minutes: int) -> list[ValidatedTick]:
    """One tick every 30 seconds with a moving price."""
    rng = random.Random(start.isoformat())
    return [
        tick(start + i * 30 * SECOND, str(D(200000 + rng.randint(-300, 300)) / 100))
        for i in range(minutes * 2)
    ]


def new_engine() -> FeatureEngine:
    return FeatureEngine(make.SYMBOL, make.quality_limits())


def engine_with(*items: ValidatedTick) -> FeatureEngine:
    engine = new_engine()
    for item in items:
        engine.add(item)
    return engine


def snapshot(engine: FeatureEngine) -> MarketFeatures:
    result = engine.snapshot()
    assert result is not None
    return result


def ny(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=NEW_YORK)


# Snapshots


def test_nothing_is_known_before_the_first_tick() -> None:
    engine = new_engine()
    assert engine.snapshot() is None
    engine.advance_to(make.NOW)
    assert engine.snapshot() is None


def test_first_tick_gives_price_data_but_no_candles() -> None:
    features = snapshot(engine_with(tick(make.NOW)))
    assert (features.timestamp, features.tick_id) == (make.NOW, make.NOW.isoformat())
    assert (features.spread, features.session_vwap) == (D("0.30"), D("2000.00"))
    assert features.timeframes == ()
    assert features.is_usable


def from_scratch(ticks: list[ValidatedTick], now: datetime) -> MarketFeatures:
    """Rebuild a snapshot separately, using only ticks up to the decision time."""
    known = [item for item in ticks if item.tick.timestamp <= now]
    # A tick at the decision time proves which candles have closed by then.
    clock = ValidatedTick(make.tick(timestamp=now), suspect=False)
    timeframes: list[TimeframeFeatures] = []
    previous: list[TimeframeFeatures] = []
    for timeframe in DEFAULT_TIMEFRAMES:
        indicators = TimeframeIndicators(timeframe)
        results = [indicators.update(bar) for bar in build_bars([*known, clock], timeframe)]
        timeframes += results[-1:]
        previous += results[-2:-1]
    vwap = SessionVwap()
    for item in known:
        vwap.add(item.tick.timestamp, item.tick.bid)
    return make.market_features(
        timestamp=now,
        tick_id=known[-1].tick.tick_id,
        spread=known[-1].tick.spread,
        session_vwap=vwap.value_at(now),
        timeframes=tuple(timeframes),
        previous_timeframes=tuple(previous),
    )


def test_every_snapshot_depends_only_on_the_past() -> None:
    """Each snapshot equals one rebuilt from nothing but the ticks known at that moment."""
    ticks = steady(make.NOW, 300)
    engine, checked = new_engine(), 0
    for index, item in enumerate(ticks):
        engine.add(item)
        if index % 37 == 0 or item.tick.timestamp.minute % 15 == 0:
            assert snapshot(engine) == from_scratch(ticks, item.tick.timestamp)
            checked += 1
    assert checked > 40
    final = snapshot(engine)
    assert [item.timeframe for item in final.timeframes] == [M1, M5, M15]
    assert all(item.ema_20 is not None for item in final.timeframes[:2])


def test_candle_is_visible_from_the_moment_it_closes() -> None:
    engine = engine_with(tick(make.NOW))
    close = make.NOW + MINUTE
    assert engine.advance_to(close - timedelta(microseconds=1)) == ()
    assert snapshot(engine).for_timeframe(M1) is None
    (bar,) = engine.advance_to(close)
    assert bar.candle.close_time == close
    visible = snapshot(engine).for_timeframe(M1)
    assert visible is not None
    assert visible.candle_close_time == close


def test_one_tick_can_complete_every_timeframe() -> None:
    engine = engine_with(tick(make.NOW), tick(make.NOW + 14 * MINUTE))
    bars = engine.add(tick(make.NOW + 15 * MINUTE))
    assert [bar.candle.timeframe for bar in bars] == [M1, M5, M15]


def test_clock_updates_between_ticks_do_not_change_results() -> None:
    ticks = steady(make.NOW, 60)
    with_clock = new_engine()
    for item in ticks:
        with_clock.advance_to(item.tick.timestamp - SECOND)
        with_clock.add(item)
    assert with_clock.snapshot() == engine_with(*ticks).snapshot()


# Feed status


def test_feed_becomes_stale_after_the_limit_and_recovers() -> None:
    engine = engine_with(tick(make.NOW))
    engine.advance_to(make.NOW + 5 * SECOND)
    assert snapshot(engine).feed_status is FeedStatus.OK
    engine.advance_to(make.NOW + 5 * SECOND + timedelta(microseconds=1))
    assert snapshot(engine).feed_status is FeedStatus.STALE
    assert not snapshot(engine).is_usable
    engine.add(tick(make.NOW + 6 * SECOND))
    assert snapshot(engine).is_usable


def test_disconnection_lasts_until_the_next_tick() -> None:
    engine = engine_with(tick(make.NOW))
    engine.disconnect()
    assert snapshot(engine).feed_status is FeedStatus.DISCONNECTED
    engine.advance_to(make.NOW + MINUTE)
    assert snapshot(engine).feed_status is FeedStatus.DISCONNECTED
    engine.add(tick(make.NOW + MINUTE))
    assert snapshot(engine).feed_status is FeedStatus.OK


def test_suspect_tick_blocks_now_and_while_its_candles_are_the_latest() -> None:
    engine = engine_with(tick(make.NOW, suspect=True))
    status = {}
    assert snapshot(engine).feed_status is FeedStatus.SUSPECT
    for second in range(1, 31 * 60):
        engine.add(tick(make.NOW + second * SECOND))
        status[second] = snapshot(engine).feed_status
    suspect = [second for second, value in status.items() if value is FeedStatus.SUSPECT]
    # The 1m candle is the latest from 1:00 to 2:00, 5m from 5:00 to 10:00, 15m from 15:00 to 30:00.
    assert suspect == [*range(60, 120), *range(300, 600), *range(900, 1800)]


# Gaps


def available(engine: FeatureEngine) -> list[Timeframe]:
    return [item.timeframe for item in snapshot(engine).timeframes]


def test_unexpected_gap_restarts_only_timeframes_that_lost_a_candle() -> None:
    # The last tick is at 12:59:30. Silence until 13:07 loses 1m and 5m candles, but no 15m one.
    before = steady(make.NOW, 60)
    resumed = make.NOW + 67 * MINUTE
    engine = engine_with(*before)
    assert available(engine) == [M1, M5, M15]
    bars = engine.add(tick(resumed))
    assert [bar.candle.timeframe for bar in bars] == [M1, M5, M15]
    assert available(engine) == [M15]

    for item in steady(resumed + 30 * SECOND, 19):
        engine.add(item)
    one_minute = snapshot(engine).for_timeframe(M1)
    assert one_minute is not None
    assert one_minute.ema_9 is not None
    assert one_minute.ema_20 is None  # only 19 candles since the restart


def test_silence_at_the_limit_keeps_history() -> None:
    engine = engine_with(*steady(make.NOW, 30))
    last = make.NOW + 30 * MINUTE - 30 * SECOND
    engine.add(tick(last + 5 * MINUTE))
    assert available(engine) == [M1, M5, M15]


@pytest.mark.parametrize(
    ("close", "reopen"),
    [
        ("2027-01-05 17:00", "2027-01-05 18:00"),
        ("2027-01-08 17:00", "2027-01-10 18:00"),
        ("2027-03-12 17:00", "2027-03-14 18:00"),  # clocks go forward during the weekend
    ],
    ids=["daily-break", "weekend", "clock-change"],
)
def test_scheduled_closures_keep_history_but_start_a_new_vwap(close: str, reopen: str) -> None:
    start = ny(close) - 60 * MINUTE
    engine = engine_with(*steady(start, 60))
    engine.add(tick(ny(reopen), "2003.00"))
    features = snapshot(engine)
    assert available(engine) == [M1, M5, M15]
    one_minute = features.for_timeframe(M1)
    assert one_minute is not None
    assert one_minute.ema_50 is not None
    assert features.session_vwap == D("2003.00")


def test_short_silence_around_a_closure_keeps_history() -> None:
    """Three quiet minutes before the break and two after it are together within the limit."""
    close = ny("2027-01-05 17:00")
    engine = engine_with(*steady(close - 63 * MINUTE, 60), tick(close - 3 * MINUTE))
    engine.add(tick(ny("2027-01-05 18:02")))
    assert available(engine) == [M1, M5, M15]


def test_candles_missing_only_during_a_closure_do_not_count_as_lost() -> None:
    """Eight open minutes are silent, yet 5m and 15m have ticks on both sides of the break."""
    close = ny("2027-01-05 17:00")
    engine = engine_with(*steady(close - 64 * MINUTE, 60), tick(close - 4 * MINUTE))
    engine.add(tick(ny("2027-01-05 18:04")))
    assert available(engine) == [M5, M15]


def test_vwap_is_empty_during_the_break_after_a_session() -> None:
    engine = engine_with(tick(ny("2027-01-05 16:59")))
    engine.advance_to(ny("2027-01-05 17:00"))
    features = snapshot(engine)
    assert features.session_vwap is None
    assert features.feed_status is FeedStatus.STALE


# Invalid use


def test_invalid_use_is_rejected_without_side_effects() -> None:
    engine = engine_with(tick(make.NOW))
    before = engine.snapshot()
    with pytest.raises(ValueError, match="backwards"):
        engine.add(tick(make.NOW - SECOND))
    with pytest.raises(ValueError, match="XAUUSD"):
        engine.add(ValidatedTick(make.tick(symbol="EURUSD"), suspect=False))
    assert engine.snapshot() == before
    for timeframes in ((), (M1, M1)):
        with pytest.raises(ValueError, match="once each"):
            FeatureEngine(make.SYMBOL, make.quality_limits(), timeframes)
