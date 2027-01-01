"""Checks indicators against hand calculations and a separately written exact calculation.

The exact version uses fractions and recomputes everything from the full history with textbook
formulas, so it shares neither code nor method with the implementation.
"""

import math
import random
from collections.abc import Sequence
from datetime import timedelta
from decimal import Decimal as D
from fractions import Fraction as F
from itertools import pairwise

import pytest

from core.domain.bars import Bar
from core.domain.enums import Timeframe
from core.domain.features import TimeframeFeatures
from core.features.indicators import TimeframeIndicators
from tests import factories as make

Ohlc = tuple[D, D, D, D]

FIRST_AVAILABLE = {
    "ema_9": 9,
    "ema_20": 20,
    "ema_50": 50,
    "rsi_14": 15,
    "atr_14": 15,
    "bollinger_lower": 20,
    "bollinger_middle": 20,
    "bollinger_upper": 20,
    "macd_line": 34,
    "macd_signal": 34,
    "macd_histogram": 34,
    "donchian_lower": 21,
    "donchian_upper": 21,
    "volatility_20": 21,
    "momentum_10": 11,
    "return_1": 2,
    "return_5": 6,
    "return_15": 16,
}


def bar(index: int, ohlc: Ohlc, timeframe: Timeframe = Timeframe.M1) -> Bar:
    start = make.NOW + index * timeframe.duration
    opening, high, low, close = ohlc
    return make.bar(
        candle=make.candle(
            timeframe=timeframe,
            open_time=start,
            close_time=start + timeframe.duration,
            open=opening,
            high=high,
            low=low,
            close=close,
            tick_volume=D(1),
        ),
        spread=make.spread_stats(total=D("0.30")),
        bid_total=close,
    )


def run(candles: Sequence[Ohlc]) -> list[TimeframeFeatures]:
    indicators = TimeframeIndicators(Timeframe.M1)
    return [indicators.update(bar(i, ohlc)) for i, ohlc in enumerate(candles)]


def flat(*closes: float | str) -> list[Ohlc]:
    return [(D(str(c)),) * 4 for c in closes]


def random_candles(seed: int, count: int = 120) -> list[Ohlc]:
    rng, close, result = random.Random(seed), 200000, []
    for _ in range(count):
        opening = close + rng.randint(-20, 20)
        close = opening + rng.randint(-150, 150)
        high = max(opening, close) + rng.randint(0, 60)
        low = min(opening, close) - rng.randint(0, 60)
        result.append((D(opening) / 100, D(high) / 100, D(low) / 100, D(close) / 100))
    return result


# Exact reference


def mean(items: Sequence[F]) -> F:
    return sum(items, F(0)) / len(items)


def smoothed(items: Sequence[F], period: int, weight: F) -> F:
    """The closed form: each value weighted directly by its age, plus the decayed start."""
    later = items[period:]
    n = len(later)
    start = mean(items[:period]) * (1 - weight) ** n
    return start + sum(
        (weight * (1 - weight) ** (n - 1 - i) * x for i, x in enumerate(later)), F(0)
    )


def ema(items: Sequence[F], period: int) -> F:
    return smoothed(items, period, F(2, period + 1))


def reference(candles: Sequence[Ohlc]) -> dict[str, float]:
    highs = [F(c[1]) for c in candles]
    lows = [F(c[2]) for c in candles]
    closes = [F(c[3]) for c in candles]
    changes = [b - a for a, b in pairwise(closes)]
    ranges = [
        max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
        for i in range(1, len(closes))
    ]
    gain = smoothed([max(c, F(0)) for c in changes], 14, F(1, 14))
    loss = smoothed([max(-c, F(0)) for c in changes], 14, F(1, 14))
    window = closes[-20:]
    variance = mean([(x - mean(window)) ** 2 for x in window])
    lines = [ema(closes[:n], 12) - ema(closes[:n], 26) for n in range(26, len(closes) + 1)]
    logs = [math.log(closes[i] / closes[i - 1]) for i in range(len(closes) - 20, len(closes))]
    log_mean = math.fsum(logs) / 20
    return {
        "ema_9": float(ema(closes, 9)),
        "ema_20": float(ema(closes, 20)),
        "ema_50": float(ema(closes, 50)),
        "rsi_14": float(100 - 100 / (1 + gain / loss)),
        "atr_14": float(smoothed(ranges, 14, F(1, 14))),
        "bollinger_lower": float(mean(window)) - 2 * math.sqrt(variance),
        "bollinger_middle": float(mean(window)),
        "bollinger_upper": float(mean(window)) + 2 * math.sqrt(variance),
        "macd_line": float(lines[-1]),
        "macd_signal": float(ema(lines, 9)),
        "macd_histogram": float(lines[-1] - ema(lines, 9)),
        "donchian_lower": float(min(lows[-21:-1])),
        "donchian_upper": float(max(highs[-21:-1])),
        "volatility_20": math.sqrt(math.fsum((x - log_mean) ** 2 for x in logs) / 19),
        "momentum_10": float(closes[-1] - closes[-11]),
        "return_1": float(closes[-1] / closes[-2] - 1),
        "return_5": float(closes[-1] / closes[-6] - 1),
        "return_15": float(closes[-1] / closes[-16] - 1),
    }


@pytest.mark.parametrize("seed", range(4))
@pytest.mark.parametrize("length", [50, 51, 77, 120])
def test_indicators_match_the_exact_reference(seed: int, length: int) -> None:
    candles = random_candles(seed)[:length]
    actual = run(candles)[-1]
    for name, expected in reference(candles).items():
        assert getattr(actual, name) == pytest.approx(expected, rel=1e-9, abs=1e-9), name


# Hand calculations


def test_ema_by_hand() -> None:
    # The average of 1 to 9 is 5; then 5 + 0.2 x (10 - 5) = 6.
    results = run(flat(*range(1, 11)))
    assert [r.ema_9 for r in results[7:]] == [None, 5.0, 6.0]


def test_rsi_by_hand() -> None:
    # Seven gains of 2 and seven losses of 1: 100 x 14 / (14 + 7).
    closes = [100.0]
    for _ in range(7):
        closes += [closes[-1] + 2, closes[-1] + 1]
    assert run(flat(*closes))[-1].rsi_14 == pytest.approx(200 / 3)


def test_atr_includes_the_jump_from_the_previous_close() -> None:
    quiet: list[Ohlc] = [(D(100), D(101), D(99), D(100))] * 15
    jump: Ohlc = (D(110), D(111), D(109), D(110))
    results = run([*quiet, jump])
    assert results[14].atr_14 == pytest.approx(2)
    assert results[15].atr_14 == pytest.approx((2 * 13 + 11) / 14)


def test_bollinger_by_hand() -> None:
    # Alternating 99 and 101: average 100, population deviation 1.
    result = run(flat(*[99, 101] * 10))[-1]
    bands = (result.bollinger_lower, result.bollinger_middle, result.bollinger_upper)
    assert bands == pytest.approx((98, 100, 102))


def test_donchian_excludes_the_current_candle() -> None:
    result = run([*flat(*[100] * 20), (D(100), D(150), D(50), D(120))])[-1]
    assert (result.donchian_lower, result.donchian_upper) == (100.0, 100.0)


def test_momentum_and_returns_by_hand() -> None:
    result = run(flat(*[100] * 5, *[200] * 10, 300))[-1]
    assert (result.momentum_10, result.return_1) == (100.0, 0.5)
    assert (result.return_5, result.return_15) == (0.5, 2.0)


def test_candle_ratios_by_hand() -> None:
    # Range 10: body 5, upper wick 2, lower wick 3. Direction does not matter.
    for candle in [(D(103), D(110), D(100), D(108)), (D(108), D(110), D(100), D(103))]:
        (result,) = run([candle])
        ratios = (result.body_ratio, result.upper_wick_ratio, result.lower_wick_ratio)
        assert ratios == (0.5, 0.2, 0.3)


# Warm-up and special markets


def test_every_indicator_appears_exactly_when_documented() -> None:
    results = run(random_candles(1, 60))
    for name, needed in FIRST_AVAILABLE.items():
        available = [getattr(result, name) is not None for result in results]
        assert available == [False] * (needed - 1) + [True] * (60 - needed + 1), name


def test_market_without_movement() -> None:
    result = run(flat(*[2000] * 60))[-1]
    assert result.rsi_14 == 50
    assert result.atr_14 == result.volatility_20 == result.momentum_10 == result.return_15 == 0
    assert result.bollinger_lower == result.bollinger_upper == result.ema_50 == 2000
    assert result.macd_line == result.macd_histogram == 0
    assert (result.body_ratio, result.upper_wick_ratio, result.lower_wick_ratio) == (0, 0, 0)


def test_one_way_markets_reach_the_rsi_limits() -> None:
    assert run(flat(*range(1000, 1060)))[-1].rsi_14 == 100
    assert run(flat(*range(1060, 1000, -1)))[-1].rsi_14 == 0


def test_missing_candles_do_not_invent_values() -> None:
    """Indicators count candles, not minutes. Restarting after a gap is the caller's choice."""
    candles = random_candles(2, 30)
    indicators = TimeframeIndicators(Timeframe.M1)
    spaced = [indicators.update(bar(i * 7, ohlc)) for i, ohlc in enumerate(candles)]
    for with_gaps, without in zip(spaced, run(candles), strict=True):
        assert (with_gaps.ema_20, with_gaps.rsi_14) == (without.ema_20, without.rsi_14)


def test_later_candles_never_change_earlier_results() -> None:
    candles = random_candles(3)
    full = run(candles)
    for length in (1, 21, 50, 80):
        changed_future = [*candles[:length], *flat(*[1] * 10)]
        assert run(changed_future)[:length] == full[:length]


def test_results_carry_the_candle_close_time() -> None:
    (result,) = run(flat(100))
    assert result.candle_close_time == make.NOW + timedelta(minutes=1)


def test_wrong_candles_are_errors() -> None:
    indicators = TimeframeIndicators(Timeframe.M1)
    candle = flat(100)[0]
    with pytest.raises(ValueError, match="M1"):
        indicators.update(bar(0, candle, Timeframe.M5))
    indicators.update(bar(1, candle))
    for index in (0, 1):
        with pytest.raises(ValueError, match="order"):
            indicators.update(bar(index, candle))
