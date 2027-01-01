# ADR 0002: Paper-only operation

**Status:** Accepted

## Decision

Live trading is prevented in layers: no live adapter exists, an architecture test fails if
another broker adapter is added, and configuration (GOLD-003) accepts only paper mode.

## Consequences

Live support needs a separate project phase that deliberately changes these checks.
