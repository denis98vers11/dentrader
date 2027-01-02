"""Orders, their lifecycle, and fills."""

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal

from core.domain.enums import FillReason, OrderStatus, OrderType, Side
from core.domain.errors import DomainValidationError, InvalidOrderTransitionError
from core.domain.risk import RiskDecision
from core.domain.signals import require_exit_levels
from core.domain.validation import (
    ZERO,
    require_enum,
    require_non_negative,
    require_positive,
    require_text,
    to_utc,
)

_TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.CREATED: frozenset(
        {OrderStatus.SUBMITTED, OrderStatus.CANCELLED, OrderStatus.REJECTED}
    ),
    OrderStatus.SUBMITTED: frozenset(
        {
            OrderStatus.PARTIALLY_FILLED,
            OrderStatus.FILLED,
            OrderStatus.CANCELLED,
            OrderStatus.REJECTED,
        }
    ),
    OrderStatus.PARTIALLY_FILLED: frozenset(
        {OrderStatus.PARTIALLY_FILLED, OrderStatus.FILLED, OrderStatus.CANCELLED}
    ),
    OrderStatus.FILLED: frozenset(),
    OrderStatus.CANCELLED: frozenset(),
    OrderStatus.REJECTED: frozenset(),
}


@dataclass(frozen=True, slots=True, kw_only=True)
class OrderRequest:
    """A request to trade. It cannot exist without a matching risk approval.

    worst_price is the worst price at which the order may fill; the rest is then cancelled.
    Retries must reuse the idempotency_key so that one intent never becomes two orders.
    """

    idempotency_key: str
    timestamp: datetime
    symbol: str
    side: Side
    quantity: Decimal
    order_type: OrderType
    stop_loss: Decimal | None
    take_profit: Decimal | None
    risk_decision: RiskDecision
    worst_price: Decimal | None = None

    def __post_init__(self) -> None:
        require_text("idempotency_key", self.idempotency_key)
        require_text("symbol", self.symbol)
        object.__setattr__(self, "timestamp", to_utc("timestamp", self.timestamp))
        require_enum("side", self.side, Side)
        require_enum("order_type", self.order_type, OrderType)
        require_positive("quantity", self.quantity)
        require_exit_levels(self.side, self.stop_loss, self.take_profit)
        self._require_matching_approval()

    def _require_matching_approval(self) -> None:
        decision = self.risk_decision
        if not isinstance(decision, RiskDecision):
            raise DomainValidationError("risk_decision must be a RiskDecision")
        if not decision.approved:
            raise DomainValidationError(f"risk decision {decision.decision_id} is a rejection")
        if (self.symbol, self.side) != (decision.symbol, decision.side):
            raise DomainValidationError("order symbol and side must match the risk decision")
        if self.quantity > decision.approved_quantity:
            raise DomainValidationError(
                f"quantity {self.quantity} exceeds approved {decision.approved_quantity}"
            )
        if self.stop_loss != decision.stop_loss:
            raise DomainValidationError("stop_loss must match the risk decision")
        if self.worst_price != decision.worst_price:
            raise DomainValidationError("worst_price must match the risk decision")
        if self.timestamp < decision.timestamp:
            raise DomainValidationError("order must not predate its risk decision")
        if decision.expires_at is None or self.timestamp > decision.expires_at:
            raise DomainValidationError(f"risk decision {decision.decision_id} has expired")

    @property
    def reduce_only(self) -> bool:
        return self.risk_decision.reduce_only


@dataclass(frozen=True, slots=True, kw_only=True)
class Order:
    """An immutable snapshot of an order. Use transition_to to obtain the next state."""

    order_id: str
    request: OrderRequest
    status: OrderStatus
    created_at: datetime
    updated_at: datetime
    filled_quantity: Decimal = ZERO
    average_fill_price: Decimal | None = None
    rejection_reason: str | None = None

    def __post_init__(self) -> None:
        require_text("order_id", self.order_id)
        if not isinstance(self.request, OrderRequest):
            raise DomainValidationError("request must be an OrderRequest")
        require_enum("status", self.status, OrderStatus)
        object.__setattr__(self, "created_at", to_utc("created_at", self.created_at))
        object.__setattr__(self, "updated_at", to_utc("updated_at", self.updated_at))
        if self.updated_at < self.created_at:
            raise DomainValidationError("updated_at must not precede created_at")
        self._require_consistent_fill()
        if self.status is OrderStatus.REJECTED:
            require_text("rejection_reason", self.rejection_reason)
        elif self.rejection_reason is not None:
            raise DomainValidationError("only a rejected order has a rejection_reason")

    def _require_consistent_fill(self) -> None:
        require_non_negative("filled_quantity", self.filled_quantity)
        filled, total = self.filled_quantity, self.request.quantity
        match self.status:
            case OrderStatus.FILLED:
                consistent = filled == total
            case OrderStatus.PARTIALLY_FILLED:
                consistent = ZERO < filled < total
            case OrderStatus.CANCELLED:
                consistent = filled < total
            case _:
                consistent = filled == ZERO
        if not consistent:
            raise DomainValidationError(
                f"filled_quantity {filled} of {total} is inconsistent with {self.status.value}"
            )
        if (self.average_fill_price is None) != (filled == ZERO):
            raise DomainValidationError("average_fill_price must be set exactly when filled")
        if self.average_fill_price is not None:
            require_positive("average_fill_price", self.average_fill_price)

    @property
    def remaining_quantity(self) -> Decimal:
        """Quantity never filled. For a finished order, nothing more will fill."""
        return self.request.quantity - self.filled_quantity

    @property
    def is_terminal(self) -> bool:
        return not _TRANSITIONS[self.status]

    def transition_to(
        self,
        status: OrderStatus,
        *,
        at: datetime,
        filled_quantity: Decimal | None = None,
        average_fill_price: Decimal | None = None,
        rejection_reason: str | None = None,
    ) -> "Order":
        """Return the order in its next state. Fill values are cumulative; omit to keep them."""
        require_enum("status", status, OrderStatus)
        if status not in _TRANSITIONS[self.status]:
            raise InvalidOrderTransitionError(
                f"order {self.order_id} cannot go from {self.status.value} to {status.value}"
            )
        at = to_utc("at", at)
        if at < self.updated_at:
            raise InvalidOrderTransitionError("a transition must not precede the last update")
        quantity = self.filled_quantity if filled_quantity is None else filled_quantity
        require_non_negative("filled_quantity", quantity)
        is_fill = status in (OrderStatus.PARTIALLY_FILLED, OrderStatus.FILLED)
        if is_fill and quantity <= self.filled_quantity:
            raise InvalidOrderTransitionError("a fill must increase filled_quantity")
        if not is_fill and quantity != self.filled_quantity:
            raise InvalidOrderTransitionError("only a fill may change filled_quantity")
        if is_fill and average_fill_price is None:
            raise InvalidOrderTransitionError("a fill needs an average_fill_price")
        if not is_fill and average_fill_price not in (None, self.average_fill_price):
            raise InvalidOrderTransitionError("only a fill may change average_fill_price")
        return replace(
            self,
            status=status,
            updated_at=at,
            filled_quantity=quantity,
            average_fill_price=average_fill_price if is_fill else self.average_fill_price,
            rejection_reason=rejection_reason,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class Fill:
    """One execution. An order may have several. commission is a cost, so never negative.

    For a stop-loss or take-profit, order_id is the entry order that it was attached to.
    """

    fill_id: str
    order_id: str
    symbol: str
    side: Side
    quantity: Decimal
    price: Decimal
    commission: Decimal
    timestamp: datetime
    reason: FillReason

    def __post_init__(self) -> None:
        for name in ("fill_id", "order_id", "symbol"):
            require_text(name, getattr(self, name))
        require_enum("side", self.side, Side)
        require_enum("reason", self.reason, FillReason)
        require_positive("quantity", self.quantity)
        require_positive("price", self.price)
        require_non_negative("commission", self.commission)
        object.__setattr__(self, "timestamp", to_utc("timestamp", self.timestamp))
