# ADR 0005: Market data contracts

**Status:** Proposed, awaiting the GOLD-008 contract review

## Decision

- `Candle` is unchanged and holds BID prices. `Bar` adds the spread, so cost data stays separate.
- Bars store sums rather than averages, which keeps combined bars and VWAP exact.
- One `MarketFeatures` object describes one decision time and cannot contain later candles.
- Missing history is `None`. Bad data is a feed status. The two are never confused.
- `tzdata` is a dependency because Windows has no timezone database.

## Consequences

Adding an indicator changes the `TimeframeFeatures` contract and needs approval. Data quality
settings are required, so an existing `.env` must be extended.
