"""Re-label stored public news with the current rule algorithm (D-055).

Items whose annotation was frozen into an alert evaluation keep their stored label so that evidence stays verifiable;
every other public item is integrity-checked against its stored algorithm first and then rewritten.
Dry run by default; pass --apply to write, in one transaction.

Usage (from platform/backend):
    python news_reannotate.py            # report only
    python news_reannotate.py --apply
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from sqlalchemy import create_engine

import news_alerts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="write the new annotations (default: dry run)")
    parser.add_argument("--limit", type=int, default=None, help="at most this many candidate items")
    args = parser.parse_args(argv)
    with create_engine(os.environ["QUANTAI_DATABASE_URL"]).begin() as db:
        result = news_alerts.reannotate_public(db, apply=args.apply, limit=args.limit)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if not result["integrity_failed"] else 2


if __name__ == "__main__":
    sys.exit(main())
