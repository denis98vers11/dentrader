import dataclasses
from datetime import timedelta
from decimal import Decimal as D
from typing import Any

import pytest

from core.domain.enums import FeedStatus, Timeframe
from core.domain.errors import DomainValidationError
from core.domain.features import MarketSnapshot, TimeframeFeatures
from tests import factories as make

WARM: dict[str, float] = {
    "ema_9": 2000.0,
    "ema_20": 2000.0,
    "ema_50": 2000.0,
    "rsi_14": 50.0,
    "atr_14": 1.0,
    "bollinger_lower": 1998.0,
    "bollinger_middle": 2000.0,
    "bollinger_upper": 2002.0,
    "macd_line": -0.1,
    "macd_signal": 0.1,
    "macd_histogram": -0.2,
    "donchian_lower": 1997.0,
    "donchian_upper": 2003.0,
    "volatility_20": 0.001,
    "momentum_10": -1.0,
    "return_1": -0.001,
    "return_5": 0.0,
    "return_15": 0.001,
}
RATIOS = ["body_ratio", "upper_wick_ratio", "lower_wick_ratio"]


def test_every_indicator_is_empty_until_warm() -> None:
    cold = make.timeframe_features()
    assert all(getattr(cold, name) is None for name in WARM)


def test_examples_cover_every_field() -> None:
    names = {field.name for field in dataclasses.fields(TimeframeFeatures)}
    assert names == {*WARM, *RATIOS, "timeframe", "candle_close_time", "close"}


@pytest.mark.parametrize("name", [*WARM, *RATIOS])
@pytest.mark.parametrize("bad", [float("nan"), float("inf"), D("0.5"), 1, True], ids=repr)
def test_indicators_accept_only_finite_floats(name: str, bad: object) -> None:
    with pytest.raises(DomainValidationError, match=name):
        make.timeframe_features(**(WARM | {name: bad}))


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        ({"rsi_14": -0.1}, "rsi_14"),
        ({"rsi_14": 100.1}, "rsi_14"),
        ({"atr_14": -0.1}, "atr_14"),
        ({"volatility_20": -0.1}, "volatility_20"),
        ({"body_ratio": 1.1}, "body_ratio"),
        ({"lower_wick_ratio": -0.1}, "lower_wick_ratio"),
        ({"bollinger_middle": None}, "set together"),
        ({"macd_signal": None}, "set together"),
        ({"donchian_upper": None}, "set together"),
        ({"bollinger_upper": 1999.0}, "must not cross"),
        ({"donchian_lower": 2004.0}, "must not cross"),
    ],
)
def test_impossible_indicators_are_rejected(bad: dict[str, Any], message: str) -> None:
    with pytest.raises(DomainValidationError, match=message):
        make.timeframe_features(**(WARM | bad))


def test_flat_market_bands_may_touch() -> None:
    flat = dict.fromkeys(("bollinger_lower", "bollinger_middle", "bollinger_upper"), 2000.0)
    assert make.timeframe_features(**flat).bollinger_upper == 2000.0


def test_features_from_the_future_are_rejected() -> None:
    later = make.timeframe_features(candle_close_time=make.NOW + timedelta(microseconds=1))
    with pytest.raises(DomainValidationError, match="after the decision time"):
        make.market_features(timeframes=(later,))


@pytest.mark.parametrize("status", FeedStatus)
def test_only_a_healthy_feed_is_usable(status: FeedStatus) -> None:
    assert make.market_features(feed_status=status).is_usable is (status is FeedStatus.OK)


def test_timeframes_are_looked_up_and_unique() -> None:
    one = make.timeframe_features()
    five = make.timeframe_features(timeframe=Timeframe.M5)
    features = make.market_features(timeframes=(one, five))
    assert features.for_timeframe(Timeframe.M5) is five
    assert features.for_timeframe(Timeframe.M15) is None
    with pytest.raises(DomainValidationError, match="only once"):
        make.market_features(timeframes=(one, one))


def test_start_of_session_has_no_vwap_or_candles() -> None:
    features = make.market_features(session_vwap=None, timeframes=())
    assert features.session_vwap is None


@pytest.mark.parametrize(
    "bad",
    [
        {"timeframes": [make.timeframe_features()]},
        {"timeframes": (None,)},
        {"spread": D("-0.01")},
        {"session_vwap": D(0)},
    ],
)
def test_invalid_market_features_are_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(DomainValidationError):
        make.market_features(**bad)


def test_close_must_be_a_positive_price() -> None:
    with pytest.raises(DomainValidationError, match="close"):
        make.timeframe_features(close=0.0)


def test_previous_features_must_precede_the_current_ones() -> None:
    same = make.timeframe_features()
    with pytest.raises(DomainValidationError, match="previous"):
        make.market_features(previous_timeframes=(same,))
    with pytest.raises(DomainValidationError, match="previous"):
        make.market_features(timeframes=(), previous_timeframes=(same,))


def test_snapshot_needs_a_quote_from_the_same_tick() -> None:
    features = make.market_features()
    assert MarketSnapshot(quote=make.tick(), features=features).quote == make.tick()
    for wrong in (
        {"tick_id": "other"},
        {"symbol": "EURUSD"},
        {"timestamp": make.NOW + timedelta(seconds=1)},
    ):
        with pytest.raises(DomainValidationError):
            MarketSnapshot(quote=make.tick(**wrong), features=features)
