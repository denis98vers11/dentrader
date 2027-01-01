"""Valid domain objects for tests. Override only the fields a test is about.

Instrument values are test fixtures, not a validated broker specification.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from adapters.brokers.paper import PaperBroker
from core.domain.enums import OrderStatus, OrderType, Side, SignalAction, Timeframe
from core.domain.instrument import InstrumentSpec
from core.domain.market import Candle, MarketTick
from core.domain.orders import Fill, Order, OrderRequest
from core.domain.portfolio import AccountSnapshot, Position
from core.domain.risk import RiskDecision, RiskLimits
from core.domain.signals import StrategyResult, TradingSignal

NOW = datetime(2027, 1, 4, 12, 0, tzinfo=UTC)
SYMBOL = "XAUUSD"
D = Decimal
QUANTITY = D("0.10")


def tick(**overrides: Any) -> MarketTick:
    values: dict[str, Any] = {
        "tick_id": "tick-1",
        "symbol": SYMBOL,
        "timestamp": NOW,
        "bid": D("2000.00"),
        "ask": D("2000.30"),
        "source": "test",
    }
    return MarketTick(**(values | overrides))


def candle(**overrides: Any) -> Candle:
    values: dict[str, Any] = {
        "symbol": SYMBOL,
        "timeframe": Timeframe.M1,
        "open_time": NOW,
        "close_time": NOW + timedelta(minutes=1),
        "open": D("2000"),
        "high": D("2002"),
        "low": D("1999"),
        "close": D("2001"),
        "source": "test",
    }
    return Candle(**(values | overrides))


def instrument(**overrides: Any) -> InstrumentSpec:
    values: dict[str, Any] = {
        "symbol": SYMBOL,
        "quote_currency": "USD",
        "contract_size": D("100"),
        "tick_size": D("0.01"),
        "minimum_lot": D("0.01"),
        "lot_step": D("0.01"),
    }
    return InstrumentSpec(**(values | overrides))


def signal(**overrides: Any) -> TradingSignal:
    values: dict[str, Any] = {
        "signal_id": "signal-1",
        "tick_id": "tick-1",
        "symbol": SYMBOL,
        "timestamp": NOW,
        "action": SignalAction.BUY,
        "strategy_id": "test-strategy",
        "confidence": 0.5,
        "stop_loss": D("1995"),
        "take_profit": D("2010"),
        "model_version": None,
    }
    return TradingSignal(**(values | overrides))


def no_trade_signal() -> TradingSignal:
    return signal(action=SignalAction.NO_TRADE, stop_loss=None, take_profit=None)


def strategy_result(**overrides: Any) -> StrategyResult:
    values: dict[str, Any] = {
        "signal": signal(),
        "reason_codes": ("TEST",),
        "maximum_holding_time": timedelta(minutes=5),
    }
    return StrategyResult(**(values | overrides))


def risk_decision(**overrides: Any) -> RiskDecision:
    values: dict[str, Any] = {
        "decision_id": "decision-1",
        "signal_id": "signal-1",
        "timestamp": NOW,
        "symbol": SYMBOL,
        "side": Side.BUY,
        "approved": True,
        "reason": "WITHIN_LIMITS",
        "approved_quantity": D("0.10"),
        "maximum_loss": D("53"),
        "stop_loss": D("1995"),
    }
    return RiskDecision(**(values | overrides))


def risk_limits(**overrides: Any) -> RiskLimits:
    values: dict[str, Any] = {
        "risk_per_trade": D("0.0025"),
        "daily_loss_limit": D("0.01"),
        "maximum_open_positions": 1,
    }
    return RiskLimits(**(values | overrides))


def order_request(**overrides: Any) -> OrderRequest:
    values: dict[str, Any] = {
        "idempotency_key": "key-1",
        "timestamp": NOW,
        "symbol": SYMBOL,
        "side": Side.BUY,
        "quantity": D("0.10"),
        "order_type": OrderType.MARKET,
        "stop_loss": D("1995"),
        "take_profit": D("2010"),
        "risk_decision": risk_decision(),
    }
    return OrderRequest(**(values | overrides))


def order(**overrides: Any) -> Order:
    values: dict[str, Any] = {
        "order_id": "order-1",
        "request": order_request(),
        "status": OrderStatus.SUBMITTED,
        "created_at": NOW,
        "updated_at": NOW,
    }
    return Order(**(values | overrides))


def fill(**overrides: Any) -> Fill:
    values: dict[str, Any] = {
        "fill_id": "fill-1",
        "order_id": "order-1",
        "symbol": SYMBOL,
        "side": Side.BUY,
        "quantity": D("0.10"),
        "price": D("2000.30"),
        "commission": D("0"),
        "timestamp": NOW,
    }
    return Fill(**(values | overrides))


def position(**overrides: Any) -> Position:
    values: dict[str, Any] = {
        "symbol": SYMBOL,
        "side": Side.BUY,
        "quantity": D("0.10"),
        "average_entry_price": D("2000"),
        "opened_at": NOW,
        "updated_at": NOW,
        "stop_loss": D("1995"),
        "take_profit": D("2010"),
    }
    return Position(**(values | overrides))


def account(**overrides: Any) -> AccountSnapshot:
    values: dict[str, Any] = {
        "account_id": "paper",
        "timestamp": NOW,
        "currency": "USD",
        "balance": D("10000"),
        "equity": D("10000"),
        "margin_used": D("0"),
        "margin_available": D("10000"),
    }
    return AccountSnapshot(**(values | overrides))


def paper_broker(**overrides: Any) -> PaperBroker:
    values: dict[str, Any] = {
        "instrument": instrument(),
        "account_id": "paper",
        "currency": "USD",
        "starting_balance": D("10000"),
        "margin_rate": D("0.05"),
        "started_at": NOW,
    }
    return PaperBroker(**(values | overrides))


def close_request(
    key: str = "close-1", quantity: Decimal = QUANTITY, side: Side = Side.SELL
) -> OrderRequest:
    """A reduce-only order, by default the exit for the default buy."""
    decision = risk_decision(
        decision_id=f"decision-{key}",
        side=side,
        reduce_only=True,
        approved_quantity=quantity,
        maximum_loss=D(0),
        stop_loss=None,
    )
    return order_request(
        idempotency_key=key,
        side=side,
        quantity=quantity,
        stop_loss=None,
        take_profit=None,
        risk_decision=decision,
    )
