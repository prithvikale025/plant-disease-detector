"""Thread-safe in-memory sliding-window rate limiter.

Suitable for single-process deployments and local development. Use a shared store
such as Redis when running multiple API replicas in production.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque


class SlidingWindowRateLimiter:
    """Bounded sliding-window rate limiter keyed by opaque hashed identifiers."""

    def __init__(self, *, max_keys: int = 20_000) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}
        self._max_keys = max_keys

    def check_and_record(
        self,
        key: str,
        *,
        limit: int,
        window_seconds: int,
        now: float | None = None,
    ) -> tuple[bool, int]:
        """Record an event if under limit; return (allowed, retry_after_seconds)."""
        current = time.monotonic() if now is None else now
        cutoff = current - window_seconds

        with self._lock:
            if len(self._buckets) > self._max_keys:
                self._prune_locked(current, window_seconds)

            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = deque()
                self._buckets[key] = bucket

            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= limit:
                oldest = bucket[0]
                retry_after = max(1, int(math.ceil((oldest + window_seconds) - current)))
                return False, retry_after

            bucket.append(current)
            return True, 0

    def reset(self) -> None:
        """Clear all recorded rate-limit buckets (used in tests)."""
        with self._lock:
            self._buckets.clear()

    def _prune_locked(self, now: float, window_seconds: int) -> None:
        cutoff = now - window_seconds
        stale_keys = [
            key for key, events in self._buckets.items() if not events or events[-1] <= cutoff
        ]
        for key in stale_keys:
            del self._buckets[key]
