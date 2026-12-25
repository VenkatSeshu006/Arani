"""Thread-safe per-agent/per-tool token bucket rate limiter.

Adapted from OpenJarvis (Apache-2.0).
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass


@dataclass(slots=True)
class RateLimitConfig:
    requests_per_minute: int = 60
    burst_size: int = 10
    enabled: bool = True


class TokenBucket:
    def __init__(self, rate: float, capacity: int) -> None:
        self._rate = float(rate)
        self._capacity = int(capacity)
        self._tokens = float(capacity)
        self._last_refill = time.monotonic()
        self._lock = threading.Lock()

    def consume(self, tokens: int = 1) -> tuple[bool, float]:
        with self._lock:
            now = time.monotonic()
            elapsed = max(0.0, now - self._last_refill)
            self._tokens = min(self._capacity, self._tokens + elapsed * self._rate)
            self._last_refill = now
            if self._tokens >= tokens:
                self._tokens -= tokens
                return True, 0.0
            wait = (tokens - self._tokens) / self._rate if self._rate > 0 else float("inf")
            return False, wait

    @property
    def available(self) -> float:
        with self._lock:
            now = time.monotonic()
            elapsed = max(0.0, now - self._last_refill)
            return min(self._capacity, self._tokens + elapsed * self._rate)


class RateLimiter:
    def __init__(self, config: RateLimitConfig | None = None) -> None:
        self._config = config or RateLimitConfig()
        self._buckets: dict[str, TokenBucket] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> tuple[bool, float]:
        if not self._config.enabled:
            return True, 0.0
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = TokenBucket(
                    rate=self._config.requests_per_minute / 60.0,
                    capacity=self._config.burst_size,
                )
                self._buckets[key] = bucket
        return bucket.consume()

    def reset(self, key: str | None = None) -> None:
        with self._lock:
            if key is not None:
                self._buckets.pop(key, None)
            else:
                self._buckets.clear()
