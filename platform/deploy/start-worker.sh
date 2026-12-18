#!/usr/bin/env sh
set -eu

cd /app/platform/backend
export PYTHONPATH="/app/platform/backend:${PYTHONPATH:-}"

python worker.py &
COORD_PID=$!

cleanup() {
  kill -TERM "$COORD_PID" 2>/dev/null || true
}
trap cleanup INT TERM EXIT

exec celery -A worker:queue worker \
  -Q quantai,quantai-io,quantai-ai,quantai-compute \
  --concurrency=2 \
  --without-gossip \
  --without-mingle \
  -n "quantai-test-worker@%h"
