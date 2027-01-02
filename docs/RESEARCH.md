# Research: can the price be predicted?

Code: [`predictability.py`](../backtesting/research/predictability.py) and
[`find_signal.py`](../scripts/find_signal.py).

**Conclusion: no usable signal from 5 minutes to 4 hours, in 2026 or in the four years before.**

```powershell
uv run python -m scripts.find_signal --first 2026-01 --last 2026-09
uv run python -m scripts.find_signal --first 2022-01 --last 2025-12 --data research/datasets/2022 research/datasets/2023 research/datasets/2024 research/datasets/2025
```

## Method

Everything here was fixed before the first run on real prices, and nothing was tuned afterwards.

- Every five minutes, 24 features describe the past day: returns, place in the range, distance to
  averages, volatility, spread, activity and time.
- Two models, a linear one and LightGBM, predict the move of the next 5, 15, 30, 60, 120 and 240 minutes.
- They learn on all months before a test month, one month after the other. Training positions that
  are still open when the test begins are left out.
- Only predictions as strong as the strongest 10% in training are traded, one position at a time. The
  entry is one minute after the decision. Nothing stays open over the daily break.
- Costs: the real spread, 0.10 USD slippage per order and 0.07 USD commission, all per ounce.
- **To pass:** a profit after costs of at least three standard errors, and profit in two thirds of the months.
  Three instead of two, because twelve tests are made.

Tests prove that the method finds a planted signal, finds none in a random market, and cannot see
later prices.

## Result

None of the 24 tests passed. Best of the two models, in USD per ounce; standard errors in brackets:

| Horizon | 2022 to 2025, 45 tested months | 2026, 6 tested months |
|---|---:|---:|
| | **Before costs / costs** | **Before costs / costs** |
| 5 minutes | 0.04 (2.5) / 0.71 | 0.28 (3.4) / 0.96 |
| 15 minutes | 0.12 (3.9) / 0.70 | 0.44 (2.5) / 0.95 |
| 30 minutes | 0.18 (3.1) / 0.70 | 0.33 (0.9) / 0.96 |
| 60 minutes | 0.28 (3.0) / 0.70 | 0.73 (1.4) / 0.96 |
| 120 minutes | 0.27 (1.6) / 0.71 | 0.48 (0.6) / 0.96 |
| 240 minutes | -0.08 (-0.3) / 0.71 | 1.92 (1.3) / 1.02 |

Full reports: [2022 to 2025](../research/reports/2022-01_2025-12_predictability.md) and
[2026](../research/reports/2026-01_2026-09_predictability.md). The years 2022 to 2025 were examined second, with
the same models, settings and rule, to settle the open question at four hours.

- **Up to one hour there is a weak effect that is probably real. In the 45 months the costs were at least
  2.5 times as large.**
  Slippage and commission alone, 0.27 USD, use up nearly all of it, even without any spread.
- **The profit at four hours in 2026 was luck.** With far more data it is a loss.
- No model is added to the Decision Engine, because none is better than not trading.

**This direction is closed.** More variants on the same data would sooner or later pass by luck. A new
attempt needs new information, such as another market, news or the order book, or much lower costs.

Limits: one source, missing hours in the first half of 2023, costs that belong to no broker, and only
features from candles. October and November 2026 remain untouched.
