# Features

Every feature uses only completed candles or past ticks. `None` means there is not enough history.

## Session VWAP

Code: [`core/features/vwap.py`](../core/features/vwap.py).

- **Method:** the average BID of the session, with every tick counted once.
- **It is an approximation.** Spot gold has no central traded volume, so busy periods weigh more
  because they have more ticks, not because more was traded. Values depend on the data provider.
- **Session:** starts at 17:00 America/New_York, which is 22:00 UTC in winter and 21:00 in summer.
- **History needed:** one tick in the current session. There is no value before that.
- Ticks and completed bars give exactly the same result.
- Suspect ticks are included. They are marked on the bar and must be handled by the consumer.

## Indicators

Code: [`core/features/indicators.py`](../core/features/indicators.py). Each timeframe is calculated
separately, once per completed candle, from BID prices.

| Feature | Method | Candles needed |
|---|---|---|
| `ema_9`, `ema_20`, `ema_50` | Weight 2/(n+1), started from the simple average of the first n closes | 9, 20, 50 |
| `rsi_14` | Wilder smoothing of gains and losses; 50 when nothing moved | 15 |
| `atr_14` | Wilder smoothing of the true range, including jumps from the previous close | 15 |
| `bollinger_*` | 20-candle average, plus and minus 2 population standard deviations | 20 |
| `macd_*` | EMA 12 minus EMA 26; signal is its EMA 9; histogram is the difference | 34 |
| `donchian_*` | Highest high and lowest low of the 20 candles **before** this one | 21 |
| `volatility_20` | Sample standard deviation of 20 log returns, per candle, not annualised | 21 |
| `momentum_10` | Close minus the close 10 candles earlier, in price units | 11 |
| `return_1`, `_5`, `_15` | Close divided by the close n candles earlier, minus 1 | 2, 6, 16 |
| `body_ratio`, `*_wick_ratio` | Share of the candle's range; 0 when the range is zero | 1 |

- **No look-ahead:** a result depends only on the candles given so far.
- **Early values:** EMA, RSI, ATR and MACD still depend noticeably on their starting average when
  they first appear. They settle after about three times the period.
- **Gaps:** indicators count candles, not minutes. The feature engine restarts them after an
  unexpected gap.

## Feature engine

Code: [`core/features/engine.py`](../core/features/engine.py). It receives accepted ticks and returns
one `MarketFeatures` snapshot for the latest time. Replay and live data use the same engine.

**Live use:** call `advance_to` regularly, even without ticks. Otherwise time stands still and a
silent feed cannot be recognised as stale.

Feed status, most serious first. Only `OK` permits a new trade:

| Status | Meaning |
|---|---|
| `DISCONNECTED` | A lost connection was reported and no tick has arrived since |
| `STALE` | No tick for longer than `STALE_AFTER_SECONDS`, including during scheduled closures |
| `SUSPECT` | The latest tick is extreme, or the latest completed candle of any timeframe contains one |
| `OK` | None of these |

One suspect tick can therefore block trading until the 15m candle after its own has completed.
Afterwards it still influences indicators with longer memory, which is not flagged.

Gaps:

- After an unexpected gap, each timeframe that lost a whole candle restarts its warm-up and is absent
  until its next candle completes.
- Daily breaks and weekends keep indicator history. VWAP starts again with the new session.
- The first candle after a start or gap may cover only part of its period. It is still used.
