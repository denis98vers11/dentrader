# Trading specification

Trading behaviour is defined in the [master specification](../GOLD_SCALPER_MASTER_SPEC.md),
sections 7 to 11. This page records how it is implemented.

## Rules shared by all strategies

Code: [`core/strategies/base.py`](../core/strategies/base.py). A strategy receives a `MarketSnapshot`
(quote and features of the same tick) and returns a `StrategyResult`. It keeps no state and cannot
import anything that creates orders or risk decisions.

| Topic | Rule |
|---|---|
| When | Only within 5 seconds after a 1-minute candle closes, and only with a healthy feed |
| Spread limit | 0.50 USD |
| Stop-loss | 1.5 x ATR 14, at least 1.50 USD from the price at which the position would close |
| Take-profit | 1.5 x the stop distance from the entry, unless the strategy has its own target |
| Own target | Refused if it is closer than the stop distance |
| Maximum holding time | 10 minutes |
| Early exit | When the idea behind the trade has failed (`should_exit`) |
| Signal ID | Strategy and candle, so one candle can never lead to two orders |
| Confidence | A score from 0 to 1. **Not a probability**, and not calibrated |

Buying and selling always use mirrored rules. If both apply at once, there is no trade. All numbers are
starting points that no test on real data has confirmed.

Market data decisions, including the VWAP session, are in [MARKET_DATA.md](MARKET_DATA.md).

Open question: priority between overlapping regimes (for example trending and high volatility).
