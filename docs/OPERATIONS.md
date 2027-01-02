# Operations

How to run paper trading on this computer. Real orders are impossible: there is no broker connection.

**All prices are simulated until a data provider is connected (GOLD-031). Results say nothing about
the real market.**

## Start

Once: copy `.env.example` to `.env`. Then, in two terminals:

```powershell
uv run python -m apps.worker.main --speed 60
```

```powershell
uv run python -m apps.api.main
```

Then open <http://127.0.0.1:8000> in a browser for the dashboard. Stop each program with Ctrl+C. `--speed 60` lets one simulated minute pass per second. The strategies need about
two hours of market time before the first trade. Further options: `--help`.

## Kill switch

Stops new entries. An open position keeps its stop-loss and can still be closed.

```powershell
uv run python -m scripts.kill_switch activate "reason"
uv run python -m scripts.kill_switch reset "why it is safe again"
```

It stays active after a restart. A reset needs a running worker and is refused while the position and
the recorded fills disagree; the journal says why. If both commands wait, the activation wins.

## Data

Everything is in `runtime` (`--data` changes this). Only one worker can use a folder at a time.

| File | Content |
|---|---|
| `account.json` | Simulated balance, position and recent fills |
| `risk.json` | Daily limit, losses, pause and kill switch |
| `status.json` | What the API shows, written about once a second |
| `journal/DATE.jsonl` | Every decision, one JSON object per line. `correlation_id` links a signal to its order |
| `commands` | Kill switch commands that wait for the worker |

If `account.json` or `risk.json` is missing or damaged while the other exists, the worker refuses to start,
because past losses would be forgotten. To begin a new test, use another `--data` folder.

## API

It listens only on this computer (`127.0.0.1:8000`) and cannot trade.

| Request | Answer |
|---|---|
| `GET /` | The dashboard, refreshed every second |
| `GET /api/status` | Prices, account, position, risk state and counters |
| `GET /api/events?limit=50` | Latest journal entries, newest first |
| `GET /health` | 200 if the worker wrote its status within 10 seconds, otherwise 503 |
| `POST /api/kill-switch` | Activates the kill switch. Needs `{"reason": "..."}` and an `X-Requested-With` header. There is no reset here |
