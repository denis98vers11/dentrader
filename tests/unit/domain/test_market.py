from datetime import timedelta
from decimal import Decimal as D
from typing import Any

import pytest

from core.domain.enums import Timeframe
from core.domain.errors import DomainValidationError
from tests import factories as make


def test_spread() -> None:
    assert make.tick().spread == D("0.30")


def test_locked_quote_is_valid() -> None:
    assert make.tick(ask=D("2000.00")).spread == 0


@pytest.mark.parametrize(
    "bad", [{"ask": D("1999.99")}, {"bid": D(0)}, {"bid": D(-1)}, {"ask": D(0)}]
)
def test_invalid_quotes_are_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(DomainValidationError):
        make.tick(**bad)


@pytest.mark.parametrize(
    "bad",
    [
        {"high": D("2000.5")},
        {"low": D("2000.5")},
        {"high": D("1998")},
        {"low": D(0)},
        {"close_time": make.NOW},
        {"close_time": make.NOW + timedelta(minutes=5)},
        {"tick_volume": D(-1)},
    ],
)
def test_invalid_candles_are_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(DomainValidationError):
        make.candle(**bad)


@pytest.mark.parametrize(
    ("timeframe", "minutes"),
    [(Timeframe.M1, 1), (Timeframe.M5, 5), (Timeframe.M15, 15), (Timeframe.H1, 60)],
)
def test_candle_spans_its_timeframe(timeframe: Timeframe, minutes: int) -> None:
    close_time = make.NOW + timedelta(minutes=minutes)
    assert make.candle(timeframe=timeframe, close_time=close_time).close_time == close_time


def test_flat_candle_is_valid() -> None:
    price = D("2000")
    assert make.candle(open=price, high=price, low=price, close=price).high == price


def test_instrument_quantities_and_tick_value() -> None:
    spec = make.instrument()
    assert spec.tick_value == D("1.00")
    assert spec.is_valid_quantity(D("0.01"))
    assert spec.is_valid_quantity(D("0.25"))
    assert not spec.is_valid_quantity(D("0.005"))
    assert not spec.is_valid_quantity(D("0.015"))
    assert not spec.is_valid_quantity(D(0))


def test_minimum_lot_must_fit_the_lot_step() -> None:
    with pytest.raises(DomainValidationError, match="multiple of lot_step"):
        make.instrument(minimum_lot=D("0.015"))
