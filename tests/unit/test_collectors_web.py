"""Unit tests for web/interactive quota collectors (ChatGPT, OpenCode)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.services.collectors.chatgpt import ChatGPTCollector
from app.services.collectors.opencode import OpenCodeCollector


class TestChatGPTCollector:
    """Test suite for ChatGPT collector."""

    @pytest.mark.asyncio
    async def test_collect_api_success(self, mock_http_client, mock_chatgpt_usage_response):
        """Test successful ChatGPT API collection."""
        collector = ChatGPTCollector()

        # Mock Usage Info (Unified)
        usage_data = mock_chatgpt_usage_response.copy()
        usage_data["plan_type"] = "plus"

        usage_response = MagicMock(spec=httpx.Response)
        usage_response.status_code = 200
        usage_response.headers = {}
        usage_response.json.return_value = usage_data

        # Only one call needed now
        mock_http_client.request.side_effect = [usage_response]

        with patch(
            "app.services.credentials.provider.CredentialProvider.get_chatgpt_data",
            return_value={"access_token": "test_token"},
        ):
            result = await collector.collect(mock_http_client)

        assert isinstance(result, list)
        assert len(result) == 1
        assert result[0].get("variant") == "Codex"
        assert "PLUS" in str(result[0].get("detail", ""))
        assert "%" in str(result[0].get("remaining", ""))


class TestOpenCodeCollector:
    """Test suite for OpenCode collector (api/web strategies + identity pinning).

    Most of the opencode tests live in
    ``tests/unit/test_opencode_account_id_fix.py``; this module retains
    the base-class enrichment-merge coverage.
    """

    @pytest.mark.asyncio
    async def test_enrich_results_matches_by_service_name(self):
        """Enrichment suffix lands on the matching primary card; orphan is dropped."""
        collector = OpenCodeCollector()

        primary = [
            {
                "service_name": "OpenCode",
                "window_type": "session",
                "detail": "$1.00 used · Web API",
                "remaining": "$11.00",
            },
            {
                "service_name": "OpenCode",
                "window_type": "weekly",
                "detail": "$5.00 used · Web API",
                "remaining": "$25.00",
            },
        ]
        enrichment = [
            {
                "service_name": "OpenCode",
                "window_type": "session",
                "_enrichment_detail": "$1.00 | in:10,000",
            },
            {
                "service_name": "OpenCode",
                "window_type": "weekly",
                "_enrichment_detail": "$5.00 | in:50,000",
            },
            {
                "service_name": "OpenCode",
                "window_type": "monthly",
                "_enrichment_detail": "$8.00 | in:80,000",
            },
        ]

        result = collector._enrich_results(primary, enrichment)

        assert len(result) == 2
        fh = next(c for c in result if c["window_type"] == "session")
        assert "in:10,000" in fh["detail"]
        weekly = next(c for c in result if c["window_type"] == "weekly")
        assert "in:50,000" in weekly["detail"]

    @pytest.mark.asyncio
    async def test_enrich_results_no_primary_returns_empty(self):
        """Enrichment does not promote fallback when primary is empty."""
        collector = OpenCodeCollector()

        enrichment = [
            {
                "service_name": "OpenCode",
                "window_type": "session",
                "_enrichment_detail": "$0.00",
                "token_usage": {"input": 0, "output": 0, "total": 0},
                "msgs": 0,
            },
        ]

        result = collector._enrich_results([], enrichment)
        assert result == []

    @pytest.mark.asyncio
    async def test_enrich_results_error_enrichment_returns_primary(self):
        """Error-shaped or empty enrichment leaves primary untouched."""
        collector = OpenCodeCollector()

        primary = [
            {
                "service_name": "OpenCode",
                "window_type": "session",
                "detail": "$1.00 used",
                "remaining": "$11.00",
            }
        ]

        assert collector._enrich_results(primary, []) == primary
        assert collector._enrich_results(primary, [{"remaining": "ERR"}]) == primary
