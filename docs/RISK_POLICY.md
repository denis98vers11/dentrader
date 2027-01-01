# Risk policy

Summary of spec sections 11 to 13 and 20. This file does not set policy; the specification does.
The values are test parameters, not recommendations for real trading.

| Rule | Initial test value |
|---|---|
| Risk per trade | 0.25% of equity |
| Daily loss limit | 1% of equity |
| Open positions | 1 |
| Consecutive losses | Pause after 3 |
| Stop-loss | Mandatory |
| Martingale | Forbidden |
| New orders on a stale feed | Forbidden |

AI components cannot override risk rules. Missing or unvalidated instrument data means no order.

**Status:** contracts and settings exist (GOLD-018a). The Risk Engine that applies them does not yet.

## Approved decisions

The specification leaves these open. They were decided for GOLD-018.

| Topic | Decision |
|---|---|
| Daily reset | 17:00 America/New_York, the same as the trading session |
| Daily loss | 1% of the equity at the reset, including open positions and costs |
| After the daily limit | New trades stay blocked until the reset, even if equity recovers. An open position keeps its stop-loss and is not closed |
| Loss pause | 60 minutes after three losing trades in a row |
| Loss count resets | After a winning trade, the end of a pause or the daily reset. Break-even changes nothing |
| Exits | Always allowed: on a stale feed, after the daily limit, during a pause and with the kill switch on |
| Kill switch | Stops entries, never exits. Also activated by an unknown position, a position without a stop, or contradictory account data |
| Before a closure | No new positions in the last 15 minutes before the daily break or weekend |
| Saved state | A small local file for now |

## Costs in the position size

The planned loss includes the spread, a slippage allowance and commission. It is not a guarantee: if
the price jumps past the stop, the real loss can be larger.

The slippage, commission, stop distance, maximum size and instrument values in `.env.example` are
placeholders. **Check them against the broker's specification.**

## Configuration checks

Configuration rejects a risk per trade above 5%, a daily limit above 20%, a risk per trade above
the daily limit, and any open position count other than 1. Other limits have similar ceilings. They
only catch unit mistakes, such as entering `0.25` for 0.25%, and are not recommended limits.

## Not covered

There is no limit on losses over several days. This should be decided before paper trading.
