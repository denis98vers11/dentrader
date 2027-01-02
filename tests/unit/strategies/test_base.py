"""The rules every strategy inherits, shown with the simplest possible one."""

from datetime import timedelta
from decimal import Decimal as D
from typing import Any, ClassVar

import pytest

from core.domain.enums import FeedStatus, MarketRegime, Side, SignalAction
from core.domain.errors import DomainValidationError
from core.domain.features import MarketSnapshot
from core.domain.signals import StrategyResult
from core.strategies.base import Setup, Strategy, StrategyParameters, View
from tests import factories as make


class CloseMoved(Strategy):
    """Follows the last candle."""

    strategy_id: ClassVar[str] = "close-moved"
    regimes: ClassVar[frozenset[MarketRegime]] = frozenset({MarketRegime.RANGING})
    target: float | None = None

    def find_setup(self, view: View) -> Setup | None:
        if view.above(view.now.close, view.before.close):
            return Setup(score=3.0, reason="MOVED", target=self.target)
        return None

    def is_invalid(self, view: View) -> bool:
        return view.above(view.before.close, view.now.close)


def snapshot(
    close: float = 2001.0, atr: float | None = 2.0, ask: str = "2000.30", **features: Any
) -> MarketSnapshot:
    now = make.timeframe_features(close=close, atr_14=atr)
    before = make.timeframe_features(candle_close_time=make.NOW - timedelta(minutes=1))
    values = {"timeframes": (now,), "previous_timeframes": (before,), "spread": D(ask) - 2000}
    return MarketSnapshot(
        quote=make.tick(ask=D(ask)), features=make.market_features(**(values | features))
    )


def strategy(**parameters: Any) -> CloseMoved:
    return CloseMoved(D("0.01"), StrategyParameters(**parameters))


def levels(result: StrategyResult) -> tuple[SignalAction, D | None, D | None]:
    return result.signal.action, result.signal.stop_loss, result.signal.take_profit


def test_buy_levels() -> None:
    result = strategy().evaluate(snapshot())
    # 1.5 x ATR 2.00 is 3.00 below the bid; the target is 1.5 x 3.00 above the ask.
    assert levels(result) == (SignalAction.BUY, D("1997.00"), D("2004.80"))
    assert result.reason_codes == ("MOVED",)
    assert result.maximum_holding_time == timedelta(minutes=10)
    assert result.signal.confidence == 1.0  # limited


def test_sell_levels_are_mirrored() -> None:
    result = strategy().evaluate(snapshot(close=1999.0))
    assert levels(result) == (SignalAction.SELL, D("2003.30"), D("1995.50"))


def test_rounding_never_shortens_the_stop() -> None:
    buy = strategy().evaluate(snapshot(atr=2.0033))
    sell = strategy().evaluate(snapshot(close=1999.0, atr=2.0033))
    assert (buy.signal.stop_loss, buy.signal.take_profit) == (D("1996.99"), D("2004.80"))
    assert (sell.signal.stop_loss, sell.signal.take_profit) == (D("2003.31"), D("1995.50"))


def test_quiet_market_uses_the_minimum_stop() -> None:
    assert strategy().evaluate(snapshot(atr=0.1)).signal.stop_loss == D("1998.50")


@pytest.mark.parametrize(
    ("market", "reason"),
    [
        (snapshot(feed_status=FeedStatus.STALE), "FEED_NOT_OK"),
        (snapshot(timeframes=(), previous_timeframes=()), "WARMING_UP"),
        (snapshot(previous_timeframes=()), "WARMING_UP"),
        (snapshot(atr=None), "WARMING_UP"),
        (snapshot(timestamp=make.NOW + timedelta(seconds=5.1)), "NO_NEW_CANDLE"),
        (snapshot(ask="2000.51"), "SPREAD_TOO_WIDE"),
        (snapshot(close=2000.0), "NO_SETUP"),
    ],
)
def test_reasons_not_to_trade(market: MarketSnapshot, reason: str) -> None:
    result = strategy().evaluate(market)
    assert result.signal.action is SignalAction.NO_TRADE
    assert result.reason_codes == (reason,)


def test_limits_are_inclusive() -> None:
    for market in (snapshot(timestamp=make.NOW + timedelta(seconds=5)), snapshot(ask="2000.50")):
        assert strategy().evaluate(market).signal.action is SignalAction.BUY


@pytest.mark.parametrize(("target", "is_taken"), [(2003.31, True), (2003.29, False)])
def test_own_target_must_be_worth_the_risk(target: float, is_taken: bool) -> None:
    rules = strategy()
    rules.target = target
    result = rules.evaluate(snapshot())
    assert (result.signal.action is SignalAction.BUY) is is_taken
    assert result.reason_codes == (("MOVED",) if is_taken else ("TARGET_TOO_CLOSE",))


def test_contradictory_setups_are_refused() -> None:
    class Both(CloseMoved):
        def find_setup(self, view: View) -> Setup | None:
            return Setup(score=1.0, reason="ALWAYS")

        def is_invalid(self, view: View) -> bool:
            return False

    result = Both(D("0.01")).evaluate(snapshot())
    assert result.reason_codes == ("CONTRADICTORY_SETUPS",)


def test_setup_that_has_already_failed_is_not_traded() -> None:
    class Failed(CloseMoved):
        def is_invalid(self, view: View) -> bool:
            return True

    result = Failed(D("0.01")).evaluate(snapshot())
    assert result.reason_codes == ("NO_SETUP",)


def test_one_candle_gives_one_signal_id() -> None:
    first = strategy().evaluate(snapshot())
    later = strategy().evaluate(snapshot(timestamp=make.NOW + timedelta(seconds=2)))
    assert first.signal.signal_id == later.signal.signal_id


def test_early_exit() -> None:
    falling = snapshot(close=1999.0)
    assert strategy().should_exit(falling, Side.BUY)
    assert not strategy().should_exit(falling, Side.SELL)
    stale = snapshot(close=1999.0, feed_status=FeedStatus.STALE)
    assert not strategy().should_exit(stale, Side.BUY)
    assert not strategy().should_exit(snapshot(previous_timeframes=()), Side.BUY)


@pytest.mark.parametrize(
    "wrong",
    [
        {"maximum_spread": D(0)},
        {"minimum_stop": D(0)},
        {"maximum_holding_time": timedelta(0)},
        {"signal_window": timedelta(0)},
        {"stop_atr": 0.0},
        {"stop_atr": 1},
        {"reward": 0.5},
    ],
)
def test_parameters_are_checked(wrong: dict[str, Any]) -> None:
    with pytest.raises(DomainValidationError):
        StrategyParameters(**wrong)


def test_changed_parameters_leave_the_original_alone() -> None:
    original = strategy()
    wider = original.with_changes(stop_atr=2.0)
    assert wider.evaluate(snapshot()).signal.stop_loss == D("1996.00")
    assert original.evaluate(snapshot()).signal.stop_loss == D("1997.00")
    with pytest.raises(DomainValidationError):
        original.with_changes(stop_atr=0.0)
    with pytest.raises(TypeError):
        original.with_changes(unknown=1.0)
