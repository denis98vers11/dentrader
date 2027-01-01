import random
from datetime import timedelta
from decimal import Decimal as D
from fractions import Fraction as F

import pytest

from core.domain.enums import Side
from core.domain.orders import Fill
from core.domain.portfolio import ClosedTrade, OpenTrade
from core.portfolio.trades import apply_fill
from tests import factories as make

OUNCES = D(100)


def fill(seconds: int, side: Side, quantity: str, price: str, commission: str = "0") -> Fill:
    return make.fill(
        fill_id=f"fill-{seconds}",
        side=side,
        quantity=D(quantity),
        price=D(price),
        commission=D(commission),
        timestamp=make.NOW + timedelta(seconds=seconds),
    )


def run(*fills: Fill) -> OpenTrade | ClosedTrade:
    trade: OpenTrade | ClosedTrade | None = None
    for item in fills:
        assert not isinstance(trade, ClosedTrade)
        trade = apply_fill(trade, item, OUNCES)
    assert trade is not None
    return trade


def test_simple_trades_by_hand() -> None:
    won = run(
        fill(0, Side.BUY, "0.10", "2000.00", "0.35"), fill(9, Side.SELL, "0.10", "2003.00", "0.35")
    )
    assert won == make.closed_trade(
        gross_result=D(30), commission=D("0.70"), closed_at=make.NOW + timedelta(seconds=9)
    )
    lost = run(fill(0, Side.SELL, "0.10", "2000.00"), fill(1, Side.BUY, "0.10", "2003.00"))
    assert isinstance(lost, ClosedTrade)
    assert (lost.side, lost.net_result) == (Side.SELL, D(-30))


def test_partial_entries_and_exits_are_one_trade() -> None:
    fills = [
        fill(0, Side.BUY, "0.04", "2000.00", "0.10"),
        fill(1, Side.BUY, "0.06", "2001.00", "0.10"),
        fill(2, Side.SELL, "0.03", "2002.00", "0.10"),
        fill(3, Side.SELL, "0.07", "1999.00", "0.10"),
    ]
    still_open = run(*fills[:3])
    assert isinstance(still_open, OpenTrade)
    assert (still_open.quantity, still_open.entered_quantity) == (D("0.07"), D("0.10"))
    closed = run(*fills)
    assert isinstance(closed, ClosedTrade)
    # Bought for 8000 + 12006, sold for 6006 + 13993.
    assert (closed.quantity, closed.gross_result) == (D("0.10"), D(-7))
    assert closed.net_result == D("-7.40")


def test_commission_can_turn_a_gain_into_a_loss() -> None:
    trade = run(
        fill(0, Side.BUY, "0.10", "2000.00", "3"), fill(1, Side.SELL, "0.10", "2000.50", "3")
    )
    assert isinstance(trade, ClosedTrade)
    assert (trade.gross_result, trade.net_result) == (D(5), D(-1))


def test_fills_that_do_not_fit_are_errors() -> None:
    trade = run(fill(5, Side.BUY, "0.10", "2000.00"))
    assert isinstance(trade, OpenTrade)
    with pytest.raises(ValueError, match="reverse"):
        apply_fill(trade, fill(6, Side.SELL, "0.11", "2000.00"), OUNCES)
    with pytest.raises(ValueError, match="older"):
        apply_fill(trade, fill(4, Side.SELL, "0.10", "2000.00"), OUNCES)
    with pytest.raises(ValueError, match="EURUSD"):
        apply_fill(trade, make.fill(symbol="EURUSD"), OUNCES)


@pytest.mark.parametrize("seed", range(20))
def test_result_is_exactly_the_difference_of_all_cash_flows(seed: int) -> None:
    rng = random.Random(seed)
    side = rng.choice(list(Side))
    trade: OpenTrade | ClosedTrade | None = None
    lots, expected, seconds = 0, F(0), 0
    while not isinstance(trade, ClosedTrade):
        seconds += 1
        entering = lots == 0 or (seconds < 30 and rng.random() < 0.5)
        quantity = rng.randint(1, 20) if entering else rng.randint(1, lots)
        price, fee = D(rng.randint(190000, 210000)) / 100, D(rng.randint(0, 50)) / 100
        fill_side = side if entering else side.opposite
        item = fill(seconds, fill_side, str(D(quantity) / 100), str(price), str(fee))
        trade = apply_fill(trade, item, OUNCES)
        lots += quantity if entering else -quantity
        expected += F(price) * quantity * (1 if fill_side is Side.SELL else -1) - F(fee)
    assert lots == 0
    assert F(trade.net_result) == expected
