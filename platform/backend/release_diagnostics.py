"""Aggregate-only local diagnostics. No business rows, environment or log dump."""
import argparse
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import shutil

from sqlalchemy import create_engine,text
from release_doctor import local_configuration
from runtime import status
from retention import preview,DEFAULT_KEEP


def diagnose():
    local_configuration()
    root=Path(os.environ['QUANTAI_ARTIFACT_ROOT'])
    disk=shutil.disk_usage(root)
    result=dict(runtime=status()['status'],disk=dict(total_bytes=disk.total,free_bytes=disk.free),production_capacity=None)
    engine=create_engine(os.environ['QUANTAI_DATABASE_URL'],connect_args={'connect_timeout':3})
    try:
        with engine.connect() as db:
            result['tasks']={r[0]:r[1] for r in db.execute(text('SELECT status,count(*) FROM tasks GROUP BY status'))}
            result['outbox']=dict(db.execute(text('SELECT count(*) AS total,coalesce(sum(retry_count),0) AS retries FROM outbox')).mappings().one())
    finally: engine.dispose()
    return result


def main():
    parser=argparse.ArgumentParser();parser.add_argument('command',choices=['diagnose','retention-preview']);parser.add_argument('--backup-root');args=parser.parse_args()
    try:
        if args.command=='diagnose': result=diagnose()
        else:
            if not args.backup_root: raise ValueError('BACKUP_ROOT_REQUIRED')
            result=preview(args.backup_root,DEFAULT_KEEP)
        print(json.dumps(result,sort_keys=True))
    except Exception: print('{"error":"DIAGNOSTICS_FAILED"}');raise SystemExit(1) from None


if __name__=='__main__': main()
