"""Where the worker keeps its data and where the API finds it."""

from dataclasses import dataclass
from pathlib import Path

DEFAULT = Path("runtime")


@dataclass(frozen=True, slots=True)
class RuntimeFolder:
    root: Path

    @property
    def account(self) -> Path:
        return self.root / "account.json"

    @property
    def risk(self) -> Path:
        return self.root / "risk.json"

    @property
    def status(self) -> Path:
        return self.root / "status.json"

    @property
    def journal(self) -> Path:
        return self.root / "journal"

    @property
    def commands(self) -> Path:
        return self.root / "commands"
