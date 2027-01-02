"""The simulated account in one local JSON file, for one process at a time."""

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from adapters.brokers.paper.account import PaperAccount
from adapters.storage.files import read_amount, write_json
from core.domain.enums import FillReason, Side
from core.domain.orders import Fill
from core.domain.portfolio import Position

_VERSION = 1


class PaperAccountError(Exception):
    """The simulated account could not be read or saved."""


class PaperAccountFile:
    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> PaperAccount | None:
        """Return the saved account, or None if none was ever saved."""
        try:
            return _decode(json.loads(self._path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return None
        except (OSError, UnicodeDecodeError) as error:
            raise PaperAccountError(f"cannot read {self._path.name}") from error
        except (ValueError, TypeError, KeyError, ArithmeticError, RecursionError) as error:
            raise PaperAccountError(f"{self._path.name} is damaged: {error!r}") from error

    def save(self, account: PaperAccount) -> None:
        try:
            write_json(self._path, _encode(account))
        except OSError as error:
            raise PaperAccountError(f"cannot write {self._path.name}: {error.strerror}") from error


def _encode(account: PaperAccount) -> dict[str, Any]:
    position = account.position
    return {
        "version": _VERSION,
        "account_id": account.account_id,
        "balance": str(account.balance),
        "position": None
        if position is None
        else {
            "symbol": position.symbol,
            "side": position.side.value,
            "quantity": str(position.quantity),
            "average_entry_price": str(position.average_entry_price),
            "opened_at": position.opened_at.isoformat(),
            "updated_at": position.updated_at.isoformat(),
            "stop_loss": None if position.stop_loss is None else str(position.stop_loss),
            "take_profit": None if position.take_profit is None else str(position.take_profit),
        },
        "entry_order_id": account.entry_order_id,
        "is_stop_triggered": account.is_stop_triggered,
        "order_count": account.order_count,
        "fill_count": account.fill_count,
        "recent_keys": list(account.recent_keys),
        "recent_fills": [
            {
                "fill_id": fill.fill_id,
                "order_id": fill.order_id,
                "symbol": fill.symbol,
                "side": fill.side.value,
                "quantity": str(fill.quantity),
                "price": str(fill.price),
                "commission": str(fill.commission),
                "timestamp": fill.timestamp.isoformat(),
                "reason": fill.reason.value,
            }
            for fill in account.recent_fills
        ],
    }


def _decode(values: dict[str, Any]) -> PaperAccount:
    if values["version"] != _VERSION:
        raise ValueError(f"unsupported version {values['version']!r}")
    position = values["position"]
    return PaperAccount(
        account_id=values["account_id"],
        balance=read_amount(values["balance"]),
        position=None if position is None else _position(position),
        entry_order_id=values["entry_order_id"],
        is_stop_triggered=values["is_stop_triggered"],
        order_count=values["order_count"],
        fill_count=values["fill_count"],
        recent_keys=tuple(values["recent_keys"]),
        recent_fills=tuple(_fill(fill) for fill in values["recent_fills"]),
    )


def _position(values: dict[str, Any]) -> Position:
    stop, target = values["stop_loss"], values["take_profit"]
    return Position(
        symbol=values["symbol"],
        side=Side(values["side"]),
        quantity=read_amount(values["quantity"]),
        average_entry_price=read_amount(values["average_entry_price"]),
        opened_at=datetime.fromisoformat(values["opened_at"]),
        updated_at=datetime.fromisoformat(values["updated_at"]),
        stop_loss=None if stop is None else read_amount(stop),
        take_profit=None if target is None else read_amount(target),
    )


def _fill(values: dict[str, Any]) -> Fill:
    return Fill(
        fill_id=values["fill_id"],
        order_id=values["order_id"],
        symbol=values["symbol"],
        side=Side(values["side"]),
        quantity=read_amount(values["quantity"]),
        price=read_amount(values["price"]),
        commission=read_amount(values["commission"]),
        timestamp=datetime.fromisoformat(values["timestamp"]),
        reason=FillReason(values["reason"]),
    )
