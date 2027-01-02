"""The strategies that exist. Adding one here makes it available to backtests and decisions."""

from decimal import Decimal

from core.strategies.base import Strategy
from core.strategies.breakout import AtrVolatilityExpansion, DonchianBreakout, SqueezeBreakout
from core.strategies.reversion import BollingerMeanReversion, RsiReversal, VwapMeanReversion
from core.strategies.trend import EmaMomentum, EmaPullback


def all_strategies(tick_size: Decimal) -> tuple[Strategy, ...]:
    """Return every strategy of spec section 10 with its default parameters."""
    return (
        VwapMeanReversion(tick_size),
        EmaMomentum(tick_size),
        EmaPullback(tick_size),
        SqueezeBreakout(tick_size),
        BollingerMeanReversion(tick_size),
        RsiReversal(tick_size),
        AtrVolatilityExpansion(tick_size),
        DonchianBreakout(tick_size),
    )
