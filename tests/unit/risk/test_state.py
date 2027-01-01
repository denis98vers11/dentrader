from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal as D
from typing import Any

import pytest

from core.domain.enums import Side
from core.domain.orders import Fill
from core.domain.risk import RiskState
from core.market_data.sessions import NEW_YORK
from core.risk.state import UpdateError, is_paused, remaining_daily_loss, start_state, update_state
from tests import factories as make

LIMITS = make.risk_limits()
MINUTE = timedelta(minutes=1)


def ny(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=NEW_YORK)


START = ny("2027-01-05 10:00")


def begin(moment: datetime = START, equity: str = "10000") -> RiskState:
    return start_state(make.account(timestamp=moment, equity=D(equity)))


def update(
    state: RiskState, moment: datetime, equity: str, *fills: Fill, **other: Any
) -> RiskState:
    return update_state(
        state,
        account=make.account(timestamp=moment, equity=D(equity), **other),
        fills=fills,
        contract_size=D(100),
        limits=LIMITS,
    )


def trade(moment: datetime, result: str) -> list[Fill]:
    """A 0.01 lot buy and its exit, both at this moment, with the given result in USD."""
    return [
        make.fill(quantity=D("0.01"), price=D(2000), timestamp=moment),
        make.fill(side=Side.SELL, quantity=D("0.01"), price=D(2000) + D(result), timestamp=moment),
    ]


# Daily loss


def test_limit_is_reached_at_exactly_one_percent() -> None:
    state = update(begin(), START + MINUTE, "9900.01")
    assert not state.daily_limit_hit
    assert remaining_daily_loss(state, LIMITS) == D("0.01")
    state = update(state, START + 2 * MINUTE, "9900.00")
    assert state.daily_limit_hit
    assert remaining_daily_loss(state, LIMITS) == 0


def test_limit_stays_hit_after_a_recovery_until_the_reset() -> None:
    state = update(begin(), START + MINUTE, "9890")
    state = update(state, START + 2 * MINUTE, "10500")
    assert state.daily_limit_hit
    assert remaining_daily_loss(state, LIMITS) == 0
    state = update(state, ny("2027-01-05 16:59"), "10500")
    assert state.daily_limit_hit
    state = update(state, ny("2027-01-05 17:00"), "10500")
    assert not state.daily_limit_hit
    assert state.starting_equity == D(10500)


def test_allowance_is_fixed_at_the_reset_and_gains_add_room() -> None:
    state = update(begin(), START + MINUTE, "10050")
    assert remaining_daily_loss(state, LIMITS) == D(150)
    assert not update(state, START + 2 * MINUTE, "9900.01").daily_limit_hit


@pytest.mark.parametrize(
    ("close", "reopen"),
    [
        ("2027-01-05 17:00", "2027-01-05 18:00"),
        ("2027-01-08 17:00", "2027-01-10 18:00"),
        ("2027-03-12 17:00", "2027-03-14 18:00"),  # clocks go forward
        ("2027-11-05 17:00", "2027-11-07 18:00"),  # clocks go back
    ],
    ids=["daily-break", "weekend", "spring", "autumn"],
)
def test_price_jump_over_a_closure_counts_towards_the_new_day(close: str, reopen: str) -> None:
    state = begin(ny(close) - MINUTE)
    state = update(state, ny(reopen), "9900")
    assert state.starting_equity == D(10000)
    assert state.daily_limit_hit
    assert state.session_start < state.updated_at


@pytest.mark.parametrize(
    ("last", "back"),
    [
        ("2027-01-05 10:00", "2027-01-07 10:00"),  # a whole session missed
        ("2027-01-05 10:00", "2027-01-05 18:00"),  # only the hours before the reset
        ("2027-01-05 16:54", "2027-01-05 20:00"),
    ],
)
def test_higher_equity_is_used_if_trading_time_was_missed(last: str, back: str) -> None:
    risen = update(begin(ny(last)), ny(back), "10500")
    assert risen.starting_equity == D(10500)
    fallen = update(begin(ny(last)), ny(back), "9700")
    assert (fallen.starting_equity, fallen.daily_limit_hit) == (D(10000), True)


def test_five_missing_minutes_before_the_reset_are_tolerated() -> None:
    state = update(begin(ny("2027-01-05 16:55")), ny("2027-01-05 20:00"), "10500")
    assert state.starting_equity == D(10000)


def test_short_absence_within_the_day_keeps_the_starting_equity() -> None:
    state = update(begin(), START + timedelta(hours=5), "9950")
    assert state.starting_equity == D(10000)
    assert remaining_daily_loss(state, LIMITS) == D(50)


def test_account_without_equity_stays_blocked_until_it_has_some() -> None:
    state = update(begin(), START + MINUTE, "-5")
    for day in (1, 2):
        state = update(state, START + timedelta(days=day), "-5")
        assert state.daily_limit_hit
    state = update(state, START + timedelta(days=2, hours=1), "5000")
    assert (state.starting_equity, state.daily_limit_hit) == (D(5000), False)
    with pytest.raises(ValueError, match="starting_equity"):
        begin(equity="0")


# Loss count and pause


def after(*results: str) -> RiskState:
    """One trade per minute with these results."""
    state = begin()
    for index, result in enumerate(results, start=1):
        moment = START + index * MINUTE
        state = update(state, moment, "10000", *trade(moment, result))
    return state


@pytest.mark.parametrize(
    ("results", "count"),
    [
        (["-1"], 1),
        (["-1", "-1"], 2),
        (["-1", "-1", "1"], 0),
        (["-1", "-1", "1", "-1"], 1),
        (["-1", "0", "-1"], 2),  # break-even changes nothing
        (["0"], 0),
    ],
)
def test_loss_count(results: list[str], count: int) -> None:
    state = after(*results)
    assert state.consecutive_losses == count
    assert state.paused_until is None


def test_third_loss_pauses_for_exactly_one_hour() -> None:
    state = after("-1", "-1", "-1")
    closed = START + 3 * MINUTE
    assert state.paused_until == closed + 60 * MINUTE
    almost = closed + 60 * MINUTE - timedelta(microseconds=1)
    assert is_paused(state, almost)
    state = update(state, almost, "10000")
    assert (state.consecutive_losses, is_paused(state, almost)) == (3, True)
    end = closed + 60 * MINUTE
    assert not is_paused(state, end)
    state = update(state, end, "10000")
    assert (state.consecutive_losses, state.paused_until) == (0, None)


def test_losses_after_a_pause_start_from_zero() -> None:
    state = after("-1", "-1", "-1")
    moment = START + 70 * MINUTE
    state = update(state, moment, "10000", *trade(moment, "-1"))
    assert (state.consecutive_losses, state.paused_until) == (1, None)


def test_daily_reset_clears_the_count_but_not_a_running_pause() -> None:
    late = ny("2027-01-05 16:58")
    state = begin(late)
    state = update(state, late, "10000", *trade(late, "-1"), *trade(late, "-1"))
    assert update(state, late + 2 * MINUTE, "10000").consecutive_losses == 0
    state = update(state, late, "10000", *trade(late, "-1"))
    state = update(state, late + 2 * MINUTE, "10000")
    assert state.consecutive_losses == 0
    assert is_paused(state, late + 59 * MINUTE)
    assert not is_paused(state, late + 60 * MINUTE)


def test_trade_across_the_reset_counts_when_it_closes() -> None:
    entry, leave = trade(ny("2027-01-05 16:59"), "-1")
    state = update(begin(), entry.timestamp, "10000", entry)
    assert state.open_trade is not None
    reopened = ny("2027-01-05 18:00")
    state = update(
        state,
        reopened,
        "9999",
        make.fill(side=Side.SELL, quantity=leave.quantity, price=leave.price, timestamp=reopened),
    )
    assert (state.open_trade, state.consecutive_losses) == (None, 1)


def test_partial_exit_does_not_count_until_the_trade_is_flat() -> None:
    state = begin()
    steps = [(Side.BUY, "0.02", "2000"), (Side.SELL, "0.01", "1990"), (Side.SELL, "0.01", "1990")]
    counts = []
    for index, (side, quantity, price) in enumerate(steps):
        moment = START + index * MINUTE
        item = make.fill(side=side, quantity=D(quantity), price=D(price), timestamp=moment)
        state = update(state, moment, "10000", item)
        counts.append(state.consecutive_losses)
    assert counts == [0, 0, 1]


def test_gain_smaller_than_its_commission_counts_as_a_loss() -> None:
    entry, leave = trade(START, "1")
    costly = replace(leave, commission=D("1.01"))
    assert update(begin(), START, "10000", entry, costly).consecutive_losses == 1
    exact = replace(leave, commission=D("1.00"))
    assert update(begin(), START, "10000", entry, exact).consecutive_losses == 0


def test_other_fields_are_kept() -> None:
    state = make.risk_state(kill_switch=make.kill_switch(), paused_until=None)
    later = make.NOW + timedelta(days=1)
    assert update(state, later, "10000").kill_switch == make.kill_switch()


# Input that cannot be trusted


def test_input_that_does_not_fit_is_an_error() -> None:
    state = begin()
    with pytest.raises(ValueError, match="older"):
        update(state, START - MINUTE, "10000")
    with pytest.raises(ValueError, match="belongs to account"):
        update(state, START, "10000", account_id="other")
    with pytest.raises(ValueError, match="newer"):
        update(state, START, "10000", *trade(START + MINUTE, "-1"))
    state = update(state, START, "10000", trade(START, "-1")[0])
    with pytest.raises(ValueError, match="reverse"):
        update(state, START, "10000", make.fill(side=Side.SELL, timestamp=START))


def test_rejected_update_keeps_what_fits() -> None:
    loss, misfit = trade(START, "-1"), make.fill(timestamp=START + MINUTE)
    with pytest.raises(UpdateError) as caught:
        update(begin(), START, "9900", *loss, misfit)
    assert (caught.value.state.consecutive_losses, caught.value.state.daily_limit_hit) == (1, True)
    with pytest.raises(UpdateError) as caught:
        update(begin(), START - MINUTE, "9000", *loss)
    assert caught.value.state.consecutive_losses == 1
    assert caught.value.state.last_equity == D(10000)
