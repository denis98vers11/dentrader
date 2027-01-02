import math
from datetime import timedelta
from decimal import Decimal as D

import pytest

from core.domain.errors import DomainValidationError
from core.domain.portfolio import ClosedTrade
from core.performance.metrics import calculate_metrics
from tests import factories as make


def trade(gross: str, minutes: int = 2) -> ClosedTrade:
    """A trade with 1 USD commission."""
    closed = make.NOW + timedelta(minutes=minutes)
    return make.closed_trade(gross_result=D(gross), commission=D(1), closed_at=closed)


def test_hand_calculated_example() -> None:
    # Net results: +30, -10, 0, -20, +15.
    trades = [trade("31", 1), trade("-9", 2), trade("1", 3), trade("-19", 4), trade("16", 5)]
    metrics = calculate_metrics(
        trades, starting_balance=D(1000), daily_equity=[D(1020), D(1020), D(1015)]
    )
    assert metrics.trades == 5
    assert (metrics.net_profit, metrics.commission) == (D(15), D(5))
    assert metrics.win_rate == 0.4  # break-even is not a win
    assert metrics.profit_factor == 1.5  # 45 / 30
    assert metrics.expectancy == 3
    assert (metrics.average_win, metrics.average_loss) == (D("22.5"), D(-15))
    assert metrics.average_holding_time == timedelta(minutes=3)
    assert metrics.trades_per_day == pytest.approx(5 / 3)
    # Returns: 0.02, 0 and -5/1020.
    returns = [0.02, 0.0, -5 / 1020]
    mean = sum(returns) / 3
    spread = math.sqrt(sum((r - mean) ** 2 for r in returns) / 2)
    assert metrics.sharpe == pytest.approx(mean / spread * math.sqrt(252))
    downside = math.sqrt((5 / 1020) ** 2 / 3)
    assert metrics.sortino == pytest.approx(mean / downside * math.sqrt(252))


def test_nothing_is_invented_without_trades() -> None:
    metrics = calculate_metrics([], starting_balance=D(1000), daily_equity=[D(1000), D(1000)])
    assert (metrics.trades, metrics.net_profit, metrics.trades_per_day) == (0, D(0), 0.0)
    for name in ("win_rate", "profit_factor", "expectancy", "average_win", "average_loss"):
        assert getattr(metrics, name) is None
    assert (metrics.average_holding_time, metrics.sharpe, metrics.sortino) == (None, None, None)


def test_ratios_need_two_days_and_profit_factor_needs_a_loss() -> None:
    metrics = calculate_metrics([trade("5")], starting_balance=D(1000), daily_equity=[D(1004)])
    assert (metrics.profit_factor, metrics.sharpe, metrics.sortino) == (None, None, None)
    only_gains = calculate_metrics(
        [trade("5")], starting_balance=D(1000), daily_equity=[D(1004), D(1010)]
    )
    assert only_gains.sharpe is not None
    assert only_gains.sortino is None


def test_lost_account_has_no_returns() -> None:
    with pytest.raises(DomainValidationError, match="daily equity"):
        calculate_metrics([], starting_balance=D(1000), daily_equity=[D(0), D(0)])
