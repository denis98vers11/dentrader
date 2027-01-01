"""Several trading days with random entries. Each rule is checked separately from the results.

The entries are random, so they say nothing about a strategy. They exist to reach every limit.
"""

import random
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path

import pytest

from adapters.brokers.paper import FillModel, FullFill, LimitedFill
from adapters.storage.risk_state import RiskStateFile
from core.domain.enums import Side
from core.domain.market import MarketTick
from core.market_data.sessions import NEW_YORK, is_market_open
from tests import factories as make
from tests.integration.paper_system import MemoryStore, PaperSystem, quote

START = datetime(2027, 1, 7, 14, tzinfo=UTC)
"""Thursday 09:00 in New York, so that a daily break and a weekend follow."""


def market(seed: int, hours: int) -> list[MarketTick]:
    """One tick every 30 seconds while the market is open, with price jumps after closures."""
    rng, cents, ticks, was_open = random.Random(seed), 200000, [], True
    for index in range(hours * 120):
        moment = START + index * timedelta(seconds=30)
        if not is_market_open(moment):
            was_open = False
            continue
        cents += rng.randint(-60, 60) + (0 if was_open else rng.randint(-300, 300))
        was_open = True
        ticks.append(quote(moment, D(cents) / 100))
    return ticks


async def run(
    ticks: list[MarketTick],
    store: MemoryStore | RiskStateFile,
    *,
    fill_model: FillModel | None = None,
    restart_every: int | None = None,
) -> PaperSystem:
    broker = make.paper_broker(
        started_at=START, fill_model=fill_model or FullFill(), costs=make.execution_costs()
    )
    system, rng = PaperSystem(broker, store), random.Random(1)
    await system.start(ticks[0])
    for index, tick in enumerate(ticks[1:], start=1):
        if restart_every is not None and index % restart_every == 0:
            system.restart_risk()
        await system.process(tick)
        if index % 4 == 0:
            side = rng.choice(list(Side))
            decision = await system.assess(side, f"signal-{index}")
            if decision.approved:
                await system.submit(decision)
    return system


def trading_day(moment: datetime) -> object:
    """Days change at 17:00 New York time. The weekend belongs to Monday."""
    day = (moment.astimezone(NEW_YORK) + timedelta(hours=7)).date()
    return day + timedelta(days={5: 2, 6: 1}.get(day.weekday(), 0))


@pytest.mark.parametrize("seed", range(3))
@pytest.mark.parametrize("fill_model", [FullFill(), LimitedFill(D("0.04"))], ids=["full", "part"])
async def test_no_approval_ever_breaks_a_rule(seed: int, fill_model: FillModel) -> None:
    system = await run(market(seed, hours=100), MemoryStore(), fill_model=fill_model)
    assert system.risk.state is not None
    assert system.risk.state.kill_switch is None

    # Rebuild daily equity and completed trades from the broker's records alone.
    basis: dict[object, D] = {}
    lowest: dict[object, list[tuple[datetime, D]]] = {}
    previous = system.accounts[0].equity
    for account in system.accounts:
        day = trading_day(account.timestamp)
        basis.setdefault(day, previous)
        history = lowest.setdefault(day, [])
        history.append((account.timestamp, min([account.equity, *(h[1] for h in history[-1:])])))
        previous = account.equity
    pauses: list[datetime] = []
    last_day: object = None
    losses, cash, lots = 0, D(0), D(0)
    for fill in system.fills:
        if (day := trading_day(fill.timestamp)) != last_day:
            losses, last_day = 0, day
        if pauses and losses >= 3 and fill.timestamp >= pauses[-1] + timedelta(hours=1):
            losses = 0
        sign = 1 if fill.side is Side.SELL else -1
        cash += sign * fill.price * fill.quantity * 100 - fill.commission
        lots += sign * fill.quantity
        if lots == 0:
            losses = losses + 1 if cash < 0 else (0 if cash > 0 else losses)
            if losses >= 3:
                pauses.append(fill.timestamp)
            cash = D(0)

    approved = [item for item in system.entries if item.decision.approved]
    assert len(approved) > 10
    for item in approved:
        decision, equity = item.decision, item.account.equity
        now = decision.timestamp
        day = trading_day(now)
        assert not item.had_exposure
        assert decision.maximum_loss <= equity * D("0.0025")
        allowance = basis[day] * D("0.01")
        low = min(value for moment, value in lowest[day] if moment <= now)
        assert basis[day] - low < allowance
        assert basis[day] - equity + decision.maximum_loss <= allowance
        assert not any(start <= now < start + timedelta(hours=1) for start in pauses)
        local = now.astimezone(NEW_YORK)
        assert not 16 * 60 + 45 <= local.hour * 60 + local.minute < 18 * 60

    # The run is only meaningful if the rules really refused something. The daily limit itself is
    # reached in test_risk_failures, as the planned loss already refuses entries close to it.
    reasons = Counter(code for item in system.entries for code in item.decision.reason.split(","))
    assert {"LOSS_PAUSE", "MARKET_CLOSING", "POSITION_ALREADY_OPEN"} <= set(reasons)
    assert reasons["DAILY_LOSS_LIMIT"] > 0
    assert len(basis) == 3


async def test_replay_is_repeatable() -> None:
    ticks = market(5, hours=30)
    first, second = await run(ticks, MemoryStore()), await run(ticks, MemoryStore())
    assert first.entries == second.entries
    assert first.fills == second.fills
    assert first.risk.state == second.risk.state


async def test_restarts_change_nothing(tmp_path: Path) -> None:
    """Restarting the risk part every few ticks, often with an open position, gives the same run."""
    ticks = market(6, hours=12)
    expected = await run(ticks, MemoryStore())
    file = RiskStateFile(tmp_path / "risk.json")
    actual = await run(ticks, file, restart_every=7)
    assert len(expected.fills) > 6
    assert actual.entries == expected.entries
    assert actual.fills == expected.fills
    assert file.load() == expected.risk.state
