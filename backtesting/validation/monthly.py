"""Walk-forward validation from finished monthly backtests, for data too large to repeat.

Every variant is tested once in every month, always from the same starting balance. Choosing and
judging then only combines these results.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from backtesting.engine.backtest import BacktestResult
from backtesting.validation.walk_forward import FEWEST_TRADES, combine
from core.domain.errors import DomainValidationError
from core.domain.validation import ZERO
from core.performance.metrics import Metrics

MonthResults = Mapping[str, BacktestResult]
"""The result of every variant in one month."""


@dataclass(frozen=True, slots=True, kw_only=True)
class MonthlyFold:
    """test_month is an index. chosen is None if no variant earned money before it."""

    test_month: int
    chosen: str | None
    trained: Metrics | None
    test: BacktestResult | None


def choose_monthly(
    months: Sequence[MonthResults],
    variants: Sequence[str],
    *,
    train_months: int = 3,
    fewest_trades: int = FEWEST_TRADES,
) -> tuple[MonthlyFold, ...]:
    """Choose the best average trade of the months before, then look at the month after them."""
    if not variants or not 0 < train_months < len(months):
        raise DomainValidationError("validation needs variants, training months and a later month")
    folds = []
    for index in range(train_months, len(months)):
        trained = {
            name: combine([month[name] for month in months[index - train_months : index]])
            for name in variants
        }
        usable = {
            name: item.expectancy
            for name, item in trained.items()
            if item.trades >= fewest_trades
            and item.expectancy is not None
            and item.expectancy > ZERO
        }
        chosen = max(usable, key=lambda name: usable[name]) if usable else None
        folds.append(
            MonthlyFold(
                test_month=index,
                chosen=chosen,
                trained=None if chosen is None else trained[chosen],
                test=None if chosen is None else months[index][chosen],
            )
        )
    return tuple(folds)
