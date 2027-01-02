# Contracts

Interfaces between modules. There is no HTTP API yet.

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
| `Candle` | BID prices; consistent OHLC; spans exactly its timeframe; known only from `close_time` |
| `InstrumentSpec` | Contract size, tick size, lot limits; no defaults |
| `TradingSignal` | Confidence 0 to 1; exits on the right sides; `NO_TRADE` has no exits |
| `StrategyResult` | Signal, reason codes, and a holding time for trades |
| `RiskDecision` | Bound to symbol, side, quantity and stop, and expires; a rejection approves nothing |
| `RiskLimits` | All risk settings with sanity ceilings; exactly one open position |
| `RiskState` | Daily starting equity, last equity, limit hit, loss count, pause, kill switch and open trade |
| `OpenTrade` | A trade built from its fills that is not flat yet |
| `ClosedTrade` | One trade from flat to flat; its net result includes commission |
| `KillSwitch` | When and why it was activated |
| `OrderRequest` | Must match an approved, unexpired `RiskDecision`; carries the idempotency key |
| `Order` | Status and fill quantity always agree; changes only through `transition_to` |
| `Fill` | One execution and its reason; commission is a non-negative cost |
| `ExecutionCosts` | Slippage, commission and latency for the simulation |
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
  cannot prevent trusted code from constructing a `RiskDecision`, but a test fails if production
  code outside `core/risk` does so.
- `RiskDecision` does not limit reuse; the broker's idempotency key prevents duplicate orders.
- Strategy parameters and regime, also required by §2.3, will be recorded with the decision log.

## Market data and features (GOLD-008)

| Model | Key rules |
|---|---|
| `SpreadStats` | Closing, minimum, maximum and total spread of one bar |
| `Bar` | BID `Candle`, its `SpreadStats`, the sum of BID prices, and a suspect flag |
| `TimeframeFeatures` | Indicators at one completed candle; `None` until warm |
| `MarketFeatures` | One decision time: feed status, spread, VWAP and each timeframe |
| `DataQualityLimits` | Configured thresholds for stale, extreme and rejected data |

- **Sums, not averages:** bars store totals, so 1m bars combine into larger ones, and into VWAP,
  without rounding.
- **No look-ahead:** `MarketFeatures` rejects a candle that closed after the decision time.
- **Usable data:** only `FeedStatus.OK` is usable. `STALE`, `SUSPECT` and `DISCONNECTED` are not.
- **Floats:** indicators are floats and reject `Decimal`, so statistics and money stay separate.
  Spread and VWAP are `Decimal`.

## Broker interface (GOLD-004)

Code: [`core/execution/broker.py`](../core/execution/broker.py), re-exported from
`adapters/brokers/base.py`. Every adapter must pass
[`tests/contract/broker_contract.py`](../tests/contract/broker_contract.py).

| Method | Returns | Specific errors |
|---|---|---|
| `connect`, `disconnect` | Nothing; safe to repeat | |
| `get_account` | `AccountSnapshot` | |
| `get_positions` | Tuple of `Position`, empty when flat | |
| `get_quote` | `MarketTick` | `QuoteUnavailableError` |
| `submit_order` | `Order` | `OrderRejectedError`, `DuplicateOrderError` |
| `cancel_order` | `Order` | `OrderNotFoundError`, `OrderNotCancellableError` |
| `get_order` | `Order` | `OrderNotFoundError` |

All methods except `connect` and `disconnect` raise `BrokerNotConnectedError` while disconnected.
Any method may raise `BrokerTimeoutError`. All errors derive from `BrokerError`.

Rules:

- **Duplicates:** the same idempotency key and request returns the existing order. The same key
  with a different request raises `DuplicateOrderError`.
- **Rejection:** raises an error carrying the recorded `REJECTED` order, so it cannot be overlooked.
- **Timeout:** the outcome is unknown. It is deliberately not an `OrderError`. Repeat the identical
  request; never use a new key.
- **Cancel:** repeating a cancel is safe. An earlier partial fill is kept.
- **`reduce_only`:** the broker must ensure such an order never opens, grows or reverses a position.

### Known gaps

Required by spec §13 and §19, but missing from the interface in §6.1:

- Listing open orders and fills, for reconciliation after a restart.
- Finding an order by idempotency key. After a timeout, repeating the request is safe, but it
  places the order if the first attempt never arrived.
- Fetching the instrument specification.

## Paper broker

Code: [`adapters/brokers/paper`](../adapters/brokers/paper). It implements the broker interface in
memory and receives the market through `process_tick`.

- **Fills:** an order fills only on a tick later than itself, and not before `PAPER_LATENCY_MS` has
  passed. Buys pay the ask plus slippage, sells get the bid less slippage.
  `FullFill` fills at once; `LimitedFill` fills a fixed number of lots per tick.
- **Stop-loss:** triggers when the price at which the position closes reaches it. It fills on that tick
  at the market price made worse by `PAPER_STOP_SLIPPAGE`, so a price jump costs more than planned. Once
  triggered it closes everything, even if the price recovers, but never at a better price than the take-profit.
- **Take-profit:** fills at exactly its price, only while the market is there or beyond.
- **Order of events:** both come before orders and have no latency. When a stop triggers or a
  take-profit fills, every open order is cancelled, including a pending exit: check the position before sending a new one. A
  position that opens beyond its stop is closed on the next tick.
- **Their fills** name the reason and carry the ID of the entry order. They do not change that order's
  filled quantity, so add up only fills with the reason `ORDER` for an order.
- **Positions:** one at a time. A second entry is refused while a position or entry is open.
- **Exits:** pending exits reserve their quantity, so together they cannot exceed the position.
  Cancel a partly filled entry before closing it, or its remainder can open the position again.
- **Account:** half of the commission is taken from the balance at each entry and exit, in proportion
  to the filled lots. The result is added when a position closes. Equity also includes the open
  result at the current bid or ask, without the costs of the later exit.
- **Determinism:** time comes from ticks and requests, and IDs are sequential.

Refusal reasons: `UNKNOWN_SYMBOL`, `NO_QUOTE`, `INVALID_QUANTITY`, `POSITION_ALREADY_OPEN`,
`ENTRY_ALREADY_PENDING`, `INVALID_EXIT_LEVELS`, `INSUFFICIENT_MARGIN`, `NO_POSITION_TO_REDUCE`,
`EXCEEDS_POSITION`, `STOP_ALREADY_TRIGGERED`.

### Limits

Any report based on this broker must name these limits:

- Slippage and latency are fixed, whatever the order size, volatility or news. Their values are
  placeholders until they are checked against a broker.
- Stop-loss and take-profit are judged only at ticks, so a move between two ticks is unseen.
- An entry beyond its `worst_price` is cancelled, so signals in fast markets are traded less often.
- Cancelling has no latency. There is no swap, margin call or currency conversion. Margin is checked
  when an order is submitted, not when it fills.
- How much of an order fills per tick is a chosen model, not real market depth.
- The account, the open position and recent fills can be saved (`account_state`) and restored. Orders
  that were still waiting are cancelled by a restart.

The reasons are in [ADR 0007](ADR/0007-execution-simulation.md).

## Storage interface

`OrderRepository` in [`core/domain/repositories.py`](../core/domain/repositories.py) stores the
latest state of each order. It has no implementation yet.
