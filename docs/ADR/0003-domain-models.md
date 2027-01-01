# ADR 0003: Domain models

**Status:** Proposed, awaiting acceptance at the GOLD-002 checkpoint

## Decision

- Frozen standard-library dataclasses that validate on creation. Pydantic is limited to
  configuration, so numeric strings and floats are never silently converted to money.
- Every opening order needs a stop-loss, and every `OrderRequest` embeds the risk approval it
  relies on. Mismatches fail on construction.
- Exits also need a risk decision, marked `reduce_only`; they need no stop-loss.

## Consequences

Malformed broker or feed data raises `DomainValidationError`; adapters must handle it. Order,
risk and position rules are tested without any broker.
