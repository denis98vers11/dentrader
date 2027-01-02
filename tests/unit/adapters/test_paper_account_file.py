import json
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from adapters.brokers.paper.account import PaperAccount
from adapters.storage.files import FolderInUseError, FolderLock
from adapters.storage.paper_account import PaperAccountError, PaperAccountFile
from tests import factories as make


def account(**overrides: Any) -> PaperAccount:
    values: dict[str, Any] = {
        "account_id": "paper",
        "balance": D("9999.9999999999999999999"),
        "position": make.position(),
        "entry_order_id": "paper-order-1",
        "is_stop_triggered": True,
        "order_count": 1,
        "fill_count": 1,
        "recent_keys": ("key-1",),
        "recent_fills": (make.fill(),),
    }
    return PaperAccount(**(values | overrides))


@pytest.mark.parametrize(
    "saved",
    [
        account(),
        account(position=make.position(stop_loss=None, take_profit=None)),
        account(position=None, recent_keys=(), recent_fills=()),
    ],
)
def test_saved_account_is_read_back_exactly(tmp_path: Path, saved: PaperAccount) -> None:
    file = PaperAccountFile(tmp_path / "new" / "account.json")
    assert file.load() is None
    file.save(saved)
    assert file.load() == saved


def test_damaged_files_are_refused(tmp_path: Path) -> None:
    path = tmp_path / "account.json"
    file = PaperAccountFile(path)
    file.save(account())
    good = json.loads(path.read_text(encoding="utf-8"))
    for name in good:
        path.write_text(
            json.dumps({key: value for key, value in good.items() if key != name}), encoding="utf-8"
        )
        with pytest.raises(PaperAccountError, match="damaged"):
            file.load()
    for text in ("", "[]", json.dumps(good | {"balance": 1.5}), json.dumps(good | {"version": 2})):
        path.write_text(text, encoding="utf-8")
        with pytest.raises(PaperAccountError, match="damaged"):
            file.load()


def test_failed_save_is_reported(tmp_path: Path) -> None:
    (tmp_path / "file").write_text("", encoding="utf-8")
    with pytest.raises(PaperAccountError, match="cannot write"):
        PaperAccountFile(tmp_path / "file" / "account.json").save(account())


def test_only_one_process_may_use_a_folder(tmp_path: Path) -> None:
    lock = FolderLock(tmp_path)
    with pytest.raises(FolderInUseError):
        FolderLock(tmp_path)
    lock.release()
    FolderLock(tmp_path).release()
