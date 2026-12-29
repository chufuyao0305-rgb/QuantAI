"""Redis read-through cache for hot, workspace-scoped reference reads (GAP-16).

Rules:
- Every key starts with the workspace id, so cached rows never cross workspaces.
- Callers run their permission and session checks before reading through the cache; permissions,
  sessions and live provider quotes (realtime) are never cached.
- A loader result of None (missing row) is not cached.
- Redis failures are misses (fail-open). A short breaker stops every request from paying a timeout
  while Redis is down; TTLs bound how long a stale value can survive a missed invalidation.
"""
import json
import os
import time

import redis

PREFIX = "qa:cache:v1"
BREAKER_SECONDS = 30
_client = None
_down_until = 0.0


def _redis():
    global _client
    if _client is None:
        url = os.environ.get("QUANTAI_BROKER_URL")
        if not url:
            return None
        _client = redis.Redis.from_url(url, socket_connect_timeout=0.2, socket_timeout=0.2)
    return _client


def _trip():
    global _down_until
    _down_until = time.monotonic() + BREAKER_SECONDS


def _key(workspace, namespace, parts):
    return ":".join([PREFIX, str(workspace), namespace, *(str(part) for part in parts)])


def read_through(workspace, namespace, parts, ttl, loader):
    """Return loader() cached for ttl seconds under the workspace-scoped key."""
    key = _key(workspace, namespace, parts)
    client = _redis() if time.monotonic() >= _down_until else None
    if client is not None:
        try:
            raw = client.get(key)
            if raw is not None:
                return json.loads(raw)
        except (redis.RedisError, ValueError, OSError):
            _trip()
            client = None
    value = loader()
    if value is not None and client is not None:
        try:
            client.set(key, json.dumps(value, separators=(",", ":")), ex=ttl)
        except (redis.RedisError, OSError, TypeError, ValueError):
            _trip()
    return value


def invalidate(workspace, namespace):
    """Drop every cached entry of one namespace in one workspace."""
    if namespace == "instrument":
        import sys
        module = sys.modules.get("market_data")
        if module:
            module.invalidate_catalog(workspace)
    client = _redis()
    if client is None:
        return
    try:
        for key in client.scan_iter(match=f"{PREFIX}:{workspace}:{namespace}:*", count=200):
            client.delete(key)
    except (redis.RedisError, OSError):
        _trip()
