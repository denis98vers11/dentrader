"""Structural guarantees that hold regardless of which features exist."""

import ast
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_only_the_paper_broker_adapter_exists() -> None:
    brokers = ROOT / "adapters" / "brokers"
    packages = {p.name for p in brokers.iterdir() if p.is_dir() and p.name != "__pycache__"}
    modules = {p.name for p in brokers.glob("*.py")}

    assert packages == {"paper"}
    assert modules <= {"__init__.py", "base.py"}


def test_env_example_is_paper_only_and_contains_no_connection_secrets() -> None:
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    values = dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))

    assert values["EXECUTION_MODE"] == "paper"
    assert values["ENABLE_LIVE_TRADING"] == "false"
    assert values["BROKER_PROVIDER"] == "none"
    assert values["DATABASE_URL"] == ""
    assert values["REDIS_URL"] == ""


def test_env_files_with_real_values_are_ignored_by_git() -> None:
    def is_ignored(name: str) -> bool:
        result = subprocess.run(["git", "check-ignore", "-q", name], cwd=ROOT, check=False)
        return result.returncode == 0

    assert is_ignored(".env")
    assert is_ignored(".env.production")
    assert not is_ignored(".env.example")


def test_paper_broker_imports_nothing_that_could_reach_a_network() -> None:
    allowed = {"adapters", "core", "dataclasses", "datetime", "decimal", "typing"}
    files = list((ROOT / "adapters" / "brokers").rglob("*.py"))
    assert files
    for path in files:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            assert {name.split(".")[0] for name in names} <= allowed, path


def test_no_project_code_imports_a_network_library() -> None:
    """All data is local in this phase, so nothing outside the unused API needs a network."""
    banned = {"aiohttp", "ftplib", "http", "httpx", "requests", "socket", "urllib", "websockets"}
    files = [p for top in ("core", "adapters", "scripts") for p in (ROOT / top).rglob("*.py")]
    assert files
    for path in files:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            assert not {name.split(".")[0] for name in names} & banned, path


def test_only_the_risk_engine_creates_risk_decisions() -> None:
    """An approval from anywhere else would be a way around the risk rules."""
    files = [
        path
        for top in ("apps", "adapters", "backtesting", "core", "scripts")
        for path in (ROOT / top).rglob("*.py")
        if (ROOT / "core" / "risk") not in path.parents
    ]
    assert files
    for path in files:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                called = node.func
                name = called.attr if isinstance(called, ast.Attribute) else None
                name = called.id if isinstance(called, ast.Name) else name
                assert name != "RiskDecision", path
