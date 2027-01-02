"""Performance figures from completed trades and daily equity. Definitions: docs/TRADING_SPEC.md."""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from core.domain.portfolio import ClosedTrade
from core.domain.validation import ZERO, require_positive

TRADING_DAYS_PER_YEAR = 252


@dataclass(frozen=True, slots=True, kw_only=True)
class Metrics:
    """Amounts are net of all costs, in the account currency. None means it cannot be calculated.

    profit_factor is None without a losing trade, and the ratios without at least two days of
    different results. average_loss is negative.
    """

    trades: int
    net_profit: Decimal
    commission: Decimal
    win_rate: float | None
    profit_factor: float | None
    expectancy: Decimal | None
    average_win: Decimal | None
    average_loss: Decimal | None
    average_holding_time: timedelta | None
    trades_per_day: float | None
    sharpe: float | None
    sortino: float | None


def calculate_metrics(
    trades: Sequence[ClosedTrade], *, starting_balance: Decimal, daily_equity: Sequence[Decimal]
) -> Metrics:
    """daily_equity is the equity at the end of each trading day, including days without trades."""
    results = [trade.net_result for trade in trades]
    wins = [value for value in results if value > ZERO]
    losses = [value for value in results if value < ZERO]
    returns = _daily_returns(starting_balance, daily_equity)
    return Metrics(
        trades=len(trades),
        net_profit=sum(results, ZERO),
        commission=sum((trade.commission for trade in trades), ZERO),
        win_rate=len(wins) / len(results) if results else None,
        profit_factor=float(sum(wins, ZERO) / -sum(losses, ZERO)) if losses else None,
        expectancy=_average(results),
        average_win=_average(wins),
        average_loss=_average(losses),
        average_holding_time=(
            sum((t.closed_at - t.opened_at for t in trades), timedelta(0)) / len(trades)
            if trades
            else None
        ),
        trades_per_day=len(trades) / len(daily_equity) if daily_equity else None,
        sharpe=_sharpe(returns),
        sortino=_sortino(returns),
    )


def _average(values: Sequence[Decimal]) -> Decimal | None:
    return sum(values, ZERO) / len(values) if values else None


def _daily_returns(starting_balance: Decimal, daily_equity: Sequence[Decimal]) -> list[float]:
    """Return each day's change as a fraction of the equity before it."""
    require_positive("starting_balance", starting_balance)
    returns, previous = [], starting_balance
    for equity in daily_equity:
        require_positive("daily equity", previous)
        returns.append(float(equity / previous - 1))
        previous = equity
    return returns


def _sharpe(returns: Sequence[float]) -> float | None:
    """Mean over sample standard deviation, annualised, with a risk-free rate of zero."""
    if len(returns) < 2:
        return None
    mean = math.fsum(returns) / len(returns)
    deviation = math.sqrt(math.fsum((r - mean) ** 2 for r in returns) / (len(returns) - 1))
    return mean / deviation * math.sqrt(TRADING_DAYS_PER_YEAR) if deviation > 0 else None


def _sortino(returns: Sequence[float]) -> float | None:
    """Like Sharpe, but only falls count as risk: their root mean square over all days."""
    if len(returns) < 2:
        return None
    downside = math.sqrt(math.fsum(min(r, 0.0) ** 2 for r in returns) / len(returns))
    mean = math.fsum(returns) / len(returns)
    return mean / downside * math.sqrt(TRADING_DAYS_PER_YEAR) if downside > 0 else None
