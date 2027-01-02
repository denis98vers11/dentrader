# Data sources for XAU/USD

Checked on 2027-01-02 on the providers' own pages. Conditions can change.

## Historical ticks

| Source | Bid and ask | Period | Conditions |
|---|---|---|---|
| **[HistData.com](https://www.histdata.com/f-a-q/) (recommended)** | Yes, in "Generic ASCII" tick files | 2009 to November 2026, one archive per month | Free, without an account. No warranty. The FAQ says it is shared for backtesting; no licence text was found |
| [Dukascopy](https://wiki.dukascopy.com/en/development/data-export) | Yes | Start not confirmed | The official bulk access needs a paid AWS account. The [website terms](https://www.dukascopy.com/swiss/english/legal-pages/terms-of-use/) forbid automated downloads and building a database without consent |

Use HistData for a first judgement only. Its origin and completeness are not documented, and its spreads
are not those of a later broker. A result that matters needs a second source.

Findings in the files of January to November 2026 (81 million quotes):

- **The documented time zone is wrong.** The clock is five hours behind London, so it follows the European
  clock changes. The daily break of the market proves it. The converter corrects this. For other years,
  check that "Ticks outside trading hours" is close to zero after the import.
- From June on, times have whole seconds only, and up to 0.6% of rows are one second out of order.
- Half of all spreads were between 0.5 and 0.9 USD, far more than the 0.25 to 0.30 in our artificial data.
- November ends on the 13th.

Findings in the files of 2022 to 2025 (212 million quotes):

- The clock follows the same rule as in 2026.
- On the last Sunday of October one hour is written twice. The converter keeps it once.
- **From late February to July 2023 whole hours are missing**, about 100 a month. They cannot be restored.
- Half of all spreads were below 0.31 to 0.44 USD until 2024, and below 0.51 to 0.70 USD in 2025.

Both periods:

- The import rejected no row of the reduced files. Two quotes were outside trading hours.

`--one-per-second` keeps the last quote of each second: 16 instead of 81 million quotes. Price peaks within
a second disappear, so stop losses and take profits can trigger less often than in reality. The delay of
half a second before an order is filled becomes a whole second. A strategy that passes must be tested
again with all quotes.

Put the downloaded archives into `research/datasets`, which Git ignores. Then:

```powershell
uv run python -m scripts.convert_histdata research/datasets/HISTDATA_COM_ASCII_XAUUSD_T_202610.zip --one-per-second
uv run python -m scripts.import_ticks research/datasets/HISTDATA_COM_ASCII_XAUUSD_T_202610.csv.gz --source histdata
```

The import accepts several files at once, which is faster, because it rebuilds the candles only once.

## Live prices (GOLD-031)

| Source | Facts | Open question |
|---|---|---|
| [OANDA v20](https://developer.oanda.com/rest-live-v20/pricing-ep/) | Bid and ask, at most 4 prices per second. Free demo account. **The same token can also place orders** | Accounts of OANDA TMS Brokers, an EU company, [have no access](https://developer.oanda.com/rest-live-v20/introduction/). Whether that applies in Hungary is not confirmed |
| [Twelve Data](https://twelvedata.com/pricing) | Prices only, orders are impossible. Full streaming from 99 USD a month, or 82 USD with yearly payment | Bid and ask for XAU/USD are only "where available" |

**No choice yet.** Real historical data comes first: if no strategy survives validation, a live feed is
not worth paying for. Twelve Data would be safer, because its key cannot trade. An OANDA token must
belong to a demo account.
