"""Offline rebuild of the pinned engine; compare two clean builds and active dist."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[3]
COMMIT = '1441337941cfca71085719daa1997cb3a4335694'
REFERENCE = ROOT / 'references/TradingAgents'
_VENDOR_ENGINE = ROOT / 'platform/vendor/tradingagents/locked-14413379'
ENGINE = _VENDOR_ENGINE if (_VENDOR_ENGINE / 'package.json').is_file() else ROOT / 'platform/.tmp/m0-tradingagents/locked-14413379'


def inventory(folder):
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob('*')) if p.is_file()}


def main():
    archive = subprocess.check_output(['git', '-C', str(REFERENCE), 'archive', COMMIT])
    builds = []
    # Parent node_modules supplies the already installed compiler/dependencies;
    # no install scripts, network access, or modification of references is needed.
    for _ in range(2):
        with tempfile.TemporaryDirectory(prefix='rebuild-', dir=ENGINE) as temporary:
            destination = Path(temporary)
            with tarfile.open(fileobj=io.BytesIO(archive)) as source:
                source.extractall(destination, filter='data')
            for name in ('package.json', 'package-lock.json', 'tsconfig.json', 'tsconfig.build.json'):
                if (destination / name).read_bytes().replace(b'\r\n', b'\n') != (ENGINE / name).read_bytes().replace(b'\r\n', b'\n'):
                    raise RuntimeError('Pinned build input mismatch: ' + name)
            subprocess.run(['node', str(ENGINE / 'node_modules/typescript/bin/tsc'),
                            '-p', str(destination / 'tsconfig.build.json')], check=True)
            builds.append(inventory(destination / 'dist'))
    active = inventory(ENGINE / 'dist')
    if not builds[0] or builds[0] != builds[1] or active != builds[0]:
        raise RuntimeError('Engine build artifacts differ')
    report = {'status': 'passed', 'commit': COMMIT,
              'scope': 'two clean source builds and active dist; existing local dependencies',
              'node': subprocess.check_output(['node', '--version'], text=True).strip(),
              'lock_sha256': hashlib.sha256((ENGINE / 'package-lock.json').read_bytes()).hexdigest(),
              'files': active}
    output = ENGINE.parent / 'build-reproduction.json'
    output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(f'PASS: {len(active)} artifacts identical across both clean builds and active dist; {output}')


if __name__ == '__main__':
    main()
