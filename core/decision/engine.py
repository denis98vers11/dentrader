"""Chooses at most one trade from the proposals of all strategies. Rules: docs/TRADING_SPEC.md."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta

from core.decision.edge import SuccessEstimator, expected_edge
from core.domain.costs import ExecutionCosts
from core.domain.enums import MarketRegime, Side, SignalAction
from core.domain.features import MarketSnapshot
from core.domain.instrument import InstrumentSpec
from core.domain.signals import StrategyResult, TradingSignal
from core.regime.classifier import RegimeClassifier
from core.strategies.base import Strategy

_AGAINST = {MarketRegime.TRENDING_UP: Side.SELL, MarketRegime.TRENDING_DOWN: Side.BUY}


class DecisionEngine:
    """Proposes a trade only if the regime fits and the estimated edge is positive after costs.

    The result is the chosen strategy's own, with the regime and the edge added. The Risk Engine
    still decides whether it may become an order.
    """

    def __init__(
        self,
        *,
        strategies: Sequence[Strategy],
        classifier: RegimeClassifier,
        estimator: SuccessEstimator,
        costs: ExecutionCosts,
        instrument: InstrumentSpec,
        smallest_edge: float = 0.0,
    ) -> None:
        self._strategies = {item.strategy_id: item for item in strategies}
        if not strategies or len(self._strategies) != len(strategies):
            raise ValueError("the strategies must be given once each")
        self._classifier = classifier
        self._estimator = estimator
        self._costs = costs
        self._instrument = instrument
        self._smallest_edge = smallest_edge

    @property
    def signal_window(self) -> timedelta:
        return max(item.signal_window for item in self._strategies.values())

    def evaluate(self, snapshot: MarketSnapshot) -> StrategyResult:
        regime = self._classifier.classify(snapshot.features).regime
        if regime is MarketRegime.UNKNOWN:
            return _no_trade(snapshot, regime, "REGIME_UNKNOWN")
        found: list[StrategyResult] = []
        reasons: list[str] = []
        for strategy in self._strategies.values():
            if regime not in strategy.regimes:
                continue
            result = strategy.evaluate(snapshot)
            side = result.signal.action.side
            if side is None:
                continue
            if _AGAINST.get(regime) is side:
                reasons.append(f"{strategy.strategy_id}:AGAINST_TREND")
                continue
            edge = expected_edge(
                result,
                snapshot,
                chance=self._estimator.chance(result, snapshot, regime),
                costs=self._costs,
                instrument=self._instrument,
            )
            if edge <= self._smallest_edge:
                reasons.append(f"{strategy.strategy_id}:NO_EDGE")
                continue
            found.append(replace(result, regime=regime, expected_edge=edge))
        if not found:
            return _no_trade(snapshot, regime, *(reasons or ["NO_SETUP"]))
        if len({item.signal.action for item in found}) > 1:
            return _no_trade(snapshot, regime, "STRATEGIES_DISAGREE")
        # The first one wins a tie, so the same input always gives the same choice.
        return max(found, key=lambda item: item.expected_edge or 0.0)

    def should_exit(self, snapshot: MarketSnapshot, side: Side, strategy_id: str) -> bool:
        """Only the strategy that opened the position can judge whether its idea has failed."""
        return self._strategies[strategy_id].should_exit(snapshot, side)


class SingleStrategy:
    """Passes on one strategy unfiltered, for comparing strategies. The regime is only noted."""

    def __init__(self, strategy: Strategy, classifier: RegimeClassifier) -> None:
        self._strategy = strategy
        self._classifier = classifier

    @property
    def signal_window(self) -> timedelta:
        return self._strategy.signal_window

    def evaluate(self, snapshot: MarketSnapshot) -> StrategyResult:
        result = self._strategy.evaluate(snapshot)
        if result.signal.action is SignalAction.NO_TRADE:
            return result
        return replace(result, regime=self._classifier.classify(snapshot.features).regime)

    def should_exit(self, snapshot: MarketSnapshot, side: Side, strategy_id: str) -> bool:
        return self._strategy.should_exit(snapshot, side)


def _no_trade(snapshot: MarketSnapshot, regime: MarketRegime, *reasons: str) -> StrategyResult:
    features = snapshot.features
    return StrategyResult(
        signal=TradingSignal(
            signal_id=f"decision:{features.tick_id}",
            tick_id=features.tick_id,
            symbol=features.symbol,
            timestamp=features.timestamp,
            action=SignalAction.NO_TRADE,
            strategy_id="decision",
            confidence=0.0,
            stop_loss=None,
            take_profit=None,
            model_version=None,
        ),
        reason_codes=reasons,
        maximum_holding_time=None,
        regime=regime,
    )
