# Research: can the price be predicted?

Code: [`predictability.py`](../backtesting/research/predictability.py) and
[`find_signal.py`](../scripts/find_signal.py). Full result:
[report](../research/reports/2026-01_2026-09_predictability.md).

```powershell
uv run python -m scripts.find_signal --first 2026-01 --last 2026-09
```

## Method

Everything here was fixed before the first run on real prices, and nothing was tuned afterwards.

- Every five minutes, 24 features describe the past day: returns, place in the range, distance to
  averages, volatility, spread, activity and time.
- Two models, a linear one and LightGBM, predict the move of the next 5, 15, 30, 60, 120 and 240 minutes.
- They learn on all months before a test month, from April to September 2026. Training positions that
  are still open when the test begins are left out.
- Only predictions as strong as the strongest 10% in training are traded, one position at a time. The
  entry is one minute after the decision. Nothing stays open over the daily break.
- Costs: the real spread, 0.10 USD slippage per order and 0.07 USD commission, all per ounce.
- **To pass:** a profit after costs of at least three standard errors, and profit in four of six months.
  Three instead of two, because twelve tests are made.

Tests prove that the method finds a planted signal, finds none in a random market, and cannot see
later prices.

## Result

**None of the twelve tests passed.**

| Horizon | Best result before costs | Costs | Meaning |
|---|---:|---:|---|
| 5 minutes | 0.28 USD (3.4 standard errors) | 0.96 USD | Probably a real effect, but less than a third of the cost |
| 15 to 120 minutes | 0.15 to 0.73 USD | 0.95 to 0.99 USD | Below the cost everywhere |
| 240 minutes | 1.92 USD (1.3 standard errors) | 1.02 USD | 0.90 USD left, but only 0.6 standard errors. The prediction does not even correlate with the move, so this looks like chance |

Consequences:

- **Scalping with these indicators cannot work at these costs.** Slippage and commission alone, 0.27 USD,
  would use up the five-minute effect, even without any spread.
- Longer holding needs fewer right guesses: 52% at four hours instead of 68% at five minutes. But six
  months contain too few such trades to judge. That needs several years.
- No model is added to the Decision Engine, because none is better than not trading.

Limits: one source, nine months, one market phase, and only features from candles. Order book, news
and other markets were not examined.
