"""Keeps the daily loss limit, the loss count and the pause up to date.

Nothing here reads a clock or a file. Call update_state with a new account snapshot after every
tick and every fill: a loss between two calls cannot be seen.
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from decimal import Decimal

from core.domain.orders import Fill
from core.domain.portfolio import AccountSnapshot, ClosedTrade
from core.domain.risk import RiskLimits, RiskState
from core.domain.validation import ZERO
from core.market_data.sessions import scheduled_open_time, session_at
from core.portfolio.trades import apply_fill


def start_state(account: AccountSnapshot) -> RiskState:
    """Return the state for a first start without any history and without an open position."""
    return RiskState(
        account_id=account.account_id,
        updated_at=account.timestamp,
        last_equity=account.equity,
        session_start=session_at(account.timestamp).start,
        starting_equity=account.equity,
        daily_limit_hit=False,
        consecutive_losses=0,
        paused_until=None,
        kill_switch=None,
        open_trade=None,
    )


def update_state(
    state: RiskState,
    *,
    account: AccountSnapshot,
    fills: Sequence[Fill],
    contract_size: Decimal,
    limits: RiskLimits,
) -> RiskState:
    """Return the state after new fills, oldest first, and the account snapshot that follows them.

    Each fill must be passed exactly once. Input that does not fit raises ValueError and must
    block trading, because the state can then no longer be trusted.
    """
    now = account.timestamp
    if account.account_id != state.account_id:
        raise ValueError(f"state belongs to account {state.account_id}")
    if now < state.updated_at:
        raise ValueError("the account snapshot is older than the state")

    state = _start_new_session(state, account)
    if state.paused_until is not None and now >= state.paused_until:
        state = replace(state, paused_until=None, consecutive_losses=0)
    for fill in fills:
        if fill.timestamp > now:
            raise ValueError(f"fill {fill.fill_id} is newer than the account snapshot")
        trade = apply_fill(state.open_trade, fill, contract_size)
        if isinstance(trade, ClosedTrade):
            state = _count(replace(state, open_trade=None), trade, limits)
        else:
            state = replace(state, open_trade=trade)

    loss = state.starting_equity - account.equity
    return replace(
        state,
        updated_at=now,
        last_equity=account.equity,
        daily_limit_hit=state.daily_limit_hit or loss >= _allowance(state, limits),
    )


def remaining_daily_loss(state: RiskState, limits: RiskLimits) -> Decimal:
    """Return how much may still be lost today, in the account currency."""
    if state.daily_limit_hit:
        return ZERO
    return max(ZERO, _allowance(state, limits) - (state.starting_equity - state.last_equity))


def is_paused(state: RiskState, now: datetime) -> bool:
    return state.paused_until is not None and now < state.paused_until


def _allowance(state: RiskState, limits: RiskLimits) -> Decimal:
    return state.starting_equity * limits.daily_loss_limit


def _start_new_session(state: RiskState, account: AccountSnapshot) -> RiskState:
    session = session_at(account.timestamp)
    if session.start == state.session_start:
        return state
    # The first tick after a closure can already contain a price jump, so the equity at the reset
    # is the last one before it. That only holds if no trading time was missed in between.
    last_close = session_at(state.updated_at).end
    is_continuous = last_close <= session.start and not scheduled_open_time(
        last_close, session.start
    )
    equity = state.last_equity if is_continuous else account.equity
    if equity <= ZERO:
        # No limit can be calculated from this, so trading stays blocked.
        return replace(state, daily_limit_hit=True)
    return replace(
        state,
        updated_at=account.timestamp,
        session_start=session.start,
        starting_equity=equity,
        daily_limit_hit=False,
        consecutive_losses=0,
    )


def _count(state: RiskState, trade: ClosedTrade, limits: RiskLimits) -> RiskState:
    """A pause keeps its full length, even if a later trade wins or a new session starts."""
    if trade.net_result == ZERO:
        return state
    if trade.net_result > ZERO:
        return replace(state, consecutive_losses=0)
    losses = state.consecutive_losses + 1
    if losses < limits.maximum_consecutive_losses:
        return replace(state, consecutive_losses=losses)
    return replace(
        state, consecutive_losses=losses, paused_until=trade.closed_at + limits.loss_pause
    )
