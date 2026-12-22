"""Ollama balance collector and settings enrichment. Moved from test_ollama.py."""

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.services.collectors.ollama import OllamaCollector
from tests.unit._ollama_helpers import (
    FIXTURE_MODELS,
    SETTINGS_FIXTURE,
    _balance_body,
    _make_response,
)


class TestOllamaBalanceCollector:
    """`GET /api/balance` — the endpoint that carries the quota."""

    def test_modern_shape_reports_allowance_and_reset(self):
        collector = OllamaCollector(account_id="acc_test")
        cards = collector._build_cards_from_api_balance(_balance_body(balance=2.0, allowance=2.5))
        assert cards[0]["period_from"] == "2026-10-12T06:45:12+00:00"
        assert len(cards) == 1
        card = cards[0]
        assert card["service_name"] == "Ollama Cloud"
        assert card["provider_id"] == "ollama"
        assert card["window_type"] == "monthly"
        assert card["unit_type"] == "currency"
        assert card["currency"] == "USD"
        assert card["used_value"] == pytest.approx(0.5)
        assert card["limit_value"] == pytest.approx(2.5)
        assert card["pct_used"] == pytest.approx(20.0)
        assert card["remaining"] == "80.0%"
        assert card["health"] == "good"
        assert card["reset_at"] == "2026-11-12T06:45:12+00:00"
        assert card["reset"] != "—"
        assert card["detail"].startswith("$0.50 of $2.50 used")
        assert card["data_source"] == OllamaCollector.DATA_SOURCE_API

    def test_full_allowance_reports_nothing_used(self):
        collector = OllamaCollector(account_id="acc_test")
        cards = collector._build_cards_from_api_balance(_balance_body())
        assert len(cards) == 1
        card = cards[0]
        assert card["pct_used"] == pytest.approx(0.0)
        assert card["remaining"] == "100.0%"
        assert card["used_value"] == pytest.approx(0.0)
        assert card["health"] == "good"

    def test_exhausted_allowance_is_critical(self):
        collector = OllamaCollector(account_id="acc_test")
        cards = collector._build_cards_from_api_balance(_balance_body(balance=0.0, allowance=2.5))
        assert len(cards) == 1
        card = cards[0]
        assert card["pct_used"] == pytest.approx(100.0)
        assert card["remaining"] == "0.0%"
        assert card["health"] == "critical"

    def test_purchased_credits_appear_in_detail(self):
        collector = OllamaCollector(account_id="acc_test")
        cards = collector._build_cards_from_api_balance(_balance_body(purchased=25.0))
        assert "+$25.00 usage credits" in cards[0]["detail"]

    def test_legacy_session_and_weekly_cards(self):
        collector = OllamaCollector(account_id="acc_test")
        body = {
            "included": {
                "session": {"remaining_percent": 75, "resets_at": "2026-10-01T07:00:00Z"},
                "weekly": {"remaining_percent": 40, "resets_at": "2026-10-05T00:00:00Z"},
            },
            "purchased": {"balance_usd": 25},
        }
        cards = collector._build_cards_from_api_balance(body)
        assert len(cards) == 2
        session, weekly = cards
        assert session["window_type"] == "session"
        assert session["remaining"] == "75.0%"
        assert session["pct_used"] == pytest.approx(25.0)
        assert session["unit_type"] == "percent"
        assert session["reset_at"] == "2026-10-01T07:00:00+00:00"
        assert weekly["window_type"] == "weekly"
        assert weekly["remaining"] == "40.0%"
        assert weekly["pct_used"] == pytest.approx(60.0)

    def test_purchased_only_account_reports_credits_balance(self):
        collector = OllamaCollector(account_id="acc_test")
        cards = collector._build_cards_from_api_balance({"purchased": {"balance_usd": 25}})
        assert len(cards) == 1
        card = cards[0]
        assert card["remaining"] == "$25.00"
        assert card["unit_type"] == "currency"
        assert card["pct_used"] is None
        assert card["window_type"] == "rolling"

    def test_exhausted_credits_still_report_a_card(self):
        """An account with no credits left is exactly when the card matters."""
        collector = OllamaCollector(account_id="acc_test")
        cards = collector._build_cards_from_api_balance({"purchased": {"balance_usd": 0}})
        assert len(cards) == 1
        assert cards[0]["remaining"] == "$0.00"
        assert cards[0]["health"] == "critical"

    def test_zero_allowance_falls_back_to_purchased_credits(self):
        """No allowance to meter, but purchased credits are still the balance."""
        collector = OllamaCollector(account_id="acc_test")
        cards = collector._build_cards_from_api_balance(
            {"included": {"balance_usd": 0, "allowance_usd": 0}, "purchased": {"balance_usd": 25}}
        )
        assert len(cards) == 1
        assert cards[0]["remaining"] == "$25.00"
        assert cards[0]["variant"] == "credits"

    @pytest.mark.parametrize(
        "body",
        [
            {},  # not a balance payload at all
            {"included": None},  # no purchased block to prove there is no allowance
            {"included": None, "purchased": {"balance_usd": "not-a-number"}},
        ],
    )
    def test_payload_without_evidence_is_malformed_not_no_quota(self, body):
        """Only an explicit purchased block proves there is no included
        allowance. Anything else is unreadable data — reporting it as "no
        quota" would let the snapshot reconciliation retire a working card."""
        collector = OllamaCollector(account_id="acc_test")
        cards = collector._build_cards_from_api_balance(body)
        assert cards == []
        assert collector._no_monthly_cap is False
        assert collector._last_error_reason == "missing_data"

    def test_allowance_card_uses_its_own_pool(self):
        """A distinct variant: the stored percent card (legacy monthly limit)
        would otherwise freeze its quota fields when the unit changes."""
        collector = OllamaCollector(account_id="acc_test")
        cards = collector._build_cards_from_api_balance(_balance_body())
        assert cards[0]["variant"] == "allowance"

    def test_credits_card_uses_its_own_pool(self):
        collector = OllamaCollector(account_id="acc_test")
        cards = collector._build_cards_from_api_balance({"purchased": {"balance_usd": 25}})
        assert cards[0]["variant"] == "credits"

    def test_unreadable_legacy_window_does_not_cost_the_sibling(self):
        """One broken window must not discard the account's other meter."""
        collector = OllamaCollector(account_id="acc_test")
        body = {
            "included": {
                "session": {"remaining_percent": 75, "resets_at": "2026-10-01T07:00:00Z"},
                "weekly": {"remaining_percent": "not-a-number"},
            }
        }
        cards = collector._build_cards_from_api_balance(body)
        assert len(cards) == 1
        assert cards[0]["window_type"] == "session"
        assert cards[0]["remaining"] == "75.0%"

    def test_all_legacy_windows_unreadable_is_malformed(self):
        collector = OllamaCollector(account_id="acc_test")
        body = {"included": {"session": {"remaining_percent": "bad"}}}
        cards = collector._build_cards_from_api_balance(body)
        assert cards == []
        assert collector._last_error_reason == "missing_data"

    @pytest.mark.parametrize(
        "included",
        [
            {"balance_usd": "not-a-number", "allowance_usd": 2.5},
            {"balance_usd": 2.5, "allowance_usd": "not-a-number"},
            {"balance_usd": -1.0, "allowance_usd": 2.5},
            {"balance_usd": 2.5, "allowance_usd": float("nan")},
            {"balance_usd": 2.5},  # allowance missing
            {"unexpected": True},
        ],
    )
    def test_malformed_included_is_a_parse_error(self, included):
        collector = OllamaCollector(account_id="acc_test")
        cards = collector._build_cards_from_api_balance({"included": included})
        assert cards == []
        assert collector._last_error_reason == "missing_data"

    def test_malformed_included_container_is_a_parse_error(self):
        collector = OllamaCollector(account_id="acc_test")
        cards = collector._build_cards_from_api_balance({"included": "nope"})
        assert cards == []
        assert collector._last_error_reason == "missing_data"

    def test_zero_allowance_is_a_successful_empty_result(self):
        collector = OllamaCollector(account_id="acc_test")
        cards = collector._build_cards_from_api_balance(
            {"included": {"balance_usd": 0, "allowance_usd": 0}}
        )
        assert cards == []
        assert collector._no_monthly_cap is True
        assert collector._last_error_reason != "missing_data"

    def test_unparsable_reset_timestamp_is_tolerated(self):
        collector = OllamaCollector(account_id="acc_test")
        cards = collector._build_cards_from_api_balance(_balance_body(until="not-a-date"))
        assert len(cards) == 1
        assert cards[0]["reset_at"] is None
        assert cards[0]["reset"] == "—"


class TestOllamaSettingsEnrichment:
    @staticmethod
    async def _run(settings_response, cookie="session=abc.def-123"):
        """Run _get_ollama_api with a mocked balance + settings transport."""
        collector = OllamaCollector(account_id="acc_test")
        requested: list[str] = []

        async def fake_http(client, method, url, **kwargs):
            requested.append(url)
            if url == OllamaCollector.BALANCE_URL:
                return _make_response(_balance_body(balance=40, allowance=60))
            if isinstance(settings_response, Exception):
                raise settings_response
            return settings_response

        with (
            patch.object(collector, "_get_api_key", new=AsyncMock(return_value="k")),
            patch.object(collector, "_get_cookie_header", new=AsyncMock(return_value=cookie)),
            patch("app.services.collectors.ollama.http_request_with_retry", new=fake_http),
        ):
            collector.current_input_source = "config"
            cards = await collector._get_ollama_api(MagicMock())
        return cards, requested, collector

    @staticmethod
    def _page(text, status=200):
        resp = _make_response({}, status)
        resp.text = text
        return resp

    @pytest.mark.asyncio
    async def test_cookie_adds_free_models_and_keeps_input_source(self):
        cards, requested, collector = await self._run(self._page(SETTINGS_FIXTURE.read_text()))
        assert cards[0]["free_models"] == FIXTURE_MODELS
        assert cards[0]["tier"] == "pro"
        assert cards[0]["input_source"] == "config"
        # The identity lookup is side information: it follows the data requests.
        assert requested == [
            OllamaCollector.BALANCE_URL,
            collector.target_url,
            OllamaCollector.PROFILE_URL,
        ]

    @pytest.mark.asyncio
    async def test_plan_badge_wins_over_allowance_tier(self):
        html = (
            '<span>Included usage</span> <span class="capitalize">max</span>'
            + SETTINGS_FIXTURE.read_text()
        )
        cards, _, _ = await self._run(self._page(html))
        assert cards[0]["tier"] == "max"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "response",
        [
            403,
            500,
            "signed-out",
            httpx.ConnectError("boom"),
        ],
    )
    async def test_failed_settings_fetch_leaves_card_unchanged(self, response):
        if response == 403 or response == 500:
            response = self._page("", response)
        elif response == "signed-out":
            response = self._page("<html><h1>Sign in</h1></html>")
        cards, _, _ = await self._run(response)
        assert len(cards) == 1
        assert cards[0]["tier"] == "pro"
        assert cards[0].get("free_models") is None

    @pytest.mark.asyncio
    async def test_no_cookie_never_requests_settings(self):
        cards, requested, _ = await self._run(self._page("x"), cookie=None)
        assert requested == [OllamaCollector.BALANCE_URL]
        assert cards[0]["tier"] == "pro"
