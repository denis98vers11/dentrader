"""Import a historical tick file and rebuild the candles.

uv run python -m scripts.import_ticks FILE --source NAME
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
    parser.add_argument("file", type=Path, help="a .csv or .csv.gz tick file")
    parser.add_argument("--source", required=True, help="name of the data provider")
    parser.add_argument("--data", type=Path, default=Path("research/datasets"))
    options = parser.parse_args(arguments)
    try:
        settings = load_settings()
        file = CsvTickFile(
            options.file,
            symbol=settings.symbol,
            source=options.source,
            limits=settings.data_quality_limits,
        )
        ticks = ParquetTickStore(options.data)
        try:
            is_new = ticks.add(file)
        finally:
            _print_report(file.report)
        print(f"Dataset {file.dataset_id[:12]}: {'stored' if is_new else 'already stored'}")
        _rebuild_bars(settings.symbol, ticks, ParquetBarStore(options.data))
    except (ConfigurationError, TickFileError, StorageError, ValueError) as error:
        print(f"Import failed: {error}", file=sys.stderr)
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
    print(f"Period: {report.first_timestamp} to {report.last_timestamp}")
    print(f"Unexpected gaps: {report.unexpected_gaps}")
    print(f"Ticks outside trading hours: {report.outside_trading_hours}")


if __name__ == "__main__":
    raise SystemExit(main())
