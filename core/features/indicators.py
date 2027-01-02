"""Technical indicators for one timeframe, updated once per completed candle.

Each update does a fixed amount of work. Windows are recalculated rather than adjusted, so
rounding errors do not build up. Definitions and required history: docs/FEATURES.md.
"""

import math
from collections import deque
from datetime import datetime
from decimal import Decimal
from itertools import pairwise

from core.domain.bars import Bar
from core.domain.enums import Timeframe
from core.domain.features import TimeframeFeatures
from core.domain.market import Candle


class Ema:
    """Exponential moving average, started from the simple average of the first values."""

    def __init__(self, period: int) -> None:
        self._period = period
        self._weight = 2 / (period + 1)
        self._seed: list[float] = []
        self._value: float | None = None

    def update(self, price: float) -> float | None:
        if self._value is not None:
            self._value += self._weight * (price - self._value)
        else:
            self._seed.append(price)
            if len(self._seed) == self._period:
                self._value = math.fsum(self._seed) / self._period
                self._seed.clear()
        return self._value


class WilderAverage:
    """Wilder's smoothing, started from the simple average of the first values."""

    def __init__(self, period: int) -> None:
        self._period = period
        self._seed: list[float] = []
        self._value: float | None = None

    def update(self, item: float) -> float | None:
        if self._value is not None:
            self._value = (self._value * (self._period - 1) + item) / self._period
        else:
            self._seed.append(item)
            if len(self._seed) == self._period:
                self._value = math.fsum(self._seed) / self._period
                self._seed.clear()
        return self._value


class TimeframeIndicators:
    """All indicators of one timeframe. To restart the warm-up, create a new instance."""

    def __init__(self, timeframe: Timeframe) -> None:
        self._timeframe = timeframe
        self._last_open_time: datetime | None = None
        self._closes: deque[float] = deque(maxlen=21)
        self._highs: deque[float] = deque(maxlen=20)
        self._lows: deque[float] = deque(maxlen=20)
        self._ema_9, self._ema_20, self._ema_50 = Ema(9), Ema(20), Ema(50)
        self._macd_fast, self._macd_slow, self._macd_signal = Ema(12), Ema(26), Ema(9)
        self._gains, self._losses = WilderAverage(14), WilderAverage(14)
        self._true_ranges = WilderAverage(14)

    def update(self, bar: Bar) -> TimeframeFeatures:
        """Include the next completed candle and return the indicators as of its close."""
        candle = bar.candle
        if candle.timeframe is not self._timeframe:
            raise ValueError(f"expected a {self._timeframe.value} candle")
        if self._last_open_time is not None and candle.open_time <= self._last_open_time:
            raise ValueError("candles must be in time order without repeats")
        self._last_open_time = candle.open_time

        high, low, close = float(candle.high), float(candle.low), float(candle.close)
        previous_close = self._closes[-1] if self._closes else None
        self._closes.append(close)

        # The channel is read before this candle joins it, so a breakout can be seen.
        donchian_lower, donchian_upper = self._donchian()
        self._highs.append(high)
        self._lows.append(low)

        rsi = atr = None
        if previous_close is not None:
            rsi = self._rsi(close - previous_close)
            true_range = max(high, previous_close) - min(low, previous_close)
            atr = self._true_ranges.update(true_range)
        bollinger_lower, bollinger_middle, bollinger_upper = self._bollinger()
        macd_line, macd_signal, macd_histogram = self._macd(close)
        body, upper_wick, lower_wick = _candle_ratios(candle)
        ten_ago = self._close_ago(10)
        return TimeframeFeatures(
            timeframe=self._timeframe,
            candle_close_time=candle.close_time,
            close=close,
            body_ratio=body,
            upper_wick_ratio=upper_wick,
            lower_wick_ratio=lower_wick,
            ema_9=self._ema_9.update(close),
            ema_20=self._ema_20.update(close),
            ema_50=self._ema_50.update(close),
            rsi_14=rsi,
            atr_14=atr,
            bollinger_lower=bollinger_lower,
            bollinger_middle=bollinger_middle,
            bollinger_upper=bollinger_upper,
            macd_line=macd_line,
            macd_signal=macd_signal,
            macd_histogram=macd_histogram,
            donchian_lower=donchian_lower,
            donchian_upper=donchian_upper,
            volatility_20=self._volatility(),
            momentum_10=None if ten_ago is None else close - ten_ago,
            return_1=self._return(1),
            return_5=self._return(5),
            return_15=self._return(15),
        )

    def _close_ago(self, candles: int) -> float | None:
        return self._closes[-1 - candles] if len(self._closes) > candles else None

    def _return(self, candles: int) -> float | None:
        past = self._close_ago(candles)
        return None if past is None else self._closes[-1] / past - 1

    def _rsi(self, change: float) -> float | None:
        gain = self._gains.update(max(change, 0.0))
        loss = self._losses.update(max(-change, 0.0))
        if gain is None or loss is None:
            return None
        # Without any movement neither side dominates.
        return 50.0 if gain + loss == 0 else 100 * (gain / (gain + loss))

    def _bollinger(self) -> tuple[float, float, float] | tuple[None, None, None]:
        if len(self._closes) < 20:
            return None, None, None
        window = list(self._closes)[-20:]
        middle = math.fsum(window) / 20
        deviation = math.sqrt(math.fsum((item - middle) ** 2 for item in window) / 20)
        return middle - 2 * deviation, middle, middle + 2 * deviation

    def _macd(self, close: float) -> tuple[float, float, float] | tuple[None, None, None]:
        fast, slow = self._macd_fast.update(close), self._macd_slow.update(close)
        if fast is None or slow is None:
            return None, None, None
        line = fast - slow
        signal = self._macd_signal.update(line)
        # The three values are published together, once the signal exists.
        return (None, None, None) if signal is None else (line, signal, line - signal)

    def _donchian(self) -> tuple[float, float] | tuple[None, None]:
        if len(self._highs) < 20:
            return None, None
        return min(self._lows), max(self._highs)

    def _volatility(self) -> float | None:
        if len(self._closes) < 21:
            return None
        closes = list(self._closes)
        returns = [math.log(now / before) for before, now in pairwise(closes)]
        mean = math.fsum(returns) / 20
        return math.sqrt(math.fsum((item - mean) ** 2 for item in returns) / 19)


def _candle_ratios(candle: Candle) -> tuple[float, float, float]:
    """Return body, upper wick and lower wick as shares of the candle's range."""
    size = candle.high - candle.low
    if size == Decimal(0):
        return 0.0, 0.0, 0.0
    top, bottom = max(candle.open, candle.close), min(candle.open, candle.close)
    return (
        float((top - bottom) / size),
        float((candle.high - top) / size),
        float((bottom - candle.low) / size),
    )
