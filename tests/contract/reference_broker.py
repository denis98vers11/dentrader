"""The smallest broker that satisfies the contract. It exists only to test the suite itself.

It has no balance, costs, margin or partial fills. The real simulation is GOLD-005.
"""

from dataclasses import replace
from decimal import Decimal

from core.domain.enums import OrderStatus, Side
from core.domain.market import MarketTick
from core.domain.orders import Order, OrderRequest
from core.domain.portfolio import AccountSnapshot, Position
from core.execution.errors import (
    BrokerNotConnectedError,
    DuplicateOrderError,
    OrderNotCancellableError,
    OrderNotFoundError,
    OrderRejectedError,
    QuoteUnavailableError,
)
from tests import factories as make


class ReferenceBroker:
    def __init__(self) -> None:
        self.connected = False
        self.quote: MarketTick | None = None
        self.orders: dict[str, Order] = {}
        self.ids_by_key: dict[str, str] = {}
        self.position: Position | None = None

    async def connect(self) -> None:
        self.connected = True

    async def disconnect(self) -> None:
        self.connected = False

    async def get_account(self) -> AccountSnapshot:
        self.require_connection()
        return make.account()

    async def get_positions(self) -> tuple[Position, ...]:
        self.require_connection()
        return () if self.position is None else (self.position,)

    async def get_quote(self, symbol: str) -> MarketTick:
        self.require_connection()
        if self.quote is None or self.quote.symbol != symbol:
            raise QuoteUnavailableError(symbol)
        return self.quote

    async def submit_order(self, request: OrderRequest) -> Order:
        self.require_connection()
        known_id = self.ids_by_key.get(request.idempotency_key)
        if known_id is None:
            order = self.record(request)
        else:
            order = self.orders[known_id]
            if order.request != request:
                raise DuplicateOrderError(request.idempotency_key)
        if order.status is OrderStatus.REJECTED:
            raise OrderRejectedError(order)
        return order

    async def cancel_order(self, order_id: str) -> Order:
        order = await self.get_order(order_id)
        if order.status is OrderStatus.CANCELLED:
            return order
        if order.is_terminal:
            raise OrderNotCancellableError(order)
        cancelled = order.transition_to(OrderStatus.CANCELLED, at=order.updated_at)
        self.orders[order_id] = cancelled
        return cancelled

    async def get_order(self, order_id: str) -> Order:
        self.require_connection()
        if order_id not in self.orders:
            raise OrderNotFoundError(order_id)
        return self.orders[order_id]

    def require_connection(self) -> None:
        if not self.connected:
            raise BrokerNotConnectedError("not connected")

    def record(self, request: OrderRequest) -> Order:
        reason = self.refusal(request)
        order = Order(
            order_id=f"order-{len(self.orders) + 1}",
            request=request,
            status=OrderStatus.REJECTED if reason else OrderStatus.SUBMITTED,
            created_at=request.timestamp,
            updated_at=request.timestamp,
            rejection_reason=reason,
        )
        self.orders[order.order_id] = order
        self.ids_by_key[request.idempotency_key] = order.order_id
        return order

    def refusal(self, request: OrderRequest) -> str | None:
        if request.symbol != make.SYMBOL:
            return "UNKNOWN_SYMBOL"
        if not request.reduce_only:
            return None if self.position is None else "POSITION_ALREADY_OPEN"
        if self.position is None or self.position.side is request.side:
            return "NOTHING_TO_REDUCE"
        pending = sum(
            (o.request.quantity for o in self.orders.values() if not o.is_terminal), Decimal(0)
        )
        return "EXCEEDS_POSITION" if pending + request.quantity > self.position.quantity else None

    def fill_open_orders(self) -> None:
        assert self.quote is not None
        for order in [o for o in self.orders.values() if not o.is_terminal]:
            price = self.quote.ask if order.request.side is Side.BUY else self.quote.bid
            self.orders[order.order_id] = order.transition_to(
                OrderStatus.FILLED,
                at=order.updated_at,
                filled_quantity=order.request.quantity,
                average_fill_price=price,
            )
            self.apply(order.request, price)

    def apply(self, request: OrderRequest, price: Decimal) -> None:
        if self.position is None:
            self.position = Position(
                symbol=request.symbol,
                side=request.side,
                quantity=request.quantity,
                average_entry_price=price,
                opened_at=request.timestamp,
                updated_at=request.timestamp,
                stop_loss=request.stop_loss,
                take_profit=request.take_profit,
            )
            return
        remaining = self.position.quantity - request.quantity
        self.position = replace(self.position, quantity=remaining) if remaining else None


class ReferenceHarness:
    def __init__(self, broker: ReferenceBroker) -> None:
        self.broker = broker

    async def publish(self, tick: MarketTick) -> None:
        self.broker.quote = tick

    async def fill_open_orders(self) -> None:
        self.broker.fill_open_orders()
