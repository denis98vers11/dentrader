"""Convert downloaded HistData.com tick archives for the import. It does not download anything.

uv run python -m scripts.convert_histdata HISTDATA_COM_ASCII_XAUUSD_T_202610.zip
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from adapters.market_data.csv_ticks import TickFileError
from adapters.market_data.histdata import convert


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Convert HistData.com tick archives.")
    parser.add_argument("archives", type=Path, nargs="+", help="Generic ASCII tick .zip files")
    parser.add_argument(
        "--one-per-second", action="store_true", help="keep only the last quote of each second"
    )
    options = parser.parse_args(arguments)
    for archive in options.archives:
        output = archive.with_name(f"{archive.stem}.csv.gz")
        try:
            result = convert(archive, output, one_per_second=options.one_per_second)
            print(
                f"{output}: {result.written} of {result.read} rows, "
                f"{result.delayed} delayed by up to a second, {result.repeated} repeated"
            )
        except TickFileError as error:
            print(f"Conversion failed: {error}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
