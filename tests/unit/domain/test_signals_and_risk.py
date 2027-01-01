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


@pytest.mark.parametrize("expiry", [None, make.NOW, make.NOW - timedelta(seconds=1)])
def test_approval_must_expire_after_the_decision(expiry: object) -> None:
    for extra in ({}, {"reduce_only": True, "stop_loss": None, "maximum_loss": D(0)}):
        with pytest.raises(DomainValidationError, match="expires_at"):
            make.risk_decision(expires_at=expiry, **extra)


def test_rejection_has_no_expiry() -> None:
    nothing = {"approved": False, "approved_quantity": D(0), "maximum_loss": D(0)}
    assert make.risk_decision(**nothing).expires_at is None
    with pytest.raises(DomainValidationError, match="expires_at"):
        make.risk_decision(**nothing, expires_at=make.NOW + timedelta(seconds=5))


@pytest.mark.parametrize(
    ("name", "values"),
    [
        ("maximum_consecutive_losses", [0, 21, True, 3.0]),
        ("minimum_stop_distance", [D(0), D(-1)]),
        ("maximum_lots", [D(0), D(-1)]),
        ("slippage_allowance", [D(0), D("-0.1")]),
        ("commission_per_lot", [D("-0.01")]),
        ("loss_pause", [timedelta(0), timedelta(hours=24, seconds=1), 60]),
        ("decision_validity", [timedelta(0), timedelta(seconds=61), 5]),
        ("entry_cutoff", [timedelta(0), timedelta(hours=4, seconds=1), 15]),
    ],
)
def test_invalid_limits_are_rejected(name: str, values: list[object]) -> None:
    for value in values:
        with pytest.raises(DomainValidationError, match=name):
            make.risk_limits(**{name: value})


def test_limit_ceilings_are_inclusive_and_commission_may_be_zero() -> None:
    make.risk_limits(
        maximum_consecutive_losses=20,
        commission_per_lot=D(0),
        loss_pause=timedelta(hours=24),
        decision_validity=timedelta(minutes=1),
        entry_cutoff=timedelta(hours=4),
    )


@pytest.mark.parametrize(
    "bad",
    [
        {"starting_equity": D(0)},
        {"starting_equity": D(-1)},
        {"daily_limit_hit": 0},
        {"consecutive_losses": -1},
        {"consecutive_losses": True},
        {"kill_switch": "on"},
        {"kill_switch": False},
        {"open_trade": "trade"},
        {"updated_at": make.NOW - timedelta(hours=15)},
    ],
)
def test_invalid_risk_state_is_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(DomainValidationError, match=next(iter(bad))):
        make.risk_state(**bad)


def test_risk_state_without_pause_or_with_kill_switch() -> None:
    assert make.risk_state(paused_until=None).paused_until is None
    assert make.risk_state(kill_switch=make.kill_switch()).kill_switch == make.kill_switch()
