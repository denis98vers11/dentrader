from datetime import timedelta
from decimal import Decimal as D

import pytest

from core.domain.market import MarketTick
from core.market_data.validator import TickProblem, TickValidator, ValidatedTick
from tests import factories as make


def tick(seconds: int = 0, bid: str = "2000.00", spread: str = "0.30") -> MarketTick:
    return make.tick(
        timestamp=make.NOW + timedelta(seconds=seconds), bid=D(bid), ask=D(bid) + D(spread)
    )


def check_all(*ticks: MarketTick) -> list[ValidatedTick | TickProblem]:
    validator = TickValidator(make.SYMBOL, make.quality_limits())
    return [validator.check(item) for item in ticks]


def suspects(*ticks: MarketTick) -> list[bool]:
    results = check_all(*ticks)
    return [item.suspect for item in results if isinstance(item, ValidatedTick)]


def test_ordered_ticks_are_accepted_unchanged() -> None:
    first, second = tick(0), tick(1)
    assert check_all(first, second) == [ValidatedTick(first, False), ValidatedTick(second, False)]


def test_exact_repeat_is_a_duplicate_but_a_new_price_at_the_same_time_is_not() -> None:
    _, repeat, changed = check_all(tick(0), tick(0), tick(0, "2000.01"))
    assert repeat is TickProblem.DUPLICATE
    assert isinstance(changed, ValidatedTick)


def test_same_price_later_is_not_a_duplicate() -> None:
    assert all(isinstance(item, ValidatedTick) for item in check_all(tick(0), tick(1)))


def test_late_tick_is_rejected_and_does_not_become_the_reference() -> None:
    _, late, after = check_all(tick(5), tick(4, "1000.00"), tick(6))
    assert late is TickProblem.OUT_OF_ORDER
    assert after == ValidatedTick(tick(6), False)


def test_extreme_spread_is_flagged_above_the_limit_only() -> None:
    assert suspects(tick(0, spread="1.00"), tick(1, spread="1.01")) == [False, True]


def test_extreme_move_is_flagged_in_both_directions() -> None:
    # 1% of 2000 is exactly 20.
    assert suspects(tick(0), tick(1, "2020.00")) == [False, False]
    assert suspects(tick(0), tick(1, "2020.01")) == [False, True]
    assert suspects(tick(0), tick(1, "1979.99")) == [False, True]


def test_return_from_a_bad_price_is_flagged_too() -> None:
    assert suspects(tick(0), tick(1, "2100.00"), tick(2), tick(3)) == [False, True, True, False]


def test_wrong_symbol_is_a_programming_error() -> None:
    with pytest.raises(ValueError, match="XAUUSD"):
        check_all(make.tick(symbol="EURUSD"))
