"""Small local files that are replaced as a whole, so they are never half written."""

import json
import os
import sqlite3
from decimal import Decimal
from pathlib import Path
from typing import Any


def write_json(path: Path, values: dict[str, Any]) -> None:
    """Replace the file. Raises OSError and keeps the old one if that fails."""
    temporary = path.with_name(f"{path.name}.partial")
    path.parent.mkdir(parents=True, exist_ok=True)
    with temporary.open("w", encoding="utf-8", newline="\n") as file:
        json.dump(values, file, indent=2)
        file.flush()
        os.fsync(file.fileno())  # Otherwise a power cut could leave an empty file.
    temporary.replace(path)


def read_amount(value: object) -> Decimal:
    """Amounts are text, because a JSON number could already have lost digits."""
    if not isinstance(value, str):
        raise TypeError("amounts must be text")
    return Decimal(value)


class FolderInUseError(Exception):
    """Another process already works with this folder."""


class FolderLock:
    """Keeps a second process out of a folder. The system releases it even after a crash."""

    def __init__(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        # A database lock behaves the same on Windows and Linux. Nothing is stored in it.
        self._connection = sqlite3.connect(folder / "lock", timeout=0, isolation_level=None)
        try:
            self._connection.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as error:
            self._connection.close()
            raise FolderInUseError(f"{folder} is used by another process") from error

    def release(self) -> None:
        self._connection.close()
