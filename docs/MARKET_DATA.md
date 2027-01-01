# Market data

Decisions approved for Sprint 2. Contracts, settings and the session calendar exist so far.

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

## Trading sessions

Code: [`core/market_data/sessions.py`](../core/market_data/sessions.py). All rules use New York time
and follow its clock changes; results are in UTC.

| Period | Rule |
|---|---|
| Session | 17:00 to 17:00. It lasts 23 or 25 hours when clocks change |
| Daily break | 17:00 to 18:00, Monday to Thursday |
| Weekend | Friday 17:00 to Sunday 18:00 |

The first hour of each session falls in the break, so its first ticks normally arrive at 18:00.
Brokers differ slightly. **These hours must be checked against the real tick data.**

Only scheduled open time counts when judging silence between two ticks:

- `NONE`: within the limit.
- `EXPECTED_CLOSURE`: longer, but explained by a break or weekend.
- `UNEXPECTED`: more open time than the limit was missed. Silence before and after a closure is
  added together. Holidays and early closes also appear here.

## Deviation from the specification

Spec §7.3 also lists 1-hour candles. They are deferred by decision. `Timeframe.H1` remains defined.
