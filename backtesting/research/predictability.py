"""Asks whether past candles predict the price move of the next minutes or hours, after costs.

A model learns on the months before and predicts the next one. Every feature uses only candles that
were complete at the decision. The position opens one minute later and never stays over the daily
break. Prices are mid prices; the spread at both ends, slippage and commission are subtracted.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cache

import lightgbm as lgb
import numpy as np
import numpy.typing as npt

from core.market_data.sessions import session_at

Floats = npt.NDArray[np.float64]
Integers = npt.NDArray[np.int64]
Flags = npt.NDArray[np.bool_]
Model = Callable[[Floats, Floats, Floats], tuple[Floats, Floats]]
"""Learns from features and targets, then predicts the training features and new features."""

BAR = 300
"""Seconds between two decisions."""
DELAY = 60
"""Seconds between a decision and its entry."""
LATEST_EXIT = 15 * 60
"""Seconds before the daily break at which everything must be closed."""
VOLATILITY_BARS = 96
LONGEST = 288


@dataclass(frozen=True, slots=True, kw_only=True)
class Candles:
    """Candles in time order. closed_at is in seconds since 1970; prices are mid prices in USD."""

    closed_at: Integers
    close: Floats
    high: Floats
    low: Floats
    spread: Floats
    ticks: Floats


@dataclass(frozen=True, slots=True, kw_only=True)
class Samples:
    """One row per decision. move and cost are in USD per ounce, scale is the usual move."""

    decided_at: Integers
    exit_at: Integers
    features: Floats
    move: Floats
    cost: Floats
    scale: Floats


@dataclass(frozen=True, slots=True, kw_only=True)
class Trades:
    """month is the index of the tested month. Results are in USD per ounce."""

    day: Integers
    month: Integers
    gross: Floats
    cost: Floats


@dataclass(frozen=True, slots=True, kw_only=True)
class Outcome:
    """correlation is between prediction and move in the unseen months."""

    correlation: float
    trades: Trades

    @property
    def net(self) -> Floats:
        return self.trades.gross - self.trades.cost

    @property
    def months_won(self) -> int:
        return sum(
            float(self.net[self.trades.month == month].sum()) > 0
            for month in np.unique(self.trades.month)
        )

    def passes(self, tested_months: int) -> bool:
        """Three standard errors, as many combinations are tested, and two thirds of the months.

        The rule was fixed before the first run.
        """
        return (
            t_value(self.net, self.trades.day) >= 3.0 and self.months_won * 3 >= tested_months * 2
        )


FEATURES = (
    *(f"return {count}" for count in (1, 3, 6, 12, 24, 48, 96, 288)),
    *(f"place in range {count}" for count in (12, 48, 288)),
    *(f"distance to average {count}" for count in (12, 48, 288)),
    "volatility change",
    "candle range",
    "close in candle",
    "spread change",
    "activity change",
    "spread to volatility",
    "sine of time",
    "cosine of time",
    "weekday",
    "hours since open",
)


def make_features(bars: Candles) -> tuple[Floats, Floats]:
    """Return one row per candle and the volatility of one candle in USD. Early rows are NaN."""
    close = bars.close
    change = _change(close, 1)
    volatility = np.sqrt(_mean(change**2, VOLATILITY_BARS))
    columns = [
        _change(close, n) / (volatility * np.sqrt(n)) for n in (1, 3, 6, 12, 24, 48, 96, 288)
    ]
    for count in (12, 48, 288):
        high, low = _extreme(bars.high, count, np.max), _extreme(bars.low, count, np.min)
        columns.append((close - low) / np.maximum(high - low, 0.01) - 0.5)
    for count in (12, 48, 288):
        columns.append((close - _mean(close, count)) / (volatility * np.sqrt(count)))
    height = bars.high - bars.low
    columns.append(np.sqrt(_mean(change**2, 12)) / volatility)
    columns.append(height / volatility)
    columns.append((close - bars.low) / np.maximum(height, 0.01) - 0.5)
    columns.append(bars.spread / _mean(bars.spread, LONGEST))
    columns.append(bars.ticks / _mean(bars.ticks, LONGEST))
    columns.append(bars.spread / volatility)
    angle = 2 * np.pi * (bars.closed_at % 86400) / 86400
    columns += [np.sin(angle), np.cos(angle)]
    columns.append(((bars.closed_at // 86400 + 3) % 7).astype(np.float64))
    starts = np.array([_session(moment)[0] for moment in bars.closed_at.tolist()], np.float64)
    columns.append((bars.closed_at - starts) / 3600)
    return np.column_stack(columns), volatility


def make_samples(
    bars: Candles, minutes: Candles, horizon: int, *, slippage: float, commission: float
) -> Samples:
    """horizon is in seconds. slippage is per order, commission per ounce for the round trip."""
    features, volatility = make_features(bars)
    entry_at = bars.closed_at + DELAY
    entry = np.searchsorted(minutes.closed_at, entry_at, side="right") - 1
    leave = np.searchsorted(minutes.closed_at, entry_at + horizon, side="right") - 1
    ends = np.array([_session(moment)[1] for moment in bars.closed_at.tolist()], np.int64)
    usable: Flags = (
        np.isfinite(features).all(axis=1)
        & (minutes.closed_at[entry] == entry_at)
        # A minute without a price is normal, a long gap is not.
        & (minutes.closed_at[leave] > entry_at + horizon - min(BAR, horizon))
        & (entry_at + horizon <= ends - LATEST_EXIT)
    )
    entry, leave = entry[usable], leave[usable]
    return Samples(
        decided_at=bars.closed_at[usable],
        exit_at=(entry_at + horizon)[usable],
        features=features[usable],
        move=minutes.close[leave] - minutes.close[entry],
        cost=(minutes.spread[entry] + minutes.spread[leave]) / 2 + 2 * slippage + commission,
        scale=volatility[usable] * np.sqrt(horizon / BAR),
    )


def ridge(features: Floats, target: Floats, new: Floats) -> tuple[Floats, Floats]:
    """A linear model. The penalty equals 1% of the rows, which only matters for weak features."""
    mean, deviation = features.mean(axis=0), features.std(axis=0) + 1e-9

    def prepare(values: Floats) -> Floats:
        scaled = np.clip((values - mean) / deviation, -5, 5)
        return np.column_stack([np.ones(len(scaled)), scaled])

    known = prepare(features)
    penalty = np.eye(known.shape[1]) * len(known) * 0.01
    penalty[0, 0] = 0
    weights = np.linalg.solve(known.T @ known + penalty, known.T @ target)
    return known @ weights, prepare(new) @ weights


def boosted_trees(features: Floats, target: Floats, new: Floats) -> tuple[Floats, Floats]:
    """LightGBM with cautious settings that were never tuned on results."""
    options = {
        "objective": "regression",
        "learning_rate": 0.03,
        "num_leaves": 15,
        "min_data_in_leaf": 500,
        "feature_fraction": 0.5,
        "bagging_fraction": 0.5,
        "bagging_freq": 1,
        "lambda_l2": 10.0,
        "num_threads": 3,
        "deterministic": True,
        "force_row_wise": True,
        "seed": 1,
        "verbosity": -1,
    }
    model = lgb.train(options, lgb.Dataset(features, target), num_boost_round=200)
    return np.asarray(model.predict(features)), np.asarray(model.predict(new))


MODELS: dict[str, Model] = {"linear": ridge, "boosted trees": boosted_trees}


def walk_forward(
    samples: Samples, months: Sequence[int], model: Model, *, train_months: int = 3
) -> Outcome:
    """months holds the start of every month and the end of the last one, in seconds."""
    predicted, moved, parts = [], [], []
    for index in range(train_months, len(months) - 1):
        start, end = months[index], months[index + 1]
        # A training position must be closed before the test begins.
        known = (samples.decided_at >= months[0]) & (samples.exit_at < start)
        unseen = (samples.decided_at >= start) & (samples.decided_at < end)
        target = np.clip(samples.move[known] / samples.scale[known], -5, 5)
        before, after = model(samples.features[known], target, samples.features[unseen])
        predicted.append(after)
        moved.append(samples.move[unseen] / samples.scale[unseen])
        strong = np.abs(after) >= np.quantile(np.abs(before), 0.9)
        chosen = np.flatnonzero(unseen)[strong]
        parts.append(_trade(samples, chosen, np.sign(after[strong]), index))
    return Outcome(
        correlation=float(np.corrcoef(np.concatenate(predicted), np.concatenate(moved))[0, 1]),
        trades=Trades(
            day=np.concatenate([part.day for part in parts]),
            month=np.concatenate([part.month for part in parts]),
            gross=np.concatenate([part.gross for part in parts]),
            cost=np.concatenate([part.cost for part in parts]),
        ),
    )


def t_value(values: Floats, days: Integers) -> float:
    """How many standard errors the sum is from zero, treating each day as one observation."""
    _, groups = np.unique(days, return_inverse=True)
    sums = np.bincount(groups, weights=values) if len(values) else np.zeros(0)
    if len(sums) < 2 or not (spread := float(sums.std(ddof=1))):
        return 0.0
    return float(sums.mean()) / (spread / float(np.sqrt(len(sums))))


def _trade(samples: Samples, chosen: Integers, sides: Floats, month: int) -> Trades:
    """Hold one position at a time: signals during an open position are ignored."""
    kept, free_at = [], 0
    for place, row in enumerate(chosen.tolist()):
        if samples.decided_at[row] >= free_at:
            kept.append(place)
            free_at = int(samples.exit_at[row])
    rows = chosen[kept]
    return Trades(
        day=samples.decided_at[rows] // 86400,
        month=np.full(len(rows), month, np.int64),
        gross=samples.move[rows] * sides[kept],
        cost=samples.cost[rows],
    )


def _session(moment: int) -> tuple[int, int]:
    return _session_of_hour(moment // 3600)


@cache
def _session_of_hour(hour: int) -> tuple[int, int]:
    """Sessions begin and end on full hours. The last candle of a session closes at its end."""
    session = session_at(datetime.fromtimestamp(hour * 3600, UTC) + timedelta(minutes=1))
    return int(session.start.timestamp()), int(session.end.timestamp())


def _change(values: Floats, count: int) -> Floats:
    result = np.full(len(values), np.nan)
    result[count:] = values[count:] - values[:-count]
    return result


def _mean(values: Floats, count: int) -> Floats:
    return _extreme(values, count, np.mean)


def _extreme(values: Floats, count: int, function: Callable[..., Floats]) -> Floats:
    """Apply the function to each value and the count - 1 values before it."""
    result = np.full(len(values), np.nan)
    if len(values) >= count:
        windows = np.lib.stride_tricks.sliding_window_view(values, count)
        result[count - 1 :] = function(windows, axis=1)
    return result
