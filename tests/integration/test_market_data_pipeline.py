"""File to store to features to paper broker, as a replay.

The trading rule below exists only to create orders. It is not a strategy, and the approval is a
stand-in for the missing Risk Engine.
"""

import gzip
import random
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path

import pytest

from adapters.market_data.csv_ticks import CsvTickFile
from adapters.storage.parquet import ParquetTickStore
from core.domain.bars import Bar
from core.domain.enums import FeedStatus, Side, Timeframe
from core.domain.features import MarketFeatures
from core.domain.orders import Fill
from core.domain.portfolio import AccountSnapshot
from core.features.engine import DEFAULT_TIMEFRAMES, FeatureEngine
from core.market_data.aggregator import build_bars
from core.market_data.validator import ValidatedTick
from tests import factories as make

START = datetime(2027, 1, 4, 20, 30, tzinfo=UTC)
"""90 minutes before the daily break and the new session at 22:00 UTC."""


def write_ticks(path: Path) -> Path:
    """Ticks around a daily break, with a duplicate, a bad row, a bad price and a gap."""
    rng, cents, rows = random.Random(7), 200000, ["timestamp,bid,ask"]
    for second in range(0, 4 * 3600, 2):
        moment = START + timedelta(seconds=second)
        in_break = timedelta(minutes=90) <= moment - START < timedelta(minutes=150)
        in_gap = timedelta(minutes=180) <= moment - START < timedelta(minutes=187)
        if in_break or in_gap:
            continue
        cents += rng.randint(-15, 15)
        bid = D(cents) / 100 + (100 if second == 3000 else 0)
        rows.append(f"{moment.isoformat()},{bid},{bid + D('0.30')}")
        if second == 600:
            rows += [rows[-1], "damaged row"]
    path.write_bytes(gzip.compress("\n".join(rows).encode()))
    return path


@dataclass(frozen=True)
class Replay:
    snapshots: list[MarketFeatures]
    bars: list[Bar]
    fills: tuple[Fill, ...]
    decided_at: dict[str, datetime]
    """Decision time of each order ID."""
    account: AccountSnapshot


async def replay(ticks: Iterable[ValidatedTick]) -> Replay:
    """Run ticks through the features, and trade every tenth minute on a usable feed."""
    engine = FeatureEngine(make.SYMBOL, make.quality_limits())
    broker = make.paper_broker(started_at=START)
    await broker.connect()
    snapshots: list[MarketFeatures] = []
    bars: list[Bar] = []
    decided_at: dict[str, datetime] = {}
    for item in ticks:
        broker.process_tick(item.tick)
        completed = engine.add(item)
        bars += completed
        features = engine.snapshot()
        assert features is not None
        if not completed:
            continue
        snapshots.append(features)
        one_minute = features.for_timeframe(Timeframe.M1)
        if not features.is_usable or one_minute is None or one_minute.macd_line is None:
            continue
        positions = await broker.get_positions()
        key = f"order-{features.tick_id}"
        if positions:
            request = replace(
                make.close_request(key, positions[0].quantity), timestamp=features.timestamp
            )
        elif features.timestamp.minute % 10 == 0:
            stop = item.tick.bid - 5
            request = make.order_request(
                idempotency_key=key,
                timestamp=features.timestamp,
                stop_loss=stop,
                take_profit=None,
                risk_decision=make.risk_decision(
                    decision_id=key, stop_loss=stop, timestamp=features.timestamp
                ),
            )
        else:
            continue
        order = await broker.submit_order(request)
        decided_at[order.order_id] = features.timestamp
    return Replay(snapshots, bars, broker.fills, decided_at, await broker.get_account())


@pytest.fixture
def file(tmp_path: Path) -> CsvTickFile:
    return CsvTickFile(
        write_ticks(tmp_path / "ticks.csv.gz"),
        symbol=make.SYMBOL,
        source="test",
        limits=make.quality_limits(),
    )


async def test_replay_from_file_and_store_are_identical(file: CsvTickFile, tmp_path: Path) -> None:
    store = ParquetTickStore(tmp_path / "data")
    assert store.add(file)
    report = file.report
    assert (report.duplicates, report.rejected, report.suspect) == (1, 1, 2)
    assert (report.unexpected_gaps, report.outside_trading_hours) == (1, 0)

    direct = await replay(file.read())
    stored = await replay(store.read(make.SYMBOL))
    again = await replay(store.read(make.SYMBOL))
    assert direct == stored == again
    assert len(direct.fills) > 4


async def test_replay_results_are_consistent(file: CsvTickFile) -> None:
    ticks = list(file.read())
    result = await replay(ticks)

    for timeframe in DEFAULT_TIMEFRAMES:
        built = [bar for bar in result.bars if bar.candle.timeframe is timeframe]
        assert built == list(build_bars(ticks, timeframe))

    # Every fill comes strictly after the decision that caused it.
    assert {fill.side for fill in result.fills} == set(Side)
    assert all(fill.timestamp > result.decided_at[fill.order_id] for fill in result.fills)

    # The bad price blocks trading while the candle containing it is the latest one.
    bad_minute = START + timedelta(seconds=3000)
    blocked = [
        item
        for item in result.snapshots
        if bad_minute < item.timestamp <= bad_minute + timedelta(minutes=1)
    ]
    assert blocked
    assert all(item.feed_status is FeedStatus.SUSPECT for item in blocked)

    # VWAP starts again with the session at 22:00 UTC, when trading resumes at 23:00.
    reopening = START + timedelta(minutes=150)
    first_after = next(item for item in result.snapshots if item.timestamp >= reopening)
    first_tick = next(item.tick for item in ticks if item.tick.timestamp >= reopening)
    assert first_after.session_vwap == first_tick.bid
