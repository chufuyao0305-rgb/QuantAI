"""Bounded synthetic local backup I/O baseline; no database or network traffic."""
import argparse
import json
import platform
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from datetime import datetime, timezone

from backup import create, verify


def measure(parent, *, files=64, kib=256):
    if type(files) is not int or not 1 <= files <= 256:
        raise ValueError('files must be 1..256')
    if type(kib) is not int or not 1 <= kib <= 1024:
        raise ValueError('kib must be 1..1024')
    with TemporaryDirectory(prefix='capacity-', dir=parent) as temp:
        root = Path(temp)
        source = root/'source'; source.mkdir()
        block = bytes(range(256)) * (kib * 4)
        for index in range(files):
            (source/str(index)).write_bytes(block)
        started = perf_counter()
        create(root/'bundle', source, lambda stream: stream.write(b'synthetic-dump'))
        create_seconds = perf_counter() - started
        started = perf_counter()
        verify(root/'bundle')
        verify_seconds = perf_counter() - started
        total = files * len(block)
        return dict(schema_version=1, scope='local_synthetic_backup_io',
                    measured_at=datetime.now(timezone.utc).isoformat(),
                    environment=dict(python=platform.python_version(), system=platform.system()),
                    sample=dict(artifact_files=files, artifact_bytes=total),
                    create_seconds=create_seconds, verify_seconds=verify_seconds,
                    create_mib_per_second=total / (1024**2) / create_seconds,
                    verify_mib_per_second=total / (1024**2) / verify_seconds,
                    includes_database_dump=False, production_capacity=None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--files', type=int, default=64)
    parser.add_argument('--kib', type=int, default=256)
    args = parser.parse_args()
    # Reserve a fresh report before creating bounded temporary data.
    with Path(args.output).open('x', encoding='utf-8') as output:
        report = measure(args.directory, files=args.files, kib=args.kib)
        json.dump(report, output, sort_keys=True, indent=2)
    print(json.dumps(report, sort_keys=True))


if __name__ == '__main__':
    main()
