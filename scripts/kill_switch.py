"""Stops all new entries, or permits them again. Open positions can always be closed.

uv run python -m scripts.kill_switch activate "reason"
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from adapters.storage.commands import Command, CommandFolder, CommandKind
from core.domain.errors import DomainValidationError


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Control the kill switch of the worker.")
    parser.add_argument("action", choices=[kind.value for kind in CommandKind])
    parser.add_argument("reason", help="why; it is recorded")
    parser.add_argument("--data", type=Path, default=Path("runtime"))
    options = parser.parse_args(arguments)
    try:
        CommandFolder(options.data / "commands").send(
            Command(CommandKind(options.action), options.reason)
        )
    except (DomainValidationError, OSError) as error:
        print(f"Nothing was sent: {error}", file=sys.stderr)
        return 1
    print("Sent. A running worker reacts within about a second, otherwise at its next start.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
