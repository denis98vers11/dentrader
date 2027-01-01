"""Measure import speed and per-tick latency on generated data.

    uv run python -m scripts.benchmark_market_data

Targets from the Sprint 2 plan: at least 50,000 ticks per second on import, and less than 1 ms per
live tick at the 99th percentile. Close other programs first; results vary between computers.
"""

import random
import tempfile
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from adapters.market_data.csv_ticks import CsvTickFile
from adapters.storage.parquet import ParquetBarStore, ParquetTickStore
from core.domain.enums import Timeframe
from core.features.engine import FeatureEngine
from core.market_data.aggregator import build_bars, combine_bars
from core.market_data.quality import DataQualityLimits
from core.market_data.validator import TickValidator, ValidatedTick

SYMBOL = "XAUUSD"
TICKS = 300_000
LIMITS = DataQualityLimits(
    stale_after=timedelta(seconds=5),
    unexpected_gap=timedelta(minutes=5),
    maximum_spread=Decimal("1.00"),
    maximum_tick_move=Decimal("0.01"),
    maximum_rejected_rows=Decimal("0.001"),
)


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        file = CsvTickFile(_generate(root / "t.csv"), symbol=SYMBOL, source="x", limits=LIMITS)
        ticks = _import(file, root)
        _live(ticks)


def _generate(path: Path) -> Path:
    rng, cents, moment = random.Random(1), 200000, datetime(2027, 1, 4, tzinfo=UTC)
    with path.open("w", encoding="utf-8") as file:
        file.write("timestamp,bid,ask\n")
        for _ in range(TICKS):
            moment += timedelta(milliseconds=rng.randint(50, 500))
            cents += rng.randint(-5, 5)
            file.write(f"{moment.isoformat()},{cents / 100:.2f},{(cents + 30) / 100:.2f}\n")
    return path


def _import(file: CsvTickFile, root: Path) -> ParquetTickStore:
    ticks, bars = ParquetTickStore(root), ParquetBarStore(root)
    started = time.perf_counter()
    ticks.add(file)
    bars.replace(SYMBOL, Timeframe.M1, build_bars(ticks.read(SYMBOL), Timeframe.M1))
    for timeframe in (Timeframe.M5, Timeframe.M15):
        bars.replace(SYMBOL, timeframe, combine_bars(bars.read(SYMBOL, Timeframe.M1), timeframe))
    print(f"Import: {TICKS / (time.perf_counter() - started):,.0f} ticks per second")
    return ticks


def _live(store: ParquetTickStore) -> None:
    """Time validation, candles, VWAP, indicators and a snapshot for every single tick."""
    validator, engine = TickValidator(SYMBOL, LIMITS), FeatureEngine(SYMBOL, LIMITS)
    durations = []
    for item in store.read(SYMBOL):
        started = time.perf_counter_ns()
        checked = validator.check(item.tick)
        if isinstance(checked, ValidatedTick):
            engine.add(checked)
            engine.snapshot()
        durations.append(time.perf_counter_ns() - started)
    durations.sort()
    for label, share in (("median", 0.5), ("99%", 0.99), ("99.9%", 0.999)):
        print(f"Live tick, {label}: {durations[int(len(durations) * share)] / 1e6:.3f} ms")
    print(f"Live tick, slowest: {durations[-1] / 1e6:.3f} ms")


if __name__ == "__main__":
    main()
