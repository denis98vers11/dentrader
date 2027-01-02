"""Valid domain objects for tests. Override only the fields a test is about.

Instrument values are test fixtures, not a validated broker specification.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from adapters.brokers.paper import PaperBroker
from core.domain.bars import Bar, SpreadStats
from core.domain.costs import ExecutionCosts
from core.domain.enums import (
    FeedStatus,
    FillReason,
    OrderStatus,
    OrderType,
    Side,
    SignalAction,
    Timeframe,
)
from core.domain.features import MarketFeatures, TimeframeFeatures
from core.domain.instrument import InstrumentSpec
from core.domain.market import Candle, MarketTick
from core.domain.orders import Fill, Order, OrderRequest
from core.domain.portfolio import AccountSnapshot, ClosedTrade, OpenTrade, Position
from core.domain.risk import KillSwitch, RiskDecision, RiskLimits, RiskState
from core.domain.signals import StrategyResult, TradingSignal
from core.market_data.quality import DataQualityLimits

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
    values |= overrides
    if "expires_at" not in values:
        lifetime = timedelta(seconds=5)
        values["expires_at"] = values["timestamp"] + lifetime if values["approved"] else None
    return RiskDecision(**values)


def risk_limits(**overrides: Any) -> RiskLimits:
    values: dict[str, Any] = {
        "risk_per_trade": D("0.0025"),
        "daily_loss_limit": D("0.01"),
        "maximum_open_positions": 1,
        "maximum_consecutive_losses": 3,
        "loss_pause": timedelta(minutes=60),
        "minimum_stop_distance": D("1.00"),
        "maximum_lots": D("1.00"),
        "slippage_allowance": D("0.40"),
        "commission_per_lot": D("7.00"),
        "decision_validity": timedelta(seconds=5),
        "entry_cutoff": timedelta(minutes=15),
    }
    return RiskLimits(**(values | overrides))


def execution_costs(**overrides: Any) -> ExecutionCosts:
    values: dict[str, Any] = {
        "market_slippage": D("0.10"),
        "stop_slippage": D("0.20"),
        "commission_per_lot": D("7.00"),
        "latency": timedelta(milliseconds=500),
    }
    return ExecutionCosts(**(values | overrides))


def no_costs() -> ExecutionCosts:
    """For tests about something else, whose prices are then easy to follow."""
    return execution_costs(
        market_slippage=D(0), stop_slippage=D(0), commission_per_lot=D(0), latency=timedelta(0)
    )


def kill_switch(**overrides: Any) -> KillSwitch:
    values: dict[str, Any] = {"activated_at": NOW, "reason": "TEST"}
    return KillSwitch(**(values | overrides))


def risk_state(**overrides: Any) -> RiskState:
    values: dict[str, Any] = {
        "account_id": "paper",
        "updated_at": NOW,
        "last_equity": D("10000"),
        "session_start": NOW - timedelta(hours=14),
        "starting_equity": D("10000"),
        "daily_limit_hit": False,
        "consecutive_losses": 0,
        "paused_until": NOW + timedelta(minutes=60),
        "kill_switch": None,
        "open_trade": None,
    }
    return RiskState(**(values | overrides))


def open_trade(**overrides: Any) -> OpenTrade:
    values: dict[str, Any] = {
        "symbol": SYMBOL,
        "side": Side.BUY,
        "quantity": D("0.10"),
        "entered_quantity": D("0.10"),
        "cash": D("-20003"),
        "commission": D("0.35"),
        "opened_at": NOW,
        "updated_at": NOW,
    }
    return OpenTrade(**(values | overrides))


def closed_trade(**overrides: Any) -> ClosedTrade:
    values: dict[str, Any] = {
        "symbol": SYMBOL,
        "side": Side.BUY,
        "quantity": D("0.10"),
        "gross_result": D("-20"),
        "commission": D("0.70"),
        "opened_at": NOW,
        "closed_at": NOW,
    }
    return ClosedTrade(**(values | overrides))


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
        "reason": FillReason.ORDER,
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
        "costs": no_costs(),
        "started_at": NOW,
    }
    return PaperBroker(**(values | overrides))


def close_request(
    key: str = "close-1",
    quantity: Decimal = QUANTITY,
    side: Side = Side.SELL,
    timestamp: datetime = NOW,
) -> OrderRequest:
    """A reduce-only order, by default the exit for the default buy."""
    decision = risk_decision(
        decision_id=f"decision-{key}",
        timestamp=timestamp,
        side=side,
        reduce_only=True,
        approved_quantity=quantity,
        maximum_loss=D(0),
        stop_loss=None,
    )
    return order_request(
        idempotency_key=key,
        timestamp=timestamp,
        side=side,
        quantity=quantity,
        stop_loss=None,
        take_profit=None,
        risk_decision=decision,
    )


def spread_stats(**overrides: Any) -> SpreadStats:
    values: dict[str, Any] = {
        "closing": D("0.30"),
        "minimum": D("0.20"),
        "maximum": D("0.40"),
        "total": D("1.20"),
    }
    return SpreadStats(**(values | overrides))


def bar(**overrides: Any) -> Bar:
    values: dict[str, Any] = {
        "candle": candle(tick_volume=D(4)),
        "spread": spread_stats(),
        "bid_total": D("8002"),
        "suspect": False,
    }
    return Bar(**(values | overrides))


def timeframe_features(**overrides: Any) -> TimeframeFeatures:
    values: dict[str, Any] = {
        "timeframe": Timeframe.M1,
        "candle_close_time": NOW,
        "close": 2000.0,
        "body_ratio": 0.5,
        "upper_wick_ratio": 0.25,
        "lower_wick_ratio": 0.25,
    }
    return TimeframeFeatures(**(values | overrides))


def market_features(**overrides: Any) -> MarketFeatures:
    values: dict[str, Any] = {
        "symbol": SYMBOL,
        "timestamp": NOW,
        "tick_id": "tick-1",
        "feed_status": FeedStatus.OK,
        "spread": D("0.30"),
        "session_vwap": D("2000"),
        "timeframes": (timeframe_features(),),
    }
    return MarketFeatures(**(values | overrides))


def quality_limits(**overrides: Any) -> DataQualityLimits:
    values: dict[str, Any] = {
        "stale_after": timedelta(seconds=5),
        "unexpected_gap": timedelta(minutes=5),
        "maximum_spread": D("1.00"),
        "maximum_tick_move": D("0.01"),
        "maximum_rejected_rows": D("0.001"),
    }
    return DataQualityLimits(**(values | overrides))
