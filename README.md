# GOLD SCALPER

A modular XAU/USD intraday scalping research system. **Paper trading only.** There is no
live broker adapter, and live mode is not supported.

The source of truth is [GOLD_SCALPER_MASTER_SPEC.md](GOLD_SCALPER_MASTER_SPEC.md).
Progress and the next steps are in [PROJECT_STATUS_AND_NEXT_STEPS.md](PROJECT_STATUS_AND_NEXT_STEPS.md) (Hungarian).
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

## Market data

Import a historical bid/ask tick file into `research/datasets` and build its candles:

```powershell
uv run python -m scripts.import_ticks ticks.csv --source provider-name
```

The file format is described in [docs/MARKET_DATA.md](docs/MARKET_DATA.md), and the indicators in
[docs/FEATURES.md](docs/FEATURES.md). Then backtest the strategies, as
described in [docs/TRADING_SPEC.md](docs/TRADING_SPEC.md#backtest):

```powershell
uv run python -m scripts.run_backtest --output report.md
```

To measure speed on your computer:

```powershell
uv run python -m scripts.benchmark_market_data
```

## Continuous integration

[The workflow](.github/workflows/ci.yml) runs every check above on Windows and Linux for each pull
request and each push to `main`. Dependencies come only from `uv.lock`, actions are pinned to exact
commits, and the workflow has read-only access. The `CI passed` job succeeds only if everything did.

Branch protection is a GitHub setting, not part of this repository. Under
**Settings > Rules > Rulesets**, create an active branch ruleset for the default branch:

1. Require a pull request before merging. Require an approval only if someone else can give it,
   because authors cannot approve their own pull requests.
2. Require status checks to pass, and add `CI passed`. It can be selected after the first run.
3. Block force pushes and restrict deletions.

## Configuration

Settings come from environment variables, or from `.env` in the repository root. Copy
`.env.example` to start. Environment variables win over `.env`, and empty values count as
missing. `.env` is ignored by Git; never commit credentials.

| Setting | Required | Accepted values |
|---|---|---|
| `EXECUTION_MODE` | Yes | `paper` |
| `SYMBOL` | Yes | `XAUUSD` |
| `RISK_PER_TRADE` | Yes | Fraction of equity, up to `0.05` (`0.0025` is 0.25%) |
| `DAILY_LOSS_LIMIT` | Yes | Fraction of equity, up to `0.20`, not below `RISK_PER_TRADE` |
| `MAX_OPEN_POSITIONS` | Yes | `1` |
| `MAX_CONSECUTIVE_LOSSES` | Yes | `1` to `20` |
| `LOSS_PAUSE_MINUTES` | Yes | Whole minutes, up to `1440` |
| `MIN_STOP_DISTANCE` | Yes | Price units (USD per ounce) |
| `MAX_POSITION_LOTS` | Yes | Lots; at least `MIN_LOT` and a multiple of `LOT_STEP` |
| `SLIPPAGE_ALLOWANCE` | Yes | Price units, for entry and exit together |
| `MAX_ENTRY_DEVIATION` | Yes | Price units; an entry that would fill worse than the quote by more is cancelled. At least `PAPER_MARKET_SLIPPAGE` |
| `COMMISSION_PER_LOT` | Yes | USD per lot for entry and exit together; may be `0` |
| `DECISION_VALIDITY_SECONDS` | Yes | Whole seconds, up to `60` |
| `ENTRY_CUTOFF_MINUTES` | Yes | Whole minutes without new trades before a closure, up to `240` |
| `CONTRACT_SIZE` | Yes | Ounces per lot |
| `TICK_SIZE` | Yes | Smallest price step |
| `MIN_LOT`, `LOT_STEP` | Yes | Lots; the minimum must be a multiple of the step |
| `MARGIN_RATE` | Yes | Fraction of the position value, up to `1` (`0.05` is 5%) |
| `PAPER_MARKET_SLIPPAGE` | Yes | Price units per market order; a multiple of `TICK_SIZE`, may be `0` |
| `PAPER_STOP_SLIPPAGE` | Yes | Price units per stop-loss, as above. Together with the market slippage at most `SLIPPAGE_ALLOWANCE` |
| `PAPER_LATENCY_MS` | Yes | Whole milliseconds before an order can fill, up to `10000` |
| `STALE_AFTER_SECONDS` | Yes | Whole seconds, not above `UNEXPECTED_GAP_SECONDS` |
| `UNEXPECTED_GAP_SECONDS` | Yes | Whole seconds, up to `3600` |
| `MAX_SPREAD` | Yes | Price units (USD per ounce) |
| `MAX_TICK_MOVE` | Yes | Fraction of price, up to `0.10` (`0.01` is 1%) |
| `MAX_REJECTED_ROWS` | Yes | Fraction of rows, up to `0.10` (`0.001` is 0.1%) |
| `ENABLE_LIVE_TRADING` | No | `false` |
| `BROKER_PROVIDER` | No | `none` (no external broker) |
| `APP_ENV` | No | `development`, `test`, `production` |
| `LOG_LEVEL` | No | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` |
| `DATABASE_URL`, `REDIS_URL` | No | Treated as secrets; not used yet |

Invalid or missing settings stop startup with an error that names each setting but never shows
secret values. Unknown names in `.env` are also rejected, which catches typing mistakes.
