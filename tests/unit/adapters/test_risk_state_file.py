import json
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from adapters.storage.risk_state import RiskStateFile
from core.domain.risk import RiskState
from core.risk.manager import RiskStateError
from tests import factories as make

FULL = make.risk_state(
    kill_switch=make.kill_switch(reason="Árfolyam-ugrás"),
    open_trade=make.open_trade(cash=D("-20003.123456789012345678")),
    last_equity=D("9999.10"),
    consecutive_losses=2,
)
EMPTY = make.risk_state(paused_until=None)


@pytest.mark.parametrize("state", [FULL, EMPTY], ids=["full", "empty"])
def test_state_survives_exactly(tmp_path: Path, state: RiskState) -> None:
    path = tmp_path / "new" / "risk.json"
    RiskStateFile(path).save(state)
    loaded = RiskStateFile(path).load()
    assert loaded == state
    assert loaded is not None
    assert str(loaded.last_equity) == str(state.last_equity)
    assert [item.name for item in path.parent.iterdir()] == ["risk.json"]


def test_missing_file_means_never_saved(tmp_path: Path) -> None:
    assert RiskStateFile(tmp_path / "risk.json").load() is None


def test_saving_replaces_the_old_state(tmp_path: Path) -> None:
    file = RiskStateFile(tmp_path / "risk.json")
    file.save(FULL)
    file.save(EMPTY)
    assert file.load() == EMPTY


def paths(value: dict[str, Any], prefix: tuple[str, ...] = ()) -> list[tuple[str, ...]]:
    result = []
    for key, item in value.items():
        result.append((*prefix, key))
        if isinstance(item, dict):
            result += paths(item, (*prefix, key))
    return result


def test_every_missing_or_wrong_field_makes_the_file_unreadable(tmp_path: Path) -> None:
    path = tmp_path / "risk.json"
    RiskStateFile(path).save(FULL)
    text = path.read_text(encoding="utf-8")
    fields = paths(json.loads(text))
    assert len(fields) > 20
    changes: list[Any] = ["remove", 1.5, [], "NaN"]
    for field in fields:
        for change in changes:
            if field[-1] in ("account_id", "reason", "symbol") and change == "NaN":
                continue  # any text is valid here
            values = json.loads(text)
            parent = values
            for key in field[:-1]:
                parent = parent[key]
            if change == "remove":
                del parent[field[-1]]
            else:
                parent[field[-1]] = change
            path.write_text(json.dumps(values), encoding="utf-8")
            with pytest.raises(RiskStateError, match="damaged"):
                RiskStateFile(path).load()


@pytest.mark.parametrize("content", [b"", b"{", b"null", b"[]", b"\xff\xfe", b"1"])
def test_damaged_file_is_an_error_and_not_a_first_start(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "risk.json"
    path.write_bytes(content)
    with pytest.raises(RiskStateError):
        RiskStateFile(path).load()


def test_failed_save_keeps_the_old_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def locked(path: Path, target: Path) -> Path:
        raise PermissionError(13, "file is open")

    file = RiskStateFile(tmp_path / "risk.json")
    file.save(FULL)
    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", locked)
        with pytest.raises(RiskStateError, match="cannot write"):
            file.save(EMPTY)
    assert file.load() == FULL
    file.save(EMPTY)
    assert file.load() == EMPTY
