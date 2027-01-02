from datetime import timedelta
from decimal import Decimal as D

import pytest

from adapters.brokers.paper import LimitedFill, PaperBroker
from core.domain.enums import OrderStatus, Side
from core.domain.errors import DomainValidationError
from core.domain.market import MarketTick
from core.domain.orders import Order
from tests import factories as make


def tick_at(seconds: int, bid: str) -> MarketTick:
    return make.tick(
        tick_id=f"t{seconds}",
        timestamp=make.NOW + timedelta(seconds=seconds),
        bid=D(bid),
        ask=D(bid) + D("0.30"),
    )


async def ordered(side: Side, worst: str) -> tuple[PaperBroker, Order]:
    """An entry ordered at 2000.00 / 2000.30, with 0.10 slippage."""
    broker = make.paper_broker(
        costs=make.execution_costs(latency=timedelta(0)), fill_model=LimitedFill(D("0.04"))
    )
    await broker.connect()
    broker.process_tick(tick_at(0, "2000.00"))
    stop = D(1995) if side is Side.BUY else D(2005)
    decision = make.risk_decision(side=side, stop_loss=stop, worst_price=D(worst))
    request = make.order_request(
        side=side,
        stop_loss=stop,
        take_profit=None,
        risk_decision=decision,
        worst_price=D(worst),
    )
    return broker, await broker.submit_order(request)


@pytest.mark.parametrize(
    ("side", "worst", "still_good", "too_bad"),
    [
        (Side.BUY, "2000.60", "2000.20", "2000.21"),
        (Side.SELL, "1999.70", "1999.80", "1999.79"),
    ],
)
async def test_entry_never_fills_beyond_its_worst_price(
    side: Side, worst: str, still_good: str, too_bad: str
) -> None:
    broker, order = await ordered(side, worst)
    (fill,) = broker.process_tick(tick_at(1, still_good))
    assert fill.price == D(worst)
    assert broker.process_tick(tick_at(2, too_bad)) == ()
    rest = await broker.get_order(order.order_id)
    assert (rest.status, rest.filled_quantity) == (OrderStatus.CANCELLED, D("0.04"))
    # It stays cancelled when the price returns, and the part that was filled keeps its stop.
    assert broker.process_tick(tick_at(3, "2000.00")) == ()
    (position,) = await broker.get_positions()
    assert (position.quantity, position.stop_loss) == (D("0.04"), order.request.stop_loss)


async def test_a_better_price_always_fills() -> None:
    broker, _ = await ordered(Side.BUY, "2000.60")
    assert broker.process_tick(tick_at(1, "1997.00"))[0].price == D("1997.40")


def test_order_must_carry_the_approved_worst_price() -> None:
    decision = make.risk_decision(worst_price=D("2000.60"))
    for worst in (None, D("2001.00")):
        with pytest.raises(DomainValidationError, match="worst_price"):
            make.order_request(risk_decision=decision, worst_price=worst)


def test_exits_and_rejections_have_no_worst_price() -> None:
    with pytest.raises(DomainValidationError, match="worst_price"):
        make.risk_decision(reduce_only=True, worst_price=D(2000))
    with pytest.raises(DomainValidationError, match="worst_price"):
        make.risk_decision(
            approved=False, approved_quantity=D(0), maximum_loss=D(0), worst_price=D(2000)
        )
