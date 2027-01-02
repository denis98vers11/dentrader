"""Market data, features, Risk Engine and paper broker wired together as an application would.

This is test code, not the later execution engine. It fulfils the duties listed in
docs/RISK_POLICY.md: one order per signal, and cancelling entries that are no longer allowed. It
also closes positions that were held for too long.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal as D

from adapters.brokers.paper import PaperBroker
from core.domain.enums import OrderType, Side, SignalAction
from core.domain.market import MarketTick
from core.domain.orders import Fill, Order, OrderRequest
from core.domain.portfolio import AccountSnapshot, Position
from core.domain.risk import RiskDecision, RiskState
from core.execution.errors import OrderRejectedError
from core.features.engine import FeatureEngine
from core.market_data.sessions import session_at
from core.market_data.validator import TickValidator, ValidatedTick
from core.risk.engine import RiskEngine
from core.risk.manager import RiskManager, RiskStateStore
from core.risk.state import is_paused
from tests import factories as make

HOLDING_TIME = timedelta(minutes=10)


class MemoryStore:
    """Keeps the state for as long as the test runs, without the cost of writing files."""

    state: RiskState | None = None

    def load(self) -> RiskState | None:
        return self.state

    def save(self, state: RiskState) -> None:
        self.state = state


def new_manager(store: RiskStateStore) -> RiskManager:
    engine = RiskEngine(
        limits=make.risk_limits(maximum_entry_deviation=D("0.30")),
        instrument=make.instrument(),
        margin_rate=D("0.05"),
        maximum_spread=make.quality_limits().maximum_spread,
    )
    return RiskManager(engine, store)


@dataclass(frozen=True)
class Assessment:
    """One entry decision and what was true when it was made."""

    decision: RiskDecision
    account: AccountSnapshot
    had_exposure: bool


@dataclass
class PaperSystem:
    broker: PaperBroker
    store: RiskStateStore
    risk: RiskManager = field(init=False)
    features: FeatureEngine = field(init=False)
    validator: TickValidator = field(init=False)
    tick: MarketTick = field(init=False)
    account: AccountSnapshot = field(init=False)
    positions: tuple[Position, ...] = ()
    order_ids: list[str] = field(default_factory=list)
    fills: list[Fill] = field(default_factory=list)
    accounts: list[AccountSnapshot] = field(default_factory=list)
    entries: list[Assessment] = field(default_factory=list)

    def __post_init__(self) -> None:
        limits = make.quality_limits()
        self.risk = new_manager(self.store)
        self.features = FeatureEngine(make.SYMBOL, limits)
        self.validator = TickValidator(make.SYMBOL, limits)

    async def start(self, tick: MarketTick) -> None:
        await self.broker.connect()
        self._observe(tick)
        self.broker.process_tick(tick)
        await self._read_account()
        self.risk.start(self.account, self.positions, ())

    def restart_risk(self) -> None:
        """Lose everything in memory and continue from the saved state."""
        self.risk = new_manager(self.store)

    async def process(self, tick: MarketTick, *, lose_fills: bool = False) -> None:
        """Handle one tick: fills, account, risk state, then exits."""
        self._observe(tick)
        fills = self.broker.process_tick(tick)
        self.fills += fills
        await self._read_account()
        self.risk.update(self.account, self.positions, () if lose_fills else fills)
        if self._must_cancel_entries():
            await self._cancel_entries()
        await self._manage_exit()

    async def assess(
        self, side: Side, signal_id: str, stop_distance: D = D("2.00")
    ) -> RiskDecision:
        now = self.tick.timestamp
        stop = self.tick.bid - stop_distance
        if side is Side.SELL:
            stop = self.tick.ask + stop_distance
        features = self.features.snapshot()
        assert features is not None
        open_orders = await self.open_orders()
        decision = self.risk.assess_entry(
            make.signal(
                signal_id=signal_id,
                tick_id=self.tick.tick_id,
                timestamp=now,
                action=SignalAction(side.value),
                stop_loss=stop,
                take_profit=None,
            ),
            now=now,
            features=features,
            quote=self.tick,
            account=self.account,
            positions=self.positions,
            open_orders=open_orders,
        )
        exposed = bool(self.positions or open_orders)
        self.entries.append(Assessment(decision, self.account, exposed))
        return decision

    async def submit(self, decision: RiskDecision, take_profit: D | None = None) -> Order:
        """The signal ID is the idempotency key, so one signal can never become two orders."""
        order = await self.broker.submit_order(request_for(decision, take_profit))
        if order.order_id not in self.order_ids:
            self.order_ids.append(order.order_id)
        return order

    async def leave(self, reason: str) -> None:
        """Close the whole position, whatever the state of feed, limits and kill switch."""
        await self._cancel_entries()
        (position,) = self.positions
        decision = self.risk.assess_exit(
            exit_id=f"{reason}-{self.tick.tick_id}",
            now=self.tick.timestamp,
            symbol=position.symbol,
            side=position.side.opposite,
            quantity=position.quantity,
            positions=self.positions,
        )
        assert decision.approved
        await self.submit(decision)

    async def open_orders(self) -> tuple[Order, ...]:
        orders = [await self.broker.get_order(order_id) for order_id in self.order_ids]
        return tuple(order for order in orders if not order.is_terminal)

    def _observe(self, tick: MarketTick) -> None:
        self.tick = tick
        checked = self.validator.check(tick)
        assert isinstance(checked, ValidatedTick)
        self.features.add(checked)

    def _must_cancel_entries(self) -> bool:
        state, features, now = self.risk.state, self.features.snapshot(), self.tick.timestamp
        return (
            state is None
            or state.kill_switch is not None
            or state.daily_limit_hit
            or is_paused(state, now)
            or features is None
            or not features.is_usable
            or now >= session_at(now).end - make.risk_limits().entry_cutoff
        )

    async def _read_account(self) -> None:
        self.account = await self.broker.get_account()
        self.positions = await self.broker.get_positions()
        self.accounts.append(self.account)

    async def _cancel_entries(self) -> None:
        for order in await self.open_orders():
            if not order.request.reduce_only:
                await self.broker.cancel_order(order.order_id)

    async def _manage_exit(self) -> None:
        if not self.positions or any(o.request.reduce_only for o in await self.open_orders()):
            return
        (position,) = self.positions
        if self.tick.timestamp - position.opened_at >= HOLDING_TIME:
            try:
                await self.leave("time")
            except OrderRejectedError as error:
                # Its stop is already closing it, a part at a time.
                assert error.order.rejection_reason == "STOP_ALREADY_TRIGGERED"


def request_for(decision: RiskDecision, take_profit: D | None = None) -> OrderRequest:
    return OrderRequest(
        idempotency_key=decision.signal_id,
        timestamp=decision.timestamp,
        symbol=decision.symbol,
        side=decision.side,
        quantity=decision.approved_quantity,
        order_type=OrderType.MARKET,
        stop_loss=decision.stop_loss,
        take_profit=take_profit,
        risk_decision=decision,
        worst_price=decision.worst_price,
    )


def quote(moment: datetime, bid: str | D, spread: str = "0.30") -> MarketTick:
    return make.tick(
        tick_id=moment.isoformat(), timestamp=moment, bid=D(bid), ask=D(bid) + D(spread)
    )
