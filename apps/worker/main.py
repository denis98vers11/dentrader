"""Runs paper trading until it is stopped with Ctrl+C. It never places a real order.

uv run python -m apps.worker.main --speed 60
"""

import argparse
import asyncio
import contextlib
import logging
import sys
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from adapters.market_data.simulated import SimulatedTicks
from adapters.storage.files import FolderInUseError, FolderLock, write_json
from adapters.storage.paper_account import PaperAccountError
from apps.folders import DEFAULT, RuntimeFolder
from apps.worker.desk import PaperDesk, StartError, next_start
from core.config.settings import ConfigurationError, load_settings
from core.domain.market import MarketTick
from core.market_data.provider import LiveTickSource

_PAUSE = 1.0
"""Seconds between two looks at commands, and between two status files."""
_WAITING_TICKS = 1000

_log = logging.getLogger(__name__)


async def run(
    desk: PaperDesk,
    source: LiveTickSource,
    folder: RuntimeFolder,
    *,
    stop_after: timedelta | None = None,
) -> None:
    """Process ticks until the source ends or stop_after has passed."""
    queue: asyncio.Queue[MarketTick | None] = asyncio.Queue(_WAITING_TICKS)
    reader = asyncio.create_task(_read(source, queue))
    loop = asyncio.get_running_loop()
    began = loop.time()
    next_look = began
    received_at: datetime | None = None
    desk.log("started", source.name)
    try:
        while stop_after is None or loop.time() - began < stop_after.total_seconds():
            if loop.time() >= next_look:
                next_look = loop.time() + _PAUSE
                await desk.carry_out_commands()
                await _write_status(desk, source, folder, received_at, is_running=True)
            try:
                tick = await asyncio.wait_for(queue.get(), _PAUSE)
            except TimeoutError:
                continue  # Commands must work even if the market is silent.
            if tick is None:
                break
            received_at = datetime.now(UTC)
            await desk.process(tick)
        if reader.done():
            reader.result()  # Raises what stopped the source.
    finally:
        reader.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await reader
        desk.log("stopped", source.name)
        await _write_status(desk, source, folder, received_at, is_running=False)


async def _read(source: LiveTickSource, queue: asyncio.Queue[MarketTick | None]) -> None:
    try:
        async for tick in source.ticks():
            await queue.put(tick)
    finally:
        # Without waiting: when cancelled, nobody may be left to empty a full queue.
        with contextlib.suppress(asyncio.QueueFull):
            queue.put_nowait(None)


async def _write_status(
    desk: PaperDesk,
    source: LiveTickSource,
    folder: RuntimeFolder,
    received_at: datetime | None,
    *,
    is_running: bool,
) -> None:
    status = await desk.status() | {
        "is_running": is_running,
        "updated_at": datetime.now(UTC).isoformat(),
        "last_tick_received_at": None if received_at is None else received_at.isoformat(),
        "source": source.name,
        "is_simulated": source.is_simulated,
    }
    try:
        write_json(folder.status, status)
    except OSError as error:
        # On Windows this happens when the API reads the file at the same moment.
        _log.warning("the status was not written: %s", error)


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run paper trading with simulated prices.")
    parser.add_argument("--data", type=Path, default=DEFAULT, help="folder for all saved data")
    parser.add_argument("--balance", type=Decimal, default=Decimal(10000))
    parser.add_argument("--speed", type=float, default=1.0, help="simulated seconds per second")
    parser.add_argument("--seed", type=int, help="repeat the same simulated prices")
    parser.add_argument("--minutes", type=float, help="stop after this real time")
    options = parser.parse_args(arguments)
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    folder = RuntimeFolder(options.data)
    try:
        settings = load_settings()
        logging.getLogger().setLevel(settings.log_level)
        lock = FolderLock(folder.root)
        try:
            desk = PaperDesk(settings, folder, starting_balance=options.balance)
            source = SimulatedTicks(
                symbol=settings.symbol,
                start=next_start(desk, datetime.now(UTC)),
                speed=options.speed,
                seed=options.seed,
            )
            limit = None if options.minutes is None else timedelta(minutes=options.minutes)
            print("Paper trading with SIMULATED prices. Stop with Ctrl+C.", flush=True)
            asyncio.run(run(desk, source, folder, stop_after=limit))
        finally:
            lock.release()
    except KeyboardInterrupt:
        print("Stopped. An open position stays saved and is closed at the next start.")
    except (
        ConfigurationError,
        FolderInUseError,
        PaperAccountError,
        StartError,
        OSError,
        ValueError,
    ) as error:
        print(f"The worker stopped: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
