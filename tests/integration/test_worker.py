"""The application as a user runs it, with its files, commands and API."""

import asyncio
import json
import re
import threading
import time
import urllib.error
import urllib.request
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest
import uvicorn

from adapters.market_data.simulated import SimulatedTicks
from adapters.storage.commands import Command, CommandFolder, CommandKind
from adapters.storage.files import FolderLock
from adapters.storage.journal import JsonJournal, read_events
from apps.api.main import create_app
from apps.folders import RuntimeFolder
from apps.worker import main as worker
from apps.worker.desk import PaperDesk, StartError, next_start
from core.config.settings import load_settings
from core.domain.market import MarketTick
from core.market_data.sessions import is_market_open
from scripts import kill_switch
from tests.integration.paper_system import quote
from tests.unit.backtesting.test_backtest import Scripted

ROOT = Path(__file__).resolve().parents[2]
START = datetime(2027, 1, 4, 14, tzinfo=UTC)


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> RuntimeFolder:
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    for name, value in (line.split("=", 1) for line in lines if line):
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(tmp_path)
    return RuntimeFolder(tmp_path / "runtime")


def new_desk(folder: RuntimeFolder, proposer: Scripted | None = None) -> PaperDesk:
    return PaperDesk(
        load_settings(None), folder, starting_balance=D(10000), proposer=proposer or Scripted()
    )


async def feed(desk: PaperDesk, seconds: range, bid: str = "2000.00") -> None:
    for second in seconds:
        await desk.process(quote(START + timedelta(seconds=second), bid))


def events(folder: RuntimeFolder, kind: str) -> list[dict[str, Any]]:
    return [item for item in read_events(folder.journal, 10000) if item["event_type"] == kind]


def send(folder: RuntimeFolder, kind: CommandKind, reason: str = "test") -> None:
    CommandFolder(folder.commands).send(Command(kind, reason))


async def test_one_trade_leaves_a_complete_trail(folder: RuntimeFolder) -> None:
    desk = new_desk(folder)
    await feed(desk, range(65))
    status = await desk.status()
    assert status["position"]["side"] == "BUY"
    assert status["feed_status"] == "OK"
    await feed(desk, range(65, 70), "1990.00")
    assert (await desk.status())["position"] is None
    (proposal,), (decision,), (order,) = (
        events(folder, kind) for kind in ("proposal", "risk_decision", "order")
    )
    required = {"timestamp", "component", "event_type", "symbol", "strategy_id", "model_version"}
    required |= {"correlation_id", "decision", "reason", "execution_status"}
    for event in read_events(folder.journal, 100):
        assert required <= event.keys()
    keys = {item["correlation_id"] for item in (proposal, decision, order)}
    assert keys == {"only"}
    assert (proposal["decision"], decision["decision"]) == ("BUY", "APPROVED")
    leave, entry = events(folder, "fill")
    assert (entry["reason"], leave["reason"]) == ("ORDER", "STOP_LOSS")
    assert (await desk.status())["counts"]["fills"] == 2


async def test_second_start_continues(folder: RuntimeFolder) -> None:
    await feed(new_desk(folder), range(65))
    desk = new_desk(folder)
    assert desk.last_activity == START + timedelta(seconds=64)
    assert next_start(desk, START) == START + timedelta(seconds=65)
    assert next_start(desk, START + timedelta(days=1)) == START + timedelta(days=1)
    await feed(desk, range(65, 75))
    status = await desk.status()
    assert status["position"] is None  # closed at once, as its plan is unknown
    assert status["risk"]["kill_switch"] is None
    assert D(status["account"]["balance"]) < 10000


async def test_saved_files_must_belong_together(folder: RuntimeFolder) -> None:
    await feed(new_desk(folder), range(65))
    risk = folder.risk.read_text(encoding="utf-8")
    folder.risk.unlink()
    with pytest.raises(StartError, match="past losses"):
        new_desk(folder)
    folder.risk.write_text("{", encoding="utf-8")
    with pytest.raises(StartError, match="past losses"):
        new_desk(folder)
    folder.risk.write_text(risk, encoding="utf-8")
    folder.account.unlink()
    with pytest.raises(StartError, match="account"):
        new_desk(folder)


async def test_kill_switch_stops_entries_until_it_is_reset(folder: RuntimeFolder) -> None:
    desk = new_desk(folder)
    await feed(desk, range(30))
    send(folder, CommandKind.RESET, "left over")
    send(folder, CommandKind.ACTIVATE, "news")
    await desk.carry_out_commands()  # the activation wins
    await feed(desk, range(30, 66))
    status = await desk.status()
    assert status["risk"]["kill_switch"]["reason"] == "news"
    assert status["position"] is None
    assert not events(folder, "order")
    (refusal,) = events(folder, "risk_decision")  # logged once, not at every tick
    assert "KILL_SWITCH" in refusal["reason"]

    send(folder, CommandKind.RESET, "news are over")
    await desk.carry_out_commands()
    assert (await desk.status())["risk"]["kill_switch"] is None
    assert [item["decision"] for item in events(folder, "kill_switch")][:2] == [
        "RESET",
        "ACTIVATED",
    ]
    assert not CommandFolder(folder.commands).waiting()


async def test_kill_switch_sent_before_the_start(folder: RuntimeFolder) -> None:
    send(folder, CommandKind.ACTIVATE)
    desk = new_desk(folder)
    await desk.carry_out_commands()
    await feed(desk, range(5))
    await desk.carry_out_commands()
    assert (await desk.status())["risk"]["kill_switch"] is not None
    assert not CommandFolder(folder.commands).waiting()


async def test_damaged_commands_err_on_the_safe_side(folder: RuntimeFolder) -> None:
    desk = new_desk(folder)
    await feed(desk, range(5))
    send(folder, CommandKind.ACTIVATE)
    send(folder, CommandKind.RESET)
    for path in folder.commands.iterdir():
        path.write_text("{", encoding="utf-8")
    await desk.carry_out_commands()
    assert (await desk.status())["risk"]["kill_switch"]["reason"] == "UNREADABLE_COMMAND"


async def test_faulty_ticks_are_counted_and_ignored(folder: RuntimeFolder) -> None:
    desk = new_desk(folder)
    await feed(desk, range(5))
    await desk.process(quote(START, "2000.00"))
    counts = (await desk.status())["counts"]
    assert counts["ticks"] == 5
    assert sum(value for name, value in counts.items() if name.startswith("tick:")) == 1


class Silent:
    """Sends some ticks and then nothing, or an error."""

    name = "silent"
    is_simulated = True

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    async def ticks(self) -> AsyncIterator[MarketTick]:
        for second in range(5):
            yield quote(START + timedelta(seconds=second), "2000.00")
        if self.error is not None:
            raise self.error
        await asyncio.sleep(60)


async def test_commands_work_while_the_market_is_silent(folder: RuntimeFolder) -> None:
    desk = new_desk(folder)
    task = asyncio.create_task(
        worker.run(desk, Silent(), folder, stop_after=timedelta(seconds=2.5))
    )
    await asyncio.sleep(0.5)
    send(folder, CommandKind.ACTIVATE, "silence")
    await task
    status = json.loads(folder.status.read_text(encoding="utf-8"))
    assert status["risk"]["kill_switch"]["reason"] == "silence"
    assert status["is_running"] is False


async def test_failing_source_ends_the_worker(folder: RuntimeFolder) -> None:
    with pytest.raises(OSError, match="connection lost"):
        await worker.run(new_desk(folder), Silent(OSError("connection lost")), folder)
    assert events(folder, "stopped")


async def test_simulated_ticks_skip_closures_and_repeat() -> None:
    async def first(count: int) -> list[MarketTick]:
        saturday = datetime(2027, 1, 2, 12, tzinfo=UTC)
        source = SimulatedTicks(symbol="XAUUSD", start=saturday, speed=1000, seed=1)
        ticks = []
        async for tick in source.ticks():
            ticks.append(tick)
            if len(ticks) == count:
                break
        return ticks

    ticks = await first(300)
    assert ticks == await first(300)
    assert all(is_market_open(tick.timestamp) for tick in ticks)
    assert ticks[0].timestamp == datetime(2027, 1, 3, 23, tzinfo=UTC)


def test_commands_for_the_user(
    folder: RuntimeFolder, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert kill_switch.main(["activate", " "]) == 1
    assert kill_switch.main(["activate", "by hand"]) == 0
    arguments = ["--speed", "1000", "--seed", "1", "--minutes", "0.05"]
    assert worker.main(arguments) == 0
    assert "SIMULATED" in capsys.readouterr().out
    status = json.loads(folder.status.read_text(encoding="utf-8"))
    assert status["risk"]["kill_switch"]["reason"] == "by hand"
    assert status["counts"]["ticks"] > 0  # how many depends on the speed of the disk
    lock = FolderLock(folder.root)
    assert worker.main(arguments) == 1
    assert "used by another process" in capsys.readouterr().err
    lock.release()
    monkeypatch.delenv("EXECUTION_MODE")
    assert worker.main(arguments) == 1


def test_journal_skips_a_line_being_written(tmp_path: Path) -> None:
    journal = JsonJournal(tmp_path, "XAUUSD")
    for day in (4, 5):
        moment = datetime(2027, 1, day, tzinfo=UTC)
        journal.write("one", timestamp=moment, component="test")
        journal.write("two", timestamp=moment, component="test", details={"price": D("1.10")})
    with (tmp_path / "2027-01-05.jsonl").open("a", encoding="utf-8") as file:
        file.write('{"event_type": "thr')
    found = read_events(tmp_path, 3)
    assert [item["event_type"] for item in found] == ["two", "one", "two"]
    assert found[0]["details"] == {"price": "1.10"}


@pytest.fixture
def api(folder: RuntimeFolder) -> Iterator[str]:
    config = uvicorn.Config(create_app(folder), host="127.0.0.1", port=0, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join()


def call(url: str, body: object = None, **headers: str) -> tuple[int, Any]:
    data = None if body is None else json.dumps(body).encode()
    names = {name.replace("_", "-"): value for name, value in headers.items()}
    request = urllib.request.Request(url, data, {"Content-Type": "application/json"} | names)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        with error:
            return error.code, None


def test_api_shows_the_status(folder: RuntimeFolder, api: str) -> None:
    assert call(f"{api}/api/status")[0] == 503
    assert call(f"{api}/api/events") == (200, [])
    asyncio.run(worker.run(new_desk(folder), Silent(), folder, stop_after=timedelta(seconds=0.5)))
    code, status = call(f"{api}/api/status")
    assert (code, status["is_running"], status["mode"]) == (200, False, "paper")
    assert call(f"{api}/health")[0] == 503
    saved = json.loads(folder.status.read_text(encoding="utf-8"))
    for age, expected in ((0, 200), (60, 503)):
        written = datetime.now(UTC) - timedelta(seconds=age)
        change = {"is_running": True, "updated_at": written.isoformat()}
        folder.status.write_text(json.dumps(saved | change), encoding="utf-8")
        assert call(f"{api}/health")[0] == expected
    latest = call(f"{api}/api/events?limit=2")[1]
    assert [item["event_type"] for item in latest][:1] == ["stopped"]
    assert call(f"{api}/api/events?limit=0")[0] == 422


def test_api_can_only_stop_entries(folder: RuntimeFolder, api: str) -> None:
    url, commands = f"{api}/api/kill-switch", CommandFolder(folder.commands)
    assert call(url, {"reason": "x"})[0] == 403  # what another website could send
    assert call(f"{api}/api/status", Host="evil.example")[0] == 400
    assert call(url, {"reason": " "}, X_Requested_With="test")[0] == 422
    assert commands.waiting() == ()
    assert call(url, {"reason": "news"}, X_Requested_With="test")[0] == 202
    assert commands.waiting() == (Command(CommandKind.ACTIVATE, "news"),)


def test_dashboard_loads_nothing_from_elsewhere(api: str) -> None:
    with urllib.request.urlopen(f"{api}/", timeout=5) as response:
        page = response.read().decode()
        assert "default-src 'self'" in response.headers["Content-Security-Policy"]
    script = (ROOT / "apps/api/static/app.js").read_text(encoding="utf-8")
    for name in ("app.js", "style.css"):
        assert f"/static/{name}" in page
        with urllib.request.urlopen(f"{api}/static/{name}", timeout=5) as response:
            assert response.status == 200
    assert "http" not in page
    assert "innerHTML" not in script  # journal texts must never become page code
    for element in re.findall(r'(?:byId|show|fillList|fillTable|drawChart)\("([^"]+)"', script):
        assert f'id="{element}"' in page
