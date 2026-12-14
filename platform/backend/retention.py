"""Read-only retention preview for verified offline backup bundles."""
import argparse
from datetime import datetime
import json
from pathlib import Path

from backup import verify


def preview(root, keep):
    if type(keep) is not int or keep < 1:
        raise ValueError('Keep at least one verified backup')
    root = Path(root)
    if root.is_symlink() or root.is_junction() or not root.is_dir():
        raise ValueError('Use a regular backup directory')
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
            valid.append((completed, path.name))
        except (ValueError, OSError, KeyError, TypeError):
            rejected.append(path.name)
    valid.sort(reverse=True)
    return dict(schema_version=1, mode='preview_only', keep=keep,
                retained=[name for _, name in valid[:keep]],
                cleanup_candidates=[name for _, name in valid[keep:]],
                excluded_unverified=rejected, deletion_performed=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory')
    parser.add_argument('--keep', type=int, required=True)
    args = parser.parse_args()
    print(json.dumps(preview(args.directory, args.keep), ensure_ascii=True, indent=2))


if __name__ == '__main__':
    main()
