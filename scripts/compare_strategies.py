"""Tests all strategies with 12 variants each, month by month. See docs/TRADING_SPEC.md.

uv run python -m scripts.compare_strategies --first 2026-01 --last 2026-09
"""

import argparse
import asyncio
import sys
from collections.abc import Iterator, Sequence
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime
from decimal import Decimal
from functools import partial
from multiprocessing import get_context
from pathlib import Path

from adapters.storage.parquet import ParquetTickStore
from backtesting.engine.backtest import BacktestResult, BacktestSetup, run_backtests
from backtesting.validation.monthly import MonthResults, choose_monthly
from backtesting.validation.resampling import resample_trades
from backtesting.validation.walk_forward import WARM_UP, combine, session_start
from core.config.settings import ConfigurationError, load_settings
from core.domain.errors import DomainValidationError
from core.execution.cycle import Proposer
from core.market_data.storage import StorageError
from core.market_data.validator import ValidatedTick
from core.performance.metrics import Metrics
from core.strategies.base import Strategy
from core.strategies.catalogue import all_strategies
from scripts.run_backtest import DECISION, make_proposer
from scripts.validate_strategy import make_variants

BALANCE = Decimal(10000)


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare all strategies on unseen months.")
    parser.add_argument("--first", type=_month, required=True, help="such as 2026-01")
    parser.add_argument("--last", type=_month, required=True, help="included")
    parser.add_argument("--train-months", type=int, default=3)
    parser.add_argument("--fewest-trades", type=int, default=30)
    parser.add_argument(
        "--data", type=Path, nargs="+", default=[Path("research/datasets")], help="folders"
    )
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--output", type=Path, help="also write the report to this new file")
    options = parser.parse_args(arguments)
    if options.output is not None and options.output.exists():
        print(f"Comparison failed: {options.output} already exists", file=sys.stderr)
        return 1
    months = [options.first]
    while months[-1] < options.last:
        months.append(_next(months[-1]))
    try:
        load_settings()
        with ProcessPoolExecutor(options.workers, mp_context=get_context("spawn")) as pool:
            results = list(pool.map(partial(run_month, options.data), months))
        report = "\n".join(
            write_report(months, results, options.train_months, options.fewest_trades)
        )
    except (ConfigurationError, StorageError, DomainValidationError, OSError, ValueError) as error:
        print(f"Comparison failed: {error}", file=sys.stderr)
        return 1
    print(report)
    if options.output is not None:
        options.output.write_text(report + "\n", encoding="utf-8", newline="\n")
    return 0


def run_month(folders: Sequence[Path], month: date) -> dict[str, BacktestResult]:
    """Test every variant in one month, with indicators warmed up on the days before."""
    settings = load_settings()
    proposers: dict[str, Proposer] = {DECISION: make_proposer(settings, DECISION)}
    strategies: dict[str, Strategy] = {}
    for strategy in all_strategies(settings.tick_size):
        for name, proposer in make_variants(strategy).items():
            proposers[f"{strategy.strategy_id}: {name}"] = proposer
            strategies[f"{strategy.strategy_id}: {name}"] = strategy
    start, end = session_start(month), session_start(_next(month))
    ticks = _read(folders, settings.symbol, start - WARM_UP, end)
    setup = BacktestSetup.from_settings(settings, BALANCE)
    return asyncio.run(
        run_backtests(ticks, proposers, setup, warm_up_until=start, strategies=strategies)
    )


def _read(
    folders: Sequence[Path], symbol: str, start: datetime, end: datetime
) -> Iterator[ValidatedTick]:
    last = start
    for folder in folders:
        for item in ParquetTickStore(folder).read(symbol, start, end):
            if item.tick.timestamp < last:
                raise ValueError("the folders must be in time order without overlap")
            last = item.tick.timestamp
            yield item


def write_report(
    months: Sequence[date], results: Sequence[MonthResults], train_months: int, fewest: int
) -> list[str]:
    names = list(results[0])
    # Every month has its own account, so many months can lose more than one account holds.
    capital = BALANCE * len(results)
    groups: dict[str, list[str]] = {}
    for name in names:
        groups.setdefault(name.split(":")[0], []).append(name)
    tested = f"{months[train_months]:%Y-%m} to {months[-1]:%Y-%m}"
    lines = [
        "# Comparison of strategies",
        "",
        f"## Chosen on earlier months, tested on {tested}",
        "",
    ]
    lines += [
        "| Strategy | Months traded | Trades | Net | Average | Profit factor | Loss by luck |"
    ]
    lines += ["|---|---:|---:|---:|---:|---:|---:|"]
    for group, variants in [*groups.items(), ("all together", names)]:
        folds = choose_monthly(results, variants, train_months=train_months, fewest_trades=fewest)
        tests = [fold.test for fold in folds if fold.test is not None]
        metrics = combine(tests, capital)
        values = [record.trade.net_result for test in tests for record in test.trades]
        luck = f"{resample_trades(values).loss_share:.0%}" if values else "-"
        lines.append(f"| {group} | {len(tests)} of {len(folds)} | {_cells(metrics)} | {luck} |")
    lines += ["", "## Every variant over all months (not a fair test, only for comparison)", ""]
    lines += [
        "| Variant | Trades | Net | Average | Profit factor | Without commission and slippage |"
    ]
    lines += ["|---|---:|---:|---:|---:|---:|"]
    for name in names:
        runs = [month[name] for month in results]
        trades = [record for run in runs for record in run.trades]
        # The spread is part of the prices, so this leaves out only commission and slippage.
        gross = sum((r.trade.gross_result + r.slippage for r in trades), Decimal(0))
        lines.append(f"| {name} | {_cells(combine(runs, capital))} | {gross:.0f} |")
    return lines


def _cells(metrics: Metrics) -> str:
    if metrics.expectancy is None:
        return "0 | 0 | - | -"
    factor = "-" if metrics.profit_factor is None else f"{metrics.profit_factor:.2f}"
    return f"{metrics.trades} | {metrics.net_profit:.0f} | {metrics.expectancy:.2f} | {factor}"


def _month(text: str) -> date:
    return date.fromisoformat(f"{text}-01")


def _next(month: date) -> date:
    return date(month.year + month.month // 12, month.month % 12 + 1, 1)


if __name__ == "__main__":
    raise SystemExit(main())
