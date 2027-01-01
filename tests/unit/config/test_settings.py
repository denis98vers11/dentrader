import logging
import traceback
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from core.config.settings import ConfigurationError, Settings, load_settings

ROOT = Path(__file__).resolve().parents[3]
REQUIRED = {
    "EXECUTION_MODE": "paper",
    "SYMBOL": "XAUUSD",
    "RISK_PER_TRADE": "0.0025",
    "DAILY_LOSS_LIMIT": "0.01",
    "MAX_OPEN_POSITIONS": "1",
    "STALE_AFTER_SECONDS": "5",
    "UNEXPECTED_GAP_SECONDS": "300",
    "MAX_SPREAD": "1.00",
    "MAX_TICK_MOVE": "0.01",
    "MAX_REJECTED_ROWS": "0.001",
}
SECRET = "hunter2-do-not-leak"


@pytest.fixture(autouse=True)
def environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Start from exactly the required settings, whatever the developer's machine has set."""
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    for name, value in REQUIRED.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(tmp_path)


def test_required_settings_are_enough() -> None:
    settings = load_settings()
    assert settings.execution_mode == "paper"
    assert settings.enable_live_trading is False
    assert settings.broker_provider == "none"
    assert settings.database_url is None
    assert settings.risk_limits.risk_per_trade == Decimal("0.0025")
    assert settings.risk_limits.daily_loss_limit == Decimal("0.01")
    assert settings.risk_limits.maximum_open_positions == 1


def test_env_example_is_a_valid_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in REQUIRED:
        monkeypatch.delenv(name)
    assert load_settings(ROOT / ".env.example").symbol == "XAUUSD"


@pytest.mark.parametrize("name", REQUIRED)
@pytest.mark.parametrize("empty", [True, False])
def test_missing_critical_setting_fails(
    monkeypatch: pytest.MonkeyPatch, name: str, empty: bool
) -> None:
    if empty:
        monkeypatch.setenv(name, "")
    else:
        monkeypatch.delenv(name)
    with pytest.raises(ConfigurationError, match=f"{name}: Field required"):
        load_settings()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("EXECUTION_MODE", "live"),
        ("EXECUTION_MODE", "LIVE"),
        ("EXECUTION_MODE", "backtest"),
        ("ENABLE_LIVE_TRADING", "true"),
        ("ENABLE_LIVE_TRADING", "1"),
        ("ENABLE_LIVE_TRADING", "maybe"),
        ("BROKER_PROVIDER", "somebroker"),
        ("SYMBOL", "EURUSD"),
        ("APP_ENV", "prod"),
        ("LOG_LEVEL", "LOUD"),
    ],
)
def test_unsupported_values_fail(monkeypatch: pytest.MonkeyPatch, name: str, value: str) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ConfigurationError, match=name):
        load_settings()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("RISK_PER_TRADE", "0"),
        ("RISK_PER_TRADE", "-0.01"),
        ("RISK_PER_TRADE", "0.25"),
        ("RISK_PER_TRADE", "0.02"),  # above the daily limit
        ("RISK_PER_TRADE", "NaN"),
        ("RISK_PER_TRADE", "Infinity"),
        ("RISK_PER_TRADE", "0.25%"),
        ("DAILY_LOSS_LIMIT", "0"),
        ("DAILY_LOSS_LIMIT", "1"),
        ("DAILY_LOSS_LIMIT", "0.001"),  # below the risk per trade
        ("MAX_OPEN_POSITIONS", "0"),
        ("MAX_OPEN_POSITIONS", "2"),
        ("MAX_OPEN_POSITIONS", "1.5"),
    ],
)
def test_invalid_risk_values_fail(monkeypatch: pytest.MonkeyPatch, name: str, value: str) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ConfigurationError):
        load_settings()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("STALE_AFTER_SECONDS", "0"),
        ("STALE_AFTER_SECONDS", "5000"),  # milliseconds by mistake
        ("UNEXPECTED_GAP_SECONDS", "300000"),
        ("UNEXPECTED_GAP_SECONDS", "4"),  # below the stale threshold
        ("MAX_SPREAD", "0"),
        ("MAX_TICK_MOVE", "1"),  # a percentage by mistake
        ("MAX_REJECTED_ROWS", "-0.1"),
    ],
)
def test_invalid_quality_values_fail(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ConfigurationError):
        load_settings()


def test_quality_settings_become_limits() -> None:
    limits = load_settings().data_quality_limits
    assert limits.stale_after == timedelta(seconds=5)
    assert limits.unexpected_gap == timedelta(minutes=5)
    assert limits.maximum_spread == Decimal("1.00")
    assert limits.maximum_tick_move == Decimal("0.01")
    assert limits.maximum_rejected_rows == Decimal("0.001")


def test_sanity_ceilings_are_inclusive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RISK_PER_TRADE", "0.05")
    monkeypatch.setenv("DAILY_LOSS_LIMIT", "0.20")
    assert load_settings().risk_per_trade == Decimal("0.05")


def test_every_problem_is_reported_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SYMBOL")
    monkeypatch.setenv("EXECUTION_MODE", "live")
    with pytest.raises(ConfigurationError) as caught:
        load_settings()
    assert "SYMBOL" in str(caught.value)
    assert "EXECUTION_MODE" in str(caught.value)


def test_env_file_is_read_and_environment_wins(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / ".env").write_text("LOG_LEVEL=DEBUG\nAPP_ENV=test\n", encoding="utf-8")
    monkeypatch.setenv("LOG_LEVEL", "ERROR")
    settings = load_settings()
    assert (settings.log_level, settings.app_env) == ("ERROR", "test")


def test_environment_cannot_hide_live_mode_behind_the_env_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / ".env").write_text("EXECUTION_MODE=paper\n", encoding="utf-8")
    monkeypatch.setenv("EXECUTION_MODE", "live")
    with pytest.raises(ConfigurationError, match="EXECUTION_MODE"):
        load_settings()


def test_unknown_name_in_env_file_fails_without_showing_its_value(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(f"BROKER_PASSWORD={SECRET}\n", encoding="utf-8")
    with pytest.raises(ConfigurationError, match="BROKER_PASSWORD") as caught:
        load_settings()
    assert SECRET not in "".join(traceback.format_exception(caught.value))


def test_settings_cannot_be_changed_after_loading() -> None:
    settings = load_settings()
    with pytest.raises(ValidationError, match="frozen"):
        settings.enable_live_trading = True  # type: ignore[misc]


def test_secrets_are_hidden_when_settings_are_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    url = f"postgresql://user:{SECRET}@localhost/db"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("REDIS_URL", f"redis://:{SECRET}@localhost")
    settings = load_settings()
    with caplog.at_level(logging.INFO):
        logging.getLogger("test").info("%s %r %s", settings, settings, settings.model_dump())
    assert SECRET not in caplog.text
    assert SECRET not in settings.model_dump_json()
    assert settings.database_url is not None
    assert settings.database_url.get_secret_value() == url


def test_errors_never_show_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", SECRET)
    monkeypatch.setenv("RISK_PER_TRADE", "5")  # fails the whole-model check, which sees all fields
    with pytest.raises(ConfigurationError) as caught:
        load_settings()
    assert SECRET not in "".join(traceback.format_exception(caught.value))
    assert caught.value.__context__ is None

    with pytest.raises(ValidationError) as raw:
        Settings()
    assert SECRET not in str(raw.value)


def test_secret_pasted_into_another_setting_is_not_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("SYMBOL", "RISK_PER_TRADE", "MAX_OPEN_POSITIONS", "LOG_LEVEL"):
        monkeypatch.setenv(name, SECRET)
    with pytest.raises(ConfigurationError) as caught:
        load_settings()
    assert SECRET not in str(caught.value)
