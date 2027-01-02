"""An in-memory simulated broker. It never opens a network connection.

Limits of this simulation, which make results unsuitable for judging a strategy:

- Stop-loss and take-profit are judged only at ticks, so what happens between two ticks is unseen.
- Slippage and latency are fixed, whatever the size of the order or the state of the market.
- Cancelling has no latency. No swap or margin call; margin is checked only when ordering.
- Market orders in one instrument, with one position at a time.
- Nothing is saved by itself. The caller can save account_state and pass it as restored.
"""

from dataclasses import replace
from datetime import datetime
from decimal import Decimal

from adapters.brokers.paper.account import PaperAccount
from adapters.brokers.paper.fill_model import FillModel, FullFill
from core.domain.costs import ExecutionCosts
from core.domain.enums import FillReason, OrderStatus, Side
from core.domain.instrument import InstrumentSpec
from core.domain.market import MarketTick
from core.domain.orders import Fill, Order, OrderRequest
from core.domain.portfolio import AccountSnapshot, Position
from core.domain.validation import ZERO, require_positive, require_text, to_utc
from core.execution.errors import (
    BrokerNotConnectedError,
    DuplicateOrderError,
    OrderNotCancellableError,
    OrderNotFoundError,
    OrderRejectedError,
    QuoteUnavailableError,
)

_REMEMBERED = 100
"""Keys and fills kept across a restart. Signals expire long before that many orders."""


class PaperBroker:
    """Implements BrokerAdapter. The caller supplies the market through process_tick.

    Time comes only from ticks and requests and IDs are sequential, so the same calls always
    give the same result. Methods never yield midway, so concurrent tasks cannot interleave;
    the class is not safe to share between threads.
    """

    def __init__(
        self,
        *,
        instrument: InstrumentSpec,
        account_id: str,
        currency: str,
        starting_balance: Decimal,
        margin_rate: Decimal,
        costs: ExecutionCosts,
        started_at: datetime,
        fill_model: FillModel | None = None,
        restored: PaperAccount | None = None,
    ) -> None:
        """margin_rate is the fraction of a position's value held as margin, e.g. 0.05.

        restored continues an earlier account instead of starting with starting_balance.
        """
        require_text("account_id", account_id)
        require_positive("starting_balance", starting_balance)
        require_positive("margin_rate", margin_rate)
        if currency != instrument.quote_currency:
            raise ValueError("currency conversion is not supported")
        self._instrument = instrument
        self._account_id = account_id
        self._currency = currency
        self._balance = starting_balance
        self._margin_rate = margin_rate
        self._costs = costs
        self._now = to_utc("started_at", started_at)
        self._fill_model = fill_model or FullFill()
        self._connected = False
        self._quote: MarketTick | None = None
        self._orders: dict[str, Order] = {}
        self._open_ids: dict[str, None] = {}
        """Orders that can still change, oldest first, so that a tick need not visit every order."""
        self._order_ids_by_key: dict[str, str] = {}
        self._fills: list[Fill] = []
        self._position: Position | None = None
        self._entry_order_id = ""
        """The order that opened the position. Its stop-loss and take-profit protect it."""
        self._is_stop_triggered = False
        self._order_count = 0
        self._fill_count = 0
        self._used_keys: tuple[str, ...] = ()
        """Keys of orders from before a restart. The orders themselves are gone."""
        if restored is not None:
            self._restore(restored)

    # BrokerAdapter interface

    async def connect(self) -> None:
        self._connected = True

    async def disconnect(self) -> None:
        self._connected = False

    async def get_account(self) -> AccountSnapshot:
        self._require_connection()
        return self._account()

    async def get_positions(self) -> tuple[Position, ...]:
        self._require_connection()
        return () if self._position is None else (self._position,)

    async def get_quote(self, symbol: str) -> MarketTick:
        self._require_connection()
        if self._quote is None or symbol != self._instrument.symbol:
            raise QuoteUnavailableError(symbol)
        return self._quote

    async def submit_order(self, request: OrderRequest) -> Order:
        self._require_connection()
        known_id = self._order_ids_by_key.get(request.idempotency_key)
        if known_id is None:
            if request.idempotency_key in self._used_keys:
                raise DuplicateOrderError(request.idempotency_key)
            order = self._record(request)
        else:
            order = self._orders[known_id]
            if order.request != request:
                raise DuplicateOrderError(request.idempotency_key)
        if order.status is OrderStatus.REJECTED:
            raise OrderRejectedError(order)
        return order

    async def cancel_order(self, order_id: str) -> Order:
        self._require_connection()
        order = self._find(order_id)
        if order.status is OrderStatus.CANCELLED:
            return order
        if order.is_terminal:
            raise OrderNotCancellableError(order)
        return self._cancel(order)

    async def get_order(self, order_id: str) -> Order:
        self._require_connection()
        return self._find(order_id)

    # Simulation

    @property
    def fills(self) -> tuple[Fill, ...]:
        """Every execution so far, oldest first. After a restart, only the recent ones before."""
        return tuple(self._fills)

    def account_state(self) -> PaperAccount:
        """Return what has to be saved after each change, so that a restart can continue."""
        keys = self._used_keys + tuple(self._order_ids_by_key)
        return PaperAccount(
            account_id=self._account_id,
            balance=self._balance,
            position=self._position,
            entry_order_id=self._entry_order_id,
            is_stop_triggered=self._is_stop_triggered,
            order_count=self._order_count,
            fill_count=self._fill_count,
            recent_keys=keys[-_REMEMBERED:],
            recent_fills=tuple(self._fills[-_REMEMBERED:]),
        )

    def process_tick(self, tick: MarketTick) -> tuple[Fill, ...]:
        """Advance the market and return the resulting fills.

        An order fills only on a tick later than itself, so it can never trade on the quote
        that triggered it, and not before the latency has passed. Stop-loss and take-profit come
        before orders and have no latency, as the broker holds them. An order whose price would be
        worse than its worst_price is cancelled instead. The market keeps moving while
        the client is disconnected. An immediately repeated tick is ignored; a wrong symbol or
        earlier time is an error.
        """
        if tick.symbol != self._instrument.symbol:
            raise ValueError(f"expected a {self._instrument.symbol} tick, got {tick.symbol}")
        if tick.timestamp < self._now:
            raise ValueError(f"tick {tick.tick_id} is older than the simulation time")
        if self._quote is not None and tick.tick_id == self._quote.tick_id:
            return ()
        self._quote = tick
        self._now = tick.timestamp
        fills = self._fill_attached_exit(tick)
        for order in self._open_orders():
            if not self._has_arrived(order):
                continue
            if self._is_price_too_bad(order.request, tick):
                self._cancel(order)
            elif quantity := self._fillable(order.remaining_quantity, tick):
                fills.append(self._fill_order(order, quantity, tick))
        # A position opened by this very tick can already be beyond its stop.
        self._trigger_stop(tick)
        return tuple(fills)

    # Internals

    def _restore(self, saved: PaperAccount) -> None:
        if saved.account_id != self._account_id:
            raise ValueError(f"the saved state belongs to account {saved.account_id}")
        if saved.position is not None and saved.position.symbol != self._instrument.symbol:
            raise ValueError(f"the saved position is in {saved.position.symbol}")
        self._balance = saved.balance
        self._position = saved.position
        self._entry_order_id = saved.entry_order_id
        self._is_stop_triggered = saved.is_stop_triggered
        self._order_count = saved.order_count
        self._fill_count = saved.fill_count
        self._used_keys = saved.recent_keys
        self._fills = list(saved.recent_fills)

    def _require_connection(self) -> None:
        if not self._connected:
            raise BrokerNotConnectedError("the paper broker is not connected")

    def _find(self, order_id: str) -> Order:
        try:
            return self._orders[order_id]
        except KeyError:
            raise OrderNotFoundError(order_id) from None

    def _open_orders(self) -> list[Order]:
        return [self._orders[order_id] for order_id in self._open_ids]

    def _store(self, order: Order) -> None:
        self._orders[order.order_id] = order
        if order.is_terminal:
            self._open_ids.pop(order.order_id, None)
        else:
            self._open_ids[order.order_id] = None

    def _has_arrived(self, order: Order) -> bool:
        return self._now > order.created_at and self._now >= order.created_at + self._costs.latency

    def _is_price_too_bad(self, request: OrderRequest, tick: MarketTick) -> bool:
        if request.worst_price is None:
            return False
        price = self._order_price(request.side, tick)
        if request.side is Side.BUY:
            return price > request.worst_price
        return price < request.worst_price

    def _order_price(self, side: Side, tick: MarketTick) -> Decimal:
        return _slipped(side, tick, self._costs.market_slippage)

    def _account(self) -> AccountSnapshot:
        equity, margin_used = self._balance, ZERO
        position = self._position
        if position is not None and self._quote is not None:
            exit_price = _price(position.side.opposite, self._quote)
            equity += position.pnl_at(exit_price, self._instrument.contract_size)
            margin_used = self._margin(position.average_entry_price, position.quantity)
        return AccountSnapshot(
            account_id=self._account_id,
            timestamp=self._now,
            currency=self._currency,
            balance=self._balance,
            equity=equity,
            margin_used=margin_used,
            margin_available=equity - margin_used,
        )

    def _margin(self, price: Decimal, quantity: Decimal) -> Decimal:
        return price * quantity * self._instrument.contract_size * self._margin_rate

    def _record(self, request: OrderRequest) -> Order:
        reason = self._refusal_reason(request)
        created_at = max(self._now, request.timestamp)
        self._order_count += 1
        order = Order(
            order_id=f"{self._account_id}-order-{self._order_count}",
            request=request,
            status=OrderStatus.SUBMITTED if reason is None else OrderStatus.REJECTED,
            created_at=created_at,
            updated_at=created_at,
            rejection_reason=reason,
        )
        self._store(order)
        self._order_ids_by_key[request.idempotency_key] = order.order_id
        return order

    def _refusal_reason(self, request: OrderRequest) -> str | None:
        if request.symbol != self._instrument.symbol:
            return "UNKNOWN_SYMBOL"
        if self._quote is None:
            return "NO_QUOTE"
        if request.reduce_only:
            return self._reduce_refusal_reason(request)
        if not self._instrument.is_valid_quantity(request.quantity):
            return "INVALID_QUANTITY"
        if self._position is not None:
            return "POSITION_ALREADY_OPEN"
        if any(not order.request.reduce_only for order in self._open_orders()):
            return "ENTRY_ALREADY_PENDING"
        if not _exits_are_beyond_market(request, self._quote):
            return "INVALID_EXIT_LEVELS"
        margin = self._margin(self._order_price(request.side, self._quote), request.quantity)
        if margin > self._account().margin_available:
            return "INSUFFICIENT_MARGIN"
        return None

    def _reduce_refusal_reason(self, request: OrderRequest) -> str | None:
        """Pending exits reserve their quantity, so together they can never reverse a position."""
        if self._position is None or self._position.side is request.side:
            return "NO_POSITION_TO_REDUCE"
        # The minimum lot is not applied: a small partial fill must remain closable.
        if request.quantity % self._instrument.lot_step != 0:
            return "INVALID_QUANTITY"
        if self._is_stop_triggered:
            return "STOP_ALREADY_TRIGGERED"
        reserved = sum(
            (o.remaining_quantity for o in self._open_orders() if o.request.reduce_only), ZERO
        )
        if reserved + request.quantity > self._position.quantity:
            return "EXCEEDS_POSITION"
        return None

    def _trigger_stop(self, tick: MarketTick) -> None:
        """Once triggered, a stop closes everything, even if the price recovers."""
        position = self._position
        if position is None or position.stop_loss is None or self._is_stop_triggered:
            return
        price = _price(position.side.opposite, tick)
        is_buy = position.side is Side.BUY
        if price <= position.stop_loss if is_buy else price >= position.stop_loss:
            self._is_stop_triggered = True
            self._cancel_open_orders()

    def _fill_attached_exit(self, tick: MarketTick) -> list[Fill]:
        self._trigger_stop(tick)
        position = self._position
        if position is None:
            return []
        side, target = position.side.opposite, position.take_profit
        market = _price(side, tick)
        if self._is_stop_triggered:
            reason, price = FillReason.STOP_LOSS, _slipped(side, tick, self._costs.stop_slippage)
            if target is not None:
                # A late stop fill after a strong recovery must not beat the take-profit.
                price = max(price, target) if side is Side.BUY else min(price, target)
        elif target is not None and (market <= target if side is Side.BUY else market >= target):
            reason, price = FillReason.TAKE_PROFIT, target
        else:
            return []
        quantity = self._fillable(position.quantity, tick)
        if quantity == ZERO:
            return []
        # A pending exit could otherwise exceed the position, and a pending entry reopen it.
        self._cancel_open_orders()
        self._reduce_position(quantity, price)
        return [self._record_fill(self._entry_order_id, side, quantity, price, reason)]

    def _cancel_open_orders(self) -> None:
        for order in self._open_orders():
            self._cancel(order)

    def _cancel(self, order: Order) -> Order:
        cancelled = order.transition_to(OrderStatus.CANCELLED, at=max(self._now, order.updated_at))
        self._store(cancelled)
        return cancelled

    def _fillable(self, remaining: Decimal, tick: MarketTick) -> Decimal:
        quantity = self._fill_model.quantity(remaining, tick)
        if not ZERO <= quantity <= remaining or quantity % self._instrument.lot_step != 0:
            raise ValueError(f"fill model returned an invalid quantity: {quantity}")
        return quantity

    def _fill_order(self, order: Order, quantity: Decimal, tick: MarketTick) -> Fill:
        request = order.request
        price = self._order_price(request.side, tick)
        filled = order.filled_quantity + quantity
        self._store(
            order.transition_to(
                OrderStatus.FILLED if filled == request.quantity else OrderStatus.PARTIALLY_FILLED,
                at=tick.timestamp,
                filled_quantity=filled,
                average_fill_price=_average(
                    order.average_fill_price, order.filled_quantity, price, quantity
                ),
            )
        )
        if request.reduce_only:
            self._reduce_position(quantity, price)
        else:
            self._grow_position(order, quantity, price)
        return self._record_fill(order.order_id, request.side, quantity, price, FillReason.ORDER)

    def _record_fill(
        self, order_id: str, side: Side, quantity: Decimal, price: Decimal, reason: FillReason
    ) -> Fill:
        commission = quantity * self._costs.commission_per_lot / 2
        self._balance -= commission
        self._fill_count += 1
        fill = Fill(
            fill_id=f"{self._account_id}-fill-{self._fill_count}",
            order_id=order_id,
            symbol=self._instrument.symbol,
            side=side,
            quantity=quantity,
            price=price,
            commission=commission,
            timestamp=self._now,
            reason=reason,
        )
        self._fills.append(fill)
        return fill

    def _grow_position(self, order: Order, quantity: Decimal, price: Decimal) -> None:
        request, position = order.request, self._position
        if position is None:
            self._entry_order_id = order.order_id
            self._is_stop_triggered = False
            self._position = Position(
                symbol=request.symbol,
                side=request.side,
                quantity=quantity,
                average_entry_price=price,
                opened_at=self._now,
                updated_at=self._now,
                stop_loss=request.stop_loss,
                take_profit=request.take_profit,
            )
            return
        self._position = replace(
            position,
            quantity=position.quantity + quantity,
            average_entry_price=_average(
                position.average_entry_price, position.quantity, price, quantity
            ),
            updated_at=self._now,
        )

    def _reduce_position(self, quantity: Decimal, price: Decimal) -> None:
        position = self._position
        if position is None or quantity > position.quantity:
            raise RuntimeError("a reduce-only fill exceeds the open position")
        closed = replace(position, quantity=quantity)
        self._balance += closed.pnl_at(price, self._instrument.contract_size)
        remaining = position.quantity - quantity
        self._position = (
            replace(position, quantity=remaining, updated_at=self._now) if remaining else None
        )


def _price(side: Side, tick: MarketTick) -> Decimal:
    """Buyers pay the ask and sellers receive the bid, so every round trip pays the spread."""
    return tick.ask if side is Side.BUY else tick.bid


def _slipped(side: Side, tick: MarketTick, slippage: Decimal) -> Decimal:
    return _price(side, tick) + (slippage if side is Side.BUY else -slippage)


def _average(
    old_price: Decimal | None, old_quantity: Decimal, price: Decimal, quantity: Decimal
) -> Decimal:
    if old_price is None:
        return price
    return (old_price * old_quantity + price * quantity) / (old_quantity + quantity)


def _exits_are_beyond_market(request: OrderRequest, tick: MarketTick) -> bool:
    """Whether both exits are still ahead of the price at which the position would close."""
    market = _price(request.side.opposite, tick)
    stop, target = request.stop_loss, request.take_profit
    if request.side is Side.BUY:
        return (stop is None or stop < market) and (target is None or target > market)
    return (stop is None or stop > market) and (target is None or target < market)
