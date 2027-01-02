"""The search must find a planted signal, and must find nothing in pure chance."""

from dataclasses import fields, replace
from datetime import UTC, datetime

import numpy as np
import pytest

from backtesting.research.predictability import (
    FEATURES,
    MODELS,
    Candles,
    Floats,
    Outcome,
    Trades,
    make_features,
    make_samples,
    ridge,
    t_value,
    walk_forward,
)
from core.market_data.sessions import is_market_open

START = int(datetime(2026, 1, 5, tzinfo=UTC).timestamp())
WEEK = 7 * 86400


def market(weeks: int, pull: float, seed: int = 1) -> tuple[Candles, Candles]:
    """Minutes of a random market. pull lets each move continue the last half hour."""
    times = [
        moment
        for moment in range(START + 60, START + weeks * WEEK, 60)
        if is_market_open(datetime.fromtimestamp(moment - 60, UTC))
    ]
    steps = np.random.default_rng(seed).normal(0, 0.5, len(times))
    for index in range(30, len(steps)):
        steps[index] += pull * steps[index - 30 : index].mean()
    close = 4000 + np.cumsum(steps)
    minutes = Candles(
        closed_at=np.array(times, np.int64),
        close=close,
        high=close + 0.2,
        low=close - 0.2,
        spread=np.full(len(times), 0.1),
        ticks=np.full(len(times), 60.0),
    )
    every_fifth = minutes.closed_at % 300 == 0
    bars = Candles(**{f.name: getattr(minutes, f.name)[every_fifth] for f in fields(Candles)})
    return bars, minutes


def search(pull: float, model: str) -> Outcome:
    samples = make_samples(*market(14, pull), 900, slippage=0.0, commission=0.0)
    edges = [START + week * WEEK for week in range(0, 15, 2)]
    return walk_forward(samples, edges, MODELS[model], train_months=3)


@pytest.mark.parametrize("model", list(MODELS))
def test_planted_signal_is_found_and_chance_is_not(model: str) -> None:
    found = search(0.9, model)
    assert found.correlation > 0.1
    assert found.passes(4)
    chance = search(0.0, model)
    assert abs(chance.correlation) < 0.05
    assert not chance.passes(4)
    # Without a signal a trade earns nothing and pays its costs.
    assert abs(t_value(chance.trades.gross, chance.trades.day)) < 3
    assert chance.net.mean() < chance.trades.gross.mean()


def test_features_ignore_the_future() -> None:
    bars, _ = market(2, 0.0)
    features, volatility = make_features(bars)
    assert features.shape == (len(bars.close), len(FEATURES))
    cut = len(bars.close) // 2
    changed = {
        f.name: np.concatenate([getattr(bars, f.name)[:cut], getattr(bars, f.name)[cut:] * 2])
        for f in fields(Candles)
        if f.name != "closed_at"
    }
    later, later_volatility = make_features(replace(bars, **changed))
    np.testing.assert_array_equal(features[:cut], later[:cut])
    np.testing.assert_array_equal(volatility[:cut], later_volatility[:cut])
    assert np.nanmax(np.abs(features[cut:] - later[cut:])) > 0


def test_move_and_cost_by_hand() -> None:
    bars, minutes = market(2, 0.0)
    samples = make_samples(bars, minutes, 900, slippage=0.1, commission=0.07)
    row = len(samples.move) // 2
    price = dict(zip(minutes.closed_at.tolist(), minutes.close.tolist(), strict=True))
    entry = int(samples.decided_at[row]) + 60
    assert samples.exit_at[row] == entry + 900
    assert samples.move[row] == pytest.approx(price[entry + 900] - price[entry])
    assert samples.cost[row] == pytest.approx(0.1 + 2 * 0.1 + 0.07)


def test_no_position_stays_over_the_break() -> None:
    samples = make_samples(*market(3, 0.0), 4 * 3600, slippage=0.0, commission=0.0)
    for moment in samples.exit_at.tolist():
        leave = datetime.fromtimestamp(moment, UTC)
        # In January the break begins at 22:00 UTC.
        assert (leave.hour, leave.minute) <= (21, 45) or leave.hour == 23
    assert np.all(samples.exit_at - samples.decided_at == 4 * 3600 + 60)


def test_training_never_sees_the_tested_months() -> None:
    bars, minutes = market(8, 0.0)
    samples = make_samples(bars, minutes, 3600, slippage=0.0, commission=0.0)
    edges = [START + week * WEEK for week in (0, 2, 4, 6, 8)]
    seen: list[tuple[int, int]] = []

    def spy(features: Floats, target: Floats, new: Floats) -> tuple[Floats, Floats]:
        seen.append((len(features), len(new)))
        return ridge(features, target, new)

    outcome = walk_forward(samples, edges, spy, train_months=2)
    assert seen == [
        (
            int((samples.exit_at < edges[index]).sum()),
            int(((samples.decided_at >= edges[index]) & (samples.decided_at < end)).sum()),
        )
        for index, end in ((2, edges[3]), (3, edges[4]))
    ]
    assert set(outcome.trades.month.tolist()) == {2, 3}


def test_t_value_counts_days_not_trades() -> None:
    values = np.array([1.0, 1.0, 1.0, 1.0, 3.0])
    assert t_value(values, np.array([1, 1, 1, 1, 2])) == pytest.approx(
        3.5 / (np.sqrt(0.5) / np.sqrt(2))
    )
    assert t_value(values, np.array([1, 1, 1, 1, 1])) == 0.0


def test_passing_needs_certainty_and_most_months() -> None:
    count = 40
    good = Trades(
        day=np.arange(count, dtype=np.int64),
        month=np.arange(count, dtype=np.int64) % 4,
        gross=np.tile([2.0, 3.0, 2.5, 3.5], count // 4),
        cost=np.ones(count),
    )
    assert Outcome(correlation=0.1, trades=good).passes(6)
    assert not Outcome(correlation=0.1, trades=replace(good, month=good.month % 3)).passes(6)
    assert not Outcome(correlation=0.1, trades=replace(good, cost=good.cost * 2.7)).passes(4)
