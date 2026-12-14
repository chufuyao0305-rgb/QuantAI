"""Capture one bounded Zhitu daily history sample using existing credentials."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from uuid import uuid4

from zhitu_probe import HISTORY_WINDOW, PLATFORM, ProbeError, load_token, request_json

ROUTES = {basis: f'/hs/history/000001.SZ/d/{basis}' for basis in ('n', 'br')}


def capture(root):
    token = load_token()
    path = root / uuid4().hex
    attempts = {}
    for basis, endpoint in ROUTES.items():
        payload, raw = request_json(endpoint, token)
        if not isinstance(payload, list) or not payload:
            raise ProbeError('HISTORY_EMPTY_OR_INVALID')
        path.mkdir(parents=True, exist_ok=True)
        (path / f'{basis}.json').write_bytes(raw)
        attempts[basis] = {'endpoint': endpoint, 'fetched_at': datetime.now(timezone.utc).isoformat(),
                           'sha256': sha256(raw).hexdigest(), 'rows': len(payload)}
    result = {'schema_version': 1, 'source': 'zhitu', 'provider_code': '000001.SZ',
              'window': HISTORY_WINDOW, 'responses': attempts}
    (path / 'capture.json').write_text(json.dumps(result), encoding='utf-8')
    return {'capture_id': path.name, **result}


if __name__ == '__main__':
    try:
        print(json.dumps(capture(PLATFORM / '.tmp' / 'zhitu-history' / 'captures'), indent=2))
    except ProbeError as error:
        raise SystemExit(str(error)) from None
    except Exception:
        raise SystemExit('HISTORY_CAPTURE_FAILED') from None
