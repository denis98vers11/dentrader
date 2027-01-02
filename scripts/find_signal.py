"""Asks whether price moves larger than the costs can be predicted. See docs/RESEARCH.md.

uv run python -m scripts.find_signal --first 2026-01 --last 2026-09
"""

import argparse
import sys
from collections.abc import Sequence
from datetime import date, datetime
from itertools import pairwise
from pathlib import Path

import numpy as np

from adapters.storage.parquet import ParquetBarStore
from backtesting.research.predictability import (
    MODELS,
    Candles,
    Outcome,
    Samples,
    make_samples,
    t_value,
    walk_forward,
)
from backtesting.validation.walk_forward import session_start
from core.config.settings import ConfigurationError, load_settings
from core.domain.bars import Bar
from core.domain.enums import Timeframe
from core.domain.errors import DomainValidationError
from core.market_data.storage import StorageError

HORIZONS = (5, 15, 30, 60, 120, 240)
"""Minutes."""
HOLDOUT = date(2026, 10, 1)
"""Prices from here on are kept for one final check."""


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Search for predictable price moves.")
    parser.add_argument("--first", type=_month, required=True, help="such as 2026-01")
    parser.add_argument("--last", type=_month, required=True, help="included")
    parser.add_argument("--train-months", type=int, default=3)
    parser.add_argument(
        "--data", type=Path, nargs="+", default=[Path("research/datasets")], help="folders"
    )
    parser.add_argument("--output", type=Path, help="also write the report to this new file")
    options = parser.parse_args(arguments)
    try:
        if options.last >= HOLDOUT:
            raise ValueError(f"data from {HOLDOUT} on is kept for the final check")
        if options.output is not None and options.output.exists():
            raise ValueError(f"{options.output} already exists")
        months = [options.first]
        while months[-1] <= options.last:
            months.append(_next(months[-1]))
        if len(months) < options.train_months + 2 or options.train_months < 1:
            raise ValueError("there must be training months and a later month")
        report = "\n".join(_research(options.data, months, options.train_months))
    except (ConfigurationError, StorageError, DomainValidationError, OSError, ValueError) as error:
        print(f"Research failed: {error}", file=sys.stderr)
        return 1
    print(report)
    if options.output is not None:
        options.output.write_text(report + "\n", encoding="utf-8", newline="\n")
    return 0


def _research(folders: Sequence[Path], months: Sequence[date], train_months: int) -> list[str]:
    settings = load_settings()
    stores = [ParquetBarStore(folder) for folder in folders]
    starts = [session_start(month) for month in months]
    bars = _load(stores, settings.symbol, Timeframe.M5, starts[0], starts[-1])
    minutes = _load(stores, settings.symbol, Timeframe.M1, starts[0], starts[-1])
    costs = settings.execution_costs
    edges = [int(start.timestamp()) for start in starts]
    lines = [f"# Predictability from {months[0]:%Y-%m} to {months[-2]:%Y-%m}", ""]
    lines += [
        f"Tested months: {months[train_months]:%Y-%m} to {months[-2]:%Y-%m}, each with models "
        "that learned only on the months before. Amounts in USD per ounce.",
        "",
        "| Minutes | Model | Correlation | Trades | Before costs | t | Costs | After costs | t "
        "| Months won | Passed |",
        "|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    sizes = []
    for horizon in HORIZONS:
        samples = make_samples(
            bars,
            minutes,
            horizon * 60,
            slippage=float(costs.market_slippage),
            commission=float(costs.commission_per_lot / settings.contract_size),
        )
        sizes.append(_size(horizon, samples, edges[train_months]))
        for name, model in MODELS.items():
            outcome = walk_forward(samples, edges, model, train_months=train_months)
            lines.append(
                f"| {horizon} | {name} | {_cells(outcome, len(edges) - 1 - train_months)} |"
            )
    lines += ["", "## Moves and costs in the tested months", ""]
    lines += [
        "| Minutes | Average move | Average cost | Direction needed |",
        "|---:|---:|---:|---:|",
    ]
    return lines + sizes


def _cells(outcome: Outcome, months: int) -> str:
    trades = outcome.trades
    if not len(trades.day):
        return f"{outcome.correlation:.3f} | 0 | - | - | - | - | - | - | no"
    return (
        f"{outcome.correlation:.3f} | {len(trades.day)} "
        f"| {trades.gross.mean():.2f} | {t_value(trades.gross, trades.day):.1f} "
        f"| {trades.cost.mean():.2f} "
        f"| {outcome.net.mean():.2f} | {t_value(outcome.net, trades.day):.1f} "
        f"| {outcome.months_won} of {months} | {'**yes**' if outcome.passes(months) else 'no'}"
    )


def _size(horizon: int, samples: Samples, start: int) -> str:
    """Direction needed is the share of right guesses that would just pay for the costs."""
    unseen = samples.decided_at >= start
    move = float(np.abs(samples.move[unseen]).mean())
    cost = float(samples.cost[unseen].mean())
    return f"| {horizon} | {move:.2f} | {cost:.2f} | {0.5 + cost / move / 2:.0%} |"


def _load(
    stores: Sequence[ParquetBarStore],
    symbol: str,
    timeframe: Timeframe,
    start: datetime,
    end: datetime,
) -> Candles:
    bars = [bar for store in stores for bar in store.read(symbol, timeframe, start, end)]
    if not bars:
        raise ValueError("there are no candles in this period; import ticks first")
    for earlier, later in pairwise(bars):
        if earlier.candle.open_time >= later.candle.open_time:
            raise ValueError("the folders must be in time order without overlap")
    values = np.array([_numbers(bar) for bar in bars], np.float64)
    return Candles(
        closed_at=np.array([int(bar.candle.close_time.timestamp()) for bar in bars], np.int64),
        close=values[:, 0],
        high=values[:, 1],
        low=values[:, 2],
        spread=values[:, 3],
        ticks=values[:, 4],
    )


def _numbers(bar: Bar) -> tuple[float, ...]:
    """High and low get the average spread, because their own spread is not recorded."""
    half = float(bar.average_spread) / 2
    closing = float(bar.spread.closing)
    return (
        float(bar.candle.close) + closing / 2,
        float(bar.candle.high) + half,
        float(bar.candle.low) + half,
        closing,
        float(bar.tick_count),
    )


def _month(text: str) -> date:
    return date.fromisoformat(f"{text}-01")


def _next(month: date) -> date:
    return date(month.year + month.month // 12, month.month % 12 + 1, 1)


if __name__ == "__main__":
    raise SystemExit(main())
