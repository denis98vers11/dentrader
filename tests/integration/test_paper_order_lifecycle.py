"""The Sprint 1 modules working together: configuration, domain models and paper broker.

There is no Strategy, Decision or Risk Engine yet. `approve` stands in for the Risk Engine with
the simplest sizing that respects the configured limit; it is not the real risk logic.
"""

from dataclasses import dataclass, field
from datetime import timedelta
from decimal import ROUND_DOWN
from decimal import Decimal as D
from pathlib import Path

import pytest

from adapters.brokers.base import BrokerAdapter
from adapters.brokers.paper import FillModel, FullFill, LimitedFill, PaperBroker
from core.config.settings import Settings, load_settings
from core.domain.enums import OrderStatus, OrderType, Side, SignalAction
from core.domain.errors import DomainValidationError
from core.domain.instrument import InstrumentSpec
from core.domain.market import MarketTick
from core.domain.orders import Fill, Order, OrderRequest
from core.domain.portfolio import AccountSnapshot, Position
from core.domain.risk import RiskDecision
from core.domain.signals import StrategyResult
from core.execution.errors import BrokerTimeoutError
from tests import factories as make

ROOT = Path(__file__).resolve().parents[2]
BALANCE = D("10000")


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    """The shipped example configuration, unaffected by the developer's environment."""
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    return load_settings(ROOT / ".env.example")


@dataclass
class System:
    """Everything wired together as an application would do it."""

    settings: Settings
    fill_model: FillModel = field(default_factory=FullFill)
    instrument: InstrumentSpec = field(init=False)
    broker: PaperBroker = field(init=False)
    seconds: int = 0

    def __post_init__(self) -> None:
        self.instrument = make.instrument(symbol=self.settings.symbol)
        self.broker = make.paper_broker(
            instrument=self.instrument,
            starting_balance=BALANCE,
            fill_model=self.fill_model,
            costs=self.settings.execution_costs,
        )

    async def start(self) -> MarketTick:
        await self.broker.connect()
        tick, _ = self.market("2000.00")
        return tick

    def market(self, bid: str) -> tuple[MarketTick, tuple[Fill, ...]]:
        """Publish a tick one second after the last one, with a 0.30 spread."""
        self.seconds += 1
        tick = make.tick(
            tick_id=f"tick-{self.seconds}",
            symbol=self.settings.symbol,
            timestamp=make.NOW + timedelta(seconds=self.seconds),
            bid=D(bid),
            ask=D(bid) + D("0.30"),
        )
        return tick, self.broker.process_tick(tick)

    async def entry(self, tick: MarketTick) -> tuple[StrategyResult, OrderRequest]:
        """A buy proposal, approved and turned into an order request."""
        result = make.strategy_result(
            signal=make.signal(
                signal_id=f"signal-{tick.tick_id}",
                tick_id=tick.tick_id,
                symbol=tick.symbol,
                timestamp=tick.timestamp,
            )
        )
        decision = self.approve(result, tick, await self.broker.get_account())
        return result, request_for(decision, take_profit=result.signal.take_profit)

    def approve(
        self, result: StrategyResult, tick: MarketTick, account: AccountSnapshot
    ) -> RiskDecision:
        signal = result.signal
        assert signal.action is SignalAction.BUY
        assert signal.stop_loss is not None
        costs = self.settings.execution_costs
        distance = tick.ask - signal.stop_loss + 2 * costs.market_slippage
        loss_per_lot = distance * self.instrument.contract_size + costs.commission_per_lot
        budget = account.equity * self.settings.risk_limits.risk_per_trade
        step = self.instrument.lot_step
        quantity = (budget / loss_per_lot / step).to_integral_value(ROUND_DOWN) * step
        return RiskDecision(
            decision_id=f"decision-{signal.signal_id}",
            signal_id=signal.signal_id,
            timestamp=tick.timestamp,
            symbol=signal.symbol,
            side=Side.BUY,
            approved=True,
            reason="WITHIN_LIMITS",
            approved_quantity=quantity,
            maximum_loss=quantity * loss_per_lot,
            stop_loss=signal.stop_loss,
            expires_at=tick.timestamp + self.settings.risk_limits.decision_validity,
        )

    def exit(self, position: Position, tick: MarketTick) -> OrderRequest:
        """A reduce-only request that closes the whole position."""
        return request_for(
            RiskDecision(
                decision_id=f"decision-exit-{tick.tick_id}",
                signal_id=f"signal-exit-{tick.tick_id}",
                timestamp=tick.timestamp,
                symbol=position.symbol,
                side=position.side.opposite,
                approved=True,
                reason="EXIT",
                approved_quantity=position.quantity,
                maximum_loss=D(0),
                stop_loss=None,
                expires_at=tick.timestamp + self.settings.risk_limits.decision_validity,
                reduce_only=True,
            )
        )


def request_for(decision: RiskDecision, take_profit: D | None = None) -> OrderRequest:
    return OrderRequest(
        idempotency_key=decision.decision_id,
        timestamp=decision.timestamp,
        symbol=decision.symbol,
        side=decision.side,
        quantity=decision.approved_quantity,
        order_type=OrderType.MARKET,
        stop_loss=decision.stop_loss,
        take_profit=take_profit,
        risk_decision=decision,
    )


async def test_profitable_trade_from_signal_to_closed_position(settings: Settings) -> None:
    system = System(settings)
    tick = await system.start()
    result, request = await system.entry(tick)
    # 0.25% of 10,000 is 25. The stop is 5.30 away. With 0.20 slippage and 7 USD commission
    # that is 557 per lot, which allows 0.04 lots.
    assert request.quantity == D("0.04")

    entry = await system.broker.submit_order(request)
    assert entry.status is OrderStatus.SUBMITTED
    assert await system.broker.get_positions() == ()

    _, (entry_fill,) = system.market("2000.00")
    (position,) = await system.broker.get_positions()
    assert position.quantity == D("0.04")
    assert (position.stop_loss, position.take_profit) == (D("1995"), D("2010"))

    target, _ = system.market("2010.00")
    exit_order = await system.broker.submit_order(system.exit(position, target))
    _, (exit_fill,) = system.market("2010.00")

    assert await system.broker.get_positions() == ()
    account = await system.broker.get_account()
    assert account.balance == account.equity == D("10037.72")  # 9.50 x 0.04 lots x 100 - 0.28
    assert account.margin_used == 0

    # Every execution can be traced back to the tick that started it.
    assert (entry_fill.order_id, exit_fill.order_id) == (entry.order_id, exit_order.order_id)
    stored = await system.broker.get_order(entry_fill.order_id)
    assert stored.status is OrderStatus.FILLED
    assert stored.request.risk_decision.signal_id == result.signal.signal_id
    assert result.signal.tick_id == tick.tick_id


async def test_loss_at_the_stop_price_stays_within_the_risk_budget(settings: Settings) -> None:
    """The exit is explicit because the paper broker does not execute stops yet."""
    system = System(settings)
    _, request = await system.entry(await system.start())
    await system.broker.submit_order(request)
    system.market("2000.00")
    (position,) = await system.broker.get_positions()

    stop, _ = system.market("1995.00")
    await system.broker.submit_order(system.exit(position, stop))
    system.market("1995.00")

    loss = BALANCE - (await system.broker.get_account()).balance
    assert loss == request.risk_decision.maximum_loss == D("22.28")
    assert loss <= BALANCE * settings.risk_per_trade


async def test_rejected_trade_never_reaches_the_broker(settings: Settings) -> None:
    system = System(settings)
    tick = await system.start()
    rejection = RiskDecision(
        decision_id="decision-1",
        signal_id="signal-1",
        timestamp=tick.timestamp,
        symbol=tick.symbol,
        side=Side.BUY,
        approved=False,
        reason="DAILY_LOSS_LIMIT",
        approved_quantity=D(0),
        maximum_loss=D(0),
        stop_loss=None,
        expires_at=None,
    )
    with pytest.raises(DomainValidationError):
        request_for(rejection)
    _, fills = system.market("2000.00")
    assert fills == ()
    assert (await system.broker.get_account()).equity == BALANCE


async def test_partial_fill_survives_reconnect_then_cancel_and_exit(settings: Settings) -> None:
    system = System(settings, fill_model=LimitedFill(D("0.01")))
    _, request = await system.entry(await system.start())
    order = await system.broker.submit_order(request)
    system.market("2000.00")

    await system.broker.disconnect()
    system.market("2000.00")
    await system.broker.connect()
    resumed = await system.broker.get_order(order.order_id)
    assert resumed.status is OrderStatus.PARTIALLY_FILLED
    assert resumed.filled_quantity == D("0.02")

    await system.broker.cancel_order(order.order_id)
    (position,) = await system.broker.get_positions()
    assert position.quantity == D("0.02")

    tick, _ = system.market("2000.00")
    closing = await system.broker.submit_order(system.exit(position, tick))
    system.market("2000.00")
    system.market("2000.00")
    assert (await system.broker.get_order(closing.order_id)).status is OrderStatus.FILLED
    assert await system.broker.get_positions() == ()
    # The 0.30 spread and 0.20 slippage on 0.02 lots were lost, and 0.14 commission.
    assert (await system.broker.get_account()).balance == BALANCE - D("1.14")


@pytest.mark.parametrize("request_arrived", [True, False])
async def test_retry_after_a_timeout_creates_exactly_one_order(
    settings: Settings, request_arrived: bool
) -> None:
    system = System(settings)
    _, request = await system.entry(await system.start())
    broker: BrokerAdapter = system.broker

    async def submit_with_lost_reply() -> Order:
        if request_arrived:
            await broker.submit_order(request)
        raise BrokerTimeoutError("no reply", idempotency_key=request.idempotency_key)

    with pytest.raises(BrokerTimeoutError):
        await submit_with_lost_reply()
    order = await broker.submit_order(request)

    _, fills = system.market("2000.00")
    assert [fill.order_id for fill in fills] == [order.order_id]
    (position,) = await broker.get_positions()
    assert position.quantity == request.quantity


async def test_same_input_and_configuration_give_the_same_result(settings: Settings) -> None:
    async def run() -> tuple[tuple[Fill, ...], AccountSnapshot]:
        system = System(settings, fill_model=LimitedFill(D("0.03")))
        _, request = await system.entry(await system.start())
        await system.broker.submit_order(request)
        system.market("2000.10")
        system.market("2000.70")
        (position,) = await system.broker.get_positions()
        tick, _ = system.market("2003.20")
        await system.broker.submit_order(system.exit(position, tick))
        system.market("2003.10")
        system.market("2002.90")
        return system.broker.fills, await system.broker.get_account()

    first, second = await run(), await run()
    assert len(first[0]) == 4
    assert first == second
