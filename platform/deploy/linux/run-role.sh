#!/usr/bin/env bash
set -euo pipefail
python=../.tmp/m1/bin/python
case "${1:-}" in
    api) exec "$python" -m uvicorn app:app --host 127.0.0.1 --port 8191 --no-access-log --no-proxy-headers ;;
    worker-io) exec "$python" -m celery -A worker:queue worker -Q quantai-io --pool=solo --concurrency=1 --without-gossip --without-mingle --hostname "qa-io-%h" ;;
    worker-ai) exec "$python" -m celery -A worker:queue worker -Q quantai-ai --pool=solo --concurrency=1 --without-gossip --without-mingle --hostname "qa-ai-%h" ;;
    worker-compute) exec "$python" -m celery -A worker:queue worker -Q quantai-compute --pool=solo --concurrency=1 --without-gossip --without-mingle --hostname "qa-compute-%h" ;;
    coordinator) exec "$python" worker.py ;;
    *) echo 'Expected role: api, worker-io, worker-ai, worker-compute or coordinator' >&2; exit 2 ;;
esac
