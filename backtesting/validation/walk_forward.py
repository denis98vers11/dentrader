"""Chooses parameters on past data and judges them only on the data that follows.

The days at the very end, the holdout, take no part in this. They may be used once, at the end.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from backtesting.engine.backtest import BacktestResult, BacktestSetup, run_backtest
from core.domain.errors import DomainValidationError
from core.domain.validation import ZERO
from core.execution.cycle import Proposer
from core.market_data.sessions import NEW_YORK, SESSION_START
from core.market_data.validator import ValidatedTick
from core.performance.metrics import Metrics, calculate_metrics

WARM_UP = timedelta(days=4)
"""Long enough for every indicator, even after a weekend."""
FEWEST_TRADES = 30

TickLoader = Callable[[datetime, datetime], Iterable[ValidatedTick]]
"""Returns the ticks within [start, end)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Window:
    """Parameters are chosen on [train_start, test_start) and judged on [test_start, test_end)."""

    train_start: datetime
    test_start: datetime
    test_end: datetime

    def __post_init__(self) -> None:
        if not self.train_start < self.test_start < self.test_end:
            raise DomainValidationError("a window needs training data followed by test data")


@dataclass(frozen=True, slots=True, kw_only=True)
class Fold:
    """One window. chosen is None if no variant earned money on enough training trades."""

    window: Window
    training: Mapping[str, Metrics]
    chosen: str | None
    test: BacktestResult | None


@dataclass(frozen=True, slots=True, kw_only=True)
class WalkForwardResult:
    """unseen combines the test parts only, so it is the honest result."""

    folds: tuple[Fold, ...]
    unseen: Metrics
    unseen_results: tuple[Decimal, ...]


def make_windows(
    start: date, end: date, *, train_days: int, test_days: int, holdout_days: int
) -> tuple[Window, ...]:
    """Split [start, end - holdout_days) into windows whose test parts follow each other.

    Days are calendar days and begin at 17:00 New York time, when the trading day changes.
    """
    if min(train_days, test_days) < 1 or holdout_days < 0:
        raise DomainValidationError("train_days and test_days must be positive")
    windows = []
    limit = end - timedelta(days=holdout_days)
    test_start = start + timedelta(days=train_days)
    while (test_end := test_start + timedelta(days=test_days)) <= limit:
        windows.append(
            Window(
                train_start=session_start(test_start - timedelta(days=train_days)),
                test_start=session_start(test_start),
                test_end=session_start(test_end),
            )
        )
        test_start = test_end
    if not windows:
        raise DomainValidationError("the period is too short for a single window")
    return tuple(windows)


def session_start(day: date) -> datetime:
    return datetime.combine(day, time(SESSION_START.hour), NEW_YORK)


async def backtest_between(
    load: TickLoader, proposer: Proposer, setup: BacktestSetup, start: datetime, end: datetime
) -> BacktestResult:
    """Trade within [start, end), with indicators warmed up on the days before."""
    ticks = load(start - WARM_UP, end)
    return await run_backtest(ticks, proposer, setup, warm_up_until=start)


async def train(
    load: TickLoader,
    variants: Mapping[str, Proposer],
    setup: BacktestSetup,
    start: datetime,
    end: datetime,
    fewest_trades: int = FEWEST_TRADES,
) -> tuple[dict[str, Metrics], str | None]:
    """Return the result of every variant and the one with the best average trade, if any earns."""
    metrics = {}
    for name, proposer in variants.items():
        metrics[name] = combine([await backtest_between(load, proposer, setup, start, end)])
    usable = {
        name: item.expectancy
        for name, item in metrics.items()
        if item.trades >= fewest_trades and item.expectancy is not None and item.expectancy > ZERO
    }
    return metrics, max(usable, key=lambda name: usable[name]) if usable else None


async def walk_forward(
    load: TickLoader,
    variants: Mapping[str, Proposer],
    setup: BacktestSetup,
    windows: Sequence[Window],
    fewest_trades: int = FEWEST_TRADES,
) -> WalkForwardResult:
    """Judge the whole procedure of choosing parameters, not one lucky choice."""
    folds = []
    for window in windows:
        metrics, chosen = await train(
            load, variants, setup, window.train_start, window.test_start, fewest_trades
        )
        test = None
        if chosen is not None:
            test = await backtest_between(
                load, variants[chosen], setup, window.test_start, window.test_end
            )
        folds.append(Fold(window=window, training=metrics, chosen=chosen, test=test))
    tests = [fold.test for fold in folds if fold.test is not None]
    return WalkForwardResult(
        folds=tuple(folds),
        unseen=combine(tests, setup.starting_balance),
        unseen_results=tuple(r.trade.net_result for test in tests for r in test.trades),
    )


def combine(results: Sequence[BacktestResult], starting_balance: Decimal | None = None) -> Metrics:
    """Join results that each began with the same balance, adding up their daily changes."""
    if starting_balance is None:
        starting_balance = results[0].starting_balance
    equity, daily = starting_balance, []
    for result in results:
        previous = result.starting_balance
        for _, value in result.daily_equity:
            equity += value - previous
            previous = value
            daily.append(equity)
    return calculate_metrics(
        [record.trade for result in results for record in result.trades],
        starting_balance=starting_balance,
        daily_equity=daily,
    )
