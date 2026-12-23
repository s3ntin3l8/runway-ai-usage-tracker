from __future__ import annotations

import math
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable

from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.requests import Request

from app.core.config import settings

# Matches POST /api/v1/auth/session's @limiter.limit("10/minute").
ADMIN_KEY_FAILURE_LIMIT = 10
ADMIN_KEY_FAILURE_WINDOW_SECONDS = 60.0
ADMIN_KEY_FAILURE_MAX_CLIENTS = 4096


def _client_key(request: Request) -> str:
    """Resolve the IP to rate-limit on.

    Behind a reverse proxy, `request.client.host` is the proxy itself, so
    every real client would collapse into a single bucket. When the
    request comes from a trusted proxy IP we walk X-Forwarded-For from the
    right and pick the first entry that is not itself a trusted proxy — so
    behind a proxy that appends rather than replaces (e.g. nginx
    ``$proxy_add_x_forwarded_for``), a client cannot choose a fresh bucket
    per request by prepending forged entries. Untrusted sources can't forge
    their way into a different bucket because we only consult the header for
    source IPs in the configured allowlist.
    """
    direct = get_remote_address(request)
    trusted = settings.trusted_proxy_ips
    if trusted and direct in trusted:
        xff = request.headers.get("X-Forwarded-For")
        if xff:
            for entry in reversed(xff.split(",")):
                candidate = entry.strip()
                if candidate and candidate not in trusted:
                    return candidate
    return direct


class FailedKeyLimiter:
    """Bounded per-client sliding-window limiter for failed X-Admin-Key attempts."""

    def __init__(
        self,
        *,
        limit: int = ADMIN_KEY_FAILURE_LIMIT,
        window_seconds: float = ADMIN_KEY_FAILURE_WINDOW_SECONDS,
        max_clients: int = ADMIN_KEY_FAILURE_MAX_CLIENTS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_clients <= 0:
            raise ValueError("max_clients must be positive")
        self._limit = limit
        self._window_seconds = window_seconds
        self._max_clients = max_clients
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: OrderedDict[str, deque[float]] = OrderedDict()

    def _prune_client(self, key: str, now: float) -> deque[float] | None:
        q = self._entries.get(key)
        if q is None:
            return None
        cutoff = now - self._window_seconds
        while q and q[0] <= cutoff:
            q.popleft()
        if not q:
            self._entries.pop(key, None)
            return None
        return q

    def retry_after_seconds(self, key: str) -> int | None:
        """Return seconds to wait when *key* has reached the failure limit, else None."""
        with self._lock:
            now = self._clock()
            q = self._prune_client(key, now)
            if q is None or len(q) < self._limit:
                return None
            return max(1, math.ceil(q[0] + self._window_seconds - now))

    def record_failure(self, key: str) -> None:
        """Record one failed key attempt for *key*, keeping tracked clients bounded."""
        with self._lock:
            now = self._clock()
            q = self._prune_client(key, now)
            if q is None:
                # Evict expired oldest entries first, then LRU entries if still at cap.
                while len(self._entries) >= self._max_clients:
                    oldest_key = next(iter(self._entries))
                    if self._prune_client(oldest_key, now) is not None:
                        self._entries.popitem(last=False)
                q = deque()
                self._entries[key] = q
            else:
                self._entries.move_to_end(key)
            if len(q) < self._limit:
                q.append(now)

    def reset(self) -> None:
        """Clear all tracked failure windows."""
        with self._lock:
            self._entries.clear()


admin_key_failure_limiter = FailedKeyLimiter()


class _RunwayLimiter(Limiter):
    def reset(self) -> None:
        super().reset()
        admin_key_failure_limiter.reset()


def check_admin_key_rate_limit(request: Request) -> int | None:
    """Return Retry-After seconds if the caller exceeded failed X-Admin-Key attempts."""
    if not limiter.enabled:
        return None
    return admin_key_failure_limiter.retry_after_seconds(_client_key(request))


def record_admin_key_failure(request: Request) -> None:
    """Record a failed X-Admin-Key attempt for the caller's resolved client key."""
    if not limiter.enabled:
        return
    admin_key_failure_limiter.record_failure(_client_key(request))


limiter: Limiter = _RunwayLimiter(key_func=_client_key)
