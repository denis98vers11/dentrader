# ADR 0004: Broker interface semantics

**Status:** Accepted

## Decision

- The interface keeps exactly the methods in spec §6.1 and adds types and behaviour.
- Expected failures are typed exceptions in `core`. Adapters translate provider errors.
- A synchronous rejection raises, carrying the recorded order. A later rejection appears as the
  order's status.
- Behaviour is defined by a reusable contract suite. A minimal test-only reference broker proves
  the suite can be satisfied.

## Consequences

Simulated and future adapters are interchangeable to callers. The gaps listed in
[API_CONTRACTS.md](../API_CONTRACTS.md#known-gaps) need a decision before reconciliation is built.
