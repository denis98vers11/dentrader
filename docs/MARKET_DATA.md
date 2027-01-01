# Market data

Decisions approved for Sprint 2. Only the contracts and settings (GOLD-008) exist so far.

| Topic | Decision |
|---|---|
| Source | Local historical bid/ask tick files; no live connection |
| Candle price | BID; spread is stored separately |
| Timeframes | 1m, 5m and 15m |
| VWAP session | Starts at 17:00 America/New_York, including across clock changes |
| VWAP weighting | Average BID, every tick counted once; an approximation, as spot gold has no central volume |
| Stale feed | More than 5 seconds without a tick |
| Extreme data | Spread above 1.00 USD, or a move above 1% between ticks: kept but flagged |
| Import failure | More than 0.1% of rows rejected |
| Unexpected gap | More than 5 minutes without a tick while the market should be open |
| After a gap | Restart the indicators of each timeframe that lost a candle |
| Holidays | No calendar yet; they appear as gaps |

Thresholds are configurable starting points, not validated values.

## Deviation from the specification

Spec §7.3 also lists 1-hour candles. They are deferred by decision. `Timeframe.H1` remains defined.
