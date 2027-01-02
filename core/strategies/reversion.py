"""Strategies that expect a return after an excess. Rules in words: docs/TRADING_SPEC.md."""

from dataclasses import dataclass
from decimal import Decimal
from typing import ClassVar

from core.domain.enums import MarketRegime
from core.domain.errors import DomainValidationError
from core.strategies.base import NotWarmError, Setup, Strategy, StrategyParameters, View, known

_QUIET = frozenset({MarketRegime.RANGING, MarketRegime.LOW_VOLATILITY})


@dataclass(frozen=True, slots=True, kw_only=True)
class VwapReversionParameters(StrategyParameters):
    """Distances from VWAP in ATR. Beyond largest_distance the day is taken to be trending."""

    smallest_distance: float = 2.0
    largest_distance: float = 5.0
    highest_rsi: float = 40.0

    def __post_init__(self) -> None:
        StrategyParameters.__post_init__(self)
        if self.smallest_distance >= self.largest_distance:
            raise DomainValidationError("smallest_distance must be below largest_distance")

    def positive_floats(self) -> tuple[str, ...]:
        own = ("smallest_distance", "largest_distance", "highest_rsi")
        return (*StrategyParameters.positive_floats(self), *own)


class VwapMeanReversion(Strategy):
    """Trades back to the session VWAP once a stretched price begins to turn."""

    strategy_id: ClassVar[str] = "vwap-mean-reversion"
    regimes: ClassVar[frozenset[MarketRegime]] = _QUIET

    def __init__(
        self, tick_size: Decimal, parameters: VwapReversionParameters | None = None
    ) -> None:
        self._own = parameters or VwapReversionParameters()
        super().__init__(self._own, tick_size)

    def find_setup(self, view: View) -> Setup | None:
        vwap, distance = _vwap(view), self._distance(view)
        is_stretched = self._own.smallest_distance <= distance <= self._own.largest_distance
        is_turning = view.above(view.now.close, view.before.close)
        # The RSI before the turn shows the excess; the turn itself already lifts it.
        was_weak = view.rsi(view.before.rsi_14) <= self._own.highest_rsi
        if not (is_stretched and is_turning and was_weak):
            return None
        return Setup(
            score=distance / self._own.largest_distance, reason="STRETCHED_FROM_VWAP", target=vwap
        )

    def is_invalid(self, view: View) -> bool:
        return self._distance(view) > self._own.largest_distance

    def _distance(self, view: View) -> float:
        """How many ATR the price is on the losing side of VWAP; infinite without movement."""
        atr, gap = known(view.now.atr_14), (_vwap(view) - view.now.close) * view.sign
        return gap / atr if atr > 0 else float("inf")


def _vwap(view: View) -> float:
    vwap = view.snapshot.features.session_vwap
    if vwap is None:
        raise NotWarmError
    return float(vwap)


class BollingerMeanReversion(Strategy):
    """Trades to the middle band after a candle closes back inside the bands."""

    strategy_id: ClassVar[str] = "bollinger-mean-reversion"
    regimes: ClassVar[frozenset[MarketRegime]] = _QUIET

    def __init__(self, tick_size: Decimal, parameters: StrategyParameters | None = None) -> None:
        super().__init__(parameters or StrategyParameters(), tick_size)

    def find_setup(self, view: View) -> Setup | None:
        now, before = view.now, view.before
        was_outside = view.above(
            view.near(before.bollinger_lower, before.bollinger_upper), before.close
        )
        is_inside = view.above(now.close, view.near(now.bollinger_lower, now.bollinger_upper))
        if not (was_outside and is_inside):
            return None
        return Setup(
            score=(50 - view.rsi(now.rsi_14)) / 30,
            reason="BACK_INSIDE_BANDS",
            target=known(now.bollinger_middle),
        )

    def is_invalid(self, view: View) -> bool:
        return view.above(
            view.near(view.now.bollinger_lower, view.now.bollinger_upper), view.now.close
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class RsiReversalParameters(StrategyParameters):
    """RSI levels for a buy. The idea has failed once RSI falls below failed_rsi."""

    oversold_rsi: float = 30.0
    failed_rsi: float = 25.0

    def __post_init__(self) -> None:
        StrategyParameters.__post_init__(self)
        if self.failed_rsi >= self.oversold_rsi:
            raise DomainValidationError("failed_rsi must be below oversold_rsi")

    def positive_floats(self) -> tuple[str, ...]:
        return (*StrategyParameters.positive_floats(self), "oversold_rsi", "failed_rsi")


class RsiReversal(Strategy):
    """Enters when RSI leaves an extreme and the candle closes in the new direction."""

    strategy_id: ClassVar[str] = "rsi-reversal"
    regimes: ClassVar[frozenset[MarketRegime]] = _QUIET

    def __init__(self, tick_size: Decimal, parameters: RsiReversalParameters | None = None) -> None:
        self._own = parameters or RsiReversalParameters()
        super().__init__(self._own, tick_size)

    def find_setup(self, view: View) -> Setup | None:
        before, now = view.rsi(view.before.rsi_14), view.rsi(view.now.rsi_14)
        if not before < self._own.oversold_rsi <= now:
            return None
        return Setup(score=(50 - before) / 50, reason="RSI_LEFT_EXTREME")

    def is_invalid(self, view: View) -> bool:
        return view.rsi(view.now.rsi_14) < self._own.failed_rsi
