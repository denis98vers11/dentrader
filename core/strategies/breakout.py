"""Strategies that follow a sudden move. Rules in words: docs/TRADING_SPEC.md."""

from dataclasses import dataclass
from decimal import Decimal
from typing import ClassVar

from core.domain.enums import MarketRegime
from core.strategies.base import Setup, Strategy, StrategyParameters, View, known


@dataclass(frozen=True, slots=True, kw_only=True)
class SqueezeBreakoutParameters(StrategyParameters):
    """widest_squeeze is the largest width of the Bollinger Bands, in ATR, that counts as quiet."""

    widest_squeeze: float = 3.5
    smallest_body: float = 0.6

    def positive_floats(self) -> tuple[str, ...]:
        return (*StrategyParameters.positive_floats(self), "widest_squeeze", "smallest_body")


class SqueezeBreakout(Strategy):
    """Follows a strong candle that leaves unusually narrow Bollinger Bands."""

    strategy_id: ClassVar[str] = "squeeze-breakout"
    regimes: ClassVar[frozenset[MarketRegime]] = frozenset(
        {MarketRegime.BREAKOUT, MarketRegime.LOW_VOLATILITY}
    )

    def __init__(
        self, tick_size: Decimal, parameters: SqueezeBreakoutParameters | None = None
    ) -> None:
        self._own = parameters or SqueezeBreakoutParameters()
        super().__init__(self._own, tick_size)

    def find_setup(self, view: View) -> Setup | None:
        now, before = view.now, view.before
        width = known(before.bollinger_upper) - known(before.bollinger_lower)
        was_quiet = width <= self._own.widest_squeeze * known(before.atr_14)
        # Compared with the bands before this candle, as the candle itself widens them.
        has_left = view.above(now.close, view.far(before.bollinger_lower, before.bollinger_upper))
        is_strong = now.body_ratio >= self._own.smallest_body
        if not (was_quiet and has_left and is_strong and view.above(now.close, before.close)):
            return None
        return Setup(score=now.body_ratio, reason="SQUEEZE_BROKEN")

    def is_invalid(self, view: View) -> bool:
        return view.above(known(view.now.bollinger_middle), view.now.close)


@dataclass(frozen=True, slots=True, kw_only=True)
class VolatilityExpansionParameters(StrategyParameters):
    """smallest_move is the change between two closes, in ATR as it was before the move."""

    smallest_move: float = 1.5
    smallest_body: float = 0.6

    def positive_floats(self) -> tuple[str, ...]:
        return (*StrategyParameters.positive_floats(self), "smallest_move", "smallest_body")


class AtrVolatilityExpansion(Strategy):
    """Follows one candle that moves much further than recent candles did."""

    strategy_id: ClassVar[str] = "atr-volatility-expansion"
    regimes: ClassVar[frozenset[MarketRegime]] = frozenset(
        {MarketRegime.BREAKOUT, MarketRegime.HIGH_VOLATILITY}
    )

    def __init__(
        self, tick_size: Decimal, parameters: VolatilityExpansionParameters | None = None
    ) -> None:
        self._own = parameters or VolatilityExpansionParameters()
        super().__init__(self._own, tick_size)

    def find_setup(self, view: View) -> Setup | None:
        usual = known(view.before.atr_14)
        move = (view.now.close - view.before.close) * view.sign
        is_strong = view.now.body_ratio >= self._own.smallest_body
        if usual <= 0 or move < self._own.smallest_move * usual or not is_strong:
            return None
        return Setup(score=move / (2 * self._own.smallest_move * usual), reason="RANGE_EXPANDED")

    def is_invalid(self, view: View) -> bool:
        return view.above(known(view.now.ema_9), view.now.close)


class DonchianBreakout(Strategy):
    """Follows a close beyond the highest high or lowest low of the 20 candles before it."""

    strategy_id: ClassVar[str] = "donchian-breakout"
    regimes: ClassVar[frozenset[MarketRegime]] = frozenset(
        {MarketRegime.BREAKOUT, MarketRegime.TRENDING_UP, MarketRegime.TRENDING_DOWN}
    )

    def __init__(self, tick_size: Decimal, parameters: StrategyParameters | None = None) -> None:
        super().__init__(parameters or StrategyParameters(), tick_size)

    def find_setup(self, view: View) -> Setup | None:
        now, before = view.now, view.before
        is_new = view.above(now.close, view.far(now.donchian_lower, now.donchian_upper))
        # Only the first close beyond the channel counts, not every candle of a run.
        was_outside = view.above(
            before.close, view.far(before.donchian_lower, before.donchian_upper)
        )
        if not is_new or was_outside or not view.trend_agrees():
            return None
        return Setup(score=now.body_ratio, reason="CHANNEL_BROKEN")

    def is_invalid(self, view: View) -> bool:
        middle = (known(view.now.donchian_lower) + known(view.now.donchian_upper)) / 2
        return view.above(middle, view.now.close)
