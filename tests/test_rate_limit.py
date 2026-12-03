"""
Shared (Redis) rate limiter: workers share one window; while Redis is down each worker
falls back to its own window. The Lua script itself runs only when a Redis server is
reachable (skipped otherwise).
"""
import time
import uuid

import pytest

from backend.utils import cache
from backend.utils import rate_limit as rl


class FakeRedisWindow:
    """Stands in for cache._redis('eval', script, 1, key, limit, window_ms, member)."""

    def __init__(self):
        self.store = {}
        self.now_ms = 1_000_000

    def __call__(self, op, script, nkeys, key, limit, window_ms, member):
        assert op == "eval" and script == rl._SLIDING_WINDOW_LUA and nkeys == 1
        hits = [t for t in self.store.get(key, []) if t > self.now_ms - window_ms]
        self.store[key] = hits
        if len(hits) >= limit:
            return max(1, window_ms - (self.now_ms - hits[0]))
        hits.append(self.now_ms)
        return 0


def test_workers_share_one_window(monkeypatch):
    fake = FakeRedisWindow()
    monkeypatch.setattr(cache, "_redis", fake)
    worker_a, worker_b = rl.SharedLimiter("redis"), rl.SharedLimiter("redis")
    assert worker_a.hit("login:ip:1", 2, 60) == 0
    assert worker_b.hit("login:ip:1", 2, 60) == 0
    wait = worker_a.hit("login:ip:1", 2, 60)               # third hit, other worker
    assert wait == 60.0
    assert list(fake.store) == [rl.KEY_PREFIX + "login:ip:1"]
    fake.now_ms += 60_000                                    # window passed
    assert worker_b.hit("login:ip:1", 2, 60) == 0


def test_redis_down_falls_back_to_memory(monkeypatch):
    monkeypatch.setattr(cache, "_redis", lambda *a: None)
    lim = rl.SharedLimiter("redis")
    assert lim.hit("q:user:1", 1, 60) == 0
    assert lim.hit("q:user:1", 1, 60) > 0                   # still enforced, per process


def test_memory_backend_never_calls_redis(monkeypatch):
    def boom(*a):
        raise AssertionError("Redis called with RATE_LIMIT_BACKEND=memory")
    monkeypatch.setattr(cache, "_redis", boom)
    lim = rl.SharedLimiter("memory")
    assert lim.hit("k", 1, 60) == 0 and lim.hit("k", 1, 60) > 0


def test_tests_use_memory_backend():
    assert rl.limiter.backend == "memory"


def _live_redis():
    try:
        return cache.redis_client if cache.redis_client.ping() else None
    except Exception:
        return None


def test_lua_script_on_real_redis():
    client = _live_redis()
    if client is None:
        pytest.skip("no Redis server reachable")
    key = f"test:{uuid.uuid4().hex}"
    lim = rl.SharedLimiter("redis")
    try:
        assert lim.hit(key, 2, 5) == 0
        assert lim.hit(key, 2, 5) == 0
        wait = lim.hit(key, 2, 5)
        assert 0 < wait <= 5
        assert client.zcard(rl.KEY_PREFIX + key) == 2
        assert 0 < client.pttl(rl.KEY_PREFIX + key) <= 5000
    finally:
        client.delete(rl.KEY_PREFIX + key)


def test_real_redis_window_shared_and_slides():
    """Two limiters (= two workers) share one window, and old hits leave it."""
    client = _live_redis()
    if client is None:
        pytest.skip("no Redis server reachable")
    key = f"test:{uuid.uuid4().hex}"
    worker_a, worker_b = rl.SharedLimiter("redis"), rl.SharedLimiter("redis")
    try:
        assert worker_a.hit(key, 2, 0.5) == 0
        assert worker_b.hit(key, 2, 0.5) == 0
        assert worker_a.hit(key, 2, 0.5) > 0          # limit reached across both workers
        assert worker_b.hit(key, 2, 0.5) > 0
        time.sleep(0.6)
        assert worker_b.hit(key, 2, 0.5) == 0          # window slid
    finally:
        client.delete(rl.KEY_PREFIX + key)
