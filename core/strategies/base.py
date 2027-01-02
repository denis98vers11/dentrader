"""What all strategies share: when they may speak, and how a setup becomes price levels.

A strategy only proposes. It keeps no state, so the same snapshot always gives the same result.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, replace
from datetime import timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from typing import ClassVar, Self

from core.domain.enums import MarketRegime, Side, SignalAction, Timeframe
from core.domain.errors import DomainValidationError
from core.domain.features import MarketSnapshot, TimeframeFeatures
from core.domain.signals import StrategyResult, TradingSignal
from core.domain.validation import require_finite_float, require_positive

TARGET_TOO_CLOSE = "TARGET_TOO_CLOSE"
NO_VALID_LEVELS = "NO_VALID_LEVELS"
DISTANCE_REASONS = frozenset({TARGET_TOO_CLOSE, NO_VALID_LEVELS})
"""Refusals that depend on stop and reward. All others depend only on the market."""


class NotWarmError(Exception):
    """An indicator does not have enough history yet."""


@dataclass(frozen=True, slots=True, kw_only=True)
class StrategyParameters:
    """Settings of every strategy. The defaults are untested starting points, not advice.

    The stop is stop_atr times the ATR, but at least minimum_stop away from the price at which the
    position would close. Without a target of its own, a strategy aims for reward times that
    distance from the entry price. A target closer than minimum_reward times the stop is refused.
    """

    maximum_spread: Decimal = Decimal("0.50")
    maximum_holding_time: timedelta = timedelta(minutes=10)
    signal_window: timedelta = timedelta(seconds=5)
    stop_atr: float = 1.5
    minimum_stop: Decimal = Decimal("1.50")
    reward: float = 1.5
    minimum_reward: float = 1.0

    def __post_init__(self) -> None:
        require_positive("maximum_spread", self.maximum_spread)
        require_positive("minimum_stop", self.minimum_stop)
        for name in ("maximum_holding_time", "signal_window"):
            if getattr(self, name) <= timedelta(0):
                raise DomainValidationError(f"{name} must be positive")
        for name in self.positive_floats():
            value = getattr(self, name)
            require_finite_float(name, value)
            if value <= 0:
                raise DomainValidationError(f"{name} must be positive, got {value}")
        if self.reward < self.minimum_reward:
            raise DomainValidationError("reward must be at least minimum_reward")

    def positive_floats(self) -> tuple[str, ...]:
        return ("stop_atr", "reward", "minimum_reward")


@dataclass(frozen=True, slots=True, kw_only=True)
class Setup:
    """A reason to trade in one direction. target is a price, or None for the usual reward."""

    score: float
    reason: str
    target: float | None = None


@dataclass(frozen=True, slots=True)
class View:
    """The market seen from one side, so that each rule is written once for buying.

    For a sell every comparison is mirrored: above becomes below, and a rise becomes a fall.
    """

    side: Side
    snapshot: MarketSnapshot
    now: TimeframeFeatures
    before: TimeframeFeatures

    @property
    def sign(self) -> int:
        return 1 if self.side is Side.BUY else -1

    def above(self, first: float, second: float) -> bool:
        """Whether first is beyond second in the direction of the trade."""
        return (first - second) * self.sign > 0

    def rsi(self, value: float | None) -> float:
        """RSI as a buyer would read it: 30 for a sell means 70."""
        value = known(value)
        return value if self.side is Side.BUY else 100 - value

    def near(self, lower: float | None, upper: float | None) -> float:
        """The band on the losing side of the trade: the lower one for a buy."""
        return known(lower if self.side is Side.BUY else upper)

    def far(self, lower: float | None, upper: float | None) -> float:
        """The band ahead of the trade: the upper one for a buy."""
        return known(upper if self.side is Side.BUY else lower)

    def trend_agrees(self) -> bool:
        """Whether the last 5-minute candle closed on the right side of its EMA 20."""
        wider = self.snapshot.features.for_timeframe(Timeframe.M5)
        if wider is None:
            raise NotWarmError
        return self.above(wider.close, known(wider.ema_20))


class Strategy(ABC):
    """One set of trading rules, judged at each completed candle of its timeframe."""

    strategy_id: ClassVar[str]
    regimes: ClassVar[frozenset[MarketRegime]]
    """The regimes in which the rules make sense. The Decision Engine enforces them."""
    timeframe: ClassVar[Timeframe] = Timeframe.M1

    def __init__(self, tick_size: Decimal, parameters: StrategyParameters | None = None) -> None:
        require_positive("tick_size", tick_size)
        self._common = parameters or StrategyParameters()
        self._tick_size = tick_size

    def with_changes(self, **changes: object) -> Self:
        """Return the same strategy with some parameters changed, such as stop_atr=2.0."""
        # replace checks the names, and the parameters check their values.
        parameters = replace(self._common, **changes)  # type: ignore[arg-type]
        return type(self)(self._tick_size, parameters)

    @property
    def signal_window(self) -> timedelta:
        """How long after a candle closes evaluate can still propose a trade."""
        return self._common.signal_window

    @abstractmethod
    def find_setup(self, view: View) -> Setup | None:
        """Return why to enter in the direction of the view, or None."""

    @abstractmethod
    def is_invalid(self, view: View) -> bool:
        """Whether the idea behind an open position in this direction has failed."""

    def evaluate(self, snapshot: MarketSnapshot) -> StrategyResult:
        """Propose a trade or say why not. Never creates an order."""
        features = snapshot.features
        if not features.is_usable:
            return self._no_trade(snapshot, "FEED_NOT_OK")
        now = features.for_timeframe(self.timeframe)
        before = features.previous_for(self.timeframe)
        if now is None or before is None:
            return self._no_trade(snapshot, "WARMING_UP")
        if features.timestamp - now.candle_close_time > self._common.signal_window:
            return self._no_trade(snapshot, "NO_NEW_CANDLE")
        if snapshot.quote.spread > self._common.maximum_spread:
            return self._no_trade(snapshot, "SPREAD_TOO_WIDE")
        try:
            setups = [
                (view, setup)
                for side in Side
                if (setup := self.find_setup(view := View(side, snapshot, now, before)))
                # Also proves that the early exit can be judged once the trade is open.
                and not self.is_invalid(view)
            ]
            if not setups:
                return self._no_trade(snapshot, "NO_SETUP")
            if len(setups) > 1:
                return self._no_trade(snapshot, "CONTRADICTORY_SETUPS")
            return self._trade(*setups[0])
        except NotWarmError:
            return self._no_trade(snapshot, "WARMING_UP")

    def should_exit(self, snapshot: MarketSnapshot, side: Side) -> bool:
        """Whether to close a position early. Without a usable answer, stop and time decide."""
        now = snapshot.features.for_timeframe(self.timeframe)
        before = snapshot.features.previous_for(self.timeframe)
        if not snapshot.features.is_usable or now is None or before is None:
            return False
        try:
            return self.is_invalid(View(side, snapshot, now, before))
        except NotWarmError:
            return False

    def _trade(self, view: View, setup: Setup) -> StrategyResult:
        quote, common = view.snapshot.quote, self._common
        is_buy = view.side is Side.BUY
        entry, leave = (quote.ask, quote.bid) if is_buy else (quote.bid, quote.ask)
        distance = max(Decimal(known(view.now.atr_14) * common.stop_atr), common.minimum_stop)
        if setup.target is None:
            target = entry + view.sign * distance * Decimal(common.reward)
        else:
            target = Decimal(setup.target)
        if (target - entry) * view.sign < distance * Decimal(common.minimum_reward):
            return self._no_trade(view.snapshot, TARGET_TOO_CLOSE)
        # The stop is rounded away from the price and the target towards it.
        rounding = ROUND_FLOOR if is_buy else ROUND_CEILING
        stop, target = (
            (price / self._tick_size).to_integral_value(rounding) * self._tick_size
            for price in (leave - view.sign * distance, target)
        )
        if min(stop, target) <= 0:
            return self._no_trade(view.snapshot, NO_VALID_LEVELS)
        return StrategyResult(
            signal=self._signal(
                view.snapshot,
                SignalAction(view.side.value),
                score=min(max(setup.score, 0.0), 1.0),
                stop_loss=stop,
                take_profit=target,
            ),
            reason_codes=(setup.reason,),
            maximum_holding_time=common.maximum_holding_time,
        )

    def _no_trade(self, snapshot: MarketSnapshot, reason: str) -> StrategyResult:
        return StrategyResult(
            signal=self._signal(snapshot, SignalAction.NO_TRADE),
            reason_codes=(reason,),
            maximum_holding_time=None,
        )

    def _signal(
        self,
        snapshot: MarketSnapshot,
        action: SignalAction,
        *,
        score: float = 0.0,
        stop_loss: Decimal | None = None,
        take_profit: Decimal | None = None,
    ) -> TradingSignal:
        """One candle gives one signal ID, so repeating it can never become a second order."""
        features = snapshot.features
        candle = features.for_timeframe(self.timeframe)
        moment = features.timestamp if candle is None else candle.candle_close_time
        return TradingSignal(
            signal_id=f"{self.strategy_id}:{moment.isoformat()}",
            tick_id=features.tick_id,
            symbol=features.symbol,
            timestamp=features.timestamp,
            action=action,
            strategy_id=self.strategy_id,
            confidence=score,
            stop_loss=stop_loss,
            take_profit=take_profit,
            model_version=None,
        )


def known(value: float | None) -> float:
    """Return the indicator, or stop the evaluation because it is not available yet."""
    if value is None:
        raise NotWarmError
    return value
