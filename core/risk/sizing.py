"""Calculates how many lots may be traded. Formula and limits: docs/RISK_POLICY.md."""

from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal, localcontext

from core.domain.enums import RiskReason, Side
from core.domain.instrument import InstrumentSpec
from core.domain.market import MarketTick
from core.domain.portfolio import AccountSnapshot
from core.domain.risk import RiskLimits
from core.domain.validation import ZERO, require_positive

# Enough digits to keep every product exact, so rounding can never raise the size.
_PRECISION = 100


@dataclass(frozen=True, slots=True, kw_only=True)
class PositionSize:
    """maximum_loss and margin are in the account currency, for the whole quantity.

    maximum_loss includes the spread, the slippage allowance, the entry deviation and commission.
    A price that jumps past the stop can still cost more. So can one that moves away before the
    entry fills, but only if there is no worst_price.
    """

    quantity: Decimal
    maximum_loss: Decimal
    margin: Decimal
    worst_price: Decimal | None = None


def size_position(
    *,
    side: Side,
    stop_loss: Decimal,
    quote: MarketTick,
    account: AccountSnapshot,
    instrument: InstrumentSpec,
    margin_rate: Decimal,
    limits: RiskLimits,
) -> PositionSize | RiskReason:
    """Return the largest permitted position, or the reason why there is none."""
    require_positive("stop_loss", stop_loss)
    require_positive("margin_rate", margin_rate)
    # Without the right specification and currency, no amount below would mean anything.
    if quote.symbol != instrument.symbol or account.currency != instrument.quote_currency:
        return RiskReason.INSTRUMENT_UNAVAILABLE
    if account.equity <= ZERO:
        return RiskReason.NO_EQUITY

    with localcontext(prec=_PRECISION):
        # A buy enters at the ask and is stopped out at the bid; a sell the other way round.
        if side is Side.BUY:
            entry, room = quote.ask, quote.bid - stop_loss
        else:
            entry, room = quote.bid, stop_loss - quote.ask
        if room <= ZERO:
            return RiskReason.STOP_WRONG_SIDE
        if room < limits.minimum_stop_distance:
            return RiskReason.STOP_TOO_CLOSE

        # Part of a tick counts as a whole one, as the broker may move the stop to a valid price.
        deviation = limits.maximum_entry_deviation or ZERO
        distance = room + quote.spread + limits.slippage_allowance + deviation
        ticks = (distance / instrument.tick_size).to_integral_value(ROUND_CEILING)
        loss_per_lot = ticks * instrument.tick_value + limits.commission_per_lot

        budget = account.equity * limits.risk_per_trade
        step = instrument.lot_step
        steps = min(budget // (loss_per_lot * step), limits.maximum_lots // step)
        quantity = steps * step
        if quantity < instrument.minimum_lot:
            return RiskReason.BELOW_MINIMUM_LOT

        # A buy may fill higher than the current price, which needs more margin.
        worst_entry = entry + limits.slippage_allowance + deviation
        margin = worst_entry * quantity * instrument.contract_size * margin_rate
        if margin > account.margin_available:
            return RiskReason.INSUFFICIENT_MARGIN
        worst_price = None
        if limits.maximum_entry_deviation is not None:
            worst_price = entry + deviation if side is Side.BUY else entry - deviation
            if worst_price <= ZERO:
                return RiskReason.INSTRUMENT_UNAVAILABLE
        return PositionSize(
            quantity=quantity,
            maximum_loss=quantity * loss_per_lot,
            margin=margin,
            worst_price=worst_price,
        )
