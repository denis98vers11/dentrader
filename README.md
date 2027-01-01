# GOLD SCALPER

A modular XAU/USD intraday scalping research system. **Paper trading only.** There is no
live broker adapter, and live mode is not supported.

The source of truth is [GOLD_SCALPER_MASTER_SPEC.md](GOLD_SCALPER_MASTER_SPEC.md).
See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for module boundaries.

## Setup (Windows)

Requires Git and [uv](https://docs.astral.sh/uv/). uv downloads Python 3.12 if needed.

```powershell
winget install --id astral-sh.uv -e
```

Open a new terminal, then run this in the repository root:

```powershell
uv sync --locked
```

## Checks

CI runs the same commands on Windows and Linux.

| Check | Command |
|---|---|
| Tests | `uv run pytest` |
| Lint | `uv run ruff check .` |
| Formatting | `uv run ruff format --check .` |
| Types | `uv run mypy` |
| Module boundaries | `uv run lint-imports` |

## Configuration

`.env.example` lists the settings. Copy it to `.env` for local use. `.env` is ignored by
Git; never commit credentials.
