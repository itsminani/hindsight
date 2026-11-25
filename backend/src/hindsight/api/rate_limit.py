"""A small in-memory rate limiter for the sign-in and sign-up endpoints (stability + security).

Fixed window: each key (for example "signin:alice@example.com") may make `limit` attempts per
window; after that the caller gets 429 rate_limited with a Retry-After header until the window ends.

Limits live in this process's memory, so each API replica counts on its own and a restart forgets
them. That is fine for slowing down password guessing; a shared store (Redis) would be the next step.
"""

import math
import threading
import time
from collections.abc import Callable


class RateLimiter:
    """Counts attempts per key in fixed time windows."""

    def __init__(
        self, limit: int, window_seconds: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        """limit: attempts allowed per window. window_seconds: window length. clock: injectable for tests."""
        if limit < 1 or window_seconds <= 0:
            raise ValueError("limit must be >= 1 and window_seconds > 0")
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._windows: dict[str, tuple[float, int]] = {}  # key -> (window start, attempts so far)
        self._lock = threading.Lock()  # sync endpoints run in a thread pool

    def hit(self, key: str) -> int | None:
        """Count one attempt. Return None if it is allowed, or the seconds to wait if it is not."""
        now = self._clock()
        with self._lock:
            start, count = self._windows.get(key, (now, 0))
            if now - start >= self._window:
                start, count = now, 0  # the previous window is over: start a new one
            if count >= self._limit:
                return max(1, math.ceil(start + self._window - now))
            self._windows[key] = (start, count + 1)
            if len(self._windows) > 10_000:
                self._forget_expired(now)
            return None

    def _forget_expired(self, now: float) -> None:
        """Drop finished windows so memory stays bounded (called with the lock held)."""
        for key in [k for k, (start, _) in self._windows.items() if now - start >= self._window]:
            del self._windows[key]
