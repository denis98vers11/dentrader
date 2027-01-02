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
starting points. With them, no strategy was profitable on [real prices](#result-on-real-prices).

## Strategies

All rules are written for a buy on 1-minute candles; a sell is the mirror image. "Before" is the
previous candle. A setup whose early exit already applies is not traded.

| Strategy | Entry | Target | Early exit | Regimes |
|---|---|---|---|---|
| `ema-momentum` | EMA 9 crosses above EMA 20, RSI 50 to 70, MACD histogram above 0, 5m close above its EMA 20 | 1.5 x stop | EMA 9 below EMA 20 | Trending |
| `ema-pullback` | EMA 9 > 20 > 50; the candle before closed at or below EMA 9; now a higher close above it with a body of at least 50%; 5m close above its EMA 20 | 1.5 x stop | Close below EMA 50 | Trending |
| `vwap-mean-reversion` | Close 2 to 5 ATR below VWAP and higher than before, RSI before at most 40 | VWAP | More than 5 ATR below VWAP | Ranging, low volatility |
| `bollinger-mean-reversion` | Closed below the lower band before, now back inside | Middle band | Close below the lower band | Ranging, low volatility |
| `rsi-reversal` | RSI rises from below 30 to 30 or more | 1.5 x stop | RSI below 25 | Ranging, low volatility |
| `squeeze-breakout` (Breakout) | Bands before at most 3.5 ATR wide; close above the upper band before, body at least 60% | 1.5 x stop | Close below the middle band | Breakout, low volatility |
| `atr-volatility-expansion` | Close at least 1.5 ATR higher than before, body at least 60% | 1.5 x stop | Close below EMA 9 | Breakout, high volatility |
| `donchian-breakout` | First close above the highest high of the 20 candles before it, 5m close above its EMA 20 | 1.5 x stop | Close below the middle of the channel | Breakout, trending |

Code: [`trend.py`](../core/strategies/trend.py), [`reversion.py`](../core/strategies/reversion.py),
[`breakout.py`](../core/strategies/breakout.py). The Decision Engine enforces the regimes.
**None was profitable on real prices**, see [the result](#result-on-real-prices).

## Market regime

Code: [`core/regime/classifier.py`](../core/regime/classifier.py). The first rule that applies wins,
so overlapping states are decided by this order. Dangerous states come first.

| Order | Regime | Rule |
|---:|---|---|
| 1 | `UNKNOWN` | Feed not `OK`, or not enough history (about 2 hours) |
| 2 | `HIGH_VOLATILITY` | Volatility of the last 20 minutes at least 1.8 times that of the last 100 |
| 3 | `BREAKOUT` | Last 5m close outside the range of the 20 candles before it |
| 4 | `TRENDING_UP`, `TRENDING_DOWN` | 5m EMA 20 moves at least 0.15 ATR per candle, and close and EMA 9 are on the same side of it |
| 5 | `LOW_VOLATILITY` | The volatility ratio is at most 0.6 |
| 6 | `RANGING` | Everything else |

## Decision Engine

Code: [`core/decision/engine.py`](../core/decision/engine.py). It proposes a trade only if:

1. the regime is known and the strategy is meant for it,
2. the trade does not go against a trend,
3. the estimated edge is positive after spread, slippage and commission, and
4. all remaining strategies agree on the direction. The largest edge wins.

**The edge rests on an assumption.** Without skill, the chance to reach the target first is
`risk / (risk + reward)`, and the trade loses its costs on average. `AssumedAdvantage` adds up to 20
percentage points, in proportion to the score. Nothing supports this number yet. A validated model
(GOLD-029) is meant to replace it.

## From signal to trade

Code: [`core/execution/cycle.py`](../core/execution/cycle.py). Backtests and paper trading share this
code. At each tick it reads the account, updates the risk state, cancels entries that are no longer
allowed, and then either manages the position or looks for an entry.

- One signal leads to at most one order, and one position is open at a time.
- A position is closed at its maximum holding time, when the idea has failed, and half of
  `ENTRY_CUTOFF_MINUTES` before the market closes, so none is held through a closure.
- If the planned holding time is unknown, for example after a restart, the position is closed at once.
- If the broker does not answer an order, the same request is repeated at every tick until it does. The
  broker recognizes its key, so it stays one order. Until then nothing else is ordered; the stop-loss at
  the broker protects the position. An entry that arrives after its approval expired is cancelled.

## Backtest

Code: [`backtesting/engine/backtest.py`](../backtesting/engine/backtest.py). It replays recorded ticks
through the same Risk Engine, cycle and paper broker. All
[limits of the paper broker](API_CONTRACTS.md#paper-broker) apply. Equity and drawdown include the
open position at every tick.

```powershell
uv run python -m scripts.run_backtest --output report.md
```

This needs [imported ticks](MARKET_DATA.md#tick-files). Each strategy gets its own account. Useful
options: `--strategy` (`decision` is the Decision Engine), `--balance`, `--start`, `--end`, and `--workers` to run several at once.

| Figure | Definition |
|---|---|
| Net profit, expectancy | Sum and average of the trade results after all costs |
| Profit factor | Sum of wins divided by the sum of losses |
| Win rate | Share of trades above zero; break-even is not a win |
| Maximum drawdown | Largest fall from an earlier peak of the equity, in USD and as a share of the peak |
| Sharpe | Mean daily return over its sample standard deviation, x the square root of 252, risk-free rate 0 |
| Sortino | The same, but divided by the root mean square of the falls over all days |

Every report names its limits and warns below 100 trades or 60 days. **Do not choose a strategy or
parameters by these reports alone.** Use the validation below.

## Validation

Code: [`backtesting/validation`](../backtesting/validation). It asks whether choosing parameters on past
data would have worked on the days that followed:

```powershell
uv run python -m scripts.validate_strategy rsi-reversal --start 2025-01-01 --end 2026-01-01
```

1. **Training:** 12 variants of stop, reward and holding time are compared on 90 days. The best average
   trade wins, if it is positive and the variant made at least 30 trades. Otherwise nothing is traded.
2. **Test:** the winner trades the next 30 days. Then both periods move on by 30 days.
3. **Holdout:** the last 60 days are not touched. `--use-holdout` uses them for one final check. Look at
   them only once; any change after that needs new data.

The report also shows:

- **Luck:** the unseen trades are drawn at random 2,000 times. The range shows what other luck would
  have given. Trades are treated as independent, so real drawdowns are likely to be larger.
- **Sensitivity:** the average trade of every variant. If neighbours differ strongly, a good one is
  probably luck.

### All strategies at once

Code: [`scripts/compare_strategies.py`](../scripts/compare_strategies.py). It tests every variant of every
strategy and the Decision Engine in one pass, in calendar months: choose on three, test on the next.

```powershell
uv run python -m scripts.compare_strategies --first 2026-01 --last 2026-09
```

`--data` accepts several folders in time order, such as one for each year. Each month of 2022 to 2025
takes several minutes, so all four years need about two and a half hours.

### Result on real prices

**No strategy passed. All 97 variants lost money**, both in 2022 to 2025 and in January to September
2026. Full reports: [2022 to 2025](../research/reports/2022-01_2025-12_comparison.md),
[2026](../research/reports/2026-01_2026-09_comparison.md).

| Question | 2022 to 2025 | January to September 2026 |
|---|---|---|
| Would choosing on past months have worked? | No. In none of the 45 test months had any variant earned money in the three months before, so nothing was traded | No. Nothing was traded in most months, and the few choices lost |
| Decision Engine | 11,514 trades, 64,309 USD lost, 5.59 per trade | 943 trades, 3,802 USD lost, 4.03 per trade |
| Profitable variants | None in any of the four years. In single months 12 of 4,656 results were positive, the best by 90 USD | None |
| Minutes within the spread limit of 0.50 USD | About 96%, 99%, 96% and 18% (2022, 2023, 2024, 2025) | 6.6% |

Is it only the cost? The signals add nothing that could pay for it:

- **2022 to 2025:** without commission and slippage, but with the spread, the trades lost 0.35 to 0.56
  USD per ounce, depending on the year. In samples of each year, the average spread within the limit was
  0.33 to 0.48 USD. So the loss is about the spread itself.
- **2026:** at mid prices without any cost, the averages were -2.25 to +1.27 USD per trade, and none of
  the 97 differed from zero by two standard errors. This was a single check on the first seven days of
  each month from April to September, not a validation. It ignored the spread limit.

**The spread limit matters for 2026 and 2025.** The gold price rose and the spread with it, so the
strategies could enter only in a small part of the time. The results of 2026 alone are therefore weak
evidence. In 2022 to 2024 the limit hardly mattered.

Other limits: one source, one quote per second, and cost settings that belong to no broker. The variants
are similar to each other, so their trades are not independent.

October and November 2026 are untouched. Keep them for one final check of a strategy that passes.

Market data decisions, including the VWAP session, are in [MARKET_DATA.md](MARKET_DATA.md).
