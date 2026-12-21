"""In-memory sliding-window login rate limiter for AURA TRACE."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class LoginRateLimiter:
    """Thread-safe sliding-window attempt tracker keyed by client IP and email."""

    def __init__(self) -> None:
        self._attempts: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, bucket: deque[float], window_seconds: int, now: float) -> None:
        cutoff = now - window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()

    def is_rate_limited(
        self,
        ip_address: str,
        email: str,
        max_attempts: int,
        window_seconds: int,
    ) -> bool:
        """Return True if either (ip, email) or ip-wide failures exceed threshold."""
        now = time.monotonic()
        ip_key = f"ip:{ip_address}"
        pair_key = f"pair:{ip_address}:{email.strip().lower()}"
        ip_cap = max(max_attempts * 3, max_attempts)

        with self._lock:
            self._prune(self._attempts[pair_key], window_seconds, now)
            self._prune(self._attempts[ip_key], window_seconds, now)
            return (
                len(self._attempts[pair_key]) >= max_attempts
                or len(self._attempts[ip_key]) >= ip_cap
            )

    def record_failure(
        self,
        ip_address: str,
        email: str,
        window_seconds: int,
    ) -> None:
        """Record a failed authentication attempt."""
        now = time.monotonic()
        ip_key = f"ip:{ip_address}"
        pair_key = f"pair:{ip_address}:{email.strip().lower()}"
        with self._lock:
            self._prune(self._attempts[pair_key], window_seconds, now)
            self._prune(self._attempts[ip_key], window_seconds, now)
            self._attempts[pair_key].append(now)
            self._attempts[ip_key].append(now)

    def reset_account(self, ip_address: str, email: str) -> None:
        """Clear failed attempts for (ip, email) after successful login."""
        pair_key = f"pair:{ip_address}:{email.strip().lower()}"
        with self._lock:
            self._attempts.pop(pair_key, None)

    def clear_all(self) -> None:
        """Clear all rate-limit buckets (used by isolated tests)."""
        with self._lock:
            self._attempts.clear()


class EndpointRateLimiter:
    """Thread-safe sliding-window rate limiter keyed by arbitrary caller key."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def is_allowed(self, key: str, *, max_attempts: int, window_seconds: int) -> bool:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= max_attempts:
                return False
            bucket.append(now)
            return True

    def clear_all(self) -> None:
        with self._lock:
            self._hits.clear()


login_rate_limiter = LoginRateLimiter()
wallet_rate_limiter = EndpointRateLimiter()
