# Contracts

Interfaces between modules. The broker contract arrives with GOLD-004. There is no HTTP API yet.

## Domain models (GOLD-002)

Code: [`core/domain`](../core/domain). Changing these contracts needs explicit approval (spec §25).

Rules for every model:

- Immutable, keyword-only, compared by value, and validated on creation
  (`DomainValidationError`).
- Financial values are finite `Decimal`s. Floats and integers are rejected.
- Timestamps must carry a timezone and are stored in UTC.
- Quantities are in **lots**. The canonical symbol is `XAUUSD`.

| Model | Key rules |
|---|---|
| `MarketTick` | Positive prices, ask not below bid. Stale and duplicate checks belong to Sprint 2 |
| `Candle` | Consistent OHLC; spans exactly its timeframe; known only from `close_time` |
| `InstrumentSpec` | Contract size, tick size, lot limits; no defaults |
| `TradingSignal` | Confidence 0 to 1; exits on the right sides; `NO_TRADE` has no exits |
| `StrategyResult` | Signal, reason codes, and a holding time for trades |
| `RiskDecision` | Bound to symbol, side, quantity and stop; a rejection approves nothing |
| `RiskLimits` | Equity fractions with sanity ceilings; exactly one open position |
| `OrderRequest` | Must match an approved `RiskDecision`; carries the idempotency key |
| `Order` | Status and fill quantity always agree; changes only through `transition_to` |
| `Fill` | One execution; commission is a non-negative cost |
| `Position` | One open net position; flat means no object |
| `AccountSnapshot` | Broker-reported values in the account currency |

### Order states

```text
CREATED -> SUBMITTED -> PARTIALLY_FILLED -> FILLED
```

`CREATED`, `SUBMITTED` and `PARTIALLY_FILLED` may also become `CANCELLED`, which keeps any partial
fill. `CREATED` and `SUBMITTED` may become `REJECTED`. Further partial fills are allowed.

### Additions to the spec's example models

- `MarketTick.tick_id`, `TradingSignal.signal_id` and `tick_id`, `RiskDecision.decision_id`,
  `signal_id` and `timestamp`: needed for the audit trail in spec §2.3.
- `RiskDecision.symbol`, `side`, `stop_loss` and `reduce_only`: without them, an approval for one
  trade could be used for another.

### Limits

- The gate proves that a request matches a decision, not that the Risk Engine issued it. Python
  cannot prevent trusted code from constructing a `RiskDecision`.
- `RiskDecision` does not limit reuse; the broker's idempotency key prevents duplicate orders.
- Whether candles use bid, ask or mid prices is undecided and must be settled in Sprint 2.
- Strategy parameters and regime, also required by §2.3, will be recorded with the decision log.
