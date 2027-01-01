import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from typing import Any

import pytest

from core.domain.enums import Side
from core.domain.risk import RiskDecision, RiskState
from core.risk.engine import RiskEngine
from core.risk.manager import RiskManager, RiskStateError
from tests import factories as make

NOW = make.NOW
SECOND = timedelta(seconds=1)


class MemoryStore:
    def __init__(self, state: RiskState | None = None) -> None:
        self.state = state
        self.is_broken = False

    def load(self) -> RiskState | None:
        if self.is_broken:
            raise RiskStateError("unreadable")
        return self.state

    def save(self, state: RiskState) -> None:
        if self.is_broken:
            raise RiskStateError("disk full")
        self.state = state


def manager(store: MemoryStore) -> RiskManager:
    engine = RiskEngine(
        limits=make.risk_limits(),
        instrument=make.instrument(),
        margin_rate=D("0.05"),
        maximum_spread=D("1.00"),
    )
    return RiskManager(engine, store)


def started(store: MemoryStore | None = None) -> RiskManager:
    result = manager(store or MemoryStore())
    result.start(make.account(), (), ())
    return result


def enter(risk: RiskManager, now: datetime = NOW, **overrides: Any) -> RiskDecision:
    values: dict[str, Any] = {
        "features": make.market_features(timestamp=now, timeframes=()),
        "quote": make.tick(timestamp=now),
        "account": make.account(timestamp=now),
        "positions": (),
        "open_orders": (),
    }
    return risk.assess_entry(make.signal(timestamp=now), now=now, **(values | overrides))


def leave(risk: RiskManager) -> RiskDecision:
    return risk.assess_exit(
        exit_id="exit",
        now=NOW,
        symbol=make.SYMBOL,
        side=Side.SELL,
        quantity=D("0.10"),
        positions=(make.position(),),
    )


def kill_reason(risk: RiskManager) -> str | None:
    assert risk.state is not None
    return None if risk.state.kill_switch is None else risk.state.kill_switch.reason


# Starting


def test_entries_need_a_deliberate_first_start() -> None:
    store = MemoryStore()
    risk = manager(store)
    risk.update(make.account(), (), ())
    assert store.state is None
    assert enter(risk).reason == "RISK_STATE_UNAVAILABLE"
    risk.start(make.account(), (), ())
    assert enter(risk).approved
    assert store.state == risk.state


def test_first_start_cannot_replace_a_state() -> None:
    with pytest.raises(RiskStateError, match="already exists"):
        started().start(make.account(), (), ())
    store = MemoryStore()
    late = manager(store)
    started(store)
    with pytest.raises(RiskStateError, match="already exists"):
        late.start(make.account(), (), ())
    store.is_broken = True
    with pytest.raises(RiskStateError, match="unreadable"):
        manager(store).start(make.account(), (), ())


def test_first_start_needs_a_flat_and_consistent_account() -> None:
    risk = manager(MemoryStore())
    for account, positions, orders in [
        (make.account(), (make.position(),), ()),
        (make.account(), (), (make.order(),)),
        (make.account(balance=D(1)), (), ()),
    ]:
        with pytest.raises(ValueError, match=r"first start|INCONSISTENT"):
            risk.start(account, positions, orders)
    assert risk.state is None


def test_unreadable_state_blocks_entries_but_not_exits(caplog: pytest.LogCaptureFixture) -> None:
    store = MemoryStore()
    store.is_broken = True
    risk = manager(store)
    assert "unreadable" in caplog.text
    assert enter(risk).reason == "RISK_STATE_UNAVAILABLE"
    assert leave(risk).approved


# Saving


def test_failed_save_blocks_entries_until_one_succeeds() -> None:
    store = MemoryStore()
    risk = started(store)
    store.is_broken = True
    later = NOW + SECOND
    risk.update(make.account(timestamp=later), (), ())
    assert enter(risk, later).reason == "RISK_STATE_UNAVAILABLE"
    assert leave(risk).approved
    store.is_broken = False
    later += SECOND
    risk.update(make.account(timestamp=later), (), ())
    assert enter(risk, later).approved


def test_kill_switch_works_even_if_it_cannot_be_saved() -> None:
    store = MemoryStore()
    risk = started(store)
    store.is_broken = True
    with pytest.raises(RiskStateError, match="restart would lose it"):
        risk.activate_kill_switch("manual", NOW)
    assert not enter(risk).approved
    store.is_broken = False
    risk.update(make.account(), (), ())
    assert enter(risk).reason == "KILL_SWITCH"
    assert store.state is not None
    assert store.state.kill_switch is not None


# Kill switch


def test_manual_kill_switch_survives_a_restart(caplog: pytest.LogCaptureFixture) -> None:
    store = MemoryStore()
    started(store).activate_kill_switch("news event", NOW)
    assert "news event" in caplog.text
    restarted = manager(store)
    assert enter(restarted).reason == "KILL_SWITCH"
    assert leave(restarted).approved
    restarted.update(make.account(timestamp=NOW + timedelta(days=3)), (), ())
    assert kill_reason(restarted) == "news event"


def test_first_reason_is_kept() -> None:
    risk = started()
    risk.activate_kill_switch("first", NOW)
    risk.activate_kill_switch("second", NOW + SECOND)
    assert risk.state is not None
    assert risk.state.kill_switch == make.kill_switch(reason="first")


def test_kill_switch_before_the_first_start_is_not_forgotten() -> None:
    risk = manager(MemoryStore())
    with pytest.raises(RiskStateError, match="restart would lose it"):
        risk.activate_kill_switch("early", NOW)
    assert not enter(risk).approved
    risk.start(make.account(), (), ())
    assert kill_reason(risk) == "early"


BOUGHT = make.fill(price=D(2000))
HOLDING = {"equity": D(9990), "margin_used": D(1000), "margin_available": D(8990)}


@pytest.mark.parametrize(
    ("account", "positions", "fills", "reason"),
    [
        ({}, (), (), None),
        (HOLDING, (make.position(),), (BOUGHT,), None),
        (HOLDING, (make.position(),), (), "UNKNOWN_POSITION"),
        (HOLDING, (make.position(quantity=D("0.11")),), (BOUGHT,), "UNKNOWN_POSITION"),
        ({}, (), (BOUGHT,), "UNKNOWN_POSITION"),
        (
            HOLDING,
            (make.position(side=Side.SELL, stop_loss=D(2005), take_profit=None),),
            (BOUGHT,),
            "UNKNOWN_POSITION",
        ),
        (HOLDING, (make.position(stop_loss=None),), (BOUGHT,), "POSITION_WITHOUT_STOP"),
        ({"equity": D(9000)}, (), (), "ACCOUNT_INCONSISTENT"),
        ({"timestamp": NOW - SECOND}, (), (), "INVALID_UPDATE"),
        ({"account_id": "other"}, (), (), "INVALID_UPDATE"),
        ({}, (), (make.fill(timestamp=NOW + SECOND),), "INVALID_UPDATE"),
    ],
)
def test_contradictory_data_activates_the_kill_switch(
    account: dict[str, Any], positions: Any, fills: Any, reason: str | None
) -> None:
    store = MemoryStore()
    risk = started(store)
    risk.update(make.account(**account), positions, fills)
    actual = kill_reason(risk)
    assert actual is None if reason is None else str(actual).startswith(reason)
    assert store.state == risk.state


def test_wrong_equity_at_the_reset_does_not_become_the_daily_basis() -> None:
    risk = started()
    before, after = NOW + timedelta(hours=9), NOW + timedelta(hours=11)  # the reset is at +10
    risk.update(make.account(timestamp=before, equity=D(100)), (), ())
    assert str(kill_reason(risk)).startswith("ACCOUNT_INCONSISTENT")
    good = make.account(timestamp=after)
    risk.update(good, (), ())
    risk.reset_kill_switch(reason="broker fixed its report", account=good, positions=())
    assert risk.state is not None
    assert risk.state.session_start == NOW + timedelta(hours=10)
    assert risk.state.starting_equity == D(10000)


def test_reset_needs_a_reason_and_consistent_data(caplog: pytest.LogCaptureFixture) -> None:
    risk = started()
    account = make.account(**HOLDING)
    risk.update(account, (make.position(),), ())
    for bad_account, positions in [
        (account, (make.position(),)),  # still not explained by any fill
        (make.account(balance=D(1)), ()),
        (make.account(account_id="other"), ()),
    ]:
        with pytest.raises(ValueError, match=r"UNKNOWN|INCONSISTENT|belongs"):
            risk.reset_kill_switch(reason="try", account=bad_account, positions=positions)
    with pytest.raises(ValueError, match="reason"):
        risk.reset_kill_switch(reason="", account=make.account(), positions=())
    assert kill_reason(risk) is not None

    caplog.set_level(logging.INFO)
    risk.reset_kill_switch(reason="closed by hand", account=make.account(), positions=())
    assert kill_reason(risk) is None
    assert "closed by hand" in caplog.text
    assert "UNKNOWN_POSITION" in caplog.text


def test_reset_drops_a_lost_trade_but_keeps_limit_and_pause() -> None:
    paused = make.risk_state(
        kill_switch=make.kill_switch(),
        open_trade=make.open_trade(),
        daily_limit_hit=True,
        consecutive_losses=3,
    )
    risk = manager(MemoryStore(paused))
    risk.reset_kill_switch(reason="checked", account=make.account(), positions=())
    assert risk.state == make.risk_state(daily_limit_hit=True, consecutive_losses=4)
    assert enter(risk).reason == "DAILY_LOSS_LIMIT,LOSS_PAUSE"


def test_kill_switch_works_with_untidy_input() -> None:
    for reason, expected in [("", "UNSPECIFIED"), (" news \n", "news")]:
        risk = started()
        risk.activate_kill_switch(reason, NOW.replace(tzinfo=None))
        assert risk.state is not None
        assert risk.state.kill_switch == make.kill_switch(
            reason=expected, activated_at=NOW.astimezone(UTC)
        )


SELL_AT_LOSS = make.fill(side=Side.SELL, price=D(1990))


@pytest.mark.parametrize(
    ("account", "fills"),
    [
        ({"margin_used": D(50), "margin_available": D(9950)}, (SELL_AT_LOSS,)),  # margin lags
        ({}, (SELL_AT_LOSS, make.fill(timestamp=NOW + SECOND))),  # a fill too many
        ({"timestamp": NOW - SECOND}, (SELL_AT_LOSS,)),
        ({}, ()),  # the exit was never reported
    ],
)
def test_third_loss_in_a_contradictory_update_still_causes_the_pause(
    account: dict[str, Any], fills: Any
) -> None:
    before = make.risk_state(consecutive_losses=2, paused_until=None, open_trade=make.open_trade())
    risk = manager(MemoryStore(before))
    risk.update(make.account(**account), (), fills)
    assert kill_reason(risk) is not None
    assert risk.state is not None
    assert risk.state.consecutive_losses == (3 if fills else 2)  # a reported loss counts at once
    later = NOW + SECOND
    good = make.account(timestamp=later)
    risk.update(good, (), ())
    risk.reset_kill_switch(reason="checked", account=good, positions=())
    assert enter(risk, later).reason == "LOSS_PAUSE"


def test_reset_refuses_an_old_snapshot() -> None:
    risk = started()
    risk.activate_kill_switch("manual", NOW)
    with pytest.raises(ValueError, match="older"):
        risk.reset_kill_switch(
            reason="x", account=make.account(timestamp=NOW - SECOND), positions=()
        )
    assert kill_reason(risk) == "manual"


def test_reset_without_state_is_an_error_and_without_switch_does_nothing() -> None:
    with pytest.raises(RiskStateError, match="no risk state"):
        manager(MemoryStore()).reset_kill_switch(reason="x", account=make.account(), positions=())
    risk = started()
    before = risk.state
    risk.reset_kill_switch(reason="x", account=make.account(), positions=())
    assert risk.state == before
