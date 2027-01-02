from collections import Counter
from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest

from backtesting.engine.backtest import BacktestResult, TradeRecord
from backtesting.validation.monthly import choose_monthly
from core.domain.errors import DomainValidationError
from tests.factories import closed_trade

GOOD = closed_trade(gross_result=D(20))
BAD = closed_trade(gross_result=D(-20))


def month(*wins: bool) -> BacktestResult:
    records = tuple(
        TradeRecord(
            trade=GOOD if win else BAD,
            strategy_id="test",
            signal_id="test",
            exit_reason="TEST",
            regime=None,
            planned_loss=D(10),
            slippage=D(0),
        )
        for win in wins
    )
    final = D(10000) + sum((item.trade.net_result for item in records), D(0))
    moment = datetime(2026, 1, 5, tzinfo=UTC)
    return BacktestResult(
        starting_balance=D(10000),
        final_equity=final,
        started_at=moment,
        ended_at=moment,
        ticks=1,
        trades=records,
        daily_equity=((date(2026, 1, 5), final),),
        maximum_drawdown=D(0),
        maximum_drawdown_rate=D(0),
        proposals=len(wins),
        approvals=len(wins),
        refusals=Counter(),
        unfilled_entries=0,
        is_open_at_end=False,
        kill_switch=None,
    )


def test_helper_has_winners_and_losers() -> None:
    assert GOOD.net_result > 0 > BAD.net_result


def test_choice_uses_only_the_months_before() -> None:
    months = [
        {"a": month(True, True), "b": month(True, False)},
        {"a": month(True, True), "b": month(True, False)},
        {"a": month(False, False), "b": month(True, True)},
        {"a": month(True, True), "b": month(True, True)},
    ]
    first, second = choose_monthly(months, ("a", "b"), train_months=2, fewest_trades=4)
    assert (first.test_month, first.chosen, first.test) == (2, "a", months[2]["a"])
    assert (second.test_month, second.chosen, second.test) == (3, "b", months[3]["b"])


def test_nothing_is_chosen_without_profit_or_enough_trades() -> None:
    losing = [{"a": month(False, False)}] * 2
    few = [{"a": month(True)}] * 2
    for months in (losing, few):
        (fold,) = choose_monthly(months, ("a",), train_months=1, fewest_trades=2)
        assert (fold.chosen, fold.trained, fold.test) == (None, None, None)


@pytest.mark.parametrize("train_months", [0, 2])
def test_impossible_splits_are_refused(train_months: int) -> None:
    with pytest.raises(DomainValidationError):
        choose_monthly([{"a": month(True)}] * 2, ("a",), train_months=train_months)
    with pytest.raises(DomainValidationError):
        choose_monthly([{}] * 2, (), train_months=1)
