"""Turns fills into completed trades."""

from dataclasses import replace
from decimal import Decimal

from core.domain.enums import Side
from core.domain.orders import Fill
from core.domain.portfolio import ClosedTrade, OpenTrade
from core.domain.validation import ZERO, require_positive


def apply_fill(
    trade: OpenTrade | None, fill: Fill, contract_size: Decimal
) -> OpenTrade | ClosedTrade:
    """Add a fill to the open trade, or start one. Returns a ClosedTrade once it is flat.

    A fill that does not fit raises ValueError. One that would reverse the position is such a
    fill, because no order in this system may do that.
    """
    require_positive("contract_size", contract_size)
    value = fill.price * fill.quantity * contract_size
    cash = value if fill.side is Side.SELL else -value
    if trade is None:
        return OpenTrade(
            symbol=fill.symbol,
            side=fill.side,
            quantity=fill.quantity,
            entered_quantity=fill.quantity,
            cash=cash,
            commission=fill.commission,
            opened_at=fill.timestamp,
            updated_at=fill.timestamp,
        )
    if fill.symbol != trade.symbol:
        raise ValueError(f"fill {fill.fill_id} is for {fill.symbol}, not {trade.symbol}")
    if fill.timestamp < trade.updated_at:
        raise ValueError(f"fill {fill.fill_id} is older than the last one")
    is_entry = fill.side is trade.side
    remaining = trade.quantity + fill.quantity if is_entry else trade.quantity - fill.quantity
    if remaining < ZERO:
        raise ValueError(f"fill {fill.fill_id} would reverse the position")
    cash += trade.cash
    commission = trade.commission + fill.commission
    if remaining == ZERO:
        return ClosedTrade(
            symbol=trade.symbol,
            side=trade.side,
            quantity=trade.entered_quantity,
            gross_result=cash,
            commission=commission,
            opened_at=trade.opened_at,
            closed_at=fill.timestamp,
        )
    return replace(
        trade,
        quantity=remaining,
        entered_quantity=trade.entered_quantity + (fill.quantity if is_entry else ZERO),
        cash=cash,
        commission=commission,
        updated_at=fill.timestamp,
    )
