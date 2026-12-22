"""Multi-year full-market PIT lake backfill from Tongdaxin post-close daily packages.

Usage: python pit_lake_backfill.py 2021-12-20 2026-12-18 [--workers 4] [--chunk-days 90]

Runs chunk by chunk so interruption loses at most one chunk; already written
day partitions are skipped on rerun.
"""
import argparse
import json
from datetime import date, timedelta

import pit_lake_engine


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("start", type=date.fromisoformat)
    parser.add_argument("end", type=date.fromisoformat)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--chunk-days", type=int, default=90)
    parser.add_argument("--skip-reference", action="store_true",
                        help="do not rebuild calendar/adjustment/security-master tables afterwards")
    args = parser.parse_args(argv)
    if args.end < args.start or not 1 <= args.workers <= 8 or not 7 <= args.chunk_days <= 366:
        parser.error("invalid range, workers (1-8) or chunk-days (7-366)")

    totals = dict(synced=0, cached=0, holidays=0, failed=0, rows=0)
    failed_days = []
    chunk_start = args.start
    first = True
    while chunk_start <= args.end:
        chunk_end = min(args.end, chunk_start + timedelta(days=args.chunk_days - 1))
        res = pit_lake_engine.sync_market_tdx_range(
            chunk_start, chunk_end, refresh_meta=first, download_workers=args.workers,
        )
        first = False
        totals["synced"] += len(res["synced_days"])
        totals["cached"] += len(res["skipped_cached"])
        totals["holidays"] += len(res["skipped_holidays"])
        totals["failed"] += len(res["failed_days"])
        totals["rows"] += res["total_rows_written"]
        failed_days.extend(res["failed_days"])
        print(json.dumps(dict(chunk=[chunk_start.isoformat(), chunk_end.isoformat()],
                              synced=len(res["synced_days"]), cached=len(res["skipped_cached"]),
                              failed=len(res["failed_days"]), rows=res["total_rows_written"],
                              elapsed_sec=res["elapsed_sec"])), flush=True)
        chunk_start = chunk_end + timedelta(days=1)
    print(json.dumps(dict(done=True, **totals, failed_days=failed_days[:20])), flush=True)
    if not args.skip_reference:
        import pit_lake_reference

        print(json.dumps(dict(reference=pit_lake_reference.build()), ensure_ascii=False), flush=True)
    return 1 if totals["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
