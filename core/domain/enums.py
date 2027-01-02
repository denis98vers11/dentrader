"""Enumerations shared across the domain."""

from datetime import timedelta
from enum import Enum


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"

    @property
    def opposite(self) -> "Side":
        return Side.SELL if self is Side.BUY else Side.BUY


class SignalAction(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    NO_TRADE = "NO_TRADE"

    @property
    def side(self) -> Side | None:
        """The order side this action implies, or None for NO_TRADE."""
        return None if self is SignalAction.NO_TRADE else Side(self.value)


class OrderType(str, Enum):
    MARKET = "MARKET"


class OrderStatus(str, Enum):
    CREATED = "CREATED"
    SUBMITTED = "SUBMITTED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"


class FillReason(str, Enum):
    """Why an execution happened. Every reason except ORDER is an exit attached to the position."""

    ORDER = "ORDER"
    STOP_LOSS = "STOP_LOSS"
    TAKE_PROFIT = "TAKE_PROFIT"


class FeedStatus(str, Enum):
    """Health of the market data behind a decision. Only OK permits a new trade."""

    OK = "OK"
    STALE = "STALE"
    SUSPECT = "SUSPECT"
    DISCONNECTED = "DISCONNECTED"


class RiskReason(str, Enum):
    """Why the Risk Engine approved or refused. Every refusal has its own code."""

    WITHIN_LIMITS = "WITHIN_LIMITS"
    EXIT = "EXIT"

    # Switches
    KILL_SWITCH = "KILL_SWITCH"
    DAILY_LOSS_LIMIT = "DAILY_LOSS_LIMIT"
    LOSS_PAUSE = "LOSS_PAUSE"
    RISK_STATE_UNAVAILABLE = "RISK_STATE_UNAVAILABLE"

    # Market data
    FEED_NOT_OK = "FEED_NOT_OK"
    SIGNAL_EXPIRED = "SIGNAL_EXPIRED"
    SPREAD_TOO_WIDE = "SPREAD_TOO_WIDE"
    MARKET_CLOSED = "MARKET_CLOSED"
    MARKET_CLOSING = "MARKET_CLOSING"

    # Account and exposure
    ACCOUNT_UNAVAILABLE = "ACCOUNT_UNAVAILABLE"
    ACCOUNT_INCONSISTENT = "ACCOUNT_INCONSISTENT"
    NO_EQUITY = "NO_EQUITY"
    INSUFFICIENT_MARGIN = "INSUFFICIENT_MARGIN"
    POSITION_ALREADY_OPEN = "POSITION_ALREADY_OPEN"
    ENTRY_ALREADY_PENDING = "ENTRY_ALREADY_PENDING"
    EXPOSURE_UNKNOWN = "EXPOSURE_UNKNOWN"

    # Trade
    STOP_MISSING = "STOP_MISSING"
    STOP_WRONG_SIDE = "STOP_WRONG_SIDE"
    STOP_TOO_CLOSE = "STOP_TOO_CLOSE"
    INSTRUMENT_UNAVAILABLE = "INSTRUMENT_UNAVAILABLE"
    BELOW_MINIMUM_LOT = "BELOW_MINIMUM_LOT"
    NO_POSITION_TO_REDUCE = "NO_POSITION_TO_REDUCE"


class MarketRegime(str, Enum):
    """The state of the market. UNKNOWN never permits a new trade."""

    TRENDING_UP = "TRENDING_UP"
    TRENDING_DOWN = "TRENDING_DOWN"
    RANGING = "RANGING"
    HIGH_VOLATILITY = "HIGH_VOLATILITY"
    LOW_VOLATILITY = "LOW_VOLATILITY"
    BREAKOUT = "BREAKOUT"
    UNKNOWN = "UNKNOWN"


class Timeframe(str, Enum):
    M1 = "M1"
    M5 = "M5"
    M15 = "M15"
    H1 = "H1"

    @property
    def duration(self) -> timedelta:
        return _DURATIONS[self]


_DURATIONS = {
    Timeframe.M1: timedelta(minutes=1),
    Timeframe.M5: timedelta(minutes=5),
    Timeframe.M15: timedelta(minutes=15),
    Timeframe.H1: timedelta(hours=1),
}
