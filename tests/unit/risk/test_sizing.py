import random
from decimal import Decimal as D
from fractions import Fraction as F
from typing import Any

import pytest

from core.domain.enums import RiskReason, Side
from core.domain.errors import DomainValidationError
from core.risk.sizing import PositionSize, size_position
from tests import factories as make

BID, ASK = D("2000.00"), D("2000.30")


def size(**overrides: Any) -> PositionSize | RiskReason:
    """A buy with 10,000 USD equity at 2000.00 / 2000.30 unless overridden."""
    values: dict[str, Any] = {
        "side": Side.BUY,
        "stop_loss": D("1998.30"),
        "quote": make.tick(bid=BID, ask=ASK),
        "account": account(),
        "instrument": make.instrument(),
        "margin_rate": D("0.05"),
        "limits": make.risk_limits(),
    }
    return size_position(**(values | overrides))


def account(equity: str = "10000", available: str | None = None, currency: str = "USD") -> Any:
    return make.account(
        balance=D(equity),
        equity=D(equity),
        margin_used=D(0),
        margin_available=D(available or equity),
        currency=currency,
    )


def sized(**overrides: Any) -> PositionSize:
    result = size(**overrides)
    assert isinstance(result, PositionSize), result
    return result


# Hand calculations


def test_example_from_the_plan() -> None:
    # Entry 2000.30 to stop 1998.30 is 2.00; plus 0.40 slippage and 7 USD commission: 247 per lot.
    # 25 USD / 247 = 0.101, rounded down. Margin: 2000.70 x 10 oz x 5%.
    assert sized() == PositionSize(quantity=D("0.10"), maximum_loss=D("24.70"), margin=D("1000.35"))


@pytest.mark.parametrize(
    ("side", "stop", "worst"), [(Side.BUY, "1998.30", "2000.60"), (Side.SELL, "2002.00", "1999.70")]
)
def test_entry_deviation_is_part_of_the_loss(side: Side, stop: str, worst: str) -> None:
    limits = make.risk_limits(maximum_entry_deviation=D("0.30"))
    result = sized(side=side, stop_loss=D(stop), limits=limits)
    # 2.00 + 0.40 + 0.30 is 2.70, so 277 USD per lot with commission.
    assert (result.quantity, result.maximum_loss) == (D("0.09"), D("24.93"))
    assert result.worst_price == D(worst)


def test_sell_is_the_mirror_image() -> None:
    # Entry 2000.00 to stop 2002.00 is also 2.00.
    result = sized(side=Side.SELL, stop_loss=D("2002.00"))
    assert (result.quantity, result.maximum_loss) == (D("0.10"), D("24.70"))


def test_every_cost_reduces_the_size() -> None:
    limits = {"maximum_lots": D("100"), "commission_per_lot": D(0)}
    big = account("1000000")  # budget 2,500 USD
    base = sized(account=big, limits=make.risk_limits(**limits))
    assert base.quantity == D("10.41")  # 2500 / 240
    spread = make.tick(bid=D("1999.70"), ask=ASK)
    assert sized(account=big, limits=make.risk_limits(**limits), quote=spread) == base
    wider = make.tick(bid=BID, ask=D("2000.80"))
    cases: list[tuple[dict[str, Any], str]] = [
        ({"quote": wider, "limits": make.risk_limits(**limits)}, "8.62"),  # 2500 / 290
        (
            {"limits": make.risk_limits(**(limits | {"slippage_allowance": D("0.90")}))},
            "8.62",
        ),
        ({"limits": make.risk_limits(**(limits | {"commission_per_lot": D("50")}))}, "8.62"),
    ]
    for changes, expected in cases:
        assert sized(account=big, **changes).quantity == D(expected)


def test_part_of_a_tick_counts_as_a_whole_one() -> None:
    on_grid = sized(stop_loss=D("1998.29"))
    assert sized(stop_loss=D("1998.299")) == on_grid
    assert on_grid.maximum_loss == D("24.80")


def test_budget_that_fits_exactly_is_used_completely() -> None:
    exact = sized(account=account("9880"))  # budget 24.70
    assert exact.quantity == D("0.10")
    assert sized(account=account("9879.99")).quantity == D("0.09")


def test_rounding_never_raises_the_size() -> None:
    """With the default 28 digits this budget would be rounded up to exactly 24.70."""
    almost = "9879." + "9" * 40
    assert sized(account=account(almost)).quantity == D("0.09")


# Limits


def test_size_is_capped_at_the_maximum() -> None:
    assert sized(account=account("1000000")).quantity == D("1.00")
    capped = sized(account=account("1000000"), limits=make.risk_limits(maximum_lots=D("0.50")))
    assert capped.quantity == D("0.50")
    assert capped.maximum_loss == D("123.50")


def test_lot_step_and_minimum_are_respected() -> None:
    coarse = make.instrument(minimum_lot=D("0.05"), lot_step=D("0.05"))
    assert sized(instrument=coarse, account=account("9000")).quantity == D("0.05")
    assert size(instrument=coarse, account=account("4939")) is RiskReason.BELOW_MINIMUM_LOT
    assert sized(instrument=coarse, account=account("4940")).quantity == D("0.05")


def test_small_account_is_refused_instead_of_risking_more() -> None:
    assert sized(account=account("988")).quantity == D("0.01")
    assert size(account=account("987.99")) is RiskReason.BELOW_MINIMUM_LOT


def test_margin_must_cover_the_position_including_slippage() -> None:
    assert sized(account=account(available="1000.35")).margin == D("1000.35")
    for available in ("1000.34", "0", "-5"):
        refused = size(account=account(available=available))
        assert refused is RiskReason.INSUFFICIENT_MARGIN


@pytest.mark.parametrize(
    ("side", "stop", "expected"),
    [
        (Side.BUY, "1999.00", None),
        (Side.BUY, "1999.01", RiskReason.STOP_TOO_CLOSE),
        (Side.BUY, "2000.00", RiskReason.STOP_WRONG_SIDE),
        (Side.BUY, "2000.10", RiskReason.STOP_WRONG_SIDE),  # inside the spread
        (Side.BUY, "2002.00", RiskReason.STOP_WRONG_SIDE),
        (Side.SELL, "2001.30", None),
        (Side.SELL, "2001.29", RiskReason.STOP_TOO_CLOSE),
        (Side.SELL, "2000.30", RiskReason.STOP_WRONG_SIDE),
        (Side.SELL, "2000.10", RiskReason.STOP_WRONG_SIDE),
        (Side.SELL, "1998.00", RiskReason.STOP_WRONG_SIDE),
    ],
)
def test_stop_must_be_beyond_the_closing_price(
    side: Side, stop: str, expected: RiskReason | None
) -> None:
    result = size(side=side, stop_loss=D(stop))
    assert isinstance(result, PositionSize) if expected is None else result is expected


def test_wrong_currency_symbol_or_equity_is_refused() -> None:
    assert size(account=account(currency="EUR")) is RiskReason.INSTRUMENT_UNAVAILABLE
    other = make.instrument(symbol="XAGUSD")
    assert size(instrument=other) is RiskReason.INSTRUMENT_UNAVAILABLE
    for equity in ("0", "-100"):
        assert size(account=account(equity)) is RiskReason.NO_EQUITY


def test_size_depends_on_equity_and_not_on_balance() -> None:
    values = {"margin_used": D(0), "margin_available": D("10000"), "equity": D("5000")}
    for balance in ("10000", "1000"):
        result = sized(account=make.account(**values, balance=D(balance)))
        assert result.quantity == D("0.05")


@pytest.mark.parametrize("name", ["stop_loss", "margin_rate"])
def test_invalid_numbers_are_errors(name: str) -> None:
    for bad in (D(0), D(-1), D("NaN"), 1.5):
        with pytest.raises(DomainValidationError, match=name):
            size(**{name: bad})


# Random cases against exact fractions


@pytest.mark.parametrize("seed", range(5))
def test_size_is_the_largest_that_keeps_every_limit(seed: int) -> None:
    rng = random.Random(seed)
    accepted = 0
    for _ in range(1000):
        bid = D(rng.randint(100000, 500000)) / 100
        spread, room = D(rng.randint(0, 100)) / 100, D(rng.randint(100, 3000)) / 100
        side = rng.choice(list(Side))
        quote = make.tick(bid=bid, ask=bid + spread)
        stop = bid - room if side is Side.BUY else quote.ask + room
        step = rng.choice([D("0.01"), D("0.1")])
        spec = make.instrument(
            contract_size=rng.choice([D(1), D(10), D(100)]), minimum_lot=step, lot_step=step
        )
        limits = make.risk_limits(
            risk_per_trade=D(rng.randint(1, 100)) / 10000,
            slippage_allowance=D(rng.randint(1, 100)) / 100,
            commission_per_lot=D(rng.randint(0, 1000)) / 100,
            maximum_lots=step * rng.randint(1, 500),
        )
        equity = D(rng.randint(10000, 100000000)) / 100
        result = size(
            side=side,
            stop_loss=stop,
            quote=quote,
            account=account(str(equity), available="1e12"),
            instrument=spec,
            limits=limits,
        )
        distance = F(room) + F(spread) + F(limits.slippage_allowance)
        per_lot = distance * F(spec.contract_size) + F(limits.commission_per_lot)
        budget = F(equity) * F(limits.risk_per_trade)
        if result is RiskReason.BELOW_MINIMUM_LOT:
            assert F(step) * per_lot > budget
            continue
        assert isinstance(result, PositionSize)
        accepted += 1
        quantity = F(result.quantity)
        assert spec.is_valid_quantity(result.quantity)
        assert F(result.maximum_loss) == quantity * per_lot <= budget
        assert quantity <= F(limits.maximum_lots)
        larger = quantity + F(step)
        assert larger * per_lot > budget or larger > F(limits.maximum_lots)
    assert accepted > 300
