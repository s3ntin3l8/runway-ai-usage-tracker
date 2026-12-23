"""Unit tests for client-key resolution and bounded failed-key tracking (#1730)."""

from __future__ import annotations

from unittest.mock import MagicMock

from starlette.requests import Request

from app.core.config import settings
from app.core.rate_limit import FailedKeyLimiter, _client_key


def _req(host: str, xff: str | None = None) -> Request:
    req = MagicMock(spec=Request)
    req.client = MagicMock()
    req.client.host = host
    req.headers = {"X-Forwarded-For": xff} if xff is not None else {}
    return req


def test_client_key_ignores_xff_from_untrusted_source(monkeypatch):
    monkeypatch.setattr(settings, "TRUSTED_PROXY_IPS", "10.0.0.5")
    assert _client_key(_req("198.51.100.9", "1.2.3.4, 5.6.7.8")) == "198.51.100.9"


def test_client_key_uses_rightmost_untrusted_xff_from_trusted_proxy(monkeypatch):
    monkeypatch.setattr(settings, "TRUSTED_PROXY_IPS", "10.0.0.5, 10.0.0.6")
    # Spoofed left-most entry must not change the bucket when proxy appends.
    assert _client_key(_req("10.0.0.5", "spoof-a, 203.0.113.10")) == "203.0.113.10"
    assert _client_key(_req("10.0.0.5", "spoof-b, 203.0.113.10, 10.0.0.6")) == "203.0.113.10"


def test_client_key_falls_back_to_direct_when_xff_empty_or_all_trusted(monkeypatch):
    monkeypatch.setattr(settings, "TRUSTED_PROXY_IPS", "10.0.0.5")
    assert _client_key(_req("10.0.0.5", "")) == "10.0.0.5"
    assert _client_key(_req("10.0.0.5", "10.0.0.5")) == "10.0.0.5"


def test_failed_key_limiter_expires_after_window():
    now = [100.0]
    bucket = FailedKeyLimiter(limit=3, window_seconds=60.0, max_clients=10, clock=lambda: now[0])

    for _ in range(3):
        assert bucket.retry_after_seconds("1.2.3.4") is None
        bucket.record_failure("1.2.3.4")

    assert bucket.retry_after_seconds("1.2.3.4") == 60
    now[0] += 60.1
    assert bucket.retry_after_seconds("1.2.3.4") is None


def test_failed_key_limiter_bounds_memory():
    now = [100.0]
    bucket = FailedKeyLimiter(limit=3, window_seconds=60.0, max_clients=5, clock=lambda: now[0])

    for idx in range(25):
        bucket.record_failure(f"192.0.2.{idx}")

    assert len(bucket._entries) == 5
    # Only the most recent 5 clients remain tracked.
    assert set(bucket._entries.keys()) == {f"192.0.2.{idx}" for idx in range(20, 25)}
