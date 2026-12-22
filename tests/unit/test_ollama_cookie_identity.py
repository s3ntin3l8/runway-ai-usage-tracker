"""Ollama cookie and WorkOS identity tests. Moved from test_ollama.py."""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.core.config import settings
from app.services.collectors.ollama import OllamaCollector
from tests.unit._ollama_helpers import (
    FIXTURE_MODELS,
    PROFILE_FIXTURE,
    SETTINGS_FIXTURE,
    _balance_body,
    _make_response,
)


@pytest.mark.asyncio
@pytest.mark.skip(reason="browser-cookie / local fallback moved to sidecar")
async def test_ollama_cookie_header_selection():
    collector = OllamaCollector()

    # Test that it finds __Secure-session if others are missing
    with patch("app.services.collectors.ollama.get_session_cookies") as mock_get:
        mock_get.side_effect = lambda domain, name: ["val"] if name == "__Secure-session" else []
        with patch.object(settings, "OLLAMA_SESSION_TOKEN", ""):
            with patch(
                "app.services.collectors.ollama.credential_provider.get_provider_session_cookie",
                return_value=None,
            ):
                header = collector._get_cookie_header()
                assert header == "__Secure-session=val"
                assert mock_get.call_count > 1  # Should have tried previous names


def test_looks_signed_out_with_login_page():
    """Test that login page HTML is detected as signed out."""
    collector = OllamaCollector()
    login_html = """
    <html><body>
        <h1>Sign in to Ollama</h1>
        <form action="/signin">
            <input type="email" name="email">
            <input type="password" name="password">
        </form>
    </body></html>
    """
    assert collector._looks_signed_out(login_html) is True


def test_looks_signed_out_log_in_heading():
    """Test 'Log in to Ollama' heading detection."""
    collector = OllamaCollector()
    html = """
    <html><body>
        <h1>Log in to Ollama</h1>
        <form action="/login">
            <input type="email">
            <input type="password">
        </form>
    </body></html>
    """
    assert collector._looks_signed_out(html) is True


def test_looks_signed_out_logged_in_returns_false():
    """Test that logged-in HTML returns False."""
    collector = OllamaCollector()
    logged_in_html = """
    <html><body>
        <h2 id="header-email">user@example.com</h2>
        <div>Cloud Usage</div>
        <span>Session usage</span>
    </body></html>
    """
    assert collector._looks_signed_out(logged_in_html) is False


def test_validate_cookie_header():
    """Test cookie header validation."""
    collector = OllamaCollector()

    assert collector._validate_cookie_header("session=abc123") is True
    assert collector._validate_cookie_header("ollama_session=xyz") is True
    assert collector._validate_cookie_header("__Secure-session=token") is True
    assert collector._validate_cookie_header("next-auth.session-token=auth") is True
    assert collector._validate_cookie_header("__Host-ollama_session=value") is True

    assert collector._validate_cookie_header("") is False
    assert collector._validate_cookie_header(None) is False
    assert collector._validate_cookie_header("random=value") is False
    assert collector._validate_cookie_header("foo=bar; baz=qux") is False


WORKOS_SETTINGS_HTML = """
<html>
  <head><title>Usage · Settings</title></head>
  <body>
    <h2 id="header-email" class="text-neutral-800 text-sm truncate">s3ntin3l8@gmail.com</h2>
    <h2 class="text-xl font-medium flex items-center space-x-2">
      <span>Included usage</span>
      <span
        class="text-xs font-normal px-2 py-0.5 rounded-full bg-neutral-100 text-neutral-600 capitalize"
        >free</span
      >
    </h2>
    <div class="relative group" data-usage-meter>
      <div
        class="relative h-3 overflow-hidden rounded-full bg-neutral-200"
        data-usage-track
        aria-label="Free usage 0% used"
      >
        <div class="flex h-full overflow-hidden bg-neutral-950" style="width: 0%; "></div>
      </div>
      <div class="text-xs text-neutral-500 mt-1 local-time" data-time="2026-10-12T06:45:12Z">
        Resets in 2 weeks.
      </div>
    </div>
  </body>
</html>
"""


def test_wrap_cookie_bare_and_named_values():
    """Bare values are sent under both cookie names WorkOS accepts."""
    collector = OllamaCollector()

    assert collector._wrap_cookie("abc123") == "session=abc123; __Secure-session=abc123"
    assert (
        collector._wrap_cookie("b64padded==") == "session=b64padded==; __Secure-session=b64padded=="
    )
    assert collector._wrap_cookie("__Secure-session=abc123") == "__Secure-session=abc123"
    assert collector._wrap_cookie("session=abc123") == "session=abc123"
    assert collector._wrap_cookie("a=1; b=2") == "a=1; b=2"
    # A nameless pair makes it a header, not a bare value — never wrap it
    # (wrapping would produce `session=a=1; flag; …`, which validation accepts).
    assert collector._wrap_cookie("a=1; flag") == "a=1; flag"
    assert collector._validate_cookie_header("a=1; flag") is False


@pytest.mark.asyncio
async def test_get_cookie_header_wraps_bare_db_value():
    """A bare stored cookie (no name) must be wrapped for both names."""
    collector = OllamaCollector()

    with patch(
        "app.services.collectors.ollama.credential_provider.get_provider_session_cookie",
        return_value="  bare-value-123  ",
    ):
        with patch.object(settings, "OLLAMA_SESSION_TOKEN", ""):
            header = await collector._get_cookie_header()

    assert header == "session=bare-value-123; __Secure-session=bare-value-123"
    assert collector.current_input_source == "config"
    assert collector._validate_cookie_header(header) is True


@pytest.mark.asyncio
async def test_get_cookie_header_wraps_env_token():
    collector = OllamaCollector()

    with patch(
        "app.services.collectors.ollama.credential_provider.get_provider_session_cookie",
        return_value=None,
    ):
        with patch.object(settings, "OLLAMA_SESSION_TOKEN", "env-value"):
            header = await collector._get_cookie_header()

    assert header == "session=env-value; __Secure-session=env-value"
    assert collector.current_input_source == "server"


@pytest.mark.asyncio
async def test_get_cookie_header_sidecar_key_fallback():
    """Sidecar rules push `cookie_session`; settings UI stores `session_cookie`."""
    collector = OllamaCollector()

    with patch(
        "app.services.collectors.ollama.credential_provider.get_provider_session_cookie",
        return_value=None,
    ):
        with patch.object(settings, "OLLAMA_SESSION_TOKEN", "env-value"):
            with patch(
                "app.services.collectors.ollama.token_cache.get_with_metadata",
                AsyncMock(
                    return_value=(
                        {"cookie_session": "sidecar-value"},
                        {"source": "sidecar-host"},
                    )
                ),
            ):
                header = await collector._get_cookie_header()

    assert header == "session=sidecar-value; __Secure-session=sidecar-value"
    assert collector.current_input_source == "sidecar"

    with patch(
        "app.services.collectors.ollama.credential_provider.get_provider_session_cookie",
        return_value=None,
    ):
        with patch.object(settings, "OLLAMA_SESSION_TOKEN", ""):
            with patch(
                "app.services.collectors.ollama.token_cache.get_with_metadata",
                AsyncMock(
                    return_value=(
                        {"session_cookie": "ui-value", "cookie_session": "other"},
                        {"source": "config"},
                    )
                ),
            ):
                header = await collector._get_cookie_header()

    assert header == "session=ui-value; __Secure-session=ui-value"


def test_validate_cookie_header_rejects_wrapped_api_key():
    """The API-key guard must see the value, not the `session=` prefix."""
    collector = OllamaCollector()
    api_key = "sk-" + "a" * 24  # pragma: allowlist secret

    assert collector._validate_cookie_header(f"session={api_key}") is False
    assert collector._last_error_reason == "invalid_credential_type"
    assert (
        collector._validate_cookie_header(f"session={api_key}; __Secure-session={api_key}") is False
    )
    assert collector._last_error_reason == "invalid_credential_type"
    assert collector._validate_cookie_header(api_key) is False

    assert collector._validate_cookie_header("session=abc123; __Secure-session=abc123") is True


def test_workos_meter_parsing():
    """WorkOS redesign: aria-label meters, `Included usage` badge, monthly window.

    The reset date is injected relative to today so the horizon bucket stays
    stable (a fixed date would rot into `daily` once it passes).
    """
    collector = OllamaCollector()
    reset_dt = datetime.now(UTC).replace(microsecond=0) + timedelta(days=18)
    html = WORKOS_SETTINGS_HTML.replace(
        "2026-10-12T06:45:12Z", reset_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    )

    cards = collector._parse_html(html)

    assert len(cards) == 1
    card = cards[0]
    assert card["window_type"] == "monthly"
    assert card["used_value"] == 0.0
    assert card["remaining"] == "100.0%"
    assert card["tier"] == "free"
    assert card["reset_at"] == reset_dt.isoformat()
    assert "s3ntin3l8@gmail.com" in card["detail"]
    assert collector._last_error_reason == "unknown"


def test_workos_meter_unknown_label_uses_reset_horizon():
    """No label keyword → window type inferred from the reset horizon."""
    collector = OllamaCollector()
    reset_at = (datetime.now(UTC) + timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    html = WORKOS_SETTINGS_HTML.replace("Free usage 0% used", "Balance 50% used").replace(
        "2026-10-12T06:45:12Z", reset_at
    )

    cards = collector._parse_html(html)

    assert len(cards) == 1
    assert cards[0]["window_type"] == "weekly"
    assert cards[0]["used_value"] == 50.0


def test_workos_duplicate_window_meter_deduped_with_log(caplog):
    """Two meters mapping to the same window type: first wins, drop is logged."""
    collector = OllamaCollector()
    stamp = (datetime.now(UTC) + timedelta(days=18)).strftime("%Y-%m-%dT%H:%M:%SZ")
    html = WORKOS_SETTINGS_HTML.replace("2026-10-12T06:45:12Z", stamp).replace(
        "</body>",
        f"""
    <div data-usage-meter>
      <div data-usage-track aria-label="Balance 50% used"></div>
      <div class="local-time" data-time="{stamp}">Resets later.</div>
    </div>
    </body>""",
    )

    with caplog.at_level("DEBUG", logger="app.services.collectors.ollama"):
        cards = collector._parse_html(html)

    assert len(cards) == 1
    assert cards[0]["window_type"] == "monthly"
    assert cards[0]["used_value"] == 0.0
    assert any("Balance 50% used" in message for message in caplog.messages)


def test_workos_signin_page_detected():
    """The WorkOS sign-in page must not be mistaken for usage data."""
    collector = OllamaCollector()
    signin_html = """
    <html><body>
      <form action="javascript:throw new Error('React form unexpectedly submitted.')">
        <input type="email" name="email">
      </form>
      <a href="/login">Log in</a>
    </body></html>
    """
    assert collector._looks_signed_out(signin_html) is True
    assert collector._looks_signed_out(WORKOS_SETTINGS_HTML) is False

    cards = collector._parse_html(signin_html)
    assert cards == []
    assert collector._last_error_reason == "not_logged_in"


def _html_response(text, status=200):
    resp = _make_response({}, status)
    resp.text = text
    return resp


class TestOllamaCookieIdentity:
    """The usage page has no ``header-email``; the profile page names the account."""

    @staticmethod
    def _routes(*, profile=None, settings=None, balance=None):
        """A transport keyed by URL; ``None`` for a route means the request must not happen."""
        requested: list[str] = []

        async def fake_http(client, method, url, **kwargs):
            requested.append(url)
            routes = {
                OllamaCollector.BALANCE_URL: balance,
                OllamaCollector.PROFILE_URL: profile,
                "https://ollama.com/settings": settings,
            }
            route = routes.get(url)
            assert route is not None, f"unexpected request to {url}"
            if isinstance(route, Exception):
                raise route
            return route

        return fake_http, requested

    @staticmethod
    def _profile():
        return _html_response(PROFILE_FIXTURE.read_text(encoding="utf-8"))

    @staticmethod
    def _settings():
        return _html_response(SETTINGS_FIXTURE.read_text(encoding="utf-8"))

    def test_the_profile_element_yields_the_normalised_email(self):
        html = PROFILE_FIXTURE.read_text(encoding="utf-8")

        assert OllamaCollector()._parse_profile_email(html) == "User@Example.com"

    def test_the_email_input_is_the_fallback(self):
        html = '<input id="email-input" type="email" value="a.b@example.org">'

        assert OllamaCollector()._parse_profile_email(html) == "a.b@example.org"

    @pytest.mark.parametrize(
        "html",
        [
            "",
            "<html><body>Profile</body></html>",
            '<span id="email-content">not an email</span>',
            '<span id="email-content">a@b</span>',
            '<input id="email-input" value="nope">',
        ],
    )
    def test_anything_that_is_not_an_email_is_ignored(self, html):
        assert OllamaCollector()._parse_profile_email(html) is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "profile",
        [
            _make_response({}, 403),
            _make_response({}, 500),
            httpx.TimeoutException("slow"),
            _html_response("<html><h1>Sign in to Ollama</h1></html>"),
            _html_response("<html><body>Profile</body></html>"),
        ],
        ids=["403", "500", "timeout", "signed-out", "no-email"],
    )
    async def test_an_unreadable_profile_leaves_the_identity_unset(self, profile):
        collector = OllamaCollector(account_id="acc_test")
        fake_http, _ = self._routes(profile=profile)

        with patch("app.services.collectors.ollama.http_request_with_retry", new=fake_http):
            await collector._promote_cookie_identity(MagicMock(), "session=abc.def-123")

        assert collector.verified_identity is None

    @pytest.mark.asyncio
    async def test_a_key_and_a_cookie_report_the_cookies_account(self):
        """Entry point: the API path fetches the settings page for the cookie, and now
        also records which account that cookie is signed into."""
        collector = OllamaCollector(account_id="acc_test")
        fake_http, requested = self._routes(
            balance=_make_response(_balance_body(balance=40, allowance=60)),
            settings=self._settings(),
            profile=self._profile(),
        )

        with (
            patch.object(collector, "_get_api_key", new=AsyncMock(return_value="k")),
            patch.object(
                collector, "_get_cookie_header", new=AsyncMock(return_value="session=abc.def-123")
            ),
            patch("app.services.collectors.ollama.http_request_with_retry", new=fake_http),
        ):
            collector.current_input_source = "config"
            cards = await collector._get_ollama_api(MagicMock())

        assert collector.verified_identity == "user@example.com"
        assert cards[0]["free_models"] == FIXTURE_MODELS
        assert cards[0]["input_source"] == "config"
        assert OllamaCollector.PROFILE_URL in requested

    @pytest.mark.asyncio
    async def test_a_failing_profile_does_not_cost_the_card_its_free_models(self):
        collector = OllamaCollector(account_id="acc_test")
        fake_http, _ = self._routes(
            balance=_make_response(_balance_body(balance=40, allowance=60)),
            settings=self._settings(),
            profile=httpx.TimeoutException("slow"),
        )

        with (
            patch.object(collector, "_get_api_key", new=AsyncMock(return_value="k")),
            patch.object(
                collector, "_get_cookie_header", new=AsyncMock(return_value="session=abc.def-123")
            ),
            patch("app.services.collectors.ollama.http_request_with_retry", new=fake_http),
        ):
            cards = await collector._get_ollama_api(MagicMock())

        assert collector.verified_identity is None
        assert cards[0]["free_models"] == FIXTURE_MODELS

    @pytest.mark.asyncio
    async def test_a_cookie_only_account_still_reports_its_identity_through_collect(self):
        """The usage page yields no cards (an error card), but the identity is recorded."""
        collector = OllamaCollector(account_id="acc_test")
        fake_http, _ = self._routes(settings=self._settings(), profile=self._profile())

        with (
            patch.object(collector, "_get_api_key", new=AsyncMock(return_value=None)),
            patch.object(
                collector, "_get_cookie_header", new=AsyncMock(return_value="session=abc.def-123")
            ),
            patch("app.services.collectors.ollama.http_request_with_retry", new=fake_http),
        ):
            cards = await collector.collect(MagicMock())

        assert cards[0]["error_type"] == "missing_config"
        assert collector.verified_identity == "user@example.com"

    @pytest.mark.asyncio
    async def test_no_cookie_never_requests_the_profile(self):
        collector = OllamaCollector(account_id="acc_test")
        fake_http, requested = self._routes(
            balance=_make_response(_balance_body(balance=40, allowance=60))
        )

        with (
            patch.object(collector, "_get_api_key", new=AsyncMock(return_value="k")),
            patch.object(collector, "_get_cookie_header", new=AsyncMock(return_value=None)),
            patch("app.services.collectors.ollama.http_request_with_retry", new=fake_http),
        ):
            await collector._get_ollama_api(MagicMock())

        assert requested == [OllamaCollector.BALANCE_URL]
        assert collector.verified_identity is None

    @pytest.mark.asyncio
    async def test_a_prepaid_only_balance_still_records_the_identity(self):
        """No allowance card, so no settings fetch, but the cookie is still signed in."""
        collector = OllamaCollector(account_id="acc_test")
        fake_http, requested = self._routes(
            balance=_make_response({"purchased": {"balance_usd": 25}}),
            profile=self._profile(),
        )

        with (
            patch.object(collector, "_get_api_key", new=AsyncMock(return_value="k")),
            patch.object(
                collector, "_get_cookie_header", new=AsyncMock(return_value="session=abc.def-123")
            ),
            patch("app.services.collectors.ollama.http_request_with_retry", new=fake_http),
        ):
            cards = await collector._get_ollama_api(MagicMock())

        assert [c["variant"] for c in cards] == ["credits"]
        assert collector.verified_identity == "user@example.com"
        assert requested == [OllamaCollector.BALANCE_URL, OllamaCollector.PROFILE_URL]

    @pytest.mark.asyncio
    async def test_the_legacy_usage_fallback_still_records_the_identity(self):
        """A deployment without /api/balance takes the /api/usage path; the cookie is
        just as signed in there."""
        collector = OllamaCollector(account_id="acc_test")
        fake_http, requested = self._routes(
            balance=MagicMock(status_code=404), profile=self._profile()
        )
        legacy = AsyncMock(return_value=[{"variant": "percent"}])

        with (
            patch.object(collector, "_get_api_key", new=AsyncMock(return_value="k")),
            patch.object(
                collector, "_get_cookie_header", new=AsyncMock(return_value="session=abc.def-123")
            ),
            patch.object(collector, "_get_ollama_usage_legacy", new=legacy),
            patch("app.services.collectors.ollama.http_request_with_retry", new=fake_http),
        ):
            cards = await collector._get_ollama_api(MagicMock())

        assert cards == [{"variant": "percent"}]
        legacy.assert_awaited_once()
        assert collector.verified_identity == "user@example.com"
        assert requested == [OllamaCollector.BALANCE_URL, OllamaCollector.PROFILE_URL]

    @pytest.mark.asyncio
    async def test_a_signed_in_profile_with_an_email_form_and_a_login_link_still_reads(self):
        """``_looks_signed_out`` fires on any email form plus a /login link; the profile
        page has both, so the email element itself decides."""
        html = (
            PROFILE_FIXTURE.read_text(encoding="utf-8")
            + '<form><input type="email" name="email"></form><a href="/login">Log in</a>'
        )
        assert OllamaCollector()._looks_signed_out(html) is True
        collector = OllamaCollector(account_id="acc_test")
        fake_http, _ = self._routes(profile=_html_response(html))

        with patch("app.services.collectors.ollama.http_request_with_retry", new=fake_http):
            await collector._promote_cookie_identity(MagicMock(), "session=abc.def-123")

        assert collector.verified_identity == "user@example.com"

    def test_an_unrelated_attribute_cannot_name_the_account(self):
        collector = OllamaCollector()

        assert (
            collector._parse_profile_email('<input id="email-input" data-value="d@evil.example">')
            is None
        )
        assert (
            collector._parse_profile_email(
                '<input id="email-input" data-value="d@evil.example" value="real@example.org">'
            )
            == "real@example.org"
        )

    @pytest.mark.asyncio
    async def test_the_web_strategy_requests_the_profile_after_the_settings_page(self):
        collector = OllamaCollector(account_id="acc_test")
        fake_http, requested = self._routes(settings=self._settings(), profile=self._profile())

        with (
            patch.object(collector, "_get_api_key", new=AsyncMock(return_value=None)),
            patch.object(
                collector, "_get_cookie_header", new=AsyncMock(return_value="session=abc.def-123")
            ),
            patch("app.services.collectors.ollama.http_request_with_retry", new=fake_http),
        ):
            await collector._get_ollama_web(MagicMock())

        # The settings page shows no figure here, so the dashboard is read before
        # the identity lookup.
        assert requested == [
            "https://ollama.com/settings",
            OllamaCollector.DASHBOARD_URL,
            OllamaCollector.PROFILE_URL,
        ]

    @pytest.mark.asyncio
    async def test_a_hanging_profile_is_cut_off_and_never_costs_more_than_the_bound(self):
        """A slow /settings/profile must not hold the quota collection back for the
        15 s page timeout: the lookup is bounded and leaves the identity unset."""
        collector = OllamaCollector(account_id="acc_test")

        async def hanging_http(client, method, url, **kwargs):
            await asyncio.sleep(30)

        with (
            patch.object(OllamaCollector, "IDENTITY_TIMEOUT_SECONDS", 0.05),
            patch("app.services.collectors.ollama.http_request_with_retry", new=hanging_http),
        ):
            started = asyncio.get_running_loop().time()
            await collector._promote_cookie_identity(MagicMock(), "session=abc.def-123")
            elapsed = asyncio.get_running_loop().time() - started

        assert elapsed < 2
        assert collector.verified_identity is None
