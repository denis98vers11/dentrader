import pytest

from core.domain.enums import OrderStatus
from core.execution import errors
from tests import factories as make

REJECTED = make.order(status=OrderStatus.REJECTED, rejection_reason="NO_MARGIN")


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (errors.BrokerNotConnectedError("offline"), "offline"),
        (errors.BrokerTimeoutError("no answer", idempotency_key="key-1"), "no answer"),
        (errors.QuoteUnavailableError("XAUUSD"), "XAUUSD"),
        (errors.OrderRejectedError(REJECTED), "order-1 rejected: NO_MARGIN"),
        (errors.DuplicateOrderError("key-1"), "key-1"),
        (errors.OrderNotFoundError("order-9"), "order-9"),
        (errors.OrderNotCancellableError(REJECTED), "REJECTED"),
    ],
)
def test_every_failure_can_be_handled_as_a_broker_error(
    error: errors.BrokerError, message: str
) -> None:
    assert isinstance(error, errors.BrokerError)
    assert message in str(error)


def test_timeout_is_not_an_order_failure() -> None:
    """Code handling failed orders must not catch a timeout: the order may exist."""
    timeout = errors.BrokerTimeoutError("no answer", idempotency_key="key-1")
    assert not isinstance(timeout, errors.OrderError)
    assert timeout.idempotency_key == "key-1"


def test_order_errors_carry_the_order() -> None:
    assert errors.OrderRejectedError(REJECTED).order is REJECTED
    assert errors.OrderNotCancellableError(REJECTED).order is REJECTED
