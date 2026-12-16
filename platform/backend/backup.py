"""Offline local backup bundles; never overwrite an existing destination."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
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


def create(destination, artifacts, dump, metadata=None):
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
    if metadata is not None:
        manifest['release_metadata']=metadata
    (stage/'backup-manifest.json').write_text(json.dumps(manifest,sort_keys=True),encoding='utf-8')
    verify(stage)
    return destination


def keygen(destination):
    destination = Path(destination)
    if destination.exists():
        raise ValueError('Key file already exists')
    with destination.open('x', encoding='utf-8') as stream:
        stream.write(secrets.token_urlsafe(32) + '\n')


def _posix(path):
    value = str(path)
    if os.name == 'nt' and len(value) >= 2 and value[1] == ':':
        return '/' + value[0].lower() + value[2:].replace('\\', '/')
    return value


def _gpg_binary():
    override = os.environ.get('QUANTAI_GPG')
    if override and Path(override).is_file():
        return str(Path(override).resolve())
    found = shutil.which('gpg')
    if found:
        return found
    # Git-for-Windows bundles an MSYS gpg that is often absent from the system PATH
    # (so PowerShell check.ps1 cannot find it), and Git may live on any drive.
    import string
    for drive in string.ascii_uppercase:
        candidate = f'{drive}:\\Program Files\\Git\\usr\\bin\\gpg.exe'
        if os.path.isfile(candidate):
            return candidate
    raise ValueError('GPG binary not found; install GPG or set QUANTAI_GPG')


def _gpg(args):
    # Symmetric encryption uses an external passphrase file only; the passphrase
    # value is never placed on the command line or in logs.
    with TemporaryDirectory(prefix='gpg-home-') as home:
        result = subprocess.run([_gpg_binary(), '--homedir', _posix(home), '--batch', '--yes',
                                 '--pinentry-mode', 'loopback', '--quiet', *args],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode != 0:
        raise ValueError('GPG operation failed')


def encrypt(bundle, destination, key_file):
    """GPG-symmetric-encrypt a verified bundle into a single archive."""
    bundle, destination = Path(bundle).resolve(), Path(destination)
    verify(bundle)
    if destination.exists():
        raise ValueError('Use a new destination')
    key_file = Path(key_file).resolve()
    if not key_file.is_file():
        raise ValueError('External key file required')
    with TemporaryDirectory(prefix='backup-encrypt-') as temporary:
        tar_path = Path(temporary) / 'bundle.tar'
        with tarfile.open(tar_path, 'w') as tar:
            tar.add(bundle, arcname='bundle')
        _gpg(['--symmetric', '--cipher-algo', 'AES256', '--passphrase-file', _posix(key_file),
              '--output', _posix(destination), _posix(tar_path)])
    return destination


def decrypt(archive, out_dir, key_file):
    """Decrypt and extract an encrypted bundle, then verify its manifest."""
    archive, out_dir = Path(archive).resolve(), Path(out_dir)
    if not archive.is_file():
        raise ValueError('Encrypted archive missing')
    if out_dir.exists():
        raise ValueError('Use a new destination')
    key_file = Path(key_file).resolve()
    if not key_file.is_file():
        raise ValueError('External key file required')
    with TemporaryDirectory(prefix='backup-decrypt-') as temporary:
        root = Path(temporary)
        tar_path = root / 'bundle.tar'
        _gpg(['--decrypt', '--passphrase-file', _posix(key_file),
              '--output', _posix(tar_path), _posix(archive)])
        with tarfile.open(tar_path) as tar:
            tar.extractall(root, filter='data')
        shutil.move(str(root / 'bundle'), str(out_dir))
    verify(out_dir)
    return out_dir


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command',required=True)
    check = commands.add_parser('verify'); check.add_argument('directory')
    backup = commands.add_parser('create')
    backup.add_argument('directory'); backup.add_argument('--container',required=True)
    backup.add_argument('--database',required=True); backup.add_argument('--artifacts',required=True)
    backup.add_argument('--writers-stopped',action='store_true',required=True)
    key = commands.add_parser('keygen'); key.add_argument('destination')
    enc = commands.add_parser('encrypt')
    enc.add_argument('bundle'); enc.add_argument('destination'); enc.add_argument('--key-file',required=True)
    dec = commands.add_parser('decrypt')
    dec.add_argument('archive'); dec.add_argument('out_dir'); dec.add_argument('--key-file',required=True)
    args = parser.parse_args()
    if args.command == 'verify':
        verify(args.directory)
    elif args.command == 'keygen':
        keygen(args.destination)
    elif args.command == 'encrypt':
        encrypt(args.bundle, args.destination, args.key_file)
    elif args.command == 'decrypt':
        decrypt(args.archive, args.out_dir, args.key_file)
    else:
        if not all(c.isalnum() or c in '_-' for c in args.database) or args.container.startswith('-'):
            raise ValueError('Invalid database or container')
        def dump(stream):
            subprocess.run(['docker','exec',args.container,'pg_dump','-U','postgres','-d',args.database,'-Fc'],stdout=stream,stderr=subprocess.PIPE,check=True)
        create(args.directory,args.artifacts,dump)
    print('Backup operation verified')

if __name__ == '__main__':
    main()
