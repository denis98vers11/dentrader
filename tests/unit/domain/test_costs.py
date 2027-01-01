from datetime import timedelta
from decimal import Decimal as D
from typing import Any

import pytest

from core.domain.errors import DomainValidationError
from tests import factories as make


def test_costs_and_latency_may_be_zero() -> None:
    zero = D(0)
    costs = make.execution_costs(
        market_slippage=zero, stop_slippage=zero, commission_per_lot=zero, latency=timedelta(0)
    )
    assert costs.largest_round_trip_slippage == 0


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("market_slippage", D("-0.01")),
        ("stop_slippage", D("-0.01")),
        ("commission_per_lot", D(-7)),
        ("latency", timedelta(microseconds=-1)),
        ("latency", timedelta(seconds=10, microseconds=1)),
        ("latency", 0.5),
    ],
)
def test_impossible_costs_are_refused(field: str, value: Any) -> None:
    with pytest.raises(DomainValidationError, match=field):
        make.execution_costs(**{field: value})


@pytest.mark.parametrize(
    ("market", "stop", "total"), [("0.10", "0.20", "0.30"), ("0.15", "0.05", "0.30")]
)
def test_round_trip_uses_the_more_expensive_exit(market: str, stop: str, total: str) -> None:
    costs = make.execution_costs(market_slippage=D(market), stop_slippage=D(stop))
    assert costs.largest_round_trip_slippage == D(total)
