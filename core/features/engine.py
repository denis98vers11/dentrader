"""Combines candles, VWAP, indicators and feed health into one snapshot per decision time.

The same engine serves historical replay and live data. It never reads a clock: time moves only
through add and advance_to, and a snapshot contains nothing later than that time.
"""

from collections.abc import Sequence
from datetime import datetime

from core.domain.bars import Bar
from core.domain.enums import FeedStatus, Timeframe
from core.domain.features import MarketFeatures, TimeframeFeatures
from core.domain.market import MarketTick
from core.domain.validation import to_utc
from core.features.indicators import TimeframeIndicators
from core.features.vwap import SessionVwap
from core.market_data.aggregator import BarAggregator, period_start
from core.market_data.quality import DataQualityLimits
from core.market_data.sessions import GapKind, classify_gap, scheduled_open_time
from core.market_data.validator import ValidatedTick

DEFAULT_TIMEFRAMES = (Timeframe.M1, Timeframe.M5, Timeframe.M15)


class _TimeframeState:
    """Everything kept for one timeframe."""

    def __init__(self, timeframe: Timeframe) -> None:
        self.timeframe = timeframe
        self.aggregator = BarAggregator(timeframe)
        self.restart()

    def restart(self) -> None:
        """Forget all indicator history, so the warm-up begins again."""
        self.indicators = TimeframeIndicators(self.timeframe)
        self.features: TimeframeFeatures | None = None
        self.previous: TimeframeFeatures | None = None
        self.is_suspect = False

    def include(self, bar: Bar) -> None:
        self.previous = self.features
        self.features = self.indicators.update(bar)
        self.is_suspect = bar.suspect


class FeatureEngine:
    """Feed it every accepted tick of one symbol, then ask for a snapshot."""

    def __init__(
        self,
        symbol: str,
        limits: DataQualityLimits,
        timeframes: Sequence[Timeframe] = DEFAULT_TIMEFRAMES,
    ) -> None:
        if not timeframes or len(set(timeframes)) != len(timeframes):
            raise ValueError("timeframes must be given once each")
        self._symbol = symbol
        self._limits = limits
        self._states = [_TimeframeState(item) for item in timeframes]
        self._vwap = SessionVwap()
        self._time: datetime | None = None
        self._last: ValidatedTick | None = None
        self._is_connected = True

    def add(self, item: ValidatedTick) -> tuple[Bar, ...]:
        """Include a tick and return the candles it completed. Also ends a disconnection."""
        tick = item.tick
        if tick.symbol != self._symbol:
            raise ValueError(f"expected a {self._symbol} tick, got {tick.symbol}")
        completed = self.advance_to(tick.timestamp)
        if self._last is not None:
            self._restart_after_gap(self._last.tick, tick)
        for state in self._states:
            state.aggregator.add(item)
        self._vwap.add(tick.timestamp, tick.bid)
        self._last = item
        self._is_connected = True
        return completed

    def advance_to(self, moment: datetime) -> tuple[Bar, ...]:
        """Report the current time without a tick and return the candles that have closed."""
        moment = to_utc("moment", moment)
        if self._time is not None and moment < self._time:
            raise ValueError("time must not go backwards")
        self._time = moment
        completed = []
        for state in self._states:
            if bar := state.aggregator.advance_to(moment):
                state.include(bar)
                completed.append(bar)
        return tuple(completed)

    def disconnect(self) -> None:
        """Report a lost connection. The next tick ends it."""
        self._is_connected = False

    def snapshot(self) -> MarketFeatures | None:
        """Return the features as of the latest time given, or None before the first tick."""
        if self._time is None or self._last is None:
            return None
        return MarketFeatures(
            symbol=self._symbol,
            timestamp=self._time,
            tick_id=self._last.tick.tick_id,
            feed_status=self._feed_status(self._time, self._last),
            spread=self._last.tick.spread,
            session_vwap=self._vwap.value_at(self._time),
            timeframes=tuple(
                state.features for state in self._states if state.features is not None
            ),
            previous_timeframes=tuple(
                state.previous for state in self._states if state.previous is not None
            ),
        )

    def _feed_status(self, now: datetime, last: ValidatedTick) -> FeedStatus:
        """Return the most serious problem that applies."""
        if not self._is_connected:
            return FeedStatus.DISCONNECTED
        if now - last.tick.timestamp > self._limits.stale_after:
            return FeedStatus.STALE
        if last.suspect or any(state.is_suspect for state in self._states):
            return FeedStatus.SUSPECT
        return FeedStatus.OK

    def _restart_after_gap(self, previous: MarketTick, current: MarketTick) -> None:
        """After an unexpected gap, restart each timeframe that lost a whole candle."""
        silence = current.timestamp - previous.timestamp
        if silence <= self._limits.unexpected_gap:
            return
        kind = classify_gap(
            previous.timestamp, current.timestamp, limit=self._limits.unexpected_gap
        )
        if kind is not GapKind.UNEXPECTED:
            return
        for state in self._states:
            timeframe = state.timeframe
            lost_from = period_start(previous.timestamp, timeframe) + timeframe.duration
            lost_until = period_start(current.timestamp, timeframe)
            if lost_from < lost_until and scheduled_open_time(lost_from, lost_until):
                state.restart()
