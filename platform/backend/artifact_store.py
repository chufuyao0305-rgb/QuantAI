"""GAP-23: Externalized file-backed artifact storage for large ML models and predictions.

Keeps PostgreSQL JSONB payloads compact by offloading large model/prediction blobs to
content-addressed files under QUANTAI_ARTIFACT_ROOT/ml_artifacts/ with SHA-256 verification.
"""
from hashlib import sha256
import json
import os
from pathlib import Path

DEFAULT_THRESHOLD_BYTES = 65536


def _root() -> Path:
    base = os.environ.get('QUANTAI_ARTIFACT_ROOT') or os.path.join(os.getcwd(), '.tmp-artifacts')
    p = Path(base) / 'ml_artifacts'
    p.mkdir(parents=True, exist_ok=True)
    return p


def _threshold() -> int:
    try:
        return max(0, int(os.environ.get('QUANTAI_ARTIFACT_EXTERNALIZE_BYTES', str(DEFAULT_THRESHOLD_BYTES))))
    except ValueError:
        return DEFAULT_THRESHOLD_BYTES


def maybe_externalize_text(text_val: str) -> tuple[str | dict, str]:
    raw = text_val.encode('utf-8')
    digest = sha256(raw).hexdigest()
    if len(raw) < _threshold():
        return text_val, digest
    rel = f'{digest}.txt'
    target = _root() / rel
    if not target.exists():
        target.write_bytes(raw)
    return dict(external=True, kind='text', file=rel, sha256=digest, bytes=len(raw)), digest


def maybe_externalize_json(obj) -> tuple[object, str]:
    encoded = json.dumps(obj, sort_keys=True, separators=(',', ':')).encode('utf-8')
    digest = sha256(encoded).hexdigest()
    if len(encoded) < _threshold():
        return obj, digest
    rel = f'{digest}.json'
    target = _root() / rel
    if not target.exists():
        target.write_bytes(encoded)
    return dict(external=True, kind='json', file=rel, sha256=digest, bytes=len(encoded)), digest


def load_text(value, expected_sha256: str) -> str:
    if isinstance(value, str):
        if sha256(value.encode('utf-8')).hexdigest() != expected_sha256:
            raise ValueError('MODEL_INTEGRITY_FAILED')
        return value
    if isinstance(value, dict) and value.get('external') is True and value.get('kind') == 'text':
        target = _root() / str(value.get('file', ''))
        if not target.is_file():
            raise ValueError('MODEL_INTEGRITY_FAILED')
        raw = target.read_bytes()
        if sha256(raw).hexdigest() != expected_sha256:
            raise ValueError('MODEL_INTEGRITY_FAILED')
        return raw.decode('utf-8')
    raise ValueError('MODEL_INTEGRITY_FAILED')


def load_json(value, expected_sha256: str):
    if isinstance(value, dict) and value.get('external') is True and value.get('kind') == 'json':
        target = _root() / str(value.get('file', ''))
        if not target.is_file():
            raise ValueError('PREDICTION_INTEGRITY_FAILED')
        raw = target.read_bytes()
        if sha256(raw).hexdigest() != expected_sha256:
            raise ValueError('PREDICTION_INTEGRITY_FAILED')
        return json.loads(raw.decode('utf-8'))
    if value is None:
        raise ValueError('PREDICTION_INTEGRITY_FAILED')
    encoded = json.dumps(value, sort_keys=True, separators=(',', ':')).encode('utf-8')
    if sha256(encoded).hexdigest() != expected_sha256:
        raise ValueError('PREDICTION_INTEGRITY_FAILED')
    return value
