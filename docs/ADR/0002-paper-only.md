# ADR 0002: Paper-only operation

**Status:** Accepted

## Decision

Live trading is prevented in layers: no live adapter exists, an architecture test fails if
another broker adapter is added, and configuration accepts only paper mode.

`EXECUTION_MODE` and `ENABLE_LIVE_TRADING` overlap in the spec. Both are checked: only `paper`
and `false` are valid. `BROKER_PROVIDER` accepts only `none`, meaning no external broker.

## Consequences

Live support needs a separate project phase that deliberately changes these checks.
