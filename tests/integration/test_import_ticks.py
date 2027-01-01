"""The import command from file to stored candles, using the shipped example settings."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from adapters.storage.parquet import ParquetBarStore, ParquetTickStore
from core.config.settings import Settings
from core.domain.enums import Timeframe
from scripts.import_ticks import main

ROOT = Path(__file__).resolve().parents[2]
START = datetime(2027, 1, 4, 23, 50, tzinfo=UTC)


@pytest.fixture(autouse=True)
def project(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    (tmp_path / ".env").write_bytes((ROOT / ".env.example").read_bytes())
    monkeypatch.chdir(tmp_path)


def write(path: Path, start: datetime, seconds: int, *extra: str) -> Path:
    rows = [
        f"{(start + timedelta(seconds=i)).isoformat()},{2000 + i % 7}.10,{2000 + i % 7}.40"
        for i in range(seconds)
    ]
    path.write_text("\n".join(["timestamp,bid,ask", *rows, *extra]), encoding="utf-8")
    return path


def count(timeframe: Timeframe) -> int:
    return len(list(ParquetBarStore(Path("research/datasets")).read("XAUUSD", timeframe)))


def test_import_stores_ticks_and_candles_across_midnight(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = write(tmp_path / "a.csv", START, 1801, "bad row")
    assert main([str(file), "--source", "test"]) == 0
    assert len(list(ParquetTickStore(Path("research/datasets")).read("XAUUSD"))) == 1801
    assert [count(t) for t in (Timeframe.M1, Timeframe.M5, Timeframe.M15)] == [30, 6, 2]
    output = capsys.readouterr().out
    assert "rejected: 1" in output
    assert "line 1803: WRONG_COLUMN_COUNT" in output


def test_importing_again_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = write(tmp_path / "a.csv", START, 601)
    assert main([str(file), "--source", "test"]) == 0
    assert main([str(file), "--source", "test"]) == 0
    assert "already stored" in capsys.readouterr().out
    assert count(Timeframe.M1) == 10


def test_a_following_file_completes_the_open_candle(tmp_path: Path) -> None:
    """The first file stops in the middle of a minute, so that candle must wait."""
    assert main([str(write(tmp_path / "a.csv", START, 90)), "--source", "test"]) == 0
    assert count(Timeframe.M1) == 1
    later = write(tmp_path / "b.csv", START + timedelta(seconds=90), 90)
    assert main([str(later), "--source", "test"]) == 0
    bars = list(ParquetBarStore(Path("research/datasets")).read("XAUUSD", Timeframe.M1))
    assert [bar.tick_count for bar in bars] == [60, 60]


def test_bad_file_fails_clearly_and_stores_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = write(tmp_path / "a.csv", START, 100, "bad row")
    assert main([str(file), "--source", "test"]) == 1
    assert "1 of 101 rows rejected" in capsys.readouterr().err
    assert not list(Path("research/datasets").rglob("*.parquet"))
