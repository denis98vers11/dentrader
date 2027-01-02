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

**Status:** the Risk Engine is complete (GOLD-018a to e) but not connected to any strategy or order
execution yet.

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
loss per lot = (entry to stop + slippage allowance + entry deviation) x contract size + commission
lots         = equity x risk per trade / loss per lot, rounded down to the lot step
```

- **Entry to stop** includes the spread: a buy enters at the ask and is stopped out at the bid. The
  distance is rounded up to whole ticks.
- **Too large:** the size is reduced to `MAX_POSITION_LOTS`.
- **Too small:** the trade is refused. The size is never raised to the minimum lot.
- **Margin:** the trade is refused, not reduced, if the available margin cannot cover it. The margin
  is calculated at the current price plus the slippage allowance and entry deviation.
- **Stop distance:** `MIN_STOP_DISTANCE` is measured from the price at which the position would close
  now, which is the bid for a buy and the ask for a sell.
- **Currency:** the account must use the instrument's quote currency. Conversion is not supported.

**The planned loss is not a guarantee.** The real loss is larger if the
price jumps past the stop.

**Entry deviation:** the price can move away between the decision and the fill. An approval therefore
has a `worst_price`, `MAX_ENTRY_DEVIATION` away from the quote. An order that could only fill at a
worse price, slippage included, is cancelled. Exits have no such limit, as they must always fill.

The slippage, commission, stop distance, maximum size and instrument values in `.env.example` are
placeholders. **Check them against the broker's specification.**

## Daily loss and loss pause

Code: [`core/risk/state.py`](../core/risk/state.py) and
[`core/portfolio/trades.py`](../core/portfolio/trades.py).

- **Equity at the reset** is the last known equity before it, so a price jump after the break counts
  towards the new day. If more than five minutes of trading time were missed, for example while the system
  was off, the true value is unknown. The higher of the last known and the current equity is then
  used, which gives the stricter limit.
- **The limit is reached** when the loss is at least 1%. It is judged whenever the state is updated,
  so it must be updated after every tick and fill.
- **A trade** runs from flat to flat. Partial entries and exits count once, together with their
  commission. Its result counts on the day its last fill is received.
- **The pause** starts when the third losing trade closes and keeps its full length, even across the
  daily reset. The loss count starts again at zero afterwards.
- **No equity at the reset:** trading stays blocked.
- Deposits and withdrawals are not recognised. They would look like profit or loss.

## Opening a position

Code: [`core/risk/engine.py`](../core/risk/engine.py). An entry needs all of the following. Otherwise
it is refused with every reason that applies.

| Reason | Refused because |
|---|---|
| `KILL_SWITCH`, `LOSS_PAUSE` | The switch or the pause is active |
| `DAILY_LOSS_LIMIT` | The limit was reached, or the planned loss is more than what is left for today |
| `RISK_STATE_UNAVAILABLE` | There is no state, it is not saved, or it has not seen this account snapshot |
| `FEED_NOT_OK` | The feed is not `OK`, or features and quote are not from the same recent tick |
| `SIGNAL_EXPIRED` | The signal is too old or dated in the future |
| `SPREAD_TOO_WIDE` | The spread is above `MAX_SPREAD` |
| `MARKET_CLOSED`, `MARKET_CLOSING` | Outside trading hours, or within `ENTRY_CUTOFF_MINUTES` of a closure |
| `ACCOUNT_UNAVAILABLE` | There is no recent account snapshot |
| `ACCOUNT_INCONSISTENT` | The account values contradict each other |
| `POSITION_ALREADY_OPEN`, `ENTRY_ALREADY_PENDING` | Only one position is allowed |
| `EXPOSURE_UNKNOWN` | Positions or orders are unknown, do not match the recorded fills, or an old exit order is still active |
| `STOP_MISSING`, `STOP_WRONG_SIDE`, `STOP_TOO_CLOSE` | The stop-loss is unusable |
| `NO_EQUITY`, `INSUFFICIENT_MARGIN`, `BELOW_MINIMUM_LOT`, `INSTRUMENT_UNAVAILABLE` | No valid size exists |

## Closing a position

An exit is refused only if there is no matching position (`NO_POSITION_TO_REDUCE`). Feed, limits,
pause, kill switch, saved state and market hours are not even inputs. The approved quantity never
exceeds the position. If the positions are unknown, the exit is approved as requested, because the
broker must ensure that a `reduce_only` order cannot open or reverse anything.

## Kill switch and saved state

Code: [`core/risk/manager.py`](../core/risk/manager.py) and
[`adapters/storage/risk_state.py`](../adapters/storage/risk_state.py).

- **Automatic activation:** a position that does not match the recorded fills, a position without a
  stop, contradictory account data, or fills that do not fit.
- **Effect:** blocks entries, logs and saves the first reason and its time. It does not close
  positions or cancel orders.
- **Contradictory updates:** fills that fit are still counted. So is the equity, unless the account
  values themselves are contradictory.
- **Reset:** only by an explicit call with a reason, and only once the data is current and consistent
  again. The daily limit, loss count and pause stay as they were. A recorded trade that no longer
  exists counts as a loss. A trade whose fills never arrived is not counted, so check it by hand.
- **Saving:** the state is saved on every update. If that fails, entries are refused until a later
  save succeeds. A restart before that returns to the older state, so a manual activation that could
  not be saved reports an error: **activate it again after the restart.** Fills that the Risk Engine had
  not counted before a crash are counted at the restart. If the file cannot be read, entries are refused until a person repairs it.
- **First start:** a separate, deliberate step that needs an account without positions. A missing file
  is never replaced automatically, as that would forget losses and the kill switch.

Duties of the order execution that will use this:

- Update the state after every tick and fill, with account, positions and fills of the same moment.
- Cancel a pending or partly filled entry when the kill switch activates, the daily limit is hit, a
  pause starts, the feed is not `OK`, or a closure is near.
- Pass every fill exactly once. A repeated complete trade would be counted twice.
- Submit at most one order per signal. Two approvals in a row are possible until the first order is
  visible.

These duties are shown in test code in
[`paper_system.py`](../tests/integration/paper_system.py). The replay and failure tests next to it run
the Risk Engine with the paper broker over several days, through restarts and through the failures of
spec section 19.

## Configuration checks

Configuration rejects a risk per trade above 5%, a daily limit above 20%, a risk per trade above
the daily limit, and any open position count other than 1. Other limits have similar ceilings. They
only catch unit mistakes, such as entering `0.25` for 0.25%, and are not recommended limits.

## Not covered

There is no limit on losses over several days. This should be decided before paper trading.
