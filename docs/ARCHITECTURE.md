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

## Order path

```text
StrategyResult -> Decision Engine -> Risk Engine -> RiskDecision -> OrderRequest -> broker
```

Strategies propose; only risk-approved requests reach a broker.

## Status

| Area | State |
|---|---|
| Domain models, configuration, broker interface | Implemented |
| Paper broker | Skeleton; see [its limits](API_CONTRACTS.md#paper-broker-gold-005) |
| Risk Engine | Not implemented; **no sprint in the spec owns the first version** |
| Market data and features | Sprint 2; contracts only, see [MARKET_DATA.md](MARKET_DATA.md) |
| Strategies, backtesting, regime, API, worker | Later sprints |
| Live trading | Not supported |
