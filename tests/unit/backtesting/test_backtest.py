"""Hand-calculated trades, then larger runs checked against the fills alone."""

import asyncio
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from typing import Any

import pytest

from adapters.brokers.paper import FillModel, FullFill, LimitedFill
from backtesting.engine.backtest import BacktestResult, BacktestSetup, run_backtest, run_backtests
from core.decision.edge import AssumedAdvantage
from core.decision.engine import DecisionEngine, SingleStrategy
from core.domain.enums import MarketRegime, Side, SignalAction
from core.domain.features import MarketSnapshot
from core.domain.market import MarketTick
from core.domain.signals import StrategyResult
from core.execution.cycle import Proposer
from core.market_data.validator import TickValidator, ValidatedTick
from core.regime.classifier import RuleBasedClassifier
from core.strategies.base import Strategy
from core.strategies.catalogue import all_strategies
from tests import factories as make
from tests.integration.paper_system import quote
from tests.integration.test_strategies_on_ticks import market

START = datetime(2027, 1, 4, 14, tzinfo=UTC)


def setup(**overrides: Any) -> BacktestSetup:
    values: dict[str, Any] = {
        "starting_balance": D(10000),
        "limits": make.risk_limits(maximum_entry_deviation=D("0.30")),
        "instrument": make.instrument(),
        "margin_rate": D("0.05"),
        "costs": make.execution_costs(),
        "quality": make.quality_limits(stale_after=timedelta(seconds=20)),
    }
    return BacktestSetup(**(values | overrides))


class Scripted:
    """Proposes one trade per signal ID, 2 USD stop and 3 USD target, and exits on request."""

    signal_window = timedelta(seconds=5)

    def __init__(self, side: Side = Side.BUY, leave_at: datetime | None = None) -> None:
        self.side, self.leave_at = side, leave_at
        self.is_repeating = False

    def evaluate(self, snapshot: MarketSnapshot) -> StrategyResult:
        tick = snapshot.quote
        is_buy = self.side is Side.BUY
        name = tick.timestamp.isoformat(timespec="minutes") if self.is_repeating else "only"
        return make.strategy_result(
            signal=make.signal(
                signal_id=name,
                tick_id=tick.tick_id,
                timestamp=tick.timestamp,
                action=SignalAction(self.side.value),
                stop_loss=tick.bid - 2 if is_buy else tick.ask + 2,
                take_profit=tick.ask + 3 if is_buy else tick.bid - 3,
            )
        )

    def should_exit(self, snapshot: MarketSnapshot, side: Side, strategy_id: str) -> bool:
        assert (side, strategy_id) == (self.side, "test-strategy")
        return self.leave_at is not None and snapshot.quote.timestamp >= self.leave_at


def checked(ticks: Iterable[MarketTick]) -> list[ValidatedTick]:
    validator, items = TickValidator(make.SYMBOL, setup().quality), []
    for tick in ticks:
        item = validator.check(tick)
        assert isinstance(item, ValidatedTick)
        items.append(item)
    return items


def prices(*later: tuple[int, str]) -> list[ValidatedTick]:
    """14:00:00 and 14:01:00 at 2000.00, so a candle completes, then (seconds, bid) after that."""
    steps = [(0, "2000.00"), (60, "2000.00"), *((60 + after, bid) for after, bid in later)]
    return checked(quote(START + timedelta(seconds=s), bid) for s, bid in steps)


def run(
    ticks: Iterable[ValidatedTick],
    proposer: Proposer,
    fill_model: FillModel | None = None,
    **options: Any,
) -> BacktestResult:
    return asyncio.run(
        run_backtest(ticks, proposer, setup(), fill_model=fill_model or FullFill(), **options)
    )


# Hand calculations. A buy is ordered at 2000.00 / 2000.30 with its stop at 1998.00 and target at
# 2003.30. The plan is 2.30 + 0.40 + 0.30 = 3.00, so 307 USD per lot, and 25 / 307 = 0.08 lots.


@pytest.mark.parametrize(
    ("last", "exit_reason", "gross", "slippage"),
    [
        # Bought at 2000.40; 8 ounces. Commission is 0.56.
        ((60, "2003.50"), "TAKE_PROFIT", "23.20", "0.80"),  # sold at exactly 2003.30
        ((60, "1997.90"), "STOP_LOSS", "-21.60", "2.40"),  # 1997.90 - 0.20
    ],
)
def test_broker_exits(last: tuple[int, str], exit_reason: str, gross: str, slippage: str) -> None:
    result = run(prices((1, "2000.00"), last), Scripted())
    (record,) = result.trades
    assert record.trade.quantity == D("0.08")
    assert (record.trade.gross_result, record.trade.commission) == (D(gross), D("0.56"))
    assert (record.exit_reason, record.slippage) == (exit_reason, D(slippage))
    assert record.planned_loss == D("24.56")
    assert result.final_equity == 10000 + D(gross) - D("0.56")


def test_idea_failed() -> None:
    ticks = prices((1, "2000.00"), (60, "2001.00"), (61, "2001.20"))
    result = run(ticks, Scripted(leave_at=ticks[3].tick.timestamp))
    (record,) = result.trades
    # Ordered at 2001.00 and sold one tick later at 2001.20 - 0.10.
    assert (record.exit_reason, record.trade.gross_result) == ("IDEA_FAILED", D("5.60"))


def test_holding_time_is_counted_from_the_fill() -> None:
    # The factory result allows five minutes.
    ticks = prices((1, "2000.00"), (300, "2000.50"), (301, "2000.60"), (302, "2000.70"))
    (record,) = run(ticks, Scripted()).trades
    assert record.exit_reason == "HOLDING_TIME"
    assert record.trade.closed_at == ticks[-1].tick.timestamp


def test_sell() -> None:
    result = run(prices((1, "2000.00"), (60, "1996.50")), Scripted(Side.SELL))
    (record,) = result.trades
    # Sold at 1999.90 and bought back at the target, 1997.00.
    assert (record.exit_reason, record.trade.gross_result) == ("TAKE_PROFIT", D("23.20"))


def test_drawdown_includes_the_open_position() -> None:
    result = run(
        prices((1, "2000.00"), (10, "2002.40"), (20, "1999.40"), (30, "2003.30")), Scripted()
    )
    # From +2.00 to -1.00 on 8 ounces, after 0.28 entry commission.
    assert result.maximum_drawdown == D("24.00")
    assert result.maximum_drawdown_rate == D("24.00") / D("10015.72")
    assert len(result.trades) == 1


def test_open_position_at_the_end_is_valued_but_is_no_trade() -> None:
    result = run(prices((1, "2000.00"), (10, "2001.00")), Scripted())
    assert (result.is_open_at_end, result.trades) == (True, ())
    assert result.final_equity == D("10000") + D("4.80") - D("0.28")


def test_entry_that_runs_away_is_not_filled() -> None:
    result = run(prices((1, "2000.21"), (10, "2000.00")), Scripted())
    assert (result.approvals, result.unfilled_entries, result.trades) == (1, 1, ())
    assert result.final_equity == 10000


def test_one_signal_becomes_one_order() -> None:
    """The proposer repeats its signal at 14:01:02, when the first order is already cancelled."""
    assert run(prices((1, "2000.50"), (2, "2000.50"), (3, "2000.50")), Scripted()).approvals == 1


def test_position_is_closed_before_the_market_closes() -> None:
    """New York closes at 22:00 UTC. Entries end at 21:45 and positions at 21:52:30."""
    close = datetime(2027, 1, 4, 22, tzinfo=UTC)
    moments = [close - timedelta(seconds=s) for s in (1080, 1020, 1019, 470, 451, 450, 449, 200)]
    ticks = checked(quote(moment, "2000.00") for moment in moments)
    proposer = Scripted()
    original = proposer.evaluate

    def patient(snapshot: MarketSnapshot) -> StrategyResult:
        result = original(snapshot)
        return make.strategy_result(
            signal=result.signal, maximum_holding_time=timedelta(minutes=30)
        )

    proposer.evaluate = patient  # type: ignore[method-assign]
    (record,) = run(ticks, proposer).trades
    assert record.exit_reason == "MARKET_CLOSING"
    assert record.trade.closed_at == close - timedelta(seconds=449)


def test_rest_of_an_entry_is_cancelled_when_the_feed_turns_bad() -> None:
    steps = [(0, "2000.00", "0.30"), (60, "2000.00", "0.30"), (61, "2000.00", "0.30")]
    steps += [(62, "1999.10", "1.20"), (63, "2000.00", "0.30"), (64, "2003.50", "0.30")]
    steps += [(65, "2003.50", "0.30"), (66, "2003.50", "0.30")]
    ticks = checked(quote(START + timedelta(seconds=s), bid, spread) for s, bid, spread in steps)
    (record,) = run(ticks, Scripted(), LimitedFill(D("0.03"))).trades
    # 0.03 lots at 14:01:01 and 14:01:02, but the last 0.02 of the 0.08 never filled.
    assert record.trade.quantity == D("0.06")


def test_refusals_are_counted_by_reason() -> None:
    ticks = checked(quote(START + timedelta(minutes=m), "2000.00", "1.10") for m in range(3))
    result = run(ticks, Scripted())
    assert (result.proposals, result.approvals) == (2, 0)
    assert result.refusals["SPREAD_TOO_WIDE"] == 2


def test_no_ticks_is_an_error() -> None:
    with pytest.raises(ValueError, match="at least one tick"):
        run([], Scripted())


# Larger runs


@pytest.mark.parametrize("fill_model", [FullFill(), LimitedFill(D("0.03"))], ids=["full", "part"])
def test_totals_agree_and_idle_updates_change_nothing(fill_model: FillModel) -> None:
    ticks = checked(market(3, hours=30))
    for strategy in all_strategies(D("0.01")):
        proposer = SingleStrategy(strategy, RuleBasedClassifier())
        result = run(ticks, proposer, fill_model)
        assert result == run(ticks, proposer, fill_model, updates_when_idle=True)
        assert result.kill_switch is None
        assert len(result.trades) > 5
        if not result.is_open_at_end:
            total = sum((item.trade.net_result for item in result.trades), D(10000))
            assert abs(total - result.final_equity) < D("1e-15")
        assert result.daily_equity[-1][1] == result.final_equity
        assert [str(day) for day, _ in result.daily_equity] == ["2027-01-04", "2027-01-05"]
        assert all(item.slippage >= 0 for item in result.trades)
        assert {item.strategy_id for item in result.trades} == {strategy.strategy_id}


def test_decision_engine_trades_only_where_the_strategy_fits() -> None:
    strategies, costs = all_strategies(D("0.01")), make.execution_costs()
    engine = DecisionEngine(
        strategies=strategies,
        classifier=RuleBasedClassifier(),
        estimator=AssumedAdvantage(largest_advantage=0.4),  # enough to trade now and then
        costs=costs,
        instrument=make.instrument(),
    )
    records = [
        record
        for seed in range(4)
        for record in run(checked(market(seed, hours=12)), engine).trades
    ]
    allowed = {item.strategy_id: item.regimes for item in strategies}
    assert len({record.strategy_id for record in records}) >= 3
    for record in records:
        assert record.regime in allowed[record.strategy_id]
        if record.regime is MarketRegime.TRENDING_UP:
            assert record.trade.side is Side.BUY
        if record.regime is MarketRegime.TRENDING_DOWN:
            assert record.trade.side is Side.SELL


def test_shared_pass_equals_separate_runs() -> None:
    ticks = checked(market(3, hours=30))
    classifier = RuleBasedClassifier()
    proposers: dict[str, Proposer] = {}
    strategies: dict[str, Strategy] = {}
    for item in all_strategies(D("0.01")):
        for stop, reward in ((1.0, 1.0), (1.5, 1.5), (3.0, 1.0)):
            name = f"{item.strategy_id} {stop} {reward}"
            variant = item.with_changes(stop_atr=stop, reward=reward)
            proposers[name] = SingleStrategy(variant, classifier)
            strategies[name] = item
    warm_up_until = ticks[len(ticks) // 4].tick.timestamp
    together = asyncio.run(
        run_backtests(ticks, proposers, setup(), warm_up_until=warm_up_until, strategies=strategies)
    )
    assert sum(len(result.trades) for result in together.values()) > 50
    for name, proposer in proposers.items():
        alone = run_backtest(
            ticks, proposer, setup(), updates_when_idle=True, warm_up_until=warm_up_until
        )
        assert together[name] == asyncio.run(alone), name


def test_repeating_proposer_reaches_the_loss_pause() -> None:
    proposer = Scripted()
    proposer.is_repeating = True
    steps = [(0, "2000.00")]
    for trade in range(5):
        base = 2000 - 3 * trade
        steps += [(60 * trade + s, str(base - d)) for s, d in ((60, 0), (61, 0), (90, 3))]
    ticks = checked(quote(START + timedelta(seconds=s), bid) for s, bid in steps)
    result = run(ticks, proposer)
    assert [item.exit_reason for item in result.trades] == ["STOP_LOSS"] * 3
    assert result.refusals["LOSS_PAUSE"] > 0
