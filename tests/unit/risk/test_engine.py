from datetime import datetime, timedelta
from decimal import Decimal as D
from typing import Any

import pytest

from core.domain.enums import FeedStatus, OrderStatus, RiskReason, Side, SignalAction
from core.domain.risk import RiskDecision, RiskState
from core.market_data.sessions import NEW_YORK, session_at
from core.risk.engine import RiskEngine
from tests import factories as make

R = RiskReason
NOW = make.NOW
SECOND = timedelta(seconds=1)
TICK = timedelta(microseconds=1)


def engine(**limits: Any) -> RiskEngine:
    return RiskEngine(
        limits=make.risk_limits(**limits),
        instrument=make.instrument(),
        margin_rate=D("0.05"),
        maximum_spread=D("1.00"),
    )


def state(now: datetime = NOW, **overrides: Any) -> RiskState:
    values = {"updated_at": now, "session_start": session_at(now).start, "paused_until": None}
    return make.risk_state(**(values | overrides))


def assess(now: datetime = NOW, **overrides: Any) -> RiskDecision:
    """An entry that is approved unless something is overridden."""
    values: dict[str, Any] = {
        "signal": make.signal(timestamp=now),
        "features": make.market_features(timestamp=now, timeframes=()),
        "quote": make.tick(timestamp=now),
        "account": make.account(timestamp=now),
        "positions": (),
        "open_orders": (),
        "state": state(now),
    }
    values |= overrides
    return engine().assess_entry(values.pop("signal"), now=now, **values)


def poor(equity: str, **overrides: Any) -> dict[str, Any]:
    """An account with this equity and the state that has seen it."""
    amount = D(equity)
    values = {"balance": amount, "equity": amount, "margin_available": amount}
    return {
        "account": make.account(**(values | overrides)),
        "state": state(last_equity=amount, starting_equity=max(amount, D(1))),
    }


def ny(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=NEW_YORK)


OLD = NOW - 5 * SECOND - TICK
FUTURE = NOW + TICK
ENTRY_ORDER = make.order()
EXIT_ORDER = make.order(request=make.close_request())
OPEN_TRADE = make.open_trade()

REFUSALS: list[tuple[str, RiskReason, dict[str, Any]]] = [
    ("kill switch", R.KILL_SWITCH, {"state": state(kill_switch=make.kill_switch())}),
    ("limit hit", R.DAILY_LOSS_LIMIT, {"state": state(daily_limit_hit=True)}),
    ("pause", R.LOSS_PAUSE, {"state": state(paused_until=NOW + TICK)}),
    ("no state", R.RISK_STATE_UNAVAILABLE, {"state": None}),
    ("old state", R.RISK_STATE_UNAVAILABLE, {"state": state(updated_at=NOW - TICK)}),
    ("other equity", R.RISK_STATE_UNAVAILABLE, {"state": state(last_equity=D("10000.01"))}),
    ("other account", R.RISK_STATE_UNAVAILABLE, {"state": state(account_id="other")}),
    *(
        (status.value, R.FEED_NOT_OK, {"features": make.market_features(feed_status=status)})
        for status in FeedStatus
        if status is not FeedStatus.OK
    ),
    ("other tick", R.FEED_NOT_OK, {"features": make.market_features(tick_id="tick-0")}),
    ("old tick", R.FEED_NOT_OK, {"features": make.market_features(timestamp=OLD, timeframes=())}),
    ("future tick", R.FEED_NOT_OK, {"features": make.market_features(timestamp=FUTURE)}),
    ("old quote", R.FEED_NOT_OK, {"quote": make.tick(timestamp=OLD)}),
    ("old signal", R.SIGNAL_EXPIRED, {"signal": make.signal(timestamp=OLD)}),
    ("future signal", R.SIGNAL_EXPIRED, {"signal": make.signal(timestamp=FUTURE)}),
    ("wide spread", R.SPREAD_TOO_WIDE, {"quote": make.tick(ask=D("2001.01"))}),
    ("no account", R.ACCOUNT_UNAVAILABLE, {"account": None}),
    (
        "old account",
        R.ACCOUNT_UNAVAILABLE,
        {"account": make.account(timestamp=OLD), "state": state(updated_at=OLD)},
    ),
    (
        "future account",
        R.ACCOUNT_UNAVAILABLE,
        {"account": make.account(timestamp=FUTURE), "state": state(updated_at=FUTURE)},
    ),
    (
        "margin does not add up",
        R.ACCOUNT_INCONSISTENT,
        {"account": make.account(margin_available=D("9999.98"))},
    ),
    (
        "equity without position",
        R.ACCOUNT_INCONSISTENT,
        {"account": make.account(balance=D("10000.02"))},
    ),
    (
        "margin without position",
        R.ACCOUNT_INCONSISTENT,
        {"account": make.account(margin_used=D(50), margin_available=D(9950))},
    ),
    (
        "open position",
        R.POSITION_ALREADY_OPEN,
        {"positions": (make.position(),), "state": state(open_trade=OPEN_TRADE)},
    ),
    ("pending entry", R.ENTRY_ALREADY_PENDING, {"open_orders": (ENTRY_ORDER,)}),
    ("unknown positions", R.EXPOSURE_UNKNOWN, {"positions": None}),
    ("unknown orders", R.EXPOSURE_UNKNOWN, {"open_orders": None}),
    ("leftover exit", R.EXPOSURE_UNKNOWN, {"open_orders": (EXIT_ORDER,)}),
    ("lost position", R.EXPOSURE_UNKNOWN, {"state": state(open_trade=OPEN_TRADE)}),
    ("no stop", R.STOP_MISSING, {"signal": make.signal(stop_loss=None)}),
    ("stop above", R.STOP_WRONG_SIDE, {"signal": make.signal(stop_loss=D("2000.10"))}),
    ("close stop", R.STOP_TOO_CLOSE, {"signal": make.signal(stop_loss=D("1999.01"))}),
    ("no equity", R.NO_EQUITY, poor("0")),
    ("small account", R.BELOW_MINIMUM_LOT, poor("500")),
    ("other symbol", R.INSTRUMENT_UNAVAILABLE, {"signal": make.signal(symbol="XAGUSD")}),
    ("other currency", R.INSTRUMENT_UNAVAILABLE, {"account": make.account(currency="EUR")}),
]


def test_entry_within_all_limits_is_approved_and_sized() -> None:
    # Entry 2000.30 to stop 1995 is 5.30; plus 0.40 and 7 USD: 577 per lot, for 25 USD.
    assert assess() == make.risk_decision(
        decision_id=f"signal-1:{NOW.isoformat()}",
        approved_quantity=D("0.04"),
        maximum_loss=D("23.08"),
        expires_at=NOW + 5 * SECOND,
    )


def test_approved_decision_becomes_an_order_for_a_sell_too() -> None:
    signal = make.signal(action=SignalAction.SELL, stop_loss=D(2005), take_profit=D(1990))
    decision = assess(signal=signal)
    assert (decision.approved, decision.side) == (True, Side.SELL)
    make.order_request(
        side=Side.SELL,
        quantity=decision.approved_quantity,
        stop_loss=D(2005),
        take_profit=D(1990),
        risk_decision=decision,
    )


@pytest.mark.parametrize(
    ("reason", "changes"), [item[1:] for item in REFUSALS], ids=[item[0] for item in REFUSALS]
)
def test_each_problem_alone_refuses_with_its_own_reason(
    reason: RiskReason, changes: dict[str, Any]
) -> None:
    decision = assess(**changes)
    assert (decision.approved, decision.reason) == (False, reason.value)
    assert (decision.approved_quantity, decision.maximum_loss) == (D(0), D(0))
    assert decision.expires_at is None


def test_every_reason_is_tested() -> None:
    elsewhere = {
        R.WITHIN_LIMITS,
        R.EXIT,
        R.NO_POSITION_TO_REDUCE,
        R.MARKET_CLOSED,
        R.MARKET_CLOSING,
        R.INSUFFICIENT_MARGIN,
    }
    assert {item[1] for item in REFUSALS} | elsewhere == set(RiskReason)


def test_insufficient_margin_is_refused() -> None:
    tight = RiskEngine(
        limits=make.risk_limits(),
        instrument=make.instrument(),
        margin_rate=D(2),
        maximum_spread=D(1),
    )
    decision = tight.assess_entry(
        make.signal(),
        now=NOW,
        features=make.market_features(),
        quote=make.tick(),
        account=make.account(),
        positions=(),
        open_orders=(),
        state=state(),
    )
    assert decision.reason == "INSUFFICIENT_MARGIN"


def test_all_reasons_are_reported_together() -> None:
    decision = assess(
        state=state(kill_switch=make.kill_switch(), daily_limit_hit=True),
        features=make.market_features(feed_status=FeedStatus.STALE),
        positions=None,
        signal=make.signal(stop_loss=None),
    )
    assert decision.reason == (
        "KILL_SWITCH,DAILY_LOSS_LIMIT,FEED_NOT_OK,EXPOSURE_UNKNOWN,STOP_MISSING"
    )


@pytest.mark.parametrize(
    ("moment", "reason"),
    [
        ("2027-01-05 16:44:59", "WITHIN_LIMITS"),
        ("2027-01-05 16:45:00", "MARKET_CLOSING"),
        ("2027-01-05 16:59:59", "MARKET_CLOSING"),
        ("2027-01-05 17:00:00", "MARKET_CLOSED"),
        ("2027-01-05 17:59:59", "MARKET_CLOSED"),
        ("2027-01-05 18:00:00", "WITHIN_LIMITS"),
        ("2027-01-08 16:44:59", "WITHIN_LIMITS"),
        ("2027-01-08 16:45:00", "MARKET_CLOSING"),
        ("2027-01-09 12:00:00", "MARKET_CLOSED"),
        ("2027-07-06 16:45:00", "MARKET_CLOSING"),  # summer time
    ],
)
def test_no_entries_near_or_during_a_closure(moment: str, reason: str) -> None:
    assert assess(ny(moment)).reason == reason


def test_ages_are_accepted_up_to_and_including_the_limit() -> None:
    old = NOW - 5 * SECOND
    decision = assess(
        signal=make.signal(timestamp=old),
        quote=make.tick(timestamp=old),
        features=make.market_features(timestamp=old, timeframes=()),
        account=make.account(timestamp=old),
        state=state(updated_at=old),
    )
    assert decision.approved


def test_planned_loss_must_fit_into_what_is_left_today() -> None:
    # The planned loss is 23.08 at an equity of 10,000.
    enough = state(starting_equity=D("10077.69"))  # allowance 100.7769, lost 77.69: 23.0869 left
    short = state(starting_equity=D("10077.70"))  # 23.0770 left
    assert assess(state=enough).approved
    assert assess(state=short).reason == "DAILY_LOSS_LIMIT"


def test_finished_orders_do_not_block() -> None:
    done = make.order(status=OrderStatus.CANCELLED)
    assert assess(open_orders=(done,)).approved


def test_no_trade_signal_is_a_programming_error() -> None:
    with pytest.raises(ValueError, match="NO_TRADE"):
        assess(signal=make.no_trade_signal())


# Exits


def leave(quantity: str = "0.10", side: Side = Side.SELL, **overrides: Any) -> RiskDecision:
    values: dict[str, Any] = {
        "exit_id": "exit-1",
        "now": ny("2027-01-09 12:00"),  # a Saturday: market hours play no part
        "symbol": make.SYMBOL,
        "side": side,
        "quantity": D(quantity),
        "positions": (make.position(),),
    }
    return engine().assess_exit(**(values | overrides))


def test_exit_is_approved_up_to_the_open_quantity() -> None:
    for asked, approved in [("0.04", "0.04"), ("0.10", "0.10"), ("0.50", "0.10")]:
        decision = leave(asked)
        assert (decision.approved, decision.reduce_only, decision.reason) == (True, True, "EXIT")
        assert decision.approved_quantity == D(approved)


def test_exit_without_a_matching_position_is_refused() -> None:
    for changes in ({"positions": ()}, {"side": Side.BUY}, {"symbol": "XAGUSD"}):
        decision = leave(**changes)
        assert (decision.approved, decision.reason) == (False, "NO_POSITION_TO_REDUCE")
        assert decision.reduce_only


def test_exit_stays_possible_when_positions_are_unknown() -> None:
    decision = leave(positions=None)
    assert (decision.approved, decision.approved_quantity) == (True, D("0.10"))
    assert decision.reduce_only
