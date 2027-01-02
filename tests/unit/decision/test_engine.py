from datetime import timedelta
from decimal import Decimal as D
from typing import ClassVar

import pytest

from core.decision.edge import AssumedAdvantage, expected_edge
from core.decision.engine import DecisionEngine, SingleStrategy
from core.domain.enums import MarketRegime, Side, SignalAction
from core.domain.errors import DomainValidationError
from core.domain.features import MarketFeatures, MarketSnapshot
from core.domain.signals import StrategyResult
from core.regime.classifier import RegimeAssessment
from core.strategies.base import Setup, Strategy, StrategyParameters, View
from tests import factories as make

UP, RANGING = MarketRegime.TRENDING_UP, MarketRegime.RANGING


class Fixed(Strategy):
    """Always proposes the same trade."""

    strategy_id: ClassVar[str] = "fixed"
    regimes: ClassVar[frozenset[MarketRegime]] = frozenset({RANGING, UP})

    def __init__(self, name: str, side: Side | None, score: float = 1.0) -> None:
        super().__init__(StrategyParameters(), D("0.01"))
        self.strategy_id = name  # type: ignore[misc]
        self.side, self.score = side, score
        self.has_failed = False

    def find_setup(self, view: View) -> Setup | None:
        return Setup(score=self.score, reason="FIXED") if view.side is self.side else None

    def is_invalid(self, view: View) -> bool:
        return self.has_failed


class Regime:
    def __init__(self, regime: MarketRegime) -> None:
        self.regime = regime

    def classify(self, features: MarketFeatures) -> RegimeAssessment:
        return RegimeAssessment(regime=self.regime, confidence=0.5)


def snapshot() -> MarketSnapshot:
    minute = timedelta(minutes=1)
    return MarketSnapshot(
        quote=make.tick(),
        features=make.market_features(
            timeframes=(make.timeframe_features(atr_14=2.0),),
            previous_timeframes=(make.timeframe_features(candle_close_time=make.NOW - minute),),
        ),
    )


def engine(
    *strategies: Strategy, regime: MarketRegime = RANGING, smallest_edge: float = 0.0
) -> DecisionEngine:
    return DecisionEngine(
        strategies=strategies,
        classifier=Regime(regime),
        estimator=AssumedAdvantage(),
        costs=make.execution_costs(),
        instrument=make.instrument(),
        smallest_edge=smallest_edge,
    )


def decide(*strategies: Strategy, regime: MarketRegime = RANGING) -> StrategyResult:
    return engine(*strategies, regime=regime).evaluate(snapshot())


def test_edge_by_hand() -> None:
    result = decide(Fixed("a", Side.BUY))
    # Stop 3.00 below the bid and target 4.80 above it, so 3 / 7.8 without skill, plus 0.20.
    chance = 3 / 7.8 + 0.20
    # Spread 0.30, slippage 0.10 and commission 0.07; a stop slips by 0.20 more.
    edge = chance * 4.80 - (1 - chance) * 3.20 - 0.47
    assert result.expected_edge == pytest.approx(edge)
    assert (result.signal.action, result.regime) == (SignalAction.BUY, RANGING)
    assert result.reason_codes == ("FIXED",)


@pytest.mark.parametrize("side", list(Side))
def test_without_skill_only_the_costs_remain(side: Side) -> None:
    proposal = Fixed("a", side).evaluate(snapshot())
    chance = AssumedAdvantage(largest_advantage=0.0).chance(proposal, snapshot(), RANGING)
    costs = make.no_costs()
    edge = expected_edge(
        proposal, snapshot(), chance=chance, costs=costs, instrument=make.instrument()
    )
    assert edge == pytest.approx(-0.30)  # the spread


def test_best_edge_wins_and_the_first_wins_a_tie() -> None:
    weak, strong, same = Fixed("weak", Side.BUY, 0.8), Fixed("s", Side.BUY), Fixed("t", Side.BUY)
    assert decide(weak, strong, same).signal.strategy_id == "s"
    assert decide(same, weak, strong).signal.strategy_id == "t"


@pytest.mark.parametrize(
    ("result", "reason"),
    [
        (decide(Fixed("a", Side.BUY), regime=MarketRegime.UNKNOWN), "REGIME_UNKNOWN"),
        (decide(Fixed("a", Side.BUY), regime=MarketRegime.BREAKOUT), "NO_SETUP"),
        (decide(Fixed("a", None)), "NO_SETUP"),
        (decide(Fixed("a", Side.BUY, 0.1)), "a:NO_EDGE"),
        (decide(Fixed("a", Side.SELL), regime=UP), "a:AGAINST_TREND"),
        (
            decide(Fixed("a", Side.BUY), regime=MarketRegime.TRENDING_DOWN),
            "NO_SETUP",  # not a regime of this strategy
        ),
        (decide(Fixed("a", Side.BUY), Fixed("b", Side.SELL)), "STRATEGIES_DISAGREE"),
    ],
)
def test_reasons_not_to_trade(result: StrategyResult, reason: str) -> None:
    assert result.signal.action is SignalAction.NO_TRADE
    assert result.reason_codes == (reason,)
    assert result.regime is not None


def test_trade_with_the_trend_is_allowed() -> None:
    assert decide(Fixed("a", Side.BUY), regime=UP).signal.action is SignalAction.BUY


def test_smallest_edge_is_exclusive() -> None:
    edge = decide(Fixed("a", Side.BUY)).expected_edge
    assert edge is not None
    limited = engine(Fixed("a", Side.BUY), smallest_edge=edge).evaluate(snapshot())
    assert limited.reason_codes == ("a:NO_EDGE",)


def test_only_the_opening_strategy_judges_the_exit() -> None:
    calm, failed = Fixed("calm", Side.BUY), Fixed("failed", Side.BUY)
    failed.has_failed = True
    both = engine(calm, failed)
    assert not both.should_exit(snapshot(), Side.BUY, "calm")
    assert both.should_exit(snapshot(), Side.BUY, "failed")


def test_single_strategy_is_not_filtered() -> None:
    single = SingleStrategy(Fixed("a", Side.SELL, 0.0), Regime(UP))
    result = single.evaluate(snapshot())
    assert (result.signal.action, result.regime) == (SignalAction.SELL, UP)
    assert result.expected_edge is None


def test_invalid_arguments() -> None:
    with pytest.raises(ValueError, match="once each"):
        engine()
    with pytest.raises(ValueError, match="once each"):
        engine(Fixed("a", None), Fixed("a", None))
    with pytest.raises(DomainValidationError):
        AssumedAdvantage(largest_advantage=0.6)
