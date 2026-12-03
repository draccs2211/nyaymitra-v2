"""
Sliding-window rate limiter.

RATE_LIMIT_BACKEND=redis (default): the window lives in Redis (one sorted set per key,
updated by an atomic Lua script using the Redis server clock), so every uvicorn worker
shares the same count. While Redis is down (the cache's circuit breaker is open) each
worker falls back to its own in-memory window: limits stay enforced, but per worker.
RATE_LIMIT_BACKEND=memory: in-memory only (per process; tests use this).
"""
import threading
import time
import uuid
from collections import defaultdict, deque
from typing import Callable, Deque, Dict, Optional

from fastapi import Depends, HTTPException, Request

from backend.config import RATE_LIMIT_BACKEND
from backend.database.models import User
from backend.utils.auth import get_current_user

# KEYS[1] = window key; ARGV = limit, window (ms), unique member.
# Returns 0 if the hit is recorded, else milliseconds until the oldest hit leaves the window.
_SLIDING_WINDOW_LUA = """
local limit = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - window)
if redis.call('ZCARD', KEYS[1]) >= limit then
  local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
  return math.max(1, window - (now - tonumber(oldest[2])))
end
redis.call('ZADD', KEYS[1], now, ARGV[3])
redis.call('PEXPIRE', KEYS[1], window)
return 0
"""

KEY_PREFIX = "nyaymitra:ratelimit:"


class SlidingWindowLimiter:
    """Per-process window (also the fallback while Redis is down)."""

    def __init__(self):
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window: float) -> float:
        """Record a hit. Returns 0 if allowed, else seconds until a slot frees up."""
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] >= window:
                q.popleft()
            if len(q) >= limit:
                return max(0.0, window - (now - q[0]))
            q.append(now)
            return 0.0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


class SharedLimiter:
    """Redis window shared by all workers, with the in-memory window as fallback."""

    def __init__(self, backend: str = RATE_LIMIT_BACKEND):
        self.backend = backend
        self.local = SlidingWindowLimiter()

    def _redis_hit(self, key: str, limit: int, window: float) -> Optional[float]:
        """Seconds to wait (0 = allowed), or None if Redis could not answer."""
        from backend.utils.cache import _redis   # lazy: keeps the circuit breaker in one place
        res = _redis("eval", _SLIDING_WINDOW_LUA, 1, KEY_PREFIX + key,
                     int(limit), max(1, int(window * 1000)), uuid.uuid4().hex)
        if res is None:
            return None
        try:
            return int(res) / 1000.0
        except (TypeError, ValueError):
            return None

    def hit(self, key: str, limit: int, window: float) -> float:
        if self.backend == "redis":
            wait = self._redis_hit(key, limit, window)
            if wait is not None:
                return wait
        return self.local.hit(key, limit, window)

    def reset(self) -> None:
        """Clear the in-memory window (tests). Redis windows expire on their own."""
        self.local.reset()


limiter = SharedLimiter()


def _client_ip(request: Request) -> str:
    # Behind a reverse proxy, configure uvicorn --proxy-headers so this is the real client.
    return request.client.host if request.client else "unknown"


def _reject(retry_after: float):
    raise HTTPException(
        status_code=429,
        detail="Too many requests. Please slow down.",
        headers={"Retry-After": str(int(retry_after) + 1)},
    )


def limit_by_ip(scope: str, limit: int, window: float = 60.0) -> Callable:
    """Dependency for unauthenticated endpoints (login/register)."""
    def dependency(request: Request) -> None:
        wait = limiter.hit(f"{scope}:ip:{_client_ip(request)}", limit, window)
        if wait:
            _reject(wait)
    return dependency


def limit_by_user(scope: str, limit: int, window: float = 60.0) -> Callable:
    """Dependency for authenticated endpoints; returns the current user."""
    def dependency(current_user: User = Depends(get_current_user)) -> User:
        wait = limiter.hit(f"{scope}:user:{current_user.id}", limit, window)
        if wait:
            _reject(wait)
        return current_user
    return dependency
