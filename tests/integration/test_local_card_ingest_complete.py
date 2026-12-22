"""Integration tests: complete-empty snapshots and stale-card pruning on ingest."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

from sqlmodel import select

from app.main import app
from app.models.db import (
    LatestUsage,
    QuotaSnapshot,
    UsageEvent,
)
from tests.fixtures.test_client import TestClient
from tests.integration._local_card_ingest_helpers import (
    TEST_KEY,
    _ingest,
    session_fixture,  # noqa: F401 — fixture
)


def test_empty_completed_providers_heartbeat_skips_latest_usage_write_block(session):
    payload = {
        "provider": "anthropic-sidecar",
        "sidecar_id": "test-host-heartbeat",
        "metrics": [],
        "events": [],
        "completed_providers": [],
    }
    with (
        patch("app.core.config.settings") as mock_settings,
        patch("app.api.endpoints.fleet_ingest.token_cache") as mock_tc,
        patch("app.api.endpoints.fleet_ingest.prune_stale_latest_usage") as prune,
    ):
        mock_settings.INGEST_API_KEY = TEST_KEY
        mock_settings.INGEST_API_KEY_IS_INSECURE_DEFAULT = False
        mock_tc.store = AsyncMock()
        result = _ingest(TestClient(app), payload)

    assert result["metrics_stored"] == 0
    prune.assert_not_called()


def test_complete_empty_provider_snapshot_retires_sidecar_card(session):
    now = datetime.now(UTC)
    session.add(
        QuotaSnapshot(
            provider_id="anthropic",
            account_id="user@example.com",
            window_type="weekly",
            ts=now,
            pct_used=20.0,
        )
    )
    session.add(
        UsageEvent(
            provider_id="anthropic",
            account_id="user@example.com",
            event_id="historical-claude-message",
            ts=now,
            tokens_input=10,
            tokens_output=5,
        )
    )
    session.commit()

    payload = {
        "provider": "anthropic-sidecar",
        "sidecar_id": "test-host-complete",
        "metrics": [
            {
                "provider_id": "anthropic",
                "account_id": "user@example.com",
                "account_label": "user@example.com",
                "service_name": "Claude",
                "window_type": "session",
                "variant": "default",
                "icon": "🤖",
                "remaining": "80",
                "unit": "tokens",
                "health": "good",
                "pace": "Stable",
                "detail": "Test session card",
                "used_value": 20.0,
                "limit_value": 100.0,
                "unit_type": "tokens",
                "data_source": "local",
            }
        ],
        "events": [],
        "completed_providers": ["anthropic"],
    }

    with (
        patch("app.core.config.settings") as mock_settings,
        patch("app.api.endpoints.fleet_ingest.token_cache") as mock_tc,
    ):
        mock_settings.INGEST_API_KEY = TEST_KEY
        mock_settings.INGEST_API_KEY_IS_INSECURE_DEFAULT = False
        mock_tc.store = AsyncMock()
        client = TestClient(app)
        _ingest(client, payload)
        payload["metrics"] = []
        _ingest(client, payload)

    assert (
        session.exec(
            select(LatestUsage).where(
                LatestUsage.provider_id == "anthropic",
                LatestUsage.account_id == "user@example.com",
                LatestUsage.window_type == "session",
            )
        ).all()
        == []
    )
    assert (
        session.exec(
            select(QuotaSnapshot).where(
                QuotaSnapshot.provider_id == "anthropic",
                QuotaSnapshot.account_id == "user@example.com",
                QuotaSnapshot.window_type == "weekly",
                QuotaSnapshot.ts == now,
            )
        ).first()
        is not None
    )
    assert (
        session.exec(
            select(UsageEvent).where(
                UsageEvent.provider_id == "anthropic",
                UsageEvent.account_id == "user@example.com",
                UsageEvent.event_id == "historical-claude-message",
            )
        ).first()
        is not None
    )


def test_ingest_prunes_ghost_model_rows_with_past_reset_at(session):
    """A latest_usage row the sidecar stops reporting AND whose reset_at is in
    the past is pruned on the next push for the same (provider, account).
    Otherwise it lingers as a 'RESETS JUST NOW' ghost on the dashboard.
    """
    import datetime as _dt

    past = (_dt.datetime.now(_dt.UTC) - _dt.timedelta(days=2)).isoformat()
    future = (_dt.datetime.now(_dt.UTC) + _dt.timedelta(hours=4)).isoformat()

    def _card(model_id: str, reset_at: str) -> dict:
        return {
            "provider_id": "antigravity",
            "account_id": "alice@example.com",
            "account_label": "alice@example.com",
            "service_name": model_id or "default",
            "window_type": "session",
            "variant": "default",
            "model_id": model_id,
            "icon": "🛸",
            "remaining": "60.0%",
            "unit": "capacity",
            "reset": "Dynamic",
            "health": "good",
            "pace": "Continuous",
            "detail": "Pro | alice [LSP]",
            "data_source": "lsp",
            "input_source": "sidecar",
            "used_value": 40.0,
            "limit_value": 100.0,
            "pct_used": 40.0,
            "unit_type": "percent",
            "reset_at": reset_at,
        }

    with (
        patch("app.core.config.settings") as mock_settings,
        patch("app.api.endpoints.fleet_ingest.token_cache") as mock_tc,
    ):
        mock_settings.INGEST_API_KEY = TEST_KEY
        mock_settings.INGEST_API_KEY_IS_INSECURE_DEFAULT = False
        mock_tc.store = AsyncMock()
        client = TestClient(app)

        # First push: 3 models. Two will go stale (past reset_at), one stays current.
        _ingest(
            client,
            {
                "provider": "antigravity-sidecar",
                "sidecar_id": "sidecar-a",
                "metrics": [
                    _card("gemini-3-flash", past),
                    _card("gemini-3-5-flash-low", past),
                    _card("gemini-3-1-pro-high", future),
                ],
                "events": [],
            },
        )
        assert (
            len(
                session.exec(
                    select(LatestUsage).where(LatestUsage.provider_id == "antigravity")
                ).all()
            )
            == 3
        )

        # Second push: LSP now only returns the surviving model.
        _ingest(
            client,
            {
                "provider": "antigravity-sidecar",
                "sidecar_id": "sidecar-a",
                "metrics": [_card("gemini-3-1-pro-high", future)],
                "events": [],
            },
        )

    rows = session.exec(select(LatestUsage).where(LatestUsage.provider_id == "antigravity")).all()
    model_ids = {r.model_id for r in rows}
    assert model_ids == {"gemini-3-1-pro-high"}, f"Ghost rows not pruned: {model_ids}"


def test_ingest_does_not_prune_other_provider_rows(session):
    """The prune is scoped per (provider, account) — pushing one provider's
    cards must not delete another provider's rows even if their reset_at
    happens to be in the past."""
    import datetime as _dt

    past = (_dt.datetime.now(_dt.UTC) - _dt.timedelta(days=2)).isoformat()
    future = (_dt.datetime.now(_dt.UTC) + _dt.timedelta(hours=4)).isoformat()

    def _card(provider_id: str, model_id: str, reset_at: str) -> dict:
        return {
            "provider_id": provider_id,
            "account_id": "alice@example.com",
            "account_label": "alice@example.com",
            "service_name": model_id or "default",
            "window_type": "session",
            "variant": "default",
            "model_id": model_id,
            "icon": "🛸",
            "remaining": "60.0%",
            "unit": "capacity",
            "reset": "Dynamic",
            "health": "good",
            "pace": "Continuous",
            "detail": "Pro | alice [LSP]",
            "data_source": "lsp",
            "input_source": "sidecar",
            "used_value": 40.0,
            "limit_value": 100.0,
            "pct_used": 40.0,
            "unit_type": "percent",
            "reset_at": reset_at,
        }

    with (
        patch("app.core.config.settings") as mock_settings,
        patch("app.api.endpoints.fleet_ingest.token_cache") as mock_tc,
    ):
        mock_settings.INGEST_API_KEY = TEST_KEY
        mock_settings.INGEST_API_KEY_IS_INSECURE_DEFAULT = False
        mock_tc.store = AsyncMock()
        client = TestClient(app)

        # Seed a stale openai row for the same account.
        _ingest(
            client,
            {
                "provider": "openai-sidecar",
                "sidecar_id": "sidecar-a",
                "metrics": [_card("openai", "gpt-4", past)],
                "events": [],
            },
        )

        # Push fresh antigravity data — the openai stale row must survive.
        _ingest(
            client,
            {
                "provider": "antigravity-sidecar",
                "sidecar_id": "sidecar-a",
                "metrics": [_card("antigravity", "gemini", future)],
                "events": [],
            },
        )

    openai_rows = session.exec(select(LatestUsage).where(LatestUsage.provider_id == "openai")).all()
    assert len(openai_rows) == 1, "Cross-provider prune leaked"
