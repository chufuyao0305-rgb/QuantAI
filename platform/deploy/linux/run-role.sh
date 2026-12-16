#!/usr/bin/env bash
set -euo pipefail
python=../.tmp/m1/bin/python
case "${1:-}" in
    api) exec "$python" -m uvicorn app:app --host 127.0.0.1 --port 8191 --no-access-log --no-proxy-headers ;;
    worker) exec "$python" -m celery -A worker:queue worker --pool=solo --concurrency=1 --without-gossip --without-mingle ;;
    coordinator) exec "$python" worker.py ;;
    *) echo 'Expected role: api, worker or coordinator' >&2; exit 2 ;;
esac
