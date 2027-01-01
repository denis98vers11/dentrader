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
