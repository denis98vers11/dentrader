# ADR 0001: Layout and dependency direction

**Status:** Accepted

## Decision

- The existing repository root is the spec's `gold-scalper/` root.
- The project is an application, not an installable package. This avoids installing
  generically named packages such as `core` into site-packages.
- The broker protocol is defined in `core/execution/broker.py` and re-exported from
  `adapters/brokers/base.py`, the path named in the spec. Defining it in `adapters` would
  force `core` to depend on `adapters`.
- import-linter enforces the boundaries in CI.

## Consequences

Commands are run from the repository root.
