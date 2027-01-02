# Data sources for XAU/USD

Checked on 2027-01-02 on the providers' own pages. Conditions can change.

## Historical ticks

| Source | Bid and ask | Period | Conditions |
|---|---|---|---|
| **[HistData.com](https://www.histdata.com/f-a-q/) (recommended)** | Yes, in "Generic ASCII" tick files | 2009 to November 2026, one archive per month | Free, without an account. No warranty. The FAQ says it is shared for backtesting; no licence text was found |
| [Dukascopy](https://wiki.dukascopy.com/en/development/data-export) | Yes | Start not confirmed | The official bulk access needs a paid AWS account. The [website terms](https://www.dukascopy.com/swiss/english/legal-pages/terms-of-use/) forbid automated downloads and building a database without consent |

Use HistData for a first judgement only. Its origin and completeness are not documented, and its spreads
are not those of a later broker. A result that matters needs a second source.

HistData times are Eastern Standard Time all year. After an import, "Ticks outside trading hours"
should be close to zero; otherwise this statement is wrong for the file.

Put the downloaded archives into `research/datasets`, which Git ignores. Then, for each month in order:

```powershell
uv run python -m scripts.convert_histdata research/datasets/HISTDATA_COM_ASCII_XAUUSD_T_202610.zip
uv run python -m scripts.import_ticks research/datasets/HISTDATA_COM_ASCII_XAUUSD_T_202610.csv.gz --source histdata
```

## Live prices (GOLD-031)

| Source | Facts | Open question |
|---|---|---|
| [OANDA v20](https://developer.oanda.com/rest-live-v20/pricing-ep/) | Bid and ask, at most 4 prices per second. Free demo account. **The same token can also place orders** | Accounts of OANDA TMS Brokers, an EU company, [have no access](https://developer.oanda.com/rest-live-v20/introduction/). Whether that applies in Hungary is not confirmed |
| [Twelve Data](https://twelvedata.com/pricing) | Prices only, orders are impossible. Full streaming from 99 USD a month, or 82 USD with yearly payment | Bid and ask for XAU/USD are only "where available" |

**No choice yet.** Real historical data comes first: if no strategy survives validation, a live feed is
not worth paying for. Twelve Data would be safer, because its key cannot trade. An OANDA token must
belong to a demo account.
