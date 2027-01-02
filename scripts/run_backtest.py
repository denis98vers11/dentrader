"""Backtests strategies on imported ticks. See docs/TRADING_SPEC.md.

uv run python -m scripts.run_backtest --output report.md
"""

import argparse
import asyncio
import sys
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, date, datetime, time
from decimal import Decimal, InvalidOperation
from functools import partial
from multiprocessing import get_context
from pathlib import Path

from adapters.storage.parquet import ParquetTickStore
from backtesting.engine.backtest import BacktestResult, BacktestSetup, run_backtest
from backtesting.reports.markdown import write_report
from core.config.settings import ConfigurationError, Settings, load_settings
from core.decision.edge import AssumedAdvantage
from core.decision.engine import DecisionEngine, SingleStrategy
from core.execution.cycle import Proposer
from core.market_data.storage import StorageError
from core.regime.classifier import RuleBasedClassifier
from core.strategies.catalogue import all_strategies

DECISION = "decision"
"""Stands for all strategies together, chosen by the Decision Engine."""

# Only what influences a result. Connection settings could be secret.
_REPORTED = (
    "risk_per_trade",
    "daily_loss_limit",
    "max_consecutive_losses",
    "loss_pause_minutes",
    "min_stop_distance",
    "max_position_lots",
    "slippage_allowance",
    "max_entry_deviation",
    "commission_per_lot",
    "decision_validity_seconds",
    "entry_cutoff_minutes",
    "contract_size",
    "tick_size",
    "min_lot",
    "lot_step",
    "margin_rate",
    "paper_market_slippage",
    "paper_stop_slippage",
    "paper_latency_ms",
    "stale_after_seconds",
    "unexpected_gap_seconds",
    "max_spread",
    "max_tick_move",
)


def main(arguments: Sequence[str] | None = None) -> int:
    try:
        settings = load_settings()
    except ConfigurationError as error:
        print(f"Backtest failed: {error}", file=sys.stderr)
        return 1
    names = [DECISION] + [item.strategy_id for item in all_strategies(settings.tick_size)]
    parser = argparse.ArgumentParser(description="Backtest strategies on imported ticks.")
    parser.add_argument("--strategy", action="append", choices=names, help="default: all")
    parser.add_argument("--balance", type=_amount, default=Decimal(10000), help="in USD")
    parser.add_argument("--start", type=date.fromisoformat, help="first day, UTC")
    parser.add_argument("--end", type=date.fromisoformat, help="first day no longer included, UTC")
    parser.add_argument("--data", type=Path, default=Path("research/datasets"))
    parser.add_argument("--output", type=Path, help="also write the report to this new file")
    parser.add_argument("--workers", type=int, default=1, help="strategies run at the same time")
    options = parser.parse_args(arguments)
    if options.output is not None and options.output.exists():
        print(f"Backtest failed: {options.output} already exists", file=sys.stderr)
        return 1
    chosen = [name for name in names if name in (options.strategy or names)]
    run = partial(
        _run,
        settings,
        options.data,
        options.balance,
        _start_of(options.start),
        _start_of(options.end),
    )
    try:
        if options.workers > 1:
            # Forking, the Linux default, can hang because Polars already runs threads.
            context = get_context("spawn")
            with ProcessPoolExecutor(options.workers, mp_context=context) as pool:
                results = list(pool.map(run, chosen))
        else:
            results = [run(name) for name in chosen]
        reported = {name.upper(): getattr(settings, name) for name in _REPORTED}
        report = write_report(dict(zip(chosen, results, strict=True)), reported)
        if options.output is not None:
            options.output.write_text(report, encoding="utf-8", newline="\n")
    except (StorageError, OSError, ValueError) as error:
        print(f"Backtest failed: {error}", file=sys.stderr)
        return 1
    print(report)
    return 0


def _run(
    settings: Settings,
    data: Path,
    balance: Decimal,
    start: datetime | None,
    end: datetime | None,
    name: str,
) -> BacktestResult:
    proposer = make_proposer(settings, name)
    ticks = ParquetTickStore(data).read(settings.symbol, start, end)
    setup = BacktestSetup.from_settings(settings, balance)
    return asyncio.run(run_backtest(ticks, proposer, setup))


def make_proposer(settings: Settings, name: str) -> Proposer:
    strategies, classifier = all_strategies(settings.tick_size), RuleBasedClassifier()
    if name == DECISION:
        return DecisionEngine(
            strategies=strategies,
            classifier=classifier,
            estimator=AssumedAdvantage(),
            costs=settings.execution_costs,
            instrument=settings.instrument,
        )
    (strategy,) = (item for item in strategies if item.strategy_id == name)
    return SingleStrategy(strategy, classifier)


def _start_of(day: date | None) -> datetime | None:
    return None if day is None else datetime.combine(day, time(), UTC)


def _amount(text: str) -> Decimal:
    try:
        value = Decimal(text)
    except InvalidOperation:
        value = Decimal(0)
    if not value.is_finite() or value <= 0:
        raise argparse.ArgumentTypeError("must be a positive amount")
    return value


if __name__ == "__main__":
    raise SystemExit(main())
