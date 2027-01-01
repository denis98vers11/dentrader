"""Builds BID candles with separate spread from ticks.

Candles cover [open, close) and align to UTC. A candle is released only once time has reached its
close, so nobody can see an unfinished one. Periods without ticks produce no candle.
"""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from itertools import groupby

from core.domain.bars import Bar, SpreadStats
from core.domain.enums import Timeframe
from core.domain.market import Candle, MarketTick
from core.domain.validation import to_utc
from core.market_data.validator import ValidatedTick

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def period_start(moment: datetime, timeframe: Timeframe) -> datetime:
    """Return when the candle containing this moment opens."""
    moment = to_utc("moment", moment)
    return moment - (moment - _EPOCH) % timeframe.duration


@dataclass(slots=True)
class _Building:
    """A candle still receiving ticks."""

    open_time: datetime
    close_time: datetime
    first: MarketTick
    high: Decimal
    low: Decimal
    close: Decimal
    count: int
    bid_total: Decimal
    spread_closing: Decimal
    spread_minimum: Decimal
    spread_maximum: Decimal
    spread_total: Decimal
    suspect: bool


class BarAggregator:
    """Turns an ordered tick stream for one symbol into completed bars of one timeframe."""

    def __init__(self, timeframe: Timeframe) -> None:
        self._timeframe = timeframe
        self._building: _Building | None = None
        self._time: datetime | None = None
        self._symbol: str | None = None

    def add(self, item: ValidatedTick) -> Bar | None:
        """Include a tick. Returns the previous bar if this tick is beyond its close."""
        tick = item.tick
        if self._symbol is None:
            self._symbol = tick.symbol
        elif tick.symbol != self._symbol:
            raise ValueError(f"expected a {self._symbol} tick, got {tick.symbol}")
        finished = self.advance_to(tick.timestamp)
        if self._building is None:
            self._start(item)
        else:
            self._extend(self._building, item)
        return finished

    def advance_to(self, moment: datetime) -> Bar | None:
        """Report that time has passed without a tick. Returns the bar if it has now closed."""
        moment = to_utc("moment", moment)
        if self._time is not None and moment < self._time:
            raise ValueError("time must not go backwards")
        self._time = moment
        building = self._building
        if building is None or moment < building.close_time:
            return None
        self._building = None
        return self._finish(building)

    def _start(self, item: ValidatedTick) -> None:
        tick, spread = item.tick, item.tick.spread
        open_time = period_start(tick.timestamp, self._timeframe)
        self._building = _Building(
            open_time=open_time,
            close_time=open_time + self._timeframe.duration,
            first=tick,
            high=tick.bid,
            low=tick.bid,
            close=tick.bid,
            count=1,
            bid_total=tick.bid,
            spread_closing=spread,
            spread_minimum=spread,
            spread_maximum=spread,
            spread_total=spread,
            suspect=item.suspect,
        )

    def _extend(self, building: _Building, item: ValidatedTick) -> None:
        bid, spread = item.tick.bid, item.tick.spread
        building.high = max(building.high, bid)
        building.low = min(building.low, bid)
        building.close = bid
        building.count += 1
        building.bid_total += bid
        building.spread_closing = spread
        building.spread_minimum = min(building.spread_minimum, spread)
        building.spread_maximum = max(building.spread_maximum, spread)
        building.spread_total += spread
        building.suspect = building.suspect or item.suspect

    def _finish(self, building: _Building) -> Bar:
        return Bar(
            candle=Candle(
                symbol=building.first.symbol,
                timeframe=self._timeframe,
                open_time=building.open_time,
                close_time=building.close_time,
                open=building.first.bid,
                high=building.high,
                low=building.low,
                close=building.close,
                source=building.first.source,
                tick_volume=Decimal(building.count),
            ),
            spread=SpreadStats(
                closing=building.spread_closing,
                minimum=building.spread_minimum,
                maximum=building.spread_maximum,
                total=building.spread_total,
            ),
            bid_total=building.bid_total,
            suspect=building.suspect,
        )


def build_bars(ticks: Iterable[ValidatedTick], timeframe: Timeframe) -> Iterator[Bar]:
    """Yield completed bars. A last bar that no later tick has closed is left out."""
    aggregator = BarAggregator(timeframe)
    for item in ticks:
        if bar := aggregator.add(item):
            yield bar


def combine_bars(bars: Iterable[Bar], timeframe: Timeframe) -> Iterator[Bar]:
    """Build larger bars from completed, ordered smaller ones.

    Gives the same bars that build_bars would from the same ticks, except that the very last one
    may be missing: if its final minutes had no ticks, the smaller bars alone cannot show that it
    has closed. It appears once later data arrives.
    """
    pending: Bar | None = None
    for open_time, group in groupby(
        bars, key=lambda bar: period_start(bar.candle.open_time, timeframe)
    ):
        if pending is not None:
            yield pending
        parts = list(group)
        combined = _combine(parts, timeframe, open_time)
        is_complete = parts[-1].candle.close_time == combined.candle.close_time
        pending = None if is_complete else combined
        if is_complete:
            yield combined


def _combine(parts: list[Bar], timeframe: Timeframe, open_time: datetime) -> Bar:
    candles = [part.candle for part in parts]
    first, last = candles[0], candles[-1]
    if timeframe.duration % first.timeframe.duration or any(
        (item.symbol, item.timeframe) != (first.symbol, first.timeframe) for item in candles
    ):
        raise ValueError(f"these bars cannot be combined into {timeframe.value}")
    return Bar(
        candle=Candle(
            symbol=first.symbol,
            timeframe=timeframe,
            open_time=open_time,
            close_time=open_time + timeframe.duration,
            open=first.open,
            high=max(item.high for item in candles),
            low=min(item.low for item in candles),
            close=last.close,
            source=first.source,
            tick_volume=Decimal(sum(part.tick_count for part in parts)),
        ),
        spread=SpreadStats(
            closing=parts[-1].spread.closing,
            minimum=min(part.spread.minimum for part in parts),
            maximum=max(part.spread.maximum for part in parts),
            total=sum((part.spread.total for part in parts), Decimal(0)),
        ),
        bid_total=sum((part.bid_total for part in parts), Decimal(0)),
        suspect=any(part.suspect for part in parts),
    )
