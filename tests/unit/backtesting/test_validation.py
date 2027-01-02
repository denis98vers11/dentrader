"""The market here rises on training days and falls on test days, so only hindsight would win."""

import asyncio
from collections.abc import Iterator, Mapping
from datetime import date, datetime, timedelta
from decimal import Decimal as D

import pytest

from backtesting.validation.resampling import resample_trades
from backtesting.validation.walk_forward import (
    WARM_UP,
    WalkForwardResult,
    Window,
    backtest_between,
    make_windows,
    session_start,
    walk_forward,
)
from core.domain.enums import Side
from core.domain.errors import DomainValidationError
from core.execution.cycle import Proposer
from core.market_data.sessions import is_market_open
from core.market_data.validator import ValidatedTick
from tests.integration.paper_system import quote
from tests.unit.backtesting.test_backtest import Scripted, checked, setup

MONDAY = date(2027, 1, 11)
TURN = session_start(date(2027, 1, 12))


class Loader:
    """A tick at seconds 0, 1 and 30 of each minute. Each minute moves by 4 USD and back."""

    def __init__(self, turn: datetime = TURN) -> None:
        self.turn = turn
        self.requests: list[tuple[datetime, datetime]] = []

    def __call__(self, start: datetime, end: datetime) -> Iterator[ValidatedTick]:
        self.requests.append((start, end))
        moment = max(start, session_start(date(2027, 1, 10)) + timedelta(hours=1))
        ticks = []
        while moment < end:
            move = 4 if moment < self.turn else -4
            for seconds, change in ((0, 0), (1, 0), (30, move)):
                if is_market_open(moment) and moment.minute % 10 == 0:
                    later = moment + timedelta(seconds=seconds - 60 if seconds == 0 else seconds)
                    ticks.append(quote(later, D(2000 + change)))
                    if seconds == 0:
                        ticks.append(quote(moment, D(2000)))
            moment += timedelta(minutes=1)
        return iter(checked(tick for tick in ticks if start <= tick.timestamp < end))


def proposers() -> dict[str, Proposer]:
    buy, sell = Scripted(Side.BUY), Scripted(Side.SELL)
    buy.is_repeating = sell.is_repeating = True
    return {"buy": buy, "sell": sell}


def run(loader: Loader, windows: tuple[Window, ...], fewest: int = 5) -> WalkForwardResult:
    return asyncio.run(walk_forward(loader, proposers(), setup(), windows, fewest))


def days(**overrides: int) -> tuple[Window, ...]:
    values = {"train_days": 1, "test_days": 1, "holdout_days": 0} | overrides
    return make_windows(MONDAY, MONDAY + timedelta(days=3), **values)


def test_windows_follow_each_other_and_leave_the_holdout() -> None:
    windows = make_windows(
        date(2027, 1, 1), date(2027, 2, 10), train_days=10, test_days=5, holdout_days=14
    )
    assert [(w.test_start, w.test_end) for w in windows] == [
        (session_start(date(2027, 1, a)), session_start(date(2027, 1, b)))
        for a, b in ((11, 16), (16, 21), (21, 26))
    ]
    assert all(w.test_start - w.train_start == timedelta(days=10) for w in windows)


def test_impossible_windows_are_refused() -> None:
    wrong: list[Mapping[str, int]] = [
        {"holdout_days": 2},
        {"train_days": 0},
        {"test_days": 0},
        {"holdout_days": -1},
    ]
    for change in wrong:
        with pytest.raises(DomainValidationError):
            days(**change)
    with pytest.raises(DomainValidationError):
        Window(train_start=TURN, test_start=TURN, test_end=TURN + timedelta(days=1))


def test_choice_uses_only_the_past_and_the_loss_shows() -> None:
    result = run(Loader(), days()[:1])
    (fold,) = result.folds
    assert fold.chosen == "buy"  # best before the turn, and wrong after it
    assert fold.training["buy"].net_profit > 0 > fold.training["sell"].net_profit
    assert result.unseen.net_profit < 0
    assert result.unseen.net_profit == sum(result.unseen_results)
    assert fold.test is not None
    assert fold.test.started_at >= fold.window.test_start


def test_second_window_learns_from_the_first() -> None:
    result = run(Loader(), days())
    assert [fold.chosen for fold in result.folds] == ["buy", "sell"]
    first, second = (fold.test for fold in result.folds)
    assert first is not None
    assert second is not None
    assert second.final_equity > 10000 > first.final_equity
    assert result.unseen.trades == len(first.trades) + len(second.trades)


def test_data_after_each_window_is_never_loaded() -> None:
    loader = Loader()
    windows = days(holdout_days=1)
    run(loader, windows)
    (window,) = windows
    training, test = loader.requests[:2], loader.requests[2]
    assert training == [(window.train_start - WARM_UP, window.test_start)] * 2
    assert test == (window.test_start - WARM_UP, window.test_end)
    assert len(loader.requests) == 3


def test_nothing_is_traded_without_a_convincing_variant() -> None:
    result = run(Loader(), days()[:1], fewest=100000)
    assert (result.folds[0].chosen, result.folds[0].test) == (None, None)
    assert (result.unseen.trades, result.unseen_results) == (0, ())


def test_warm_up_days_are_not_part_of_the_result() -> None:
    proposer = proposers()["buy"]
    result = asyncio.run(
        backtest_between(Loader(), proposer, setup(), TURN, TURN + timedelta(days=1))
    )
    assert result.started_at >= TURN
    assert all(record.trade.opened_at >= TURN for record in result.trades)
    assert len(result.daily_equity) == 1


def test_resampling_by_hand() -> None:
    always = resample_trades([D(5)] * 4, runs=50)
    assert always.net_profit == (20.0, 20.0, 20.0)
    assert always.maximum_drawdown == (0.0, 0.0, 0.0)
    assert always.loss_share == 0.0
    # The first loss counts from the starting balance.
    never = resample_trades([D(-5)] * 4, runs=50)
    assert never.maximum_drawdown == (20.0, 20.0, 20.0)
    assert never.loss_share == 1.0


def test_resampling_is_repeatable_and_plausible() -> None:
    results = [D(10), D(-10)] * 50
    first = resample_trades(results)
    assert first == resample_trades(results)
    assert first != resample_trades(results, seed=2)
    # The standard deviation of 100 fair steps of 10 is 100.
    assert first.net_profit[2] == pytest.approx(164, abs=20)
    assert first.loss_share == pytest.approx(0.54, abs=0.04)


def test_resampling_needs_trades() -> None:
    with pytest.raises(DomainValidationError):
        resample_trades([])
