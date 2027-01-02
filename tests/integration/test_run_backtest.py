"""From a tick file to a backtest report, with the commands a user would run."""

from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest

from backtesting.reports.markdown import write_report
from core.market_data.sessions import is_market_open
from scripts import compare_strategies, find_signal, import_ticks, run_backtest, validate_strategy
from tests.integration.test_strategies_on_ticks import market
from tests.unit.backtesting.test_backtest import Scripted, prices, run

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    for name, value in (line.split("=", 1) for line in lines if line):
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("STALE_AFTER_SECONDS", "20")  # the artificial ticks are 15 seconds apart
    monkeypatch.chdir(tmp_path)
    rows = [
        f"{tick.timestamp:%Y-%m-%dT%H:%M:%SZ},{tick.bid},{tick.ask}"
        for tick in market(3, hours=30)
        if is_market_open(tick.timestamp)
    ]
    (tmp_path / "ticks.csv").write_text("timestamp,bid,ask\n" + "\n".join(rows) + "\n", "utf-8")
    assert import_ticks.main(["ticks.csv", "--source", "test", "--data", "store"]) == 0
    return tmp_path / "store"


def test_report_on_imported_ticks(data: Path, capsys: pytest.CaptureFixture[str]) -> None:
    arguments = ["--data", str(data), "--strategy", "donchian-breakout", "--strategy"]
    arguments += ["rsi-reversal", "--balance", "20000"]
    assert run_backtest.main([*arguments, "--output", "report.md"]) == 0
    printed = capsys.readouterr().out
    report = Path("report.md").read_text(encoding="utf-8")
    assert printed.endswith(report + "\n")
    for text in (
        "- Period: 2027-01-04 14:00 to 2027-01-05 19:59 UTC",
        "trading days: 2",
        "Starting balance: 20000 USD",
        "## rsi-reversal",
        "## donchian-breakout",
        "Only 2 trading days",
        "## Limits of this simulation",
        "| PAPER_LATENCY_MS | 500 |",
    ):
        assert text in report
    assert "DATABASE_URL" not in report
    assert "ema-momentum" not in report
    # The same run in several processes, without overwriting the first report.
    assert run_backtest.main([*arguments, "--workers", "2", "--output", "second.md"]) == 0
    assert Path("second.md").read_text(encoding="utf-8") == report
    assert run_backtest.main([*arguments, "--output", "report.md"]) == 1


def test_period_can_be_limited(data: Path, capsys: pytest.CaptureFixture[str]) -> None:
    options = ["--data", str(data), "--strategy", "decision"]
    assert run_backtest.main([*options, "--start", "2027-01-05"]) == 0
    assert "- Period: 2027-01-05 00:00 to 2027-01-05 19:59 UTC" in capsys.readouterr().out
    assert run_backtest.main([*options, "--start", "2028-01-01"]) == 1
    assert "at least one tick" in capsys.readouterr().err


@pytest.mark.parametrize("balance", ["0", "-5", "nan", "many"])
def test_balance_must_be_positive(data: Path, balance: str) -> None:
    with pytest.raises(SystemExit):
        run_backtest.main(["--balance", balance])


def test_report_shows_the_hand_calculated_trade() -> None:
    won = run(prices((1, "2000.00"), (60, "2003.50")), Scripted())
    report = write_report({"scripted": won}, {"RISK": D("0.0025")})
    # Gross 23.20 less 0.56 commission. The entry commission came first, so the drawdown is the
    # spread, slippage and commission of a position that has just been opened: 8 x 0.40 + 0.28.
    assert "| scripted | 1 | 22.64 | - | 22.64 | 100.0% | 3.48 (0.0%) | - | - |" in report
    assert "Commission 0.56, slippage 0.80" in report
    assert "- Exits: TAKE_PROFIT 1" in report
    assert "| RISK | 0.0025 |" in report


def test_results_from_different_ticks_cannot_share_a_report() -> None:
    first = run(prices((1, "2000.00")), Scripted())
    second = run(prices((1, "2000.00"), (2, "2000.00")), Scripted())
    with pytest.raises(ValueError, match="different ticks"):
        write_report({"a": first, "b": second}, {})
    with pytest.raises(ValueError, match="at least one"):
        write_report({}, {})


def test_validation_command(data: Path, capsys: pytest.CaptureFixture[str]) -> None:
    arguments = ["donchian-breakout", "--data", str(data), "--start", "2027-01-04"]
    arguments += ["--end", "2027-01-06", "--train-days", "1", "--test-days", "1"]
    assert validate_strategy.main([*arguments, "--holdout-days", "1"]) == 1
    assert "too short" in capsys.readouterr().err
    options = [*arguments, "--holdout-days", "0", "--fewest-trades", "1", "--use-holdout"]
    assert validate_strategy.main(options) == 1  # there is nothing to hold out
    assert "holdout" in capsys.readouterr().err
    assert validate_strategy.main([*options[:-1]]) == 0
    printed = capsys.readouterr().out
    assert "# Validation of donchian-breakout" in printed
    assert "| stop 1.5 ATR, reward 1.5, 10 min |" in printed
    assert "## Holdout" not in printed


def test_comparison_of_months(data: Path, capsys: pytest.CaptureFixture[str]) -> None:
    january = compare_strategies.run_month([data], date(2027, 1, 1))
    assert len(january) == 97  # 8 strategies with 12 variants each, and the decision engine
    months = [date(2027, 1, 1), date(2027, 2, 1)]
    report = "\n".join(compare_strategies.write_report(months, [january, january], 1, 1))
    assert "tested on 2027-02 to 2027-02" in report
    assert "| donchian-breakout: stop 1.5 ATR, reward 1.5, 10 min |" in report
    heavy = {
        name: replace(result, daily_equity=((date(2027, 1, 4), D(100)), (date(2027, 1, 5), D(100))))
        for name, result in january.items()
    }  # two such months lose more than one account holds
    assert compare_strategies.write_report(months, [heavy, heavy], 1, 1)
    arguments = ["--data", str(data), "--first", "2027-01", "--last", "2027-02", "--workers", "1"]
    assert compare_strategies.main(arguments) == 1  # February has no ticks
    assert "at least one tick" in capsys.readouterr().err
    with pytest.raises(ValueError, match="without overlap"):
        compare_strategies.run_month([data, data], date(2027, 1, 1))
    Path("old.md").write_text("old", encoding="utf-8")
    assert compare_strategies.main([*arguments, "--output", "old.md"]) == 1
    assert Path("old.md").read_text(encoding="utf-8") == "old"


def test_search_keeps_the_holdout_and_old_reports(
    data: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    arguments = ["--data", str(data), "--first", "2026-01", "--last"]
    assert find_signal.main([*arguments, "2026-10"]) == 1
    assert "kept for the final check" in capsys.readouterr().err
    assert find_signal.main([*arguments, "2026-03"]) == 1
    assert "a later month" in capsys.readouterr().err
    assert find_signal.main([*arguments, "2026-09"]) == 1
    assert "no candles" in capsys.readouterr().err
    Path("old.md").write_text("old", encoding="utf-8")
    assert find_signal.main([*arguments, "2026-09", "--output", "old.md"]) == 1
    assert Path("old.md").read_text(encoding="utf-8") == "old"


def test_search_refuses_the_same_candles_twice(
    data: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(find_signal, "HOLDOUT", date(2030, 1, 1))
    arguments = ["--first", "2026-10", "--last", "2027-01", "--data", str(data), str(data)]
    assert find_signal.main(arguments) == 1
    assert "without overlap" in capsys.readouterr().err
