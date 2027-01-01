"""Recognises broker data that contradicts itself or the risk state.

Each function returns a short description of the problem, or None.
"""

from collections.abc import Sequence
from decimal import Decimal

from core.domain.portfolio import AccountSnapshot, Position
from core.domain.risk import RiskState

_TOLERANCE = Decimal("0.01")
"""Brokers round account values to cents."""


def account_problem(account: AccountSnapshot, positions: Sequence[Position] | None) -> str | None:
    if abs(account.equity - account.margin_used - account.margin_available) > _TOLERANCE:
        return "ACCOUNT_INCONSISTENT: margin does not add up to equity"
    if positions is not None and not positions:
        if abs(account.equity - account.balance) > _TOLERANCE:
            return "ACCOUNT_INCONSISTENT: equity differs from balance without a position"
        if account.margin_used > _TOLERANCE:
            return "ACCOUNT_INCONSISTENT: margin is used without a position"
    return None


def exposure_problem(state: RiskState, positions: Sequence[Position]) -> str | None:
    """Compare the broker's positions with the trade built from our own fills."""
    trade = state.open_trade
    expected = [] if trade is None else [(trade.symbol, trade.side, trade.quantity)]
    if [(p.symbol, p.side, p.quantity) for p in positions] != expected:
        return "UNKNOWN_POSITION: the broker's position does not match the recorded fills"
    if any(position.stop_loss is None for position in positions):
        return "POSITION_WITHOUT_STOP"
    return None
