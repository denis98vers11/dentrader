from decimal import Decimal as D
from typing import Any

import pytest

from core.domain.errors import DomainValidationError
from tests import factories as make


def test_bar_reports_tick_count_and_average_spread() -> None:
    bar = make.bar()
    assert bar.tick_count == 4
    assert bar.average_spread == D("0.30")


def test_single_tick_bar_is_valid() -> None:
    price, spread = D("2000"), D("0.30")
    bar = make.bar(
        candle=make.candle(open=price, high=price, low=price, close=price, tick_volume=D(1)),
        spread=make.spread_stats(closing=spread, minimum=spread, maximum=spread, total=spread),
        bid_total=price,
    )
    assert bar.average_spread == spread


@pytest.mark.parametrize("volume", [None, D(0), D("1.5")])
def test_bar_needs_a_whole_tick_count(volume: D | None) -> None:
    with pytest.raises(DomainValidationError, match="tick_volume"):
        make.bar(candle=make.candle(tick_volume=volume))


@pytest.mark.parametrize(
    "bad",
    [
        {"bid_total": D("7995.99")},  # below 4 x the low of 1999
        {"bid_total": D("8008.01")},  # above 4 x the high of 2002
        {"spread": make.spread_stats(total=D("0.79"))},
        {"spread": make.spread_stats(total=D("1.61"))},
        {"suspect": 1},
        {"candle": None},
        {"spread": None},
    ],
)
def test_inconsistent_bars_are_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(DomainValidationError):
        make.bar(**bad)


@pytest.mark.parametrize(
    "bad", [{"closing": D("0.19")}, {"closing": D("0.41")}, {"minimum": D("-0.01")}]
)
def test_inconsistent_spreads_are_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(DomainValidationError):
        make.spread_stats(**bad)
