"""In-memory token bucket rate limiter for auth endpoints."""

from __future__ import annotations

import threading
import time

from app.core.errors import APIError


class TokenBucketLimiter:
    def __init__(self, rate_per_second: float, capacity: float) -> None:
        self.rate = rate_per_second
        self.capacity = capacity
        self._buckets: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            tokens, updated = self._buckets.get(key, (self.capacity, now))
            tokens = min(self.capacity, tokens + (now - updated) * self.rate)
            if tokens < 1:
                self._buckets[key] = (tokens, now)
                return False
            self._buckets[key] = (tokens - 1, now)
            return True

    def check(self, key: str) -> None:
        if not self.allow(key):
            raise APIError(429, "rate_limited", "Too many requests. Try again shortly.")
