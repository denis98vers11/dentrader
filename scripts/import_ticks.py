"""Import historical tick files and rebuild the candles once at the end.

uv run python -m scripts.import_ticks FILES --source NAME
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from adapters.market_data.csv_ticks import CsvTickFile, ImportReport, TickFileError
from adapters.storage.parquet import ParquetBarStore, ParquetTickStore
from core.config.settings import ConfigurationError, load_settings
from core.domain.enums import Timeframe
from core.market_data.aggregator import build_bars, combine_bars
from core.market_data.storage import StorageError

_SHOWN_EXAMPLES = 10


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import a historical tick file.")
    parser.add_argument("files", type=Path, nargs="+", help=".csv or .csv.gz tick files")
    parser.add_argument("--source", required=True, help="name of the data provider")
    parser.add_argument("--data", type=Path, default=Path("research/datasets"))
    options = parser.parse_args(arguments)
    try:
        settings = load_settings()
        files = [
            CsvTickFile(
                path,
                symbol=settings.symbol,
                source=options.source,
                limits=settings.data_quality_limits,
            )
            for path in options.files
        ]
        ticks, bars = ParquetTickStore(options.data), ParquetBarStore(options.data)
        # Before the ticks, so that candles are never silently older than the stored ticks.
        was_unfinished = bars.begin_rebuild(settings.symbol)
        for file in files:
            try:
                is_new = ticks.add(file)
            except Exception:
                if not was_unfinished:  # No ticks were added, so the candles are still right.
                    bars.finish_rebuild(settings.symbol)
                raise
            finally:
                _print_report(file.report)
            was_unfinished = was_unfinished or is_new
            print(f"Dataset {file.dataset_id[:12]}: {'stored' if is_new else 'already stored'}")
    except (ConfigurationError, TickFileError, StorageError, OSError, ValueError) as error:
        print(f"Import failed: {error}", file=sys.stderr)
        return 1
    try:
        _rebuild_bars(settings.symbol, ticks, bars)
        bars.finish_rebuild(settings.symbol)
    except (StorageError, OSError, ValueError) as error:
        print(f"Candles were not rebuilt: {error}", file=sys.stderr)
        print("The ticks are stored. Run the same command again.", file=sys.stderr)
        return 1
    return 0


def _rebuild_bars(symbol: str, ticks: ParquetTickStore, bars: ParquetBarStore) -> None:
    """Rebuild every timeframe from all stored ticks, reading the ticks only once."""
    count = bars.replace(symbol, Timeframe.M1, build_bars(ticks.read(symbol), Timeframe.M1))
    print(f"{Timeframe.M1.value}: {count} candles")
    for timeframe in (Timeframe.M5, Timeframe.M15):
        smaller = bars.read(symbol, Timeframe.M1)
        count = bars.replace(symbol, timeframe, combine_bars(smaller, timeframe))
        print(f"{timeframe.value}: {count} candles")


def _print_report(report: ImportReport) -> None:
    if not report.rows:
        return
    print(f"Rows: {report.rows}")
    print(f"  accepted: {report.accepted} ({report.suspect} suspect)")
    print(f"  duplicates dropped: {report.duplicates}")
    print(f"  rejected: {report.rejected}")
    for reason, count in report.rejections.most_common():
        print(f"    {reason.value}: {count}")
    for line, reason in report.examples[:_SHOWN_EXAMPLES]:
        print(f"    line {line}: {reason.value}")
    if report.ends_mid_line:
        print("The last row has no line ending. Check that the file is complete.")
    print(f"Period: {report.first_timestamp} to {report.last_timestamp}")
    print(f"Unexpected gaps: {report.unexpected_gaps}")
    print(f"Ticks outside trading hours: {report.outside_trading_hours}")


if __name__ == "__main__":
    raise SystemExit(main())
