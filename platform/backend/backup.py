"""Offline local backup bundles; never overwrite an existing destination."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
from uuid import uuid4


def digest(path):
    h = sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def inventory(root, exclude_manifest=False):
    result = {}
    for path in sorted(root.rglob('*')):
        if path.is_symlink() or path.is_junction():
            raise ValueError('Linked paths are not supported')
        if path.is_file() and not (exclude_manifest and path == root/'backup-manifest.json'):
            result[path.relative_to(root).as_posix()] = dict(size=path.stat().st_size,sha256=digest(path))
    return result


def verify(root):
    root = Path(root).resolve()
    manifest = json.loads((root/'backup-manifest.json').read_text(encoding='utf-8'))
    if manifest.get('schema_version') != 1 or inventory(root, exclude_manifest=True) != manifest.get('files'):
        raise ValueError('Backup verification failed')
    if not (root/'database.dump').is_file() or not (root/'artifacts').is_dir():
        raise ValueError('Incomplete backup')
    return manifest


def create(destination, artifacts, dump):
    destination, artifacts = Path(destination).absolute(), Path(artifacts).resolve()
    if destination.exists() or not artifacts.is_dir() or artifacts in destination.parents or artifacts == destination:
        raise ValueError('Use a new destination outside the artifact directory')
    started_at = datetime.now(timezone.utc).isoformat()
    before = inventory(artifacts)
    stage = destination
    stage.mkdir(parents=True)
    # A bundle is usable only after its manifest verifies; retain failures for diagnosis.
    with (stage/'database.dump').open('wb') as stream:
        dump(stream)
    shutil.copytree(artifacts,stage/'artifacts')
    if before != inventory(artifacts) or before != inventory(stage/'artifacts'):
        raise ValueError('Artifacts changed during backup')
    manifest = dict(schema_version=1, mode='offline', started_at=started_at,
                    completed_at=datetime.now(timezone.utc).isoformat(), files=inventory(stage))
    (stage/'backup-manifest.json').write_text(json.dumps(manifest,sort_keys=True),encoding='utf-8')
    verify(stage)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command',required=True)
    check = commands.add_parser('verify'); check.add_argument('directory')
    backup = commands.add_parser('create')
    backup.add_argument('directory'); backup.add_argument('--container',required=True)
    backup.add_argument('--database',required=True); backup.add_argument('--artifacts',required=True)
    backup.add_argument('--writers-stopped',action='store_true',required=True)
    args = parser.parse_args()
    if args.command == 'verify':
        verify(args.directory)
    else:
        if not all(c.isalnum() or c in '_-' for c in args.database) or args.container.startswith('-'):
            raise ValueError('Invalid database or container')
        def dump(stream):
            subprocess.run(['docker','exec',args.container,'pg_dump','-U','postgres','-d',args.database,'-Fc'],stdout=stream,stderr=subprocess.PIPE,check=True)
        create(args.directory,args.artifacts,dump)
    print('Backup bundle verified')

if __name__ == '__main__':
    main()
