# Market data

Decisions approved for Sprint 2, and how they are implemented.

| Topic | Decision |
|---|---|
| Source | Local historical bid/ask tick files; no live connection |
| Candle price | BID; spread is stored separately |
| Timeframes | 1m, 5m and 15m |
| VWAP session | Starts at 17:00 America/New_York, including across clock changes |
| VWAP weighting | Average BID, every tick counted once; an approximation, as spot gold has no central volume |
| Stale feed | More than 5 seconds without a tick |
| Extreme data | Spread above 1.00 USD, or a move above 1% between ticks: kept but flagged |
| Import failure | More than 0.1% of rows rejected |
| Unexpected gap | More than 5 minutes without a tick while the market should be open |
| After a gap | Restart the indicators of each timeframe that lost a candle |
| Holidays | No calendar yet; they appear as gaps |

Thresholds are configurable starting points, not validated values.

## Tick files

Code: [`adapters/market_data/csv_ticks.py`](../adapters/market_data/csv_ticks.py). UTF-8 `.csv` or
`.csv.gz`, one tick per row in time order:

```text
timestamp,bid,ask,bid_size,ask_size
2027-01-04T12:00:00.123Z,2000.10,2000.40,,
```

- The two size columns are optional. They are accepted but not stored.
- Timestamps need an explicit offset or `Z`, at most microseconds, and a year from 1990 to 2099.
- Every row needs as many columns as the header.
- Prices are plain decimals: no exponent, quotes or thousands separators.
- The dataset ID is the SHA-256 of the file. A tick ID is its first 12 characters plus the line
  number, so each tick leads back to an exact row.

| Problem | Handling |
|---|---|
| Wrong header, damaged archive, no valid ticks, file changed while reading | Import fails |
| Malformed row, invalid time or price, ask below bid, older than the previous tick | Row rejected |
| Exact repeat of the previous tick | Dropped and counted |
| Same time, different price | Kept, in file order |
| Extreme spread or move | Kept and marked suspect; returning from a bad price is marked too |
| Time wrongly in the future | Import stops and names the row |
| More rejected rows than the limit | Import fails at the end |

The report counts every outcome, unexpected gaps and ticks outside trading hours. It lists the line
and reason of the first 1,000 rejected rows, and mentions a last row without a line ending, because a file that
was cut off can end in a wrong but valid price.

A time counts as wrongly in the future in three cases:

- It jumps ahead, and a later row goes back by more than one minute into the time that was skipped.
- The first row is more than one minute ahead of the second.
- The last row alone follows an unexpected gap. In rare cases that row is genuine; remove it to import
  the rest.

**Not detected yet:**

- A wrong future time of up to one minute, or in several rows at the very end of the file. Check the
  reported period and rejected rows after each import.
- The first tick of a file is not compared with earlier files, so a wrong unit or instrument is not
  noticed. Ticks keep the suspect marks of the settings used when they were imported.

Where to get real files, and how to convert them: [DATA_SOURCES.md](DATA_SOURCES.md).

To import a file into `research/datasets`, which Git ignores, and rebuild all candles:

```powershell
uv run python -m scripts.import_ticks ticks.csv --source provider-name
```

## Candles

Code: [`core/market_data/aggregator.py`](../core/market_data/aggregator.py).

- Candles use BID prices, cover `[open, close)` and align to UTC. A tick exactly at the close belongs
  to the next candle.
- A candle appears only when a later tick, or the clock, reaches its close. The last candle of an
  import is therefore missing until later data arrives.
- A period without ticks produces no candle.
- Each bar stores the closing, minimum, maximum and total spread, and whether any tick was suspect.
  Suspect ticks still count towards prices.
- 5m and 15m bars are identical whether built from ticks or from 1m bars. Only the very last one may
  appear later from 1m bars, if the data ends in a quiet period.

## Storage

Interfaces: [`core/market_data/storage.py`](../core/market_data/storage.py). Implementation:
[`adapters/storage/parquet.py`](../adapters/storage/parquet.py), using local Parquet files.

- **All or nothing:** data is written under a temporary name and renamed when complete.
- **Repeatable:** importing the same file again changes nothing.
- **No overlaps:** a file that shares any moment with stored data for the symbol is refused, because
  two sources cannot be merged reliably.
- **Exact:** prices are stored as text, so no digit is lost.
- **Ticks** are split by dataset and UTC day. **Bars** are one file per timeframe, always replaced as
  a whole, because they can be rebuilt from ticks.
- **Damage is reported:** the manifest lists the tick count of every day, so a missing or shortened
  file is an error.
- **Outdated candles cannot be read:** if candles could not be rebuilt after new ticks were stored,
  reading them is an error until the same import command is run again.
- Only one process may write at a time.

## Trading sessions

Code: [`core/market_data/sessions.py`](../core/market_data/sessions.py). All rules use New York time
and follow its clock changes; results are in UTC.

| Period | Rule |
|---|---|
| Session | 17:00 to 17:00. It lasts 23 or 25 hours when clocks change |
| Daily break | 17:00 to 18:00, Monday to Thursday |
| Weekend | Friday 17:00 to Sunday 18:00 |

The first hour of each session falls in the break, so its first ticks normally arrive at 18:00.
Brokers differ slightly. **These hours must be checked against the real tick data.**

Only scheduled open time counts when judging silence between two ticks:

- `NONE`: within the limit.
- `EXPECTED_CLOSURE`: longer, but explained by a break or weekend.
- `UNEXPECTED`: more open time than the limit was missed. Silence before and after a closure is
  added together. Holidays and early closes also appear here.

## Deviation from the specification

Spec §7.3 also lists 1-hour candles. They are deferred by decision. `Timeframe.H1` remains defined.
