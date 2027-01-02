"""Checks a strategy on unseen data. See docs/TRADING_SPEC.md.

uv run python -m scripts.validate_strategy rsi-reversal --start 2025-01-01 --end 2026-01-01
"""

import argparse
import asyncio
import sys
from collections.abc import Iterator, Mapping, Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import product
from pathlib import Path

from adapters.storage.parquet import ParquetTickStore
from backtesting.engine.backtest import BacktestSetup
from backtesting.validation.resampling import resample_trades
from backtesting.validation.walk_forward import (
    TickLoader,
    WalkForwardResult,
    backtest_between,
    combine,
    make_windows,
    session_start,
    train,
    walk_forward,
)
from core.config.settings import ConfigurationError, load_settings
from core.decision.engine import SingleStrategy
from core.domain.errors import DomainValidationError
from core.execution.cycle import Proposer
from core.market_data.storage import StorageError
from core.market_data.validator import ValidatedTick
from core.performance.metrics import Metrics
from core.regime.classifier import RuleBasedClassifier
from core.strategies.base import Strategy
from core.strategies.catalogue import all_strategies


def main(arguments: Sequence[str] | None = None) -> int:
    try:
        settings = load_settings()
    except ConfigurationError as error:
        print(f"Validation failed: {error}", file=sys.stderr)
        return 1
    strategies = {item.strategy_id: item for item in all_strategies(settings.tick_size)}
    parser = argparse.ArgumentParser(description="Check a strategy on unseen data.")
    parser.add_argument("strategy", choices=list(strategies))
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True, help="not included")
    parser.add_argument("--train-days", type=int, default=90)
    parser.add_argument("--test-days", type=int, default=30)
    parser.add_argument("--holdout-days", type=int, default=60)
    parser.add_argument("--fewest-trades", type=int, default=30)
    parser.add_argument(
        "--use-holdout",
        action="store_true",
        help="final check; afterwards these days are no longer unseen",
    )
    parser.add_argument("--data", type=Path, default=Path("research/datasets"))
    options = parser.parse_args(arguments)
    if options.use_holdout and options.holdout_days < 1:
        print("Validation failed: --use-holdout needs holdout days", file=sys.stderr)
        return 1
    variants = make_variants(strategies[options.strategy])
    setup = BacktestSetup.from_settings(settings, Decimal(10000))
    store = ParquetTickStore(options.data)

    def load(start: datetime, end: datetime) -> Iterator[ValidatedTick]:
        return store.read(settings.symbol, start, end)

    try:
        windows = make_windows(
            options.start,
            options.end,
            train_days=options.train_days,
            test_days=options.test_days,
            holdout_days=options.holdout_days,
        )
        result = asyncio.run(walk_forward(load, variants, setup, windows, options.fewest_trades))
        print("\n".join(_report(options.strategy, result)))
        if options.use_holdout:
            holdout = options.end - timedelta(days=options.holdout_days)
            print("\n".join(asyncio.run(_holdout(load, variants, setup, holdout, options))))
    except (StorageError, DomainValidationError, OSError, ValueError) as error:
        print(f"Validation failed: {error}", file=sys.stderr)
        return 1
    return 0


def make_variants(strategy: Strategy) -> dict[str, Proposer]:
    """A small grid around the defaults. A larger one would find more results that are only luck."""
    classifier = RuleBasedClassifier()
    return {
        f"stop {stop} ATR, reward {reward}, {minutes} min": SingleStrategy(
            strategy.with_changes(
                stop_atr=stop, reward=reward, maximum_holding_time=timedelta(minutes=minutes)
            ),
            classifier,
        )
        for stop, reward, minutes in product((1.0, 1.5, 2.0), (1.0, 1.5), (5, 10))
    }


async def _holdout(
    load: TickLoader,
    variants: Mapping[str, Proposer],
    setup: BacktestSetup,
    start: date,
    options: argparse.Namespace,
) -> list[str]:
    begin, end = session_start(start), session_start(options.end)
    train_start = session_start(start - timedelta(days=options.train_days))
    _, chosen = await train(load, variants, setup, train_start, begin, options.fewest_trades)
    lines = ["", "## Holdout", ""]
    if chosen is None:
        return [*lines, "No variant earned money on the days before, so nothing was traded."]
    result = await backtest_between(load, variants[chosen], setup, begin, end)
    return [
        *lines,
        f"Chosen: {chosen}. {_summary(combine([result]))}",
        "",
        "**These days are no longer unseen. Changing anything now needs new data.**",
    ]


def _report(name: str, result: WalkForwardResult) -> list[str]:
    lines = [f"# Validation of {name}", "", "## Unseen data", ""]
    for fold in result.folds:
        period = f"{fold.window.test_start:%Y-%m-%d} to {fold.window.test_end:%Y-%m-%d}"
        if fold.test is None:
            lines.append(f"- {period}: no variant earned money before, so no trades")
        else:
            lines.append(f"- {period}: {fold.chosen}. {_summary(combine([fold.test]))}")
    lines += ["", f"**Together:** {_summary(result.unseen)}"]
    if result.unseen_results:
        luck = resample_trades(result.unseen_results)
        low, _, high = luck.net_profit
        lines += [
            "",
            f"**Luck** ({luck.runs} random selections of these trades): net result {low:.2f} to "
            f"{high:.2f} in 90% of runs, a loss in {luck.loss_share:.0%}. Drawdown above "
            f"{luck.maximum_drawdown[2]:.2f} in 5%.",
        ]
    lines += ["", "## Sensitivity: average trade during training", ""]
    lines += ["| Variant | " + " | ".join(f"{f.window.train_start:%Y-%m-%d}" for f in result.folds)]
    lines[-1] += " |"
    lines.append("|---|" + "---:|" * len(result.folds))
    for variant in result.folds[0].training:
        values = (fold.training[variant].expectancy for fold in result.folds)
        cells = " | ".join("-" if value is None else f"{value:.2f}" for value in values)
        lines.append(f"| {variant} | {cells} |")
    lines += ["", "If neighbouring variants differ strongly, a good one is probably luck."]
    return lines


def _summary(metrics: Metrics) -> str:
    if metrics.expectancy is None:
        return "No trades."
    factor = "-" if metrics.profit_factor is None else f"{metrics.profit_factor:.2f}"
    return (
        f"{metrics.trades} trades, net {metrics.net_profit:.2f}, "
        f"average {metrics.expectancy:.2f}, profit factor {factor}."
    )


if __name__ == "__main__":
    raise SystemExit(main())
