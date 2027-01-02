"""How another program tells the worker to use the kill switch: one small file per command."""

import json
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from adapters.storage.files import write_json
from core.domain.validation import require_text


class CommandKind(str, Enum):
    ACTIVATE = "activate"
    RESET = "reset"


@dataclass(frozen=True, slots=True)
class Command:
    kind: CommandKind
    reason: str


class CommandFolder:
    """Commands wait here until the worker has carried them out, also while it is not running."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def send(self, command: Command) -> None:
        require_text("reason", command.reason)
        write_json(self._path(command.kind), {"reason": command.reason})

    def waiting(self) -> tuple[Command, ...]:
        """Return waiting commands. An activation comes last, so it wins over a reset."""
        commands = []
        for kind in (CommandKind.RESET, CommandKind.ACTIVATE):
            path = self._path(kind)
            if not path.exists():
                continue
            try:
                reason = str(json.loads(path.read_text(encoding="utf-8"))["reason"])
            except (OSError, ValueError, KeyError, TypeError):
                if kind is CommandKind.RESET:
                    continue  # Unclear permission is no permission.
                reason = "UNREADABLE_COMMAND"
            commands.append(Command(kind, reason))
        return tuple(commands)

    def remove(self, kind: CommandKind) -> None:
        self._path(kind).unlink(missing_ok=True)

    def _path(self, kind: CommandKind) -> Path:
        return self._folder / f"{kind.value}.json"
