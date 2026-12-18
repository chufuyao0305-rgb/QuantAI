"""Offline sync for Brinson benchmark inputs (GAP-21).

Saves the current CSI constituent weight snapshot (one per weight date) and extends constituent closes up to --end.
Run monthly after CSI publishes its month-end weights; the API only reads this cache and never fetches sector data.

Usage (from platform/backend):
    python sync_benchmark_sectors.py --index 000300
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date

import official_constituents as oc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--index", default="000300", help="CSI benchmark code (000300/000905/000016/000852)")
    parser.add_argument("--end", default=date.today().isoformat(), help="close series end date, YYYY-MM-DD")
    parser.add_argument("--sleep", type=float, default=0.25, help="seconds between Tencent requests")
    args = parser.parse_args(argv)
    result = oc.sync_benchmark_sector_inputs(args.index, end_date=args.end, sleep_seconds=args.sleep)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if not result["failed_codes"] else 2


if __name__ == "__main__":
    sys.exit(main())
