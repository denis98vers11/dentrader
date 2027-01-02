"""Strategies that follow a trend. Rules in words: docs/TRADING_SPEC.md."""

from dataclasses import dataclass
from decimal import Decimal
from typing import ClassVar

from core.domain.enums import MarketRegime
from core.strategies.base import Setup, Strategy, StrategyParameters, View, known

_TRENDS = frozenset({MarketRegime.TRENDING_UP, MarketRegime.TRENDING_DOWN})


@dataclass(frozen=True, slots=True, kw_only=True)
class EmaMomentumParameters(StrategyParameters):
    """RSI limits as a buyer reads them: momentum must exist, but not be exhausted."""

    lowest_rsi: float = 50.0
    highest_rsi: float = 70.0

    def positive_floats(self) -> tuple[str, ...]:
        return (*StrategyParameters.positive_floats(self), "lowest_rsi", "highest_rsi")


class EmaMomentum(Strategy):
    """Enters when EMA 9 crosses EMA 20 and momentum and the wider trend agree."""

    strategy_id: ClassVar[str] = "ema-momentum"
    regimes: ClassVar[frozenset[MarketRegime]] = _TRENDS

    def __init__(self, tick_size: Decimal, parameters: EmaMomentumParameters | None = None) -> None:
        self._own = parameters or EmaMomentumParameters()
        super().__init__(tick_size, self._own)

    def find_setup(self, view: View) -> Setup | None:
        now, before = view.now, view.before
        fast, slow = known(now.ema_9), known(now.ema_20)
        has_crossed = view.above(fast, slow) and not view.above(
            known(before.ema_9), known(before.ema_20)
        )
        rsi = view.rsi(now.rsi_14)
        is_strong = self._own.lowest_rsi <= rsi <= self._own.highest_rsi
        has_momentum = view.above(known(now.macd_histogram), 0.0)
        if not (has_crossed and is_strong and has_momentum and view.trend_agrees()):
            return None
        return Setup(score=(rsi - 50) / 20, reason="EMA_CROSS")

    def is_invalid(self, view: View) -> bool:
        return view.above(known(view.now.ema_20), known(view.now.ema_9))


@dataclass(frozen=True, slots=True, kw_only=True)
class EmaPullbackParameters(StrategyParameters):
    """smallest_body is the share of the candle's range that its body must cover."""

    smallest_body: float = 0.5

    def positive_floats(self) -> tuple[str, ...]:
        return (*StrategyParameters.positive_floats(self), "smallest_body")


class EmaPullback(Strategy):
    """Joins an existing trend when a pullback to EMA 9 ends with a strong candle."""

    strategy_id: ClassVar[str] = "ema-pullback"
    regimes: ClassVar[frozenset[MarketRegime]] = _TRENDS

    def __init__(self, tick_size: Decimal, parameters: EmaPullbackParameters | None = None) -> None:
        self._own = parameters or EmaPullbackParameters()
        super().__init__(tick_size, self._own)

    def find_setup(self, view: View) -> Setup | None:
        now, before = view.now, view.before
        fast, middle, slow = known(now.ema_9), known(now.ema_20), known(now.ema_50)
        is_trend = view.above(fast, middle) and view.above(middle, slow)
        was_pullback = not view.above(before.close, known(before.ema_9))
        has_resumed = view.above(now.close, fast) and view.above(now.close, before.close)
        is_strong = now.body_ratio >= self._own.smallest_body
        if not (is_trend and was_pullback and has_resumed and is_strong and view.trend_agrees()):
            return None
        return Setup(score=now.body_ratio, reason="PULLBACK_ENDED")

    def is_invalid(self, view: View) -> bool:
        return view.above(known(view.now.ema_50), view.now.close)
