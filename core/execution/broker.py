"""The broker-independent adapter interface.

tests/contract/broker_contract.py is the executable version of these rules. Every adapter
must pass it.
"""

from typing import Protocol, runtime_checkable

from core.domain.market import MarketTick
from core.domain.orders import Order, OrderRequest
from core.domain.portfolio import AccountSnapshot, Position


@runtime_checkable
class BrokerAdapter(Protocol):
    """Connection to one trading account.

    Every method except connect and disconnect raises BrokerNotConnectedError while
    disconnected. Any method may raise BrokerTimeoutError. Adapters translate provider
    failures into the types in core.execution.errors.
    """

    async def connect(self) -> None:
        """Connect. Does nothing if already connected."""
        ...

    async def disconnect(self) -> None:
        """Disconnect without cancelling orders or closing positions. Safe to repeat."""
        ...

    async def get_account(self) -> AccountSnapshot:
        """Return the current account values."""
        ...

    async def get_positions(self) -> tuple[Position, ...]:
        """Return all open positions; empty when flat."""
        ...

    async def get_quote(self, symbol: str) -> MarketTick:
        """Return the latest quote, or raise QuoteUnavailableError. Callers check its age."""
        ...

    async def submit_order(self, request: OrderRequest) -> Order:
        """Submit an order at most once per idempotency key.

        The returned order is usually not filled yet. Repeating an identical request returns
        the existing order in its current state, so it is safe after a timeout. Raises
        DuplicateOrderError if the key belongs to a different request, and OrderRejectedError
        if the broker refuses. A reduce_only order must never open, grow or reverse a position.
        """
        ...

    async def cancel_order(self, order_id: str) -> Order:
        """Cancel what has not been filled and return the order.

        Cancelling an already cancelled order returns it unchanged. Raises OrderNotFoundError,
        or OrderNotCancellableError if the order was filled or rejected.
        """
        ...

    async def get_order(self, order_id: str) -> Order:
        """Return the order's current state, or raise OrderNotFoundError."""
        ...
