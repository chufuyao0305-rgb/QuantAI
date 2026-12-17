"""GAP-16: workspace-scoped Redis read-through cache for reference data (fail-open)."""
import fnmatch

import pytest
import redis

import reference_cache

WS_A = "11111111-1111-1111-1111-111111111111"
WS_B = "22222222-2222-2222-2222-222222222222"


class FakeRedis:
    def __init__(self):
        self.data = {}
        self.fail = False

    def _check(self):
        if self.fail:
            raise redis.ConnectionError("down")

    def get(self, key):
        self._check()
        return self.data.get(key)

    def set(self, key, value, ex=None):
        self._check()
        self.data[key] = value.encode() if isinstance(value, str) else value

    def delete(self, key):
        self._check()
        self.data.pop(key, None)

    def scan_iter(self, match, count=None):
        self._check()
        return [k for k in list(self.data) if fnmatch.fnmatchcase(k, match)]


@pytest.fixture
def fake(monkeypatch):
    client = FakeRedis()
    monkeypatch.setattr(reference_cache, "_redis", lambda: client)
    monkeypatch.setattr(reference_cache, "_down_until", 0.0)
    return client


def test_hit_skips_loader_and_miss_loads_once(fake):
    calls = []

    def loader():
        calls.append(1)
        return {"items": [1, 2]}

    assert reference_cache.read_through(WS_A, "calendar", ["x"], 60, loader) == {"items": [1, 2]}
    assert reference_cache.read_through(WS_A, "calendar", ["x"], 60, loader) == {"items": [1, 2]}
    assert len(calls) == 1


def test_none_result_is_not_cached(fake):
    calls = []

    def loader():
        calls.append(1)
        return None

    assert reference_cache.read_through(WS_A, "instrument", ["x"], 60, loader) is None
    assert reference_cache.read_through(WS_A, "instrument", ["x"], 60, loader) is None
    assert len(calls) == 2 and fake.data == {}


def test_keys_are_workspace_scoped(fake):
    reference_cache.read_through(WS_A, "data_sources", [True], 30, lambda: {"who": "a"})
    value = reference_cache.read_through(WS_B, "data_sources", [True], 30, lambda: {"who": "b"})
    assert value == {"who": "b"}


def test_authorization_is_part_of_the_key(fake):
    reference_cache.read_through(WS_A, "data_sources", [False], 30, lambda: {"zhitu": False})
    value = reference_cache.read_through(WS_A, "data_sources", [True], 30, lambda: {"zhitu": True})
    assert value == {"zhitu": True}


def test_invalidate_drops_only_one_namespace_in_one_workspace(fake):
    reference_cache.read_through(WS_A, "data_sources", [True], 30, lambda: {"v": 1})
    reference_cache.read_through(WS_A, "calendar", [True], 30, lambda: {"v": 2})
    reference_cache.read_through(WS_B, "data_sources", [True], 30, lambda: {"v": 3})
    reference_cache.invalidate(WS_A, "data_sources")
    assert len(fake.data) == 2
    assert reference_cache.read_through(WS_A, "data_sources", [True], 30, lambda: {"v": 9}) == {"v": 9}
    assert reference_cache.read_through(WS_A, "calendar", [True], 30, lambda: {"v": 9}) == {"v": 2}


def test_redis_outage_fails_open_and_trips_breaker(fake, monkeypatch):
    fake.fail = True
    calls = []

    def loader():
        calls.append(1)
        return {"ok": True}

    assert reference_cache.read_through(WS_A, "instrument", ["x"], 60, loader) == {"ok": True}
    assert reference_cache._down_until > 0
    # While the breaker is open Redis is not touched at all, so requests do not pay its timeout.
    fake.fail = False
    assert reference_cache.read_through(WS_A, "instrument", ["x"], 60, loader) == {"ok": True}
    assert fake.data == {} and len(calls) == 2


def test_invalidate_outage_does_not_raise(fake):
    fake.fail = True
    reference_cache.invalidate(WS_A, "data_sources")
    assert reference_cache._down_until > 0
