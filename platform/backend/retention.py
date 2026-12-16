"""Retention preview and execution for verified offline backup bundles."""
import argparse
from datetime import datetime, timezone
import json
import shutil
from pathlib import Path

from backup import verify

# Production retention policy: keep the three most recent verified backups.
# Basis: 06:55 (comply with data authorization and research reproduction) and
# the 2026-12-14 operator decision; see 13-DECISIONS D-038.
DEFAULT_KEEP = 3


def _scan(root):
    """Verify every direct child bundle; return (valid, rejected) name lists."""
    valid, rejected = [], []
    for path in sorted(root.iterdir()):
        if not path.is_dir():
            continue
        try:
            if path.is_symlink() or path.is_junction():
                raise ValueError('Linked backup')
            manifest = verify(path)
            completed = datetime.fromisoformat(manifest['completed_at'])
            if completed.utcoffset() is None:
                raise ValueError('Missing timezone')
            valid.append((completed, path.name, manifest))
        except (ValueError, OSError, KeyError, TypeError):
            rejected.append(path.name)
    valid.sort(key=lambda item: item[0], reverse=True)
    return valid, rejected


def preview(root, keep):
    if type(keep) is not int or keep < 1:
        raise ValueError('Keep at least one verified backup')
    root = Path(root)
    if root.is_symlink() or root.is_junction() or not root.is_dir():
        raise ValueError('Use a regular backup directory')
    valid, rejected = _scan(root)
    return dict(schema_version=1, mode='preview_only', keep=keep,
                retained=[name for _, name, _ in valid[:keep]],
                cleanup_candidates=[name for _, name, _ in valid[keep:]],
                excluded_unverified=rejected, deletion_performed=False)


def execute(root, keep, ledger=None):
    """Delete cleanup candidates exactly as preview computes them."""
    planned = preview(root, keep)
    root = Path(root)
    deleted = []
    for name in planned['cleanup_candidates']:
        path = root / name
        if path.is_symlink() or path.is_junction():
            raise ValueError('Linked backup')
        manifest = verify(path)  # re-verify immediately before deletion
        database_sha256 = manifest['files'].get('database.dump', {}).get('sha256')
        shutil.rmtree(path)
        deleted.append(dict(name=name, completed_at=manifest['completed_at'],
                            database_sha256=database_sha256,
                            deleted_at=datetime.now(timezone.utc).isoformat(),
                            affected_runs=[]))
    record = dict(schema_version=1, mode='execute', keep=keep,
                  retained=planned['retained'], deleted=deleted,
                  excluded_unverified=planned['excluded_unverified'],
                  deletion_performed=True,
                  affected_runs_marking='no_live_run_backup_linkage_in_m1')
    if ledger:
        ledger_path = Path(ledger)
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        with ledger_path.open('x' if not ledger_path.exists() else 'w', encoding='utf-8') as output:
            json.dump(record, output, sort_keys=True, indent=2)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory')
    parser.add_argument('--keep', type=int, default=DEFAULT_KEEP)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--ledger')
    args = parser.parse_args()
    result = execute(args.directory, args.keep, args.ledger) if args.execute \
        else preview(args.directory, args.keep)
    print(json.dumps(result, ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
