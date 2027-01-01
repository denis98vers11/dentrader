import itertools
from datetime import timedelta
from decimal import Decimal as D
from typing import Any

import pytest

from core.domain.enums import OrderStatus, Side
from core.domain.errors import DomainValidationError, InvalidOrderTransitionError
from core.domain.orders import Order
from tests import factories as make

S = OrderStatus
LATER = make.NOW + timedelta(seconds=1)
PRICE = D("2000.30")

STATES: dict[OrderStatus, dict[str, Any]] = {
    S.CREATED: {},
    S.SUBMITTED: {},
    S.PARTIALLY_FILLED: {"filled_quantity": D("0.04"), "average_fill_price": PRICE},
    S.FILLED: {"filled_quantity": D("0.10"), "average_fill_price": PRICE},
    S.CANCELLED: {},
    S.REJECTED: {"rejection_reason": "TEST"},
}
ALLOWED = {
    (S.CREATED, S.SUBMITTED),
    (S.CREATED, S.CANCELLED),
    (S.CREATED, S.REJECTED),
    (S.SUBMITTED, S.PARTIALLY_FILLED),
    (S.SUBMITTED, S.FILLED),
    (S.SUBMITTED, S.CANCELLED),
    (S.SUBMITTED, S.REJECTED),
    (S.PARTIALLY_FILLED, S.PARTIALLY_FILLED),
    (S.PARTIALLY_FILLED, S.FILLED),
    (S.PARTIALLY_FILLED, S.CANCELLED),
}


def in_state(status: OrderStatus) -> Order:
    return make.order(status=status, **STATES[status])


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        ({"quantity": D("0.11")}, "exceeds approved"),
        ({"symbol": "XAGUSD"}, "must match"),
        ({"side": Side.SELL, "stop_loss": None, "take_profit": None}, "must match"),
        ({"stop_loss": D("1990")}, "stop_loss must match"),
        ({"stop_loss": None}, "stop_loss must match"),
        ({"timestamp": make.NOW - timedelta(seconds=1)}, "predate"),
        ({"risk_decision": None}, "must be a RiskDecision"),
        ({"take_profit": D("1990")}, "reversed"),
        ({"quantity": D(0)}, "positive"),
    ],
)
def test_request_must_match_its_risk_approval(bad: dict[str, Any], message: str) -> None:
    with pytest.raises(DomainValidationError, match=message):
        make.order_request(**bad)


def test_approval_is_valid_up_to_and_including_its_expiry() -> None:
    expiry = make.risk_decision().expires_at
    assert expiry is not None
    assert make.order_request(timestamp=expiry).timestamp == expiry
    with pytest.raises(DomainValidationError, match="has expired"):
        make.order_request(timestamp=expiry + timedelta(microseconds=1))


def test_rejected_risk_decision_cannot_become_an_order() -> None:
    rejection = make.risk_decision(approved=False, approved_quantity=D(0), maximum_loss=D(0))
    with pytest.raises(DomainValidationError, match="is a rejection"):
        make.order_request(risk_decision=rejection)


def test_request_may_use_less_than_the_approved_quantity() -> None:
    assert make.order_request(quantity=D("0.05")).quantity == D("0.05")


def test_reduce_only_comes_from_the_approval() -> None:
    decision = make.risk_decision(reduce_only=True, stop_loss=None, maximum_loss=D(0))
    request = make.order_request(risk_decision=decision, stop_loss=None, take_profit=None)
    assert request.reduce_only
    assert not make.order_request().reduce_only


@pytest.mark.parametrize(("start", "end"), list(itertools.product(S, S)))
def test_only_listed_transitions_are_possible(start: OrderStatus, end: OrderStatus) -> None:
    values = dict(STATES[end])
    if start is end is S.PARTIALLY_FILLED:
        values["filled_quantity"] = D("0.05")

    if (start, end) in ALLOWED:
        moved = in_state(start).transition_to(end, at=LATER, **values)
        assert (moved.status, moved.updated_at) == (end, LATER)
    else:
        with pytest.raises(InvalidOrderTransitionError):
            in_state(start).transition_to(end, at=LATER, **values)


def test_cancelling_keeps_an_earlier_partial_fill() -> None:
    cancelled = in_state(S.PARTIALLY_FILLED).transition_to(S.CANCELLED, at=LATER)
    assert cancelled.filled_quantity == D("0.04")
    assert cancelled.average_fill_price == PRICE
    assert cancelled.remaining_quantity == D("0.06")
    assert cancelled.is_terminal


@pytest.mark.parametrize(
    ("status", "values"),
    [
        (S.PARTIALLY_FILLED, {"filled_quantity": D("0.04"), "average_fill_price": PRICE}),
        (S.PARTIALLY_FILLED, {"filled_quantity": D("0.03"), "average_fill_price": PRICE}),
        (S.PARTIALLY_FILLED, {"filled_quantity": D("0.05")}),
        (S.CANCELLED, {"filled_quantity": D("0.05")}),
        (S.CANCELLED, {"average_fill_price": D("1")}),
    ],
)
def test_fill_progress_cannot_be_rewritten(status: OrderStatus, values: dict[str, Any]) -> None:
    with pytest.raises(InvalidOrderTransitionError):
        in_state(S.PARTIALLY_FILLED).transition_to(status, at=LATER, **values)


def test_order_time_cannot_go_backwards() -> None:
    with pytest.raises(InvalidOrderTransitionError, match="precede"):
        make.order().transition_to(S.CANCELLED, at=make.NOW - timedelta(seconds=1))


def test_rejection_needs_a_reason() -> None:
    with pytest.raises(DomainValidationError, match="rejection_reason"):
        make.order().transition_to(S.REJECTED, at=LATER)


@pytest.mark.parametrize(
    "bad",
    [
        {"status": S.FILLED},
        {"status": S.FILLED, "filled_quantity": D("0.11"), "average_fill_price": PRICE},
        {"status": S.PARTIALLY_FILLED},
        {"status": S.SUBMITTED, "filled_quantity": D("0.01"), "average_fill_price": PRICE},
        {"status": S.CANCELLED, "filled_quantity": D("0.10"), "average_fill_price": PRICE},
        {"average_fill_price": PRICE},
        {"rejection_reason": "TEST"},
        {"updated_at": make.NOW - timedelta(seconds=1)},
    ],
)
def test_inconsistent_orders_are_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(DomainValidationError):
        make.order(**bad)


@pytest.mark.parametrize("bad", [{"quantity": D(0)}, {"price": D(0)}, {"commission": D(-1)}])
def test_invalid_fills_are_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(DomainValidationError):
        make.fill(**bad)
