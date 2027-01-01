# ADR 0006: Risk contracts

**Status:** Accepted

## Decision

- The Risk Engine will be a pure calculation: limits, state, account, market and instrument are all
  passed in. It reads no clock, file or broker.
- An approval expires, so a delayed order cannot use an outdated price or account value.
- Everything that must survive a restart is in `RiskState`. If it cannot be read, no position may be
  opened.
- All risk and instrument settings are required. A missing value stops startup.

## Consequences

An existing `.env` must be extended with the new settings in `.env.example`.
