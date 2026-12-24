"""Unit tests for client-key resolution and bounded failed-key tracking (#1730)."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from starlette.requests import Request

from app.core.config import settings
from app.core.rate_limit import FailedKeyLimiter, _client_key


@pytest.fixture(autouse=True)
def _no_rate_limit_only_proxies(monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_PROXY_IPS", "")


def _req(host: str, *xff: str) -> Request:
    """A request from *host* carrying one X-Forwarded-For line per value."""
    headers = [(b"x-forwarded-for", value.encode()) for value in xff]
    return Request({"type": "http", "client": (host, 40000), "headers": headers})


def test_client_key_ignores_xff_from_untrusted_source(monkeypatch):
    monkeypatch.setattr(settings, "TRUSTED_PROXY_IPS", "10.0.0.5")
    assert _client_key(_req("198.51.100.9", "1.2.3.4, 5.6.7.8")) == "198.51.100.9"


def test_client_key_uses_rightmost_untrusted_xff_from_trusted_proxy(monkeypatch):
    monkeypatch.setattr(settings, "TRUSTED_PROXY_IPS", "10.0.0.5, 10.0.0.6")
    # Spoofed left-most entry must not change the bucket when proxy appends.
    assert _client_key(_req("10.0.0.5", "spoof-a, 203.0.113.10")) == "203.0.113.10"
    assert _client_key(_req("10.0.0.5", "spoof-b, 203.0.113.10, 10.0.0.6")) == "203.0.113.10"


def test_client_key_skips_rate_limit_only_proxies(monkeypatch):
    monkeypatch.setattr(settings, "TRUSTED_PROXY_IPS", "10.0.0.5")
    monkeypatch.setattr(settings, "RATE_LIMIT_PROXY_IPS", "10.0.0.7")
    assert _client_key(_req("10.0.0.7", "spoof, 203.0.113.10")) == "203.0.113.10"
    assert _client_key(_req("10.0.0.5", "spoof, 203.0.113.10, 10.0.0.7")) == "203.0.113.10"


def test_client_key_reads_every_xff_line(monkeypatch):
    # HAProxy appends its entry as a second header line, after the client's own.
    monkeypatch.setattr(settings, "TRUSTED_PROXY_IPS", "10.0.0.5")
    assert _client_key(_req("10.0.0.5", "spoof", "203.0.113.10")) == "203.0.113.10"


def test_client_key_falls_back_to_direct_when_xff_empty_or_all_trusted(monkeypatch):
    monkeypatch.setattr(settings, "TRUSTED_PROXY_IPS", "10.0.0.5")
    assert _client_key(_req("10.0.0.5", "")) == "10.0.0.5"
    assert _client_key(_req("10.0.0.5", "10.0.0.5")) == "10.0.0.5"


def test_failed_key_limiter_expires_after_window():
    now = [100.0]
    bucket = FailedKeyLimiter(limit=3, window_seconds=60.0, max_clients=10, clock=lambda: now[0])

    for _ in range(3):
        assert bucket.retry_after_seconds("1.2.3.4") is None
        assert bucket.attempt("1.2.3.4", lambda: False) == (False, None)

    assert bucket.retry_after_seconds("1.2.3.4") == 60
    # Locked out: even a correct key is refused, and not evaluated.
    assert bucket.attempt("1.2.3.4", lambda: pytest.fail("evaluated")) == (False, 60)
    now[0] += 60.1
    assert bucket.retry_after_seconds("1.2.3.4") is None


def test_failed_key_limiter_bounds_memory():
    now = [100.0]
    bucket = FailedKeyLimiter(limit=3, window_seconds=60.0, max_clients=5, clock=lambda: now[0])

    for idx in range(25):
        bucket.attempt(f"192.0.2.{idx}", lambda: False)

    assert len(bucket._entries) == 5
    # Only the most recent 5 clients remain tracked.
    assert set(bucket._entries.keys()) == {f"192.0.2.{idx}" for idx in range(20, 25)}


def test_parallel_attempts_never_exceed_the_limit():
    bucket = FailedKeyLimiter(limit=10, window_seconds=60.0, max_clients=5, clock=lambda: 100.0)
    start = threading.Barrier(40)
    evaluated: list[int] = []

    def guess(idx: int) -> tuple[bool, int | None]:
        start.wait(timeout=10)
        return bucket.attempt("1.2.3.4", lambda: bool(evaluated.append(idx)))

    with ThreadPoolExecutor(40) as pool:
        results = list(pool.map(guess, range(40)))

    assert len(evaluated) == 10
    assert results.count((False, None)) == 10
    assert results.count((False, 60)) == 30


def test_parallel_successes_are_never_limited():
    bucket = FailedKeyLimiter(limit=1, window_seconds=60.0, max_clients=5, clock=lambda: 100.0)
    with ThreadPoolExecutor(20) as pool:
        results = list(pool.map(lambda _: bucket.attempt("1.2.3.4", lambda: True), range(100)))
    assert results == [(True, None)] * 100
