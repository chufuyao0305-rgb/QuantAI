"""Offline sync for Brinson benchmark inputs (GAP-21).

Fetches CSI constituent weights, SW industry history and constituent closes into QUANTAI_ARTIFACT_ROOT.
The API only reads this cache; it never fetches sector data inside a request.

Usage (from platform/backend):
    python sync_benchmark_sectors.py --index 000300 --start 2026-01-01 --end 2026-12-18
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta

import official_constituents as oc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--index", default="000300", help="CSI benchmark code (000300/000905/000016/000852)")
    parser.add_argument("--end", default=date.today().isoformat(), help="window end, YYYY-MM-DD")
    parser.add_argument("--start", default=None, help="window start, YYYY-MM-DD (default: end minus 365 days)")
    parser.add_argument("--sleep", type=float, default=0.25, help="seconds between Tencent requests")
    args = parser.parse_args(argv)
    end = args.end
    start = args.start or (date.fromisoformat(end) - timedelta(days=365)).isoformat()
    result = oc.sync_benchmark_sector_inputs(args.index, start, end, sleep_seconds=args.sleep)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if not result["failed_codes"] else 2


if __name__ == "__main__":
    sys.exit(main())
