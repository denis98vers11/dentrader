"""Every decision as one JSON object per line, in one file per day."""

import json
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any


class JsonJournal:
    """Appends events and keeps them on disk. correlation_id connects a signal to its order.

    Every line has the same fields; more can be added in details.
    """

    def __init__(self, folder: Path, symbol: str) -> None:
        self._folder = folder
        self._symbol = symbol

    def write(
        self,
        event_type: str,
        *,
        timestamp: datetime,
        component: str,
        strategy_id: str | None = None,
        model_version: str | None = None,
        correlation_id: str | None = None,
        decision: str | None = None,
        reason: str | None = None,
        execution_status: str | None = None,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        line = {
            "timestamp": timestamp.isoformat(),
            "component": component,
            "event_type": event_type,
            "symbol": self._symbol,
            "strategy_id": strategy_id,
            "model_version": model_version,
            "correlation_id": correlation_id,
            "decision": decision,
            "reason": reason,
            "execution_status": execution_status,
            "details": dict(details or {}),
        }
        self._folder.mkdir(parents=True, exist_ok=True)
        path = self._folder / f"{timestamp:%Y-%m-%d}.jsonl"
        with path.open("a", encoding="utf-8", newline="\n") as file:
            file.write(json.dumps(line, default=str) + "\n")


def read_events(folder: Path, limit: int) -> list[dict[str, Any]]:
    """Return the latest events, newest first. A line that is still being written is skipped."""
    events: list[dict[str, Any]] = []
    for path in sorted(folder.glob("*.jsonl"), reverse=True):
        for line in reversed(path.read_text(encoding="utf-8").splitlines()):
            try:
                events.append(json.loads(line))
            except ValueError:
                continue
            if len(events) >= limit:
                return events
    return events
