import math
from datetime import timedelta
from typing import Any

import pytest

from core.domain.enums import FeedStatus, MarketRegime, Timeframe
from core.domain.errors import DomainValidationError
from core.domain.features import MarketFeatures
from core.regime.classifier import RegimeAssessment, RegimeParameters, RuleBasedClassifier
from tests import factories as make

USUAL = 0.001


def features(ratio: float = 1.0, slope: float = 0.0, **wider: Any) -> MarketFeatures:
    """A quiet market at 2000 with an ATR of 2; ratio and slope are what the rules see."""
    values: dict[str, Any] = {
        "timeframe": Timeframe.M5,
        "volatility_20": USUAL,
        "atr_14": 2.0,
        "ema_9": 2000.0,
        "ema_20": 1999.5,
        "donchian_lower": 1995.0,
        "donchian_upper": 2005.0,
    }
    now = make.timeframe_features(**(values | wider))
    before = make.timeframe_features(
        timeframe=Timeframe.M5,
        candle_close_time=make.NOW - timedelta(minutes=5),
        ema_20=None if now.ema_20 is None else now.ema_20 - slope * 2.0,
    )
    minute = make.timeframe_features(volatility_20=ratio * USUAL / math.sqrt(5))
    return make.market_features(timeframes=(minute, now), previous_timeframes=(before,))


def regime(market: MarketFeatures) -> MarketRegime:
    return RuleBasedClassifier().classify(market).regime


DOWN = {"ema_9": 2000.0, "ema_20": 2000.5}


@pytest.mark.parametrize(
    ("market", "expected"),
    [
        (features(), MarketRegime.RANGING),
        (features(ratio=1.81), MarketRegime.HIGH_VOLATILITY),
        (features(ratio=1.79), MarketRegime.RANGING),
        (features(ratio=0.59), MarketRegime.LOW_VOLATILITY),
        (features(ratio=0.61), MarketRegime.RANGING),
        (features(close=2005.1), MarketRegime.BREAKOUT),
        (features(close=1994.9), MarketRegime.BREAKOUT),
        (features(close=2005.0), MarketRegime.RANGING),
        (features(slope=0.16), MarketRegime.TRENDING_UP),
        (features(slope=0.14), MarketRegime.RANGING),
        (features(slope=-0.16, **DOWN), MarketRegime.TRENDING_DOWN),
        # A slope alone is no trend if the price or the faster average disagrees.
        (features(slope=0.16, close=1999.4), MarketRegime.RANGING),
        (features(slope=0.16, ema_9=1999.4), MarketRegime.RANGING),
        (features(slope=-0.16), MarketRegime.RANGING),
        # Overlaps: the more dangerous state wins.
        (features(ratio=2.0, close=2006.0, slope=0.5), MarketRegime.HIGH_VOLATILITY),
        (features(close=2006.0, slope=0.5), MarketRegime.BREAKOUT),
        (features(ratio=0.5, slope=0.5), MarketRegime.TRENDING_UP),
    ],
)
def test_rules(market: MarketFeatures, expected: MarketRegime) -> None:
    assert regime(market) is expected


@pytest.mark.parametrize(
    "missing",
    [
        {"volatility_20": None},
        {"volatility_20": 0.0},
        {"atr_14": None},
        {"atr_14": 0.0},
        {"ema_9": None},
        {"ema_20": None},
        {"donchian_lower": None, "donchian_upper": None},
    ],
)
def test_missing_or_motionless_data_is_unknown(missing: dict[str, Any]) -> None:
    assert regime(features(**missing)) is MarketRegime.UNKNOWN


def test_bad_feed_and_missing_candles_are_unknown() -> None:
    assert regime(make.market_features(timeframes=())) is MarketRegime.UNKNOWN
    complete = features()
    for change in (
        {"feed_status": FeedStatus.SUSPECT},
        {"previous_timeframes": ()},
        {"timeframes": complete.timeframes[1:]},
    ):
        values = {"timeframes": complete.timeframes, "previous_timeframes": ()} | {
            "previous_timeframes": complete.previous_timeframes
        }
        assert regime(make.market_features(**(values | change))) is MarketRegime.UNKNOWN


def test_confidence_grows_with_distance_from_the_rule() -> None:
    values = [
        RuleBasedClassifier().classify(features(slope=slope)).confidence
        for slope in (0.151, 0.2, 0.3, 3.0)
    ]
    assert values == sorted(values)
    assert values[0] == pytest.approx(0.5, abs=0.01)
    assert values[-1] == 1.0


def test_values_are_checked() -> None:
    with pytest.raises(DomainValidationError):
        RegimeAssessment(regime=MarketRegime.RANGING, confidence=1.1)
    for wrong in ({"low_volatility": 2.0}, {"low_volatility": 0.0}, {"trend_slope": 0.0}):
        with pytest.raises(DomainValidationError):
            RegimeParameters(**wrong)
