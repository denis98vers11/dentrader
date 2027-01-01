"""The risk state in one local JSON file, for one process at a time."""

import json
import os
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from core.domain.enums import Side
from core.domain.portfolio import OpenTrade
from core.domain.risk import KillSwitch, RiskState
from core.risk.manager import RiskStateError

_VERSION = 1


class RiskStateFile:
    """Implements RiskStateStore. The file is replaced as a whole, so it is never half written."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> RiskState | None:
        try:
            text = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except (OSError, UnicodeDecodeError) as error:
            raise RiskStateError(f"cannot read {self._path.name}") from error
        try:
            return _decode(json.loads(text))
        except (ValueError, TypeError, KeyError, ArithmeticError, RecursionError) as error:
            raise RiskStateError(f"{self._path.name} is damaged: {error!r}") from error

    def save(self, state: RiskState) -> None:
        temporary = self._path.with_name(f"{self._path.name}.partial")
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with temporary.open("w", encoding="utf-8", newline="\n") as file:
                json.dump(_encode(state), file, indent=2)
                file.flush()
                os.fsync(file.fileno())  # Otherwise a power cut could leave an empty file.
            temporary.replace(self._path)
        except OSError as error:
            raise RiskStateError(f"cannot write {self._path.name}: {error.strerror}") from error


def _encode(state: RiskState) -> dict[str, Any]:
    kill, trade, paused = state.kill_switch, state.open_trade, state.paused_until
    return {
        "version": _VERSION,
        "account_id": state.account_id,
        "updated_at": state.updated_at.isoformat(),
        "last_equity": str(state.last_equity),
        "session_start": state.session_start.isoformat(),
        "starting_equity": str(state.starting_equity),
        "daily_limit_hit": state.daily_limit_hit,
        "consecutive_losses": state.consecutive_losses,
        "paused_until": None if paused is None else paused.isoformat(),
        "kill_switch": None
        if kill is None
        else {"activated_at": kill.activated_at.isoformat(), "reason": kill.reason},
        "open_trade": None
        if trade is None
        else {
            "symbol": trade.symbol,
            "side": trade.side.value,
            "quantity": str(trade.quantity),
            "entered_quantity": str(trade.entered_quantity),
            "cash": str(trade.cash),
            "commission": str(trade.commission),
            "opened_at": trade.opened_at.isoformat(),
            "updated_at": trade.updated_at.isoformat(),
        },
    }


def _decode(values: dict[str, Any]) -> RiskState:
    """Every field must be present: a missing kill switch must not read as an inactive one."""
    if values["version"] != _VERSION:
        raise ValueError(f"unsupported version {values['version']!r}")
    kill, trade, paused = values["kill_switch"], values["open_trade"], values["paused_until"]
    return RiskState(
        account_id=values["account_id"],
        updated_at=datetime.fromisoformat(values["updated_at"]),
        last_equity=_amount(values["last_equity"]),
        session_start=datetime.fromisoformat(values["session_start"]),
        starting_equity=_amount(values["starting_equity"]),
        daily_limit_hit=values["daily_limit_hit"],
        consecutive_losses=values["consecutive_losses"],
        paused_until=None if paused is None else datetime.fromisoformat(paused),
        kill_switch=None
        if kill is None
        else KillSwitch(
            activated_at=datetime.fromisoformat(kill["activated_at"]), reason=kill["reason"]
        ),
        open_trade=None
        if trade is None
        else OpenTrade(
            symbol=trade["symbol"],
            side=Side(trade["side"]),
            quantity=_amount(trade["quantity"]),
            entered_quantity=_amount(trade["entered_quantity"]),
            cash=_amount(trade["cash"]),
            commission=_amount(trade["commission"]),
            opened_at=datetime.fromisoformat(trade["opened_at"]),
            updated_at=datetime.fromisoformat(trade["updated_at"]),
        ),
    )


def _amount(value: object) -> Decimal:
    """Amounts are text, because a JSON number could already have lost digits."""
    if not isinstance(value, str):
        raise TypeError("amounts must be text")
    return Decimal(value)
