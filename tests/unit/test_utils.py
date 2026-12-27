"""Unit tests for app/core/utils.py"""

import base64
import json
import os
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.core.utils import (
    HealthCalculator,
    IdentityExtractor,
    PaceCalculator,
    extract_token_regex,
    http_request_with_retry,
    human_delta,
    safe_write_json,
)

# ─── Helpers ──────────────────────────────────────────────────────────────────


def _make_jwt(payload: dict) -> str:
    """Build a minimal unsigned JWT with the given payload."""
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').rstrip(b"=").decode()
    payload_b64 = base64.urlsafe_b64encode(json.dumps(payload).encode()).rstrip(b"=").decode()
    return f"{header}.{payload_b64}.fakesig"


def _make_mock_response(status_code: int, headers: dict | None = None) -> MagicMock:
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = status_code
    resp.headers = headers or {}
    return resp


# ─── IdentityExtractor ────────────────────────────────────────────────────────

#: A 2026 epoch in milliseconds — the unit every writer of the stored
#: ``expiry_date`` uses today. The reader takes the unit off the magnitude, so
#: a fixture has to name a plausible epoch rather than an arbitrary number.
_MS_EPOCH = 1_792_518_384_753


class TestIdentityExtractorStoredExpiry:
    """The stored ``expiry_date`` is read through the shared expiry rule.

    The writers store an millisecond epoch today, so that is the case that has
    to keep working. A provider that publishes another unit must not be read as
    1970 — that would make the "Expired" badge disagree with what collection
    actually sees.
    """

    def test_a_millisecond_expiry_is_read_as_epoch_seconds(self):
        exp = IdentityExtractor.exp_from_tokens({"expiry_date": "1792518384753"})
        assert exp == pytest.approx(1792518384.753)

    def test_a_second_expiry_is_read_as_epoch_seconds(self):
        exp = IdentityExtractor.exp_from_tokens({"expiry_date": "1792518384"})
        assert exp == pytest.approx(1792518384)

    def test_a_microsecond_expiry_is_read_as_epoch_seconds(self):
        exp = IdentityExtractor.exp_from_tokens({"expiry_date": "1792518384753000"})
        assert exp == pytest.approx(1792518384.753)

    def test_an_unreadable_expiry_is_no_expiry_at_all(self):
        assert IdentityExtractor.exp_from_tokens({"expiry_date": "not-a-number"}) is None

    def test_a_nan_expiry_is_no_expiry_at_all(self):
        assert IdentityExtractor.exp_from_tokens({"expiry_date": "nan"}) is None


class TestIdentityExtractorJwtPayload:
    def test_valid_jwt_returns_payload_dict(self):
        payload = {"sub": "user123", "email": "test@example.com"}
        token = _make_jwt(payload)
        result = IdentityExtractor.extract_jwt_payload(token)
        assert result["sub"] == "user123"
        assert result["email"] == "test@example.com"

    def test_invalid_short_string_returns_empty_dict(self):
        assert IdentityExtractor.extract_jwt_payload("not_a_jwt") == {}

    def test_only_two_parts_returns_empty_dict(self):
        # Two dots => 3 parts is valid, one dot => 2 parts is invalid
        assert IdentityExtractor.extract_jwt_payload("header.") == {}

    def test_handles_missing_padding(self):
        # Build a JWT whose payload has padding stripped — the function should fix it
        payload = {"sub": "abc"}
        token = _make_jwt(payload)  # already strips padding
        result = IdentityExtractor.extract_jwt_payload(token)
        assert result == {"sub": "abc"}

    def test_non_base64_payload_returns_empty_dict(self):
        result = IdentityExtractor.extract_jwt_payload("header.!!!invalid!!!.sig")
        assert result == {}


class TestIdentityExtractorGetEmail:
    def test_returns_email_claim(self):
        token = _make_jwt({"email": "user@example.com", "sub": "123"})
        assert IdentityExtractor.get_email_from_jwt(token) == "user@example.com"

    def test_returns_none_if_no_email_claim(self):
        token = _make_jwt({"sub": "123"})
        assert IdentityExtractor.get_email_from_jwt(token) is None


class TestIdentityExtractorGetClientId:
    def test_returns_azp_claim(self):
        token = _make_jwt({"azp": "my-client-id", "aud": "other-aud"})
        assert IdentityExtractor.get_client_id_from_jwt(token) == "my-client-id"

    def test_falls_back_to_aud_when_no_azp(self):
        token = _make_jwt({"aud": "my-audience"})
        assert IdentityExtractor.get_client_id_from_jwt(token) == "my-audience"

    def test_returns_none_when_neither_azp_nor_aud(self):
        token = _make_jwt({"sub": "user"})
        assert IdentityExtractor.get_client_id_from_jwt(token) is None


class TestIdentityExtractorExtractJwtExp:
    def test_extracts_exp_from_valid_jwt(self):
        exp = 1_780_000_000.0
        assert IdentityExtractor.extract_jwt_exp(_make_jwt({"exp": exp})) == exp

    def test_returns_none_when_exp_missing(self):
        assert IdentityExtractor.extract_jwt_exp(_make_jwt({"sub": "x"})) is None

    def test_returns_none_for_malformed_or_opaque_token(self):
        assert IdentityExtractor.extract_jwt_exp("not.a.jwt.with.extra.parts") is None
        assert IdentityExtractor.extract_jwt_exp("onlyone") is None
        assert IdentityExtractor.extract_jwt_exp("") is None
        assert IdentityExtractor.extract_jwt_exp("sk-ant-api03-abcdefg") is None

    def test_coerces_string_exp_to_float(self):
        assert (
            IdentityExtractor.extract_jwt_exp(_make_jwt({"exp": "1780000000"})) == 1_780_000_000.0
        )


class TestIdentityExtractorExpFromTokens:
    def test_reads_exp_from_oauth_token(self):
        tokens = {"oauth_token": _make_jwt({"exp": 100.0})}
        assert IdentityExtractor.exp_from_tokens(tokens) == 100.0

    def test_prefers_oauth_token_over_id_token(self):
        tokens = {
            "oauth_token": _make_jwt({"exp": 100.0}),
            "id_token": _make_jwt({"exp": 200.0}),
        }
        assert IdentityExtractor.exp_from_tokens(tokens) == 100.0

    def test_cli_access_expiry_precedes_identity_token_expiry(self):
        tokens = {
            "oauth_token": "opaque-oauth",
            "id_token": _make_jwt({"exp": 200.0}),
            "cli_access_token": _make_jwt({"exp": 100.0}),
        }
        assert IdentityExtractor.exp_from_tokens(tokens) == 100.0

    def test_falls_through_to_id_token_when_oauth_is_opaque(self):
        tokens = {"oauth_token": "opaque-no-exp", "id_token": _make_jwt({"exp": 200.0})}
        assert IdentityExtractor.exp_from_tokens(tokens) == 200.0

    def test_returns_none_when_no_field_carries_exp(self):
        assert IdentityExtractor.exp_from_tokens({"api_key": "sk-opaque"}) is None
        assert IdentityExtractor.exp_from_tokens({}) is None

    def test_skips_empty_values(self):
        tokens = {"oauth_token": "", "access_token": _make_jwt({"exp": 50.0})}
        assert IdentityExtractor.exp_from_tokens(tokens) == 50.0

    def test_prefers_expiry_date_ms_over_jwt_exp(self):
        # expiry_date (ms epoch) tracks the access token and outranks a stale
        # id_token exp — Gemini's opaque access token has no JWT exp of its own.
        tokens = {
            "id_token": _make_jwt({"exp": 100.0}),  # seconds
            "expiry_date": str(_MS_EPOCH),
        }
        assert IdentityExtractor.exp_from_tokens(tokens) == pytest.approx(_MS_EPOCH / 1000.0)

    def test_access_token_jwt_outranks_expiry_date(self):
        # The access token is what the collector sends and what the server
        # checks, so its own `exp` wins even when a stored `expiry_date`
        # disagrees with it (issue #474: the badge said expired, collection said
        # fine, and neither was provably right).
        tokens = {
            "xai_access": _make_jwt({"exp": 100.0}),
            "expiry_date": str(_MS_EPOCH),
        }
        assert IdentityExtractor.exp_from_tokens(tokens) == 100.0

    def test_expiry_date_still_wins_for_an_opaque_access_token(self):
        # Google's `ya29.*` carries no JWT exp of its own, so expiry_date —
        # which tracks that access token — is all there is.
        tokens = {"oauth_token": "ya29.a0AfBearerOpaqueValue", "expiry_date": str(_MS_EPOCH)}
        assert IdentityExtractor.exp_from_tokens(tokens) == pytest.approx(_MS_EPOCH / 1000.0)

    def test_expired_access_jwt_beats_a_future_expiry_date(self):
        # The badge must go red when the token collection actually holds is
        # dead, even if expiry_date claims otherwise.
        tokens = {
            "access_token": _make_jwt({"exp": 0.0}),  # already expired
            "expiry_date": str(_MS_EPOCH),  # ms → in the future
        }
        assert IdentityExtractor.exp_from_tokens(tokens) == 0.0

    def test_falls_back_to_jwt_exp_when_expiry_date_unparseable(self):
        tokens = {"id_token": _make_jwt({"exp": 100.0}), "expiry_date": "not-a-number"}
        assert IdentityExtractor.exp_from_tokens(tokens) == 100.0


# ─── PaceCalculator ───────────────────────────────────────────────────────────


class TestPaceCalculatorEstimateLongevity:
    def test_pct_used_zero_returns_stable(self):
        assert PaceCalculator.estimate_longevity(0, None) == "Stable"

    def test_no_reset_at_returns_sustainable(self):
        assert PaceCalculator.estimate_longevity(50, None) == "Sustainable"

    def test_reset_already_passed_returns_pending_reset(self):
        past = datetime.now(UTC) - timedelta(hours=1)
        assert PaceCalculator.estimate_longevity(50, past) == "Pending Reset"

    def test_remaining_pct_zero_returns_exhausted(self):
        future = datetime.now(UTC) + timedelta(hours=1)
        assert PaceCalculator.estimate_longevity(100, future) == "Exhausted"

    def test_remaining_pct_5_returns_fast_burn(self):
        future = datetime.now(UTC) + timedelta(hours=1)
        assert PaceCalculator.estimate_longevity(95, future) == "Fast Burn"

    def test_remaining_pct_20_returns_moderate_burn(self):
        future = datetime.now(UTC) + timedelta(hours=1)
        assert PaceCalculator.estimate_longevity(80, future) == "Moderate Burn"

    def test_remaining_pct_50_returns_sustainable(self):
        future = datetime.now(UTC) + timedelta(hours=1)
        assert PaceCalculator.estimate_longevity(50, future) == "Sustainable"

    def test_reset_at_without_tzinfo_gets_utc_applied(self):
        # naive datetime in future — should be treated as UTC
        future_naive = datetime.now() + timedelta(hours=2)
        # Should not raise and should return a valid pace
        result = PaceCalculator.estimate_longevity(50, future_naive)
        assert result in ("Sustainable", "Moderate Burn", "Fast Burn", "Exhausted", "Pending Reset")


# ─── human_delta ──────────────────────────────────────────────────────────────


class TestHumanDelta:
    def test_none_returns_dash(self):
        assert human_delta(None) == "—"

    def test_past_datetime_returns_just_now(self):
        past = datetime.now(UTC) - timedelta(seconds=10)
        assert human_delta(past) == "Just now"

    def test_less_than_60s_returns_seconds(self):
        future = datetime.now(UTC) + timedelta(seconds=30)
        result = human_delta(future)
        assert result.endswith("s")
        assert "30" in result or int(result.rstrip("s")) <= 30

    def test_less_than_3600s_returns_minutes(self):
        future = datetime.now(UTC) + timedelta(minutes=5, seconds=5)
        result = human_delta(future)
        assert result.endswith("m")
        assert "5" in result

    def test_less_than_86400s_returns_hours_and_minutes(self):
        future = datetime.now(UTC) + timedelta(hours=2, minutes=30)
        result = human_delta(future)
        assert "h" in result and "m" in result
        assert "2h" in result

    def test_more_than_86400s_returns_days_and_hours(self):
        future = datetime.now(UTC) + timedelta(days=1, hours=6)
        result = human_delta(future)
        assert "d" in result and "h" in result
        assert "1d" in result

    def test_datetime_without_tzinfo_is_handled(self):
        naive = datetime.now() + timedelta(hours=1)
        # Should not raise
        result = human_delta(naive)
        assert isinstance(result, str)


# ─── extract_token_regex ──────────────────────────────────────────────────────


class TestExtractTokenRegex:
    def test_finds_token_after_prefix(self):
        detail = "Bearer abc123 · more info"
        result = extract_token_regex(detail, "Bearer")
        assert result == "abc123"

    def test_returns_none_if_prefix_not_found(self):
        detail = "No token here"
        result = extract_token_regex(detail, "Bearer")
        assert result is None

    def test_extracts_token_with_special_prefix(self):
        detail = "sk-ant-api03: abcXYZ info"
        result = extract_token_regex(detail, "sk-ant-api03:")
        assert result == "abcXYZ"


# ─── http_request_with_retry ─────────────────────────────────────────────────


class TestHttpRequestWithRetry:
    @pytest.mark.parametrize("header_form", ["dict", "tuples", "headers"])
    @pytest.mark.parametrize("redirect_status", [302, 307, 308])
    async def test_explicit_cookie_is_not_forwarded_across_origins(
        self, header_form, redirect_status
    ):
        # Exercise the shared helper with real httpx redirect machinery.
        headers = {"cOoKiE": "session=redirect-test"}
        if header_form == "tuples":
            headers = list(headers.items())
        elif header_form == "headers":
            headers = httpx.Headers(headers)
        requests = []

        def handle(request):
            requests.append(request)
            if len(requests) == 1:
                return httpx.Response(
                    redirect_status, headers={"Location": "https://other.example/redirect"}
                )
            if len(requests) == 2:
                return httpx.Response(
                    redirect_status, headers={"Location": "https://original.example/returned"}
                )
            return httpx.Response(200)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            response = await http_request_with_retry(
                client,
                "GET",
                "https://original.example/start",
                headers=headers,
                follow_redirects=True,
            )

        assert response.status_code == 200
        assert [str(request.url) for request in requests] == [
            "https://original.example/start",
            "https://other.example/redirect",
            "https://original.example/returned",
        ]
        assert requests[0].headers["cookie"] == "session=redirect-test"
        assert "cookie" not in requests[1].headers
        assert "cookie" not in requests[2].headers

    @pytest.mark.parametrize("location", ["/settings2", "https://www.origin.test/x"])
    async def test_same_site_redirect_keeps_cookie(self, location):
        requests: list[httpx.Request] = []

        def upstream(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if len(requests) == 1:
                return httpx.Response(302, headers={"Location": location})
            return httpx.Response(200)

        async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
            response = await http_request_with_retry(
                client,
                "GET",
                "https://origin.test/settings",
                headers={"cookie": "session=fixture"},
                follow_redirects=True,
            )
        assert response.status_code == 200
        assert [r.headers.get("cookie") for r in requests] == ["session=fixture"] * 2

    async def test_www_prefix_cannot_extend_the_original_site(self):
        requests: list[httpx.Request] = []

        def upstream(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if len(requests) == 1:
                return httpx.Response(302, headers={"Location": "https://www.origin.test/"})
            if len(requests) == 2:
                return httpx.Response(302, headers={"Location": "https://www.www.origin.test/"})
            return httpx.Response(200)

        async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
            await http_request_with_retry(
                client,
                "GET",
                "https://origin.test/",
                headers={"Cookie": "session=fixture"},
                follow_redirects=True,
            )
        assert [r.headers.get("cookie") for r in requests] == [
            "session=fixture",
            "session=fixture",
            None,
        ]

    async def test_redirect_uses_rotated_cookie_without_unrelated_jar_cookie(self):
        requests: list[httpx.Request] = []

        def upstream(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if len(requests) == 1:
                return httpx.Response(
                    302, headers={"Location": "/next", "Set-Cookie": "session=rotated; Path=/"}
                )
            if len(requests) == 2:
                return httpx.Response(302, headers={"Location": "/last"})
            return httpx.Response(200)

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(upstream), cookies={"unrelated": "jar"}
        ) as client:
            await http_request_with_retry(
                client,
                "GET",
                "https://origin.test/",
                headers={"Cookie": "session=stale; other=kept"},
                follow_redirects=True,
            )
        assert [r.headers.get("cookie") for r in requests] == [
            "session=stale; other=kept",
            "other=kept; session=rotated",
            "other=kept; session=rotated",
        ]

    async def test_redirect_with_invalid_port_drops_cookie(self):
        requests: list[httpx.Request] = []

        def upstream(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if len(requests) == 1:
                return httpx.Response(302, headers={"Location": "https://origin.test:99999/next"})
            return httpx.Response(200)

        async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
            await http_request_with_retry(
                client,
                "GET",
                "https://origin.test/",
                headers={"Cookie": "session=fixture"},
                follow_redirects=True,
            )
        assert requests[0].headers["cookie"] == "session=fixture"
        assert "cookie" not in requests[1].headers

    @pytest.mark.parametrize("location", ["http://origin.test/", "https://origin.test:444/"])
    async def test_scheme_or_port_change_drops_cookie(self, location):
        requests: list[httpx.Request] = []

        def upstream(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if len(requests) == 1:
                return httpx.Response(302, headers={"Location": location})
            return httpx.Response(200)

        async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
            await http_request_with_retry(
                client,
                "GET",
                "https://origin.test/",
                headers={"Cookie": "session=fixture"},
                follow_redirects=True,
            )
        assert requests[0].headers["cookie"] == "session=fixture"
        assert "cookie" not in requests[1].headers

    async def test_redirect_urlsplit_cannot_parse_drops_cookie(self):
        requests: list[httpx.Request] = []

        def upstream(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if len(requests) == 1:
                return httpx.Response(302, headers={"Location": "https://x]"})
            return httpx.Response(200)

        async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
            await http_request_with_retry(
                client,
                "GET",
                "https://origin.test/",
                headers={"Cookie": "session=fixture"},
                follow_redirects=True,
            )
        assert [r.headers.get("cookie") for r in requests] == ["session=fixture", None]

    @pytest.mark.parametrize(
        "location,expected_cookie",
        [
            ("/next", "session=fixture"),
            ("https://other.test/next", None),
        ],
    )
    async def test_post_redirect_retry_preserves_method_and_cookie_policy(
        self, location, expected_cookie
    ):
        requests: list[httpx.Request] = []

        def upstream(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if len(requests) == 1:
                return httpx.Response(307, headers={"Location": location})
            if len(requests) == 2:
                return httpx.Response(429)
            return httpx.Response(200)

        async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
            with patch("asyncio.sleep", new_callable=AsyncMock):
                response = await http_request_with_retry(
                    client,
                    "POST",
                    "https://origin.test/",
                    content=b"payload",
                    headers={"Cookie": "session=fixture"},
                    follow_redirects=True,
                )
        assert response.status_code == 200
        assert [r.method for r in requests] == ["POST"] * 3
        assert [r.content for r in requests] == [b"payload"] * 3
        assert [r.headers.get("cookie") for r in requests] == [
            "session=fixture",
            expected_cookie,
            expected_cookie,
        ]

    async def test_redirect_preserves_httpx_authorization_policy_and_blocks_jar_cookie(self):
        requests: list[httpx.Request] = []

        def upstream(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            if len(requests) == 1:
                return httpx.Response(302, headers={"Location": "/same"})
            if len(requests) == 2:
                return httpx.Response(302, headers={"Location": "https://other.test/"})
            return httpx.Response(200)

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(upstream), cookies={"jar": "fixture"}
        ) as client:
            await http_request_with_retry(
                client,
                "GET",
                "https://origin.test/",
                headers={"Cookie": "session=fixture", "Authorization": "Bearer fixture"},
                follow_redirects=True,
            )
        assert [r.headers.get("authorization") for r in requests] == [
            "Bearer fixture",
            "Bearer fixture",
            None,
        ]
        assert requests[1].headers["cookie"] == "session=fixture"
        assert "cookie" not in requests[2].headers

    async def test_success_on_first_try(self):
        client = MagicMock(spec=httpx.AsyncClient)
        resp = _make_mock_response(200)
        client.request = AsyncMock(return_value=resp)

        result = await http_request_with_retry(client, "GET", "https://example.com")
        assert result.status_code == 200
        assert client.request.call_count == 1

    async def test_429_then_success_retries(self):
        client = MagicMock(spec=httpx.AsyncClient)
        resp_429 = _make_mock_response(429)
        resp_200 = _make_mock_response(200)
        client.request = AsyncMock(side_effect=[resp_429, resp_200])

        with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            result = await http_request_with_retry(
                client, "GET", "https://example.com", max_retries=3, initial_delay=0.1
            )

        assert result.status_code == 200
        assert client.request.call_count == 2
        mock_sleep.assert_called_once()

    async def test_429_with_retry_after_header_uses_that_wait_time(self):
        client = MagicMock(spec=httpx.AsyncClient)
        resp_429 = _make_mock_response(429, headers={"Retry-After": "2"})
        resp_200 = _make_mock_response(200)
        client.request = AsyncMock(side_effect=[resp_429, resp_200])

        with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            await http_request_with_retry(
                client, "GET", "https://example.com", max_retries=3, initial_delay=0.1
            )

        # Wait time should be 2 + 0.5 buffer = 2.5
        mock_sleep.assert_called_once_with(2.5)

    async def test_429_wait_time_over_5s_aborts_immediately(self):
        client = MagicMock(spec=httpx.AsyncClient)
        # Retry-After=10 → wait_time=10.5 > 5.0 → abort
        resp_429 = _make_mock_response(429, headers={"Retry-After": "10"})
        client.request = AsyncMock(return_value=resp_429)

        with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            result = await http_request_with_retry(
                client, "GET", "https://example.com", max_retries=3, initial_delay=0.1
            )

        assert result.status_code == 429
        # Should NOT have slept — aborted before sleeping
        mock_sleep.assert_not_called()
        # Only one request made
        assert client.request.call_count == 1

    async def test_all_attempts_exhausted_returns_last_429(self):
        client = MagicMock(spec=httpx.AsyncClient)
        resp_429 = _make_mock_response(429)
        client.request = AsyncMock(return_value=resp_429)

        with patch("asyncio.sleep", new_callable=AsyncMock):
            result = await http_request_with_retry(
                client, "GET", "https://example.com", max_retries=3, initial_delay=0.1
            )

        assert result.status_code == 429
        assert client.request.call_count == 3

    async def test_429_with_retry_on_429_false_returns_immediately(self):
        client = MagicMock(spec=httpx.AsyncClient)
        resp_429 = _make_mock_response(429)
        client.request = AsyncMock(return_value=resp_429)

        with patch("asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
            result = await http_request_with_retry(
                client, "GET", "https://example.com", retry_on_429=False
            )

        assert result.status_code == 429
        mock_sleep.assert_not_called()
        assert client.request.call_count == 1

    async def test_non_429_exception_on_non_final_attempt_retries(self):
        client = MagicMock(spec=httpx.AsyncClient)
        resp_200 = _make_mock_response(200)
        client.request = AsyncMock(side_effect=[httpx.ConnectError("connection refused"), resp_200])

        with patch("asyncio.sleep", new_callable=AsyncMock):
            result = await http_request_with_retry(
                client, "GET", "https://example.com", max_retries=3, initial_delay=0.1
            )

        assert result.status_code == 200

    async def test_non_429_exception_on_final_attempt_raises(self):
        client = MagicMock(spec=httpx.AsyncClient)
        client.request = AsyncMock(side_effect=httpx.ConnectError("connection refused"))

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with pytest.raises(httpx.ConnectError):
                await http_request_with_retry(
                    client, "GET", "https://example.com", max_retries=2, initial_delay=0.1
                )


# ─── safe_write_json ─────────────────────────────────────────────────────────


class TestSafeWriteJson:
    def test_writes_valid_json_to_path(self, tmp_path):
        data = {"key": "value", "number": 42}
        out_file = str(tmp_path / "subdir" / "output.json")
        safe_write_json(out_file, data)
        assert os.path.exists(out_file)

    def test_file_content_is_valid_json_matching_input(self, tmp_path):
        data = {"hello": "world", "nested": {"a": 1}}
        out_file = str(tmp_path / "output.json")
        safe_write_json(out_file, data)
        with open(out_file) as f:
            loaded = json.load(f)
        assert loaded == data

    def test_handles_write_failure_gracefully(self, tmp_path):
        data = {"key": "value"}
        out_file = str(tmp_path / "output.json")

        with patch("os.replace", side_effect=OSError("disk full")):
            with pytest.raises(OSError):
                safe_write_json(out_file, data)

        # Original file should not exist (we never wrote it successfully)
        # and temp file should be cleaned up
        assert not os.path.exists(out_file)


# ─── HealthCalculator.reconcile_residual_health ──────────────────────────────


class TestReconcileResidualHealth:
    def test_downgrades_residual_critical_when_pct_disagrees(self):
        card = {"health": "critical", "pct_used": 0.0}
        assert HealthCalculator.reconcile_residual_health(card) is True
        assert card["health"] == "good"

    def test_keeps_genuine_critical(self):
        card = {"health": "critical", "pct_used": 96.0}
        assert HealthCalculator.reconcile_residual_health(card) is False
        assert card["health"] == "critical"

    def test_balance_card_without_pct_keeps_health(self):
        card = {"health": "critical"}
        assert HealthCalculator.reconcile_residual_health(card) is False
        assert card["health"] == "critical"

    def test_used_limit_only_card_keeps_health(self):
        # No explicit pct_used → reconcile never derives one from used/limit.
        # The frontend cardStatus critical gate complements this: it skips the
        # override when cardPct is derivable (so residual used/limit-only
        # cards leave the rail) while the DB row keeps health="critical".
        card = {"health": "critical", "used_value": 50.0, "limit_value": 100.0}
        assert HealthCalculator.reconcile_residual_health(card) is False
        assert card["health"] == "critical"

    def test_leaves_good_health_alone(self):
        card = {"health": "good", "pct_used": 10.0}
        assert HealthCalculator.reconcile_residual_health(card) is False
        assert card["health"] == "good"


def test_has_refresh_credential_accepts_mapping_and_type_lists():
    from app.core.utils import has_refresh_credential

    assert has_refresh_credential({"access_token": "a", "refresh_token": "r"})
    assert has_refresh_credential({"xai_access": "a", "xai_refresh": "r"})
    assert has_refresh_credential(["access_token", "xai_refresh"])
    assert not has_refresh_credential({"access_token": "a", "refresh_token": ""})
    assert not has_refresh_credential(["access_token", "api_key"])
    assert not has_refresh_credential(None)
