"""Each strategy gets one ideal buy. Changing any single condition must remove the signal.

Every case is also mirrored around 2000, which must give the same sell.
"""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
from typing import Any, NamedTuple

import pytest

from core.domain.enums import Side, SignalAction, Timeframe
from core.domain.errors import DomainValidationError
from core.domain.features import MarketSnapshot, TimeframeFeatures
from core.strategies.base import Strategy, StrategyParameters
from core.strategies.breakout import AtrVolatilityExpansion, DonchianBreakout, SqueezeBreakout
from core.strategies.catalogue import all_strategies
from core.strategies.reversion import (
    BollingerMeanReversion,
    RsiReversal,
    RsiReversalParameters,
    VwapMeanReversion,
    VwapReversionParameters,
)
from core.strategies.trend import EmaMomentum, EmaPullback
from tests import factories as make

TICK = D("0.01")
Values = dict[str, float | None]


class Case(NamedTuple):
    strategy: Strategy
    now: Values
    before: Values
    wider: Values
    vwap: str | None
    broken: list[tuple[str, Values]]
    """Which candle to change, and how, so that there is no setup."""
    failed: Values
    """Current values that end an open buy early."""


CASES = [
    Case(
        EmaMomentum(TICK),
        {"ema_9": 2000.5, "ema_20": 2000.4, "rsi_14": 60.0, "atr_14": 1.0, **{"macd": 0.1}},
        {"ema_9": 2000.3, "ema_20": 2000.4},
        {"close": 2001.0, "ema_20": 2000.0},
        None,
        [
            ("now", {"ema_9": 2000.4}),
            ("before", {"ema_9": 2000.41}),
            ("now", {"rsi_14": 49.9}),
            ("now", {"rsi_14": 70.1}),
            ("now", {"macd": 0.0}),
            ("wider", {"close": 1999.9}),
        ],
        {"ema_9": 2000.3},
    ),
    Case(
        EmaPullback(TICK),
        {
            "close": 2002.0,
            "ema_9": 2001.5,
            "ema_20": 2001.0,
            "ema_50": 2000.0,
            "body_ratio": 0.5,
            "atr_14": 1.0,
        },
        {"close": 2001.3, "ema_9": 2001.4},
        {"close": 2001.0, "ema_20": 2000.0},
        None,
        [
            ("now", {"ema_9": 2001.0}),
            ("now", {"ema_50": 2001.0}),
            ("before", {"close": 2001.41}),
            ("now", {"close": 2001.5}),
            ("now", {"body_ratio": 0.49}),
            ("wider", {"close": 1999.9}),
        ],
        {"close": 1999.9},
    ),
    Case(
        VwapMeanReversion(TICK),
        {"close": 1995.0, "atr_14": 1.0},
        {"close": 1994.5, "rsi_14": 40.0},
        {},
        "1999.00",
        [
            ("now", {"close": 1997.1}),
            ("now", {"atr_14": 0.7}),
            ("now", {"close": 1994.5}),
            ("before", {"rsi_14": 40.1}),
        ],
        {"close": 1993.9},
    ),
    Case(
        BollingerMeanReversion(TICK),
        {
            "close": 1996.5,
            "rsi_14": 35.0,
            "atr_14": 1.0,
            "bollinger_lower": 1996.0,
            "bollinger_middle": 2003.0,
            "bollinger_upper": 2010.0,
        },
        {
            "close": 1995.9,
            "bollinger_lower": 1996.0,
            "bollinger_middle": 2003.0,
            "bollinger_upper": 2010.0,
        },
        {},
        None,
        [("now", {"close": 1996.0}), ("before", {"close": 1996.0})],
        {"close": 1995.9},
    ),
    Case(
        RsiReversal(TICK),
        {"rsi_14": 30.0, "atr_14": 1.0},
        {"rsi_14": 29.9},
        {},
        None,
        [("now", {"rsi_14": 29.95}), ("before", {"rsi_14": 30.0})],
        {"rsi_14": 24.9},
    ),
    Case(
        SqueezeBreakout(TICK),
        {
            "close": 2002.0,
            "body_ratio": 0.6,
            "atr_14": 1.2,
            "bollinger_lower": 1998.0,
            "bollinger_middle": 2000.0,
            "bollinger_upper": 2002.0,
        },
        {
            "close": 2001.0,
            "atr_14": 1.0,
            "bollinger_lower": 1998.25,
            "bollinger_middle": 2000.0,
            "bollinger_upper": 2001.75,
        },
        {},
        None,
        [
            ("before", {"atr_14": 0.99}),
            ("now", {"close": 2001.75}),
            ("now", {"body_ratio": 0.59}),
            ("before", {"close": 2002.0}),
        ],
        {"close": 1999.9},
    ),
    Case(
        AtrVolatilityExpansion(TICK),
        {"close": 2001.5, "body_ratio": 0.6, "atr_14": 1.2, "ema_9": 2000.5},
        {"close": 2000.0, "atr_14": 1.0},
        {},
        None,
        [
            ("now", {"close": 2001.49}),
            ("now", {"body_ratio": 0.59}),
            ("before", {"atr_14": 0.0}),
        ],
        {"close": 2000.4},
    ),
    Case(
        DonchianBreakout(TICK),
        {"close": 2003.0, "atr_14": 1.0, "donchian_lower": 1998.0, "donchian_upper": 2002.0},
        {"close": 2001.0, "donchian_lower": 1998.0, "donchian_upper": 2002.0},
        {"close": 2001.0, "ema_20": 2000.0},
        None,
        [
            ("now", {"close": 2002.0}),
            ("before", {"close": 2002.1}),
            ("wider", {"close": 1999.9}),
        ],
        {"close": 1999.9},
    ),
]


def features(values: Values, side: Side, **fixed: Any) -> TimeframeFeatures:
    """Build one candle's features, mirrored around 2000 for a sell."""
    values = {"close": 2000.0, "body_ratio": 0.5} | values
    if "macd" in values:
        histogram = values.pop("macd")
        values |= {"macd_line": 0.0, "macd_signal": 0.0, "macd_histogram": histogram}
    if side is Side.SELL:
        mirrored: Values = {}
        for name, value in values.items():
            new = name
            for a, b in (("lower", "upper"), ("upper", "lower")):
                if name.endswith(a):
                    new = name.removesuffix(a) + b
            if value is None or name in ("body_ratio", "atr_14"):
                mirrored[new] = value
            elif name == "rsi_14":
                mirrored[new] = 100 - value
            elif name.startswith("macd"):
                mirrored[new] = -value
            else:
                mirrored[new] = 4000 - value
        values = mirrored
    return make.timeframe_features(upper_wick_ratio=0.0, lower_wick_ratio=0.0, **values, **fixed)


def market(case: Case, side: Side) -> MarketSnapshot:
    """The quote is placed so that both directions see the same distances."""
    bid = D(str(case.now.get("close", 2000.0))) - D("0.15")
    vwap = None if case.vwap is None else D(case.vwap)
    if side is Side.SELL:
        bid = 4000 - bid - D("0.30")
        vwap = None if vwap is None else 4000 - vwap
    minute = timedelta(minutes=1)
    timeframes = [features(case.now, side)]
    if case.wider:
        timeframes.append(features(case.wider, side, timeframe=Timeframe.M5))
    return MarketSnapshot(
        quote=make.tick(bid=bid, ask=bid + D("0.30")),
        features=make.market_features(
            session_vwap=vwap,
            timeframes=tuple(timeframes),
            previous_timeframes=(features(case.before, side, candle_close_time=make.NOW - minute),),
        ),
    )


by_name = pytest.mark.parametrize("case", CASES, ids=lambda case: case.strategy.strategy_id)
both = pytest.mark.parametrize("side", list(Side))


def test_every_strategy_has_a_case() -> None:
    names = [item.strategy_id for item in all_strategies(TICK)]
    assert len(set(names)) == 8
    assert sorted(names) == sorted(case.strategy.strategy_id for case in CASES)


@by_name
@both
def test_ideal_setup_is_proposed(case: Case, side: Side) -> None:
    snapshot = market(case, side)
    result = case.strategy.evaluate(snapshot)
    signal, quote = result.signal, snapshot.quote
    assert signal.action is SignalAction(side.value), result.reason_codes
    assert 0 < signal.confidence <= 1
    assert signal.stop_loss is not None
    assert signal.take_profit is not None
    is_buy = side is Side.BUY
    entry, leave = (quote.ask, quote.bid) if is_buy else (quote.bid, quote.ask)
    sign = 1 if is_buy else -1
    risk, reward = (leave - signal.stop_loss) * sign, (signal.take_profit - entry) * sign
    assert risk >= D("1.50")
    assert reward >= risk - D("0.02")
    assert not case.strategy.should_exit(snapshot, side)


@by_name
def test_sell_mirrors_the_buy(case: Case) -> None:
    buy, sell = (case.strategy.evaluate(market(case, side)) for side in Side)
    assert buy.reason_codes == sell.reason_codes
    assert buy.signal.confidence == pytest.approx(sell.signal.confidence)
    assert buy.signal.stop_loss is not None
    assert sell.signal.stop_loss is not None
    assert buy.signal.stop_loss + sell.signal.stop_loss == 4000
    assert buy.signal.take_profit is not None
    assert sell.signal.take_profit is not None
    assert abs(buy.signal.take_profit + sell.signal.take_profit - 4000) <= D("0.01")


@pytest.mark.parametrize(
    ("case", "candle", "change"),
    [(case, *change) for case in CASES for change in case.broken],
    ids=lambda item: item.strategy.strategy_id if isinstance(item, Case) else str(item),
)
@both
def test_every_condition_is_needed(case: Case, candle: str, change: Values, side: Side) -> None:
    changed = case._replace(**{candle: getattr(case, candle) | change})
    assert case.strategy.evaluate(market(changed, side)).reason_codes == ("NO_SETUP",)


@by_name
@both
def test_failed_idea_ends_the_trade(case: Case, side: Side) -> None:
    failed = market(case._replace(now=case.now | case.failed), side)
    assert case.strategy.should_exit(failed, side)
    assert not case.strategy.should_exit(failed, side.opposite)


@by_name
def test_missing_history_never_gives_a_trade(case: Case) -> None:
    complete = market(case, Side.BUY)
    for name in case.now.keys() - {"close", "body_ratio", "macd"}:
        if name.startswith(("bollinger", "donchian")):
            names = [n for n in case.now if n.split("_")[0] == name.split("_")[0]]
        else:
            names = [name]
        changes: dict[str, Any] = dict.fromkeys(names, None)
        now = replace(complete.features.timeframes[0], **changes)
        features = replace(complete.features, timeframes=(now, *complete.features.timeframes[1:]))
        result = case.strategy.evaluate(replace(complete, features=features))
        assert result.signal.action is SignalAction.NO_TRADE, name


def test_missing_vwap_or_wider_candle_is_a_warm_up() -> None:
    vwap = next(case for case in CASES if case.vwap is not None)
    result = vwap.strategy.evaluate(market(vwap._replace(vwap=None), Side.BUY))
    assert result.reason_codes == ("WARMING_UP",)
    for case in CASES:
        if case.wider:
            result = case.strategy.evaluate(market(case._replace(wider={}), Side.BUY))
            assert result.reason_codes == ("WARMING_UP",)


def test_market_without_any_movement_gives_no_trade() -> None:
    flat = {"atr_14": 0.0, "rsi_14": 50.0, "ema_9": 2000.0, "ema_20": 2000.0, "ema_50": 2000.0}
    bands = ("bollinger_lower", "bollinger_middle", "bollinger_upper")
    channel = ("donchian_lower", "donchian_upper")
    values: Values = {**flat, **dict.fromkeys((*bands, *channel), 2000.0), "macd": 0.0}
    for case in CASES:
        still = Case(case.strategy, values, values, values, "2000.00", [], {})
        assert case.strategy.evaluate(market(still, Side.BUY)).reason_codes == ("NO_SETUP",)


@pytest.mark.parametrize(
    ("parameters", "wrong"),
    [
        (VwapReversionParameters, {"smallest_distance": 5.0}),
        (VwapReversionParameters, {"highest_rsi": 0.0}),
        (RsiReversalParameters, {"failed_rsi": 30.0}),
    ],
)
def test_own_parameters_are_checked(
    parameters: type[StrategyParameters], wrong: dict[str, Any]
) -> None:
    with pytest.raises(DomainValidationError):
        parameters(**wrong)
