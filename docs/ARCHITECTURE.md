# Architecture

Derived from the [master specification](../GOLD_SCALPER_MASTER_SPEC.md), which takes
precedence. Decisions that interpret it are recorded in [ADR/](ADR/).

## Dependency direction

```text
apps -> backtesting -> adapters -> core -> core.domain
```

Imports may only point to the right. `uv run lint-imports` enforces:

1. `core` never imports `adapters`, `backtesting` or `apps`.
2. `core.domain` imports no other project module.
3. Features, regimes, strategies and the Decision Engine cannot reach `core.execution`,
   directly or through another module. There is no strategy-to-broker path.
4. The same modules cannot reach `core.risk`, and `core.risk` cannot reach `core.execution`.

## Order path

```text
StrategyResult -> Decision Engine -> Risk Engine -> RiskDecision -> OrderRequest -> broker
```

Strategies propose; only risk-approved requests reach a broker.

## Market data path

```text
tick file -> CsvTickFile -> TickValidator -> TickStore -> FeatureEngine -> MarketFeatures
```

The same validator and feature engine are meant for a later live feed. Replaying from the file or
from the store gives identical results.

## Status

| Area | State |
|---|---|
| Domain models, configuration, broker interface | Implemented |
| Paper broker | Implemented with costs, latency, stop-loss and take-profit (GOLD-019); see [its limits](API_CONTRACTS.md#paper-broker) |
| Risk Engine | Implemented, not yet connected to strategies or execution (GOLD-018e); see [RISK_POLICY.md](RISK_POLICY.md) |
| Market data and features | Implemented for historical files; see [MARKET_DATA.md](MARKET_DATA.md) and [FEATURES.md](FEATURES.md) |
| Strategies | Eight implemented, not yet tested on real data; see [TRADING_SPEC.md](TRADING_SPEC.md) |
| Trading cycle, backtest engine | Implemented; see [TRADING_SPEC.md](TRADING_SPEC.md) |
| Regime, Decision Engine | Implemented with fixed rules and an assumed advantage; no trained model |
| Worker, API, dashboard | Implemented with simulated prices, see [OPERATIONS.md](OPERATIONS.md) |
| Live data | Waits for a data provider |
| Live trading | Not supported |
