from datetime import timedelta
from decimal import Decimal as D
from typing import Any

import pytest

from core.domain.enums import Side, SignalAction
from core.domain.errors import DomainValidationError
from tests import factories as make


def test_actions_map_to_sides() -> None:
    assert SignalAction.BUY.side is Side.BUY
    assert SignalAction.SELL.side is Side.SELL
    assert SignalAction.NO_TRADE.side is None
    assert Side.BUY.opposite is Side.SELL
    assert Side.SELL.opposite is Side.BUY


@pytest.mark.parametrize("confidence", [-0.01, 1.01, float("nan"), float("inf"), True, "0.5"])
def test_invalid_confidence_is_rejected(confidence: object) -> None:
    with pytest.raises(DomainValidationError, match="confidence"):
        make.signal(confidence=confidence)


@pytest.mark.parametrize("confidence", [0.0, 1.0])
def test_confidence_bounds_are_inclusive(confidence: float) -> None:
    assert make.signal(confidence=confidence).confidence == confidence


def test_exit_levels_must_suit_the_side() -> None:
    low, high = D("1990"), D("2010")
    make.signal(action=SignalAction.SELL, stop_loss=high, take_profit=low)
    for action, stop, target in [
        (SignalAction.BUY, high, low),
        (SignalAction.SELL, low, high),
        (SignalAction.BUY, low, low),
    ]:
        with pytest.raises(DomainValidationError, match="reversed"):
            make.signal(action=action, stop_loss=stop, take_profit=target)


def test_no_trade_is_a_complete_result_without_trade_details() -> None:
    result = make.strategy_result(signal=make.no_trade_signal(), maximum_holding_time=None)
    assert result.signal.action is SignalAction.NO_TRADE

    with pytest.raises(DomainValidationError, match="exit levels"):
        make.signal(action=SignalAction.NO_TRADE)
    with pytest.raises(DomainValidationError, match="holding time"):
        make.strategy_result(signal=make.no_trade_signal())


@pytest.mark.parametrize(
    "bad",
    [
        {"maximum_holding_time": None},
        {"maximum_holding_time": timedelta(0)},
        {"reason_codes": ()},
        {"reason_codes": ("",)},
        {"reason_codes": ["TEST"]},
        {"signal": None},
    ],
)
def test_incomplete_strategy_results_are_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(DomainValidationError):
        make.strategy_result(**bad)


def test_rejection_approves_nothing() -> None:
    make.risk_decision(approved=False, approved_quantity=D(0), maximum_loss=D(0), stop_loss=None)
    with pytest.raises(DomainValidationError, match="approve nothing"):
        make.risk_decision(approved=False)


@pytest.mark.parametrize(
    "bad",
    [
        {"approved_quantity": D(0)},
        {"maximum_loss": D(0)},
        {"maximum_loss": D(-1)},
        {"stop_loss": None},
        {"approved": 1},
    ],
)
def test_incomplete_approvals_are_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(DomainValidationError):
        make.risk_decision(**bad)


def test_reduce_only_approval_needs_no_stop() -> None:
    decision = make.risk_decision(reduce_only=True, stop_loss=None, maximum_loss=D(0))
    assert decision.reduce_only


@pytest.mark.parametrize("count", [0, 2, True, 1.0])
def test_only_one_open_position_is_supported(count: object) -> None:
    with pytest.raises(DomainValidationError, match="maximum_open_positions"):
        make.risk_limits(maximum_open_positions=count)
