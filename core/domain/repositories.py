"""Storage interfaces. Implementations belong in adapters/storage; none exists yet."""

from typing import Protocol

from core.domain.orders import Order


class OrderRepository(Protocol):
    """Stores the latest state of each order, so work can resume after a restart."""

    async def save(self, order: Order) -> None:
        """Insert the order, or replace the stored state with the same order_id."""
        ...

    async def get(self, order_id: str) -> Order | None: ...

    async def find_by_idempotency_key(self, idempotency_key: str) -> Order | None: ...

    async def list_open(self) -> tuple[Order, ...]:
        """Return every order that is not in a terminal state."""
        ...
