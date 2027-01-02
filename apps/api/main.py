"""Shows the worker's state and can stop new entries. It cannot trade or change any setting.

uv run python -m apps.api.main
"""

import argparse
import json
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

import uvicorn
from fastapi import FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, StringConstraints
from starlette.middleware.trustedhost import TrustedHostMiddleware

from adapters.storage.commands import Command, CommandFolder, CommandKind
from adapters.storage.journal import read_events
from apps.folders import DEFAULT, RuntimeFolder

_STATIC = Path(__file__).parent / "static"
_SILENT_AFTER = timedelta(seconds=10)


class KillRequest(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


def create_app(folder: RuntimeFolder) -> FastAPI:
    app = FastAPI(title="Gold Scalper (paper trading)")
    # Other websites open in the same browser must not reach this, even by renaming their server.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    app.mount("/static", StaticFiles(directory=_STATIC), name="static")

    @app.middleware("http")
    async def protect(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        # Nothing from elsewhere is loaded, and no other page can show this one in a frame.
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src data:; frame-ancestors 'none'"
        )
        return response

    @app.get("/", include_in_schema=False)
    def dashboard() -> FileResponse:
        return FileResponse(_STATIC / "index.html")

    @app.get("/api/status")
    def status() -> dict[str, Any]:
        """The worker's latest status. is_running is False if it has not written for a while."""
        try:
            values: dict[str, Any] = json.loads(folder.status.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise HTTPException(503, "the worker has never run") from None
        except (OSError, ValueError):
            raise HTTPException(503, "the status cannot be read right now") from None
        age = datetime.now(UTC) - datetime.fromisoformat(values["updated_at"])
        values["is_running"] = values["is_running"] and age < _SILENT_AFTER
        return values

    @app.get("/health")
    def health() -> dict[str, str]:
        if not status()["is_running"]:
            raise HTTPException(503, "the worker is not running")
        return {"status": "ok"}

    @app.get("/api/events")
    def events(limit: Annotated[int, Query(ge=1, le=500)] = 50) -> list[dict[str, Any]]:
        """The latest decisions, newest first."""
        return read_events(folder.journal, limit)

    @app.post("/api/kill-switch", status_code=202)
    def activate_kill_switch(
        request: KillRequest, x_requested_with: Annotated[str | None, Header()] = None
    ) -> dict[str, str]:
        """Stop new entries. Permitting them again is possible only with the command."""
        # Browsers send this header to another site only with that site's permission.
        if x_requested_with is None:
            raise HTTPException(403, "the X-Requested-With header is missing")
        CommandFolder(folder.commands).send(Command(CommandKind.ACTIVATE, request.reason))
        return {"status": "sent"}

    return app


def main(arguments: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Show the worker's state on this computer.")
    parser.add_argument("--data", type=Path, default=DEFAULT)
    parser.add_argument("--port", type=int, default=8000)
    options = parser.parse_args(arguments)
    # Only this computer can connect.
    uvicorn.run(create_app(RuntimeFolder(options.data)), host="127.0.0.1", port=options.port)


if __name__ == "__main__":
    main()
