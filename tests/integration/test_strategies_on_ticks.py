"""All strategies on the same artificial market, from raw ticks to signals.

The market is random, so the results say nothing about profit. They show that every strategy can
speak, and that whatever it says is usable.
"""

import random
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from core.domain.enums import Side, SignalAction
from core.domain.features import MarketSnapshot
from core.domain.market import MarketTick
from core.domain.signals import StrategyResult
from core.features.engine import FeatureEngine
from core.market_data.validator import TickValidator, ValidatedTick
from core.strategies.catalogue import all_strategies
from tests import factories as make
from tests.integration.paper_system import quote

START = datetime(2027, 1, 4, 14, tzinfo=UTC)


def market(seed: int, hours: int) -> list[MarketTick]:
    """A tick every 15 seconds. Drift and speed change every half hour."""
    rng, price, ticks = random.Random(seed), 2000.0, []
    drift, speed = 0.0, 0.2
    for index in range(hours * 240):
        if index % 120 == 0:
            drift, speed = rng.choice([-0.06, 0.0, 0.0, 0.06]), rng.choice([0.1, 0.25, 0.5])
        price += rng.gauss(drift, speed)
        ticks.append(quote(START + index * timedelta(seconds=15), D(str(round(price, 2)))))
    return ticks


def signals(ticks: list[MarketTick]) -> list[tuple[MarketTick, StrategyResult]]:
    limits = make.quality_limits(stale_after=timedelta(seconds=20))
    engine, validator = FeatureEngine(make.SYMBOL, limits), TickValidator(make.SYMBOL, limits)
    strategies, found = all_strategies(D("0.01")), []
    for tick in ticks:
        checked = validator.check(tick)
        assert isinstance(checked, ValidatedTick)
        engine.add(checked)
        features = engine.snapshot()
        assert features is not None
        snapshot = MarketSnapshot(quote=tick, features=features)
        for strategy in strategies:
            result = strategy.evaluate(snapshot)
            if (side := result.signal.action.side) is not None:
                assert not strategy.should_exit(snapshot, side)
                found.append((tick, result))
    return found


def test_every_strategy_speaks_and_every_signal_is_usable() -> None:
    found = [item for seed in range(2) for item in signals(market(seed, hours=7))]
    for tick, result in found:
        signal = result.signal
        side = signal.action.side
        assert signal.stop_loss is not None
        assert signal.take_profit is not None
        # Only on the tick that completed a candle, as the next one comes too late.
        assert tick.timestamp.second == 0
        if side is Side.BUY:
            assert signal.stop_loss < tick.bid < tick.ask < signal.take_profit
        else:
            assert signal.take_profit < tick.bid < tick.ask < signal.stop_loss
    counts = Counter((r.signal.strategy_id, r.signal.action) for _, r in found)
    for strategy in all_strategies(D("0.01")):
        for action in (SignalAction.BUY, SignalAction.SELL):
            assert counts[strategy.strategy_id, action], (strategy.strategy_id, action, counts)


def test_the_past_alone_decides() -> None:
    """Signals do not change when the later part of the market is missing or different."""
    ticks = market(1, hours=5)
    half = len(ticks) // 2
    complete, partial = signals(ticks), signals(ticks[:half])
    assert partial
    assert complete[: len(partial)] == partial
