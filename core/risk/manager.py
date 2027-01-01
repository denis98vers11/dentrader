"""Keeps the risk state saved and owns the kill switch."""

import logging
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Protocol

from core.domain.enums import Side
from core.domain.features import MarketFeatures
from core.domain.market import MarketTick
from core.domain.orders import Fill, Order
from core.domain.portfolio import AccountSnapshot, Position
from core.domain.risk import KillSwitch, RiskDecision, RiskState
from core.domain.signals import TradingSignal
from core.domain.validation import require_text
from core.risk.consistency import account_problem, exposure_problem
from core.risk.engine import RiskEngine
from core.risk.state import UpdateError, add_fills, drop_trade, start_state, update_state

_log = logging.getLogger(__name__)


class RiskStateError(Exception):
    """The risk state could not be read or saved."""


class RiskStateStore(Protocol):
    """Keeps one risk state across restarts."""

    def load(self) -> RiskState | None:
        """Return the saved state, None if none was ever saved, or raise RiskStateError."""
        ...

    def save(self, state: RiskState) -> None:
        """Replace the saved state completely, or raise RiskStateError and keep the old one."""
        ...


class RiskManager:
    """The only entry point to risk decisions for an application.

    After every tick and every fill, call update with values that belong to the same moment. Until
    a state exists and its latest version is saved, every entry is refused. Exits never depend on
    any of this. One process may use a store at a time.
    """

    def __init__(self, engine: RiskEngine, store: RiskStateStore) -> None:
        self._engine = engine
        self._store = store
        self._is_saved = True
        self._early_kill: KillSwitch | None = None
        self._state: RiskState | None = None
        try:
            self._state = store.load()
        except RiskStateError as error:
            _log.critical("risk state is unreadable, no entries are possible: %s", error)

    @property
    def state(self) -> RiskState | None:
        """The current state, or None if entries are impossible because there is none."""
        return self._state

    def start(
        self,
        account: AccountSnapshot,
        positions: Sequence[Position],
        open_orders: Sequence[Order],
    ) -> None:
        """Create the very first state. A deliberate step, as it forgets losses and switches.

        Raises RiskStateError if any state exists, even an unreadable one, and ValueError unless
        the account is flat and consistent.
        """
        if self._state is not None or self._store.load() is not None:
            raise RiskStateError("a risk state already exists")
        if positions or any(not order.is_terminal for order in open_orders):
            raise ValueError("the first start needs an account without positions and open orders")
        if problem := account_problem(account, positions):
            raise ValueError(problem)
        self._replace(replace(start_state(account), kill_switch=self._early_kill))

    def update(
        self, account: AccountSnapshot, positions: Sequence[Position], fills: Sequence[Fill]
    ) -> None:
        """Include new fills and the account and positions that follow them.

        Contradictory data activates the kill switch instead of raising an error.
        """
        if self._state is None:
            return
        state = self._state
        # A wrong equity at the daily reset would distort the loss limit, so only fills count.
        if problem := account_problem(account, positions):
            if account.account_id == state.account_id:
                state, _ = add_fills(
                    state,
                    fills,
                    now=max(account.timestamp, state.updated_at),
                    contract_size=self._engine.instrument.contract_size,
                    limits=self._engine.limits,
                )
            self._replace(_killed(state, problem, account.timestamp))
            return
        try:
            state = update_state(
                state,
                account=account,
                fills=fills,
                contract_size=self._engine.instrument.contract_size,
                limits=self._engine.limits,
            )
            problem = exposure_problem(state, positions)
        except UpdateError as error:
            state = error.state
            problem = f"INVALID_UPDATE: {error}"
        if problem is not None:
            state = _killed(state, problem, account.timestamp)
        self._replace(state)

    def activate_kill_switch(self, reason: str, at: datetime) -> None:
        """Stop all entries until reset_kill_switch. Positions stay open and can be closed.

        Always takes effect, even with an empty reason or a time without a zone. Raises
        RiskStateError afterwards if it could not be saved and would be lost in a restart.
        """
        reason = reason.strip() or "UNSPECIFIED"
        if at.utcoffset() is None:
            at = at.replace(tzinfo=UTC)
        if self._state is None:
            # Entries are already impossible; this keeps them so after a first start.
            self._early_kill = self._early_kill or KillSwitch(activated_at=at, reason=reason)
            _log.critical("kill switch activated without a risk state: %s", reason)
        else:
            self._replace(_killed(self._state, reason, at))
        if self._state is None or not self._is_saved:
            raise RiskStateError("the kill switch is active, but a restart would lose it")

    def reset_kill_switch(
        self,
        *,
        reason: str,
        account: AccountSnapshot,
        positions: Sequence[Position],
    ) -> None:
        """Permit entries again. Only for a person who has understood and removed the cause.

        Raises ValueError while the data is outdated or contradictory. If the account is flat, a
        recorded trade that no longer exists is dropped and counted as a loss, because its result
        is unknown. Daily limit, loss count and pause are kept.
        """
        require_text("reason", reason)
        if self._state is None:
            raise RiskStateError("there is no risk state")
        previous = self._state.kill_switch
        if previous is None:
            return
        state = replace(self._state, kill_switch=None)
        if not positions:
            state = drop_trade(state, account.timestamp, self._engine.limits)
        if account.timestamp < state.updated_at:
            raise ValueError("the account snapshot is older than the state")
        if account.account_id != state.account_id:
            raise ValueError(f"state belongs to account {state.account_id}")
        if problem := account_problem(account, positions) or exposure_problem(state, positions):
            raise ValueError(problem)
        self._replace(state)
        _log.critical("kill switch reset: %s (it was active because: %s)", reason, previous.reason)

    def assess_entry(
        self,
        signal: TradingSignal,
        *,
        now: datetime,
        features: MarketFeatures,
        quote: MarketTick,
        account: AccountSnapshot | None,
        positions: Sequence[Position] | None,
        open_orders: Sequence[Order] | None,
    ) -> RiskDecision:
        """See RiskEngine.assess_entry."""
        return self._engine.assess_entry(
            signal,
            now=now,
            features=features,
            quote=quote,
            account=account,
            positions=positions,
            open_orders=open_orders,
            state=self._state if self._is_saved else None,
        )

    def assess_exit(
        self,
        *,
        exit_id: str,
        now: datetime,
        symbol: str,
        side: Side,
        quantity: Decimal,
        positions: Sequence[Position] | None,
    ) -> RiskDecision:
        """See RiskEngine.assess_exit."""
        return self._engine.assess_exit(
            exit_id=exit_id,
            now=now,
            symbol=symbol,
            side=side,
            quantity=quantity,
            positions=positions,
        )

    def _replace(self, state: RiskState) -> None:
        self._state = state
        try:
            self._store.save(state)
        except RiskStateError as error:
            # The next update tries again. Until then a restart could forget a loss or a switch.
            if self._is_saved:
                _log.critical("risk state was not saved, no entries are possible: %s", error)
            self._is_saved = False
        else:
            self._is_saved = True


def _killed(state: RiskState, reason: str, at: datetime) -> RiskState:
    """The first reason is kept, because later ones are often only its consequences."""
    if state.kill_switch is not None:
        return state
    _log.critical("kill switch activated: %s", reason)
    return replace(state, kill_switch=KillSwitch(activated_at=at, reason=reason))
