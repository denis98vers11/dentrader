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
from core.domain.enums import FillReason, OrderStatus, Side
from core.domain.market import MarketTick
from core.domain.orders import Fill, Order
from core.market_data.sessions import NEW_YORK, is_market_open
from tests import factories as make
from tests.integration.paper_system import MemoryStore, PaperSystem, quote

START = datetime(2027, 1, 7, 14, tzinfo=UTC)
"""Thursday 09:00 in New York, so that a daily break and a weekend follow."""


def market(seed: int, hours: int) -> list[MarketTick]:
    """A tick every 30 seconds while the market is open, with price jumps after closures.

    Some are followed by two more within a second, one before and one after the order latency.
    """
    rng, cents, ticks, was_open = random.Random(seed), 200000, [], True
    for index in range(hours * 120):
        moment = START + index * timedelta(seconds=30)
        if not is_market_open(moment):
            was_open = False
            continue
        cents += rng.randint(-60, 60) + (0 if was_open else rng.randint(-300, 300))
        was_open = True
        ticks.append(quote(moment, D(cents) / 100))
        if rng.random() < 0.2:
            for milliseconds in (200, 700):
                cents += rng.randint(-20, 20)
                later = moment + timedelta(milliseconds=milliseconds)
                ticks.append(quote(later, D(cents) / 100))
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
                distance = D(rng.randint(100, 400)) / 100
                is_buy = side is Side.BUY
                await system.submit(
                    decision, tick.ask + distance if is_buy else tick.bid - distance
                )
    return system


def check_every_fill(ticks: list[MarketTick], fills: list[Fill], orders: dict[str, Order]) -> None:
    """Follow the position through every tick and check what had to happen, and at which price."""
    by_time: dict[datetime, list[Fill]] = {}
    for fill in fills:
        by_time.setdefault(fill.timestamp, []).append(fill)
    held, stop, target, is_stopped = D(0), D(0), None, False
    remaining = {order_id: order.request.quantity for order_id, order in orders.items()}
    for tick in ticks:
        now = by_time.pop(tick.timestamp, [])
        attached = [fill for fill in now if fill.reason is not FillReason.ORDER]
        market = tick.bid if held > 0 else tick.ask
        direction = 1 if held > 0 else -1
        expected = None
        if held and (is_stopped or (market - stop) * direction <= 0):
            expected, is_stopped = FillReason.STOP_LOSS, True
        elif held and target is not None and (market - target) * direction >= 0:
            expected = FillReason.TAKE_PROFIT
        assert [fill.reason for fill in attached] == ([expected] if expected else [])
        if expected:
            # Nothing else may happen on that tick, as every open order is cancelled.
            assert now == attached
        filled = {fill.order_id for fill in now if fill.reason is FillReason.ORDER}
        for order_id, order in orders.items():
            # An order that is not cancelled must fill on the first tick after the latency.
            if (
                remaining[order_id]
                and tick.timestamp >= order.created_at + timedelta(milliseconds=500)
                and not (
                    order.status is OrderStatus.CANCELLED and order.updated_at <= tick.timestamp
                )
            ):
                assert order_id in filled
        for fill in now:
            if fill.reason is FillReason.ORDER:
                remaining[fill.order_id] -= fill.quantity
            order = orders[fill.order_id]
            sign = 1 if fill.side is Side.BUY else -1
            quoted = tick.ask if fill.side is Side.BUY else tick.bid
            if fill.reason is FillReason.TAKE_PROFIT:
                assert fill.price == target
            else:
                slippage = "0.20" if fill.reason is FillReason.STOP_LOSS else "0.10"
                price = quoted + sign * D(slippage)
                if fill.reason is FillReason.STOP_LOSS and target is not None:
                    price = min(price, target) if sign < 0 else max(price, target)
                assert fill.price == price
            assert fill.timestamp >= order.created_at + timedelta(milliseconds=500)
            assert fill.commission == fill.quantity * D("3.50")
            if held == 0:
                assert order.request.stop_loss is not None
                stop, target = order.request.stop_loss, order.request.take_profit
                is_stopped = False
            held += sign * fill.quantity
        market = tick.bid if held > 0 else tick.ask
        if held and (market - stop) * (1 if held > 0 else -1) <= 0:
            is_stopped = True
        if held and is_stopped:
            for order in orders.values():
                assert order.is_terminal or order.created_at > tick.timestamp
    assert by_time == {}
    assert {fill.reason for fill in fills} == set(FillReason)


def check_planned_loss(ticks: list[MarketTick], fills: list[Fill], system: PaperSystem) -> None:
    """A trade may lose more than planned only by what the price jumped past its stop."""
    quotes = {tick.timestamp: tick for tick in ticks}
    plans = {item.decision.signal_id: item.decision for item in system.entries}
    cash = lots = jump = D(0)
    stops = 0
    for fill in fills:
        sign = 1 if fill.side is Side.SELL else -1
        cash += sign * fill.price * fill.quantity * 100 - fill.commission
        if lots == 0:
            # Entries were ordered 30 seconds or less before, by the latest approval.
            plan = max(
                (p for p in plans.values() if p.approved and p.timestamp < fill.timestamp),
                key=lambda p: p.timestamp,
            )
            assert plan.worst_price is not None
            assert (fill.price - plan.worst_price) * sign >= 0
        lots += sign * fill.quantity
        if fill.reason is FillReason.STOP_LOSS:
            assert plan.stop_loss is not None
            tick, stops = quotes[fill.timestamp], stops + 1
            market = tick.bid if fill.side is Side.SELL else tick.ask
            jump += max((plan.stop_loss - market) * sign, D(0)) * fill.quantity * 100
        if lots == 0:
            assert -cash <= plan.maximum_loss + jump
            cash = jump = D(0)
    assert stops > 5


def trading_day(moment: datetime) -> object:
    """Days change at 17:00 New York time. The weekend belongs to Monday."""
    day = (moment.astimezone(NEW_YORK) + timedelta(hours=7)).date()
    return day + timedelta(days={5: 2, 6: 1}.get(day.weekday(), 0))


@pytest.mark.parametrize("seed", range(3))
@pytest.mark.parametrize("fill_model", [FullFill(), LimitedFill(D("0.04"))], ids=["full", "part"])
async def test_no_approval_ever_breaks_a_rule(seed: int, fill_model: FillModel) -> None:
    ticks = market(seed, hours=100)
    system = await run(ticks, MemoryStore(), fill_model=fill_model)
    assert system.risk.state is not None
    assert system.risk.state.kill_switch is None
    orders = {item: await system.broker.get_order(item) for item in system.order_ids}
    check_every_fill(ticks, system.fills, orders)
    check_planned_loss(ticks, system.fills, system)
    worst = [item for item in orders.values() if item.status is OrderStatus.CANCELLED]
    assert worst, "no entry was cancelled, so the entry deviation was not tested"
    cash = sum(
        (
            (fill.price if fill.side is Side.SELL else -fill.price) * fill.quantity * 100
            - fill.commission
            for fill in system.fills
        ),
        D(0),
    )
    if not system.positions:
        assert abs(system.account.balance - 10000 - cash) < D("1e-15")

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
