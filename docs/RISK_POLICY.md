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

## Open questions

These must be settled before the Risk Engine is built:

- Which equity value the daily limit uses, and when and in which timezone the day resets.
- How long the pause after three losses lasts, and what resets the count.
- Who manages time-based exits after the kill switch stops the strategy loop.
- Whether risk-reducing exits are allowed on a stale feed (recommended: yes).
