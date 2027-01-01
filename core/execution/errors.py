"""Errors every broker adapter must use, so callers never handle provider-specific ones."""

from core.domain.orders import Order


class BrokerError(Exception):
    """Base class for all broker adapter failures."""


class BrokerNotConnectedError(BrokerError):
    """The adapter has no usable connection. The request was not sent."""


class BrokerTimeoutError(BrokerError):
    """The broker did not answer in time, so the outcome is UNKNOWN.

    The order may exist. Never treat this as a failed order or retry with a new key.
    """

    def __init__(self, message: str, *, idempotency_key: str | None = None) -> None:
        super().__init__(message)
        self.idempotency_key = idempotency_key


class QuoteUnavailableError(BrokerError):
    """There is no quote for this symbol."""

    def __init__(self, symbol: str) -> None:
        super().__init__(f"no quote available for {symbol}")
        self.symbol = symbol


class OrderError(BrokerError):
    """A failure concerning one order."""


class OrderRejectedError(OrderError):
    """The broker refused the order. The recorded REJECTED order is attached for audit."""

    def __init__(self, order: Order) -> None:
        super().__init__(f"order {order.order_id} rejected: {order.rejection_reason}")
        self.order = order


class DuplicateOrderError(OrderError):
    """An idempotency key was reused for a different request. No order was created."""

    def __init__(self, idempotency_key: str) -> None:
        super().__init__(f"idempotency key {idempotency_key} was used for a different request")
        self.idempotency_key = idempotency_key


class OrderNotFoundError(OrderError):
    """The broker does not know this order ID."""

    def __init__(self, order_id: str) -> None:
        super().__init__(f"order {order_id} not found")
        self.order_id = order_id


class OrderNotCancellableError(OrderError):
    """The order was already filled or rejected."""

    def __init__(self, order: Order) -> None:
        super().__init__(f"order {order.order_id} is {order.status.value} and cannot be cancelled")
        self.order = order
