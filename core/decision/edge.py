"""Estimates what a proposed trade is worth after costs."""

from dataclasses import dataclass
from typing import Protocol

from core.domain.costs import ExecutionCosts
from core.domain.enums import MarketRegime, Side
from core.domain.errors import DomainValidationError
from core.domain.features import MarketSnapshot
from core.domain.instrument import InstrumentSpec
from core.domain.signals import StrategyResult
from core.domain.validation import require_finite_float


class SuccessEstimator(Protocol):
    """Estimates the chance that a trade reaches its target before its stop."""

    def chance(
        self, result: StrategyResult, snapshot: MarketSnapshot, regime: MarketRegime
    ) -> float: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class AssumedAdvantage:
    """A placeholder until a model has been validated. It is an assumption, not knowledge.

    Without any skill, the chance of reaching the target first is risk / (risk + reward). A perfect
    score is assumed to add largest_advantage to that, and a lower score its share of it.
    """

    largest_advantage: float = 0.20

    def __post_init__(self) -> None:
        require_finite_float("largest_advantage", self.largest_advantage)
        if not 0 <= self.largest_advantage <= 0.5:
            raise DomainValidationError("largest_advantage must be between 0 and 0.5")

    def chance(
        self, result: StrategyResult, snapshot: MarketSnapshot, regime: MarketRegime
    ) -> float:
        risk, reward = risk_and_reward(result, snapshot)
        neutral = risk / (risk + reward)
        return min(neutral + result.signal.confidence * self.largest_advantage, 1.0)


def risk_and_reward(result: StrategyResult, snapshot: MarketSnapshot) -> tuple[float, float]:
    """Return the distance to the stop and to the target, seen from where the trade would close."""
    signal, quote = result.signal, snapshot.quote
    if signal.stop_loss is None or signal.take_profit is None:
        raise ValueError("the proposal needs a stop-loss and a take-profit")
    leave, sign = (quote.bid, 1) if signal.action.side is Side.BUY else (quote.ask, -1)
    return float((leave - signal.stop_loss) * sign), float((signal.take_profit - leave) * sign)


def expected_edge(
    result: StrategyResult,
    snapshot: MarketSnapshot,
    *,
    chance: float,
    costs: ExecutionCosts,
    instrument: InstrumentSpec,
) -> float:
    """Return the average result per ounce, in price units, after all costs."""
    risk, reward = risk_and_reward(result, snapshot)
    fixed = snapshot.quote.spread + costs.market_slippage
    fixed += costs.commission_per_lot / instrument.contract_size
    loss = risk + float(costs.stop_slippage)
    return chance * reward - (1 - chance) * loss - float(fixed)
