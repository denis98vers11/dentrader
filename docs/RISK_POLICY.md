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

**Status:** contracts, settings, position sizing and the daily state exist (GOLD-018a to c). The Risk
Engine that applies them does not yet.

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

## Position size

Code: [`core/risk/sizing.py`](../core/risk/sizing.py).

```text
loss per lot = (entry to stop + slippage allowance) x contract size + commission
lots         = equity x risk per trade / loss per lot, rounded down to the lot step
```

- **Entry to stop** includes the spread: a buy enters at the ask and is stopped out at the bid. The
  distance is rounded up to whole ticks.
- **Too large:** the size is reduced to `MAX_POSITION_LOTS`.
- **Too small:** the trade is refused. The size is never raised to the minimum lot.
- **Margin:** the trade is refused, not reduced, if the available margin cannot cover it. The margin
  is calculated at the current price plus the slippage allowance.
- **Stop distance:** `MIN_STOP_DISTANCE` is measured from the price at which the position would close
  now, which is the bid for a buy and the ask for a sell.
- **Currency:** the account must use the instrument's quote currency. Conversion is not supported.

The planned loss is not a guarantee: if the price jumps past the stop, the real loss can be larger.

The slippage, commission, stop distance, maximum size and instrument values in `.env.example` are
placeholders. **Check them against the broker's specification.**

## Daily loss and loss pause

Code: [`core/risk/state.py`](../core/risk/state.py) and
[`core/portfolio/trades.py`](../core/portfolio/trades.py).

- **Equity at the reset** is the last known equity before it, so a price jump after the break counts
  towards the new day. If trading time was missed, for example while the system was off, the current
  equity is used.
- **The limit is reached** when the loss is at least 1%. It is judged whenever the state is updated,
  so it must be updated after every tick and fill.
- **A trade** runs from flat to flat. Partial entries and exits count once, together with their
  commission. Its result counts on the day it closes.
- **The pause** starts when the third losing trade closes and keeps its full length, even across the
  daily reset. The loss count starts again at zero afterwards.
- **No equity at the reset:** trading stays blocked.
- Deposits and withdrawals are not recognised. They would look like profit or loss.

## Configuration checks

Configuration rejects a risk per trade above 5%, a daily limit above 20%, a risk per trade above
the daily limit, and any open position count other than 1. Other limits have similar ceilings. They
only catch unit mistakes, such as entering `0.25` for 0.25%, and are not recommended limits.

## Not covered

There is no limit on losses over several days. This should be decided before paper trading.
