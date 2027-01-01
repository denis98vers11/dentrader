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

## Configuration checks

Configuration rejects a risk per trade above 5%, a daily limit above 20%, a risk per trade above
the daily limit, and any open position count other than 1. The ceilings only catch unit
mistakes, such as entering `0.25` for 0.25%. They are not recommended limits.

The pause after three losses has no setting yet, because its duration is undefined.

## Open questions

These must be settled before the Risk Engine is built:

- Which equity value the daily limit uses, and when and in which timezone the day resets.
- How long the pause after three losses lasts, and what resets the count.
- Who manages time-based exits after the kill switch stops the strategy loop.
- Whether risk-reducing exits are allowed on a stale feed (recommended: yes).
