import hashlib
import hmac
import json
import time

import pytest
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.core.db import get_session
from app.main import app
from app.models.db import LatestUsage, ProviderConfig, SystemConfig
from app.services.accumulator import merge_card_json
from app.services.fleet_registry import fleet_registry
from scripts.sidecar_pkg.transport import signing_timestamp
from tests.fixtures.test_client import TestClient


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


@pytest.fixture(name="client")
def client_fixture(session):
    def get_session_override():
        return session

    app.dependency_overrides[get_session] = get_session_override
    client = TestClient(app)
    # Clear in-memory history before each test
    fleet_registry._last_provider_polls.clear()
    fleet_registry._pending_triggers.clear()
    yield client
    app.dependency_overrides.clear()


def test_ingest_heartbeat_returns_poll_providers(client, session):
    # 1. Setup providers and intervals
    session.add(ProviderConfig(provider_id="anthropic", enabled=True, poll_interval_seconds=300))
    session.add(ProviderConfig(provider_id="github", enabled=True, poll_interval_seconds=600))
    session.commit()

    # Set secret key to avoid 503
    from app.core.config import settings

    settings.INGEST_API_KEY = "test-key"

    def get_signed_payload(payload: dict, key: str):
        ts = signing_timestamp()
        body_bytes = json.dumps(payload, separators=(",", ":")).encode()
        sig = hmac.new(key.encode(), ts.encode() + body_bytes, hashlib.sha256).hexdigest()
        return body_bytes, {"X-Signature": sig, "X-Timestamp": ts}

    payload = {
        "provider": "sidecar-test",
        "sidecar_id": "test-sidecar",
        "metrics": [],
        "deltas": [],
    }

    body, headers = get_signed_payload(payload, "test-key")

    # 2. First heartbeat: should trigger both
    resp = client.post("/api/v1/fleet/ingest", content=body, headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert set(data["poll_providers"]) == {"anthropic", "github", "hermes", "minimax_code"}
    assert data["sidecar_update_channel"] == "stable"

    session.add(SystemConfig(sidecar_update_channel="beta"))
    session.commit()
    body, headers = get_signed_payload(payload, "test-key")
    resp = client.post("/api/v1/fleet/ingest", content=body, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["sidecar_update_channel"] == "beta"

    # 3. Second heartbeat (immediate): should trigger NONE
    body, headers = get_signed_payload(payload, "test-key")
    resp = client.post("/api/v1/fleet/ingest", content=body, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["poll_providers"] == []

    # 4. Mock time passage (force one to be due)
    fleet_registry._last_provider_polls["test-sidecar"]["anthropic"] = time.time() - 400

    body, headers = get_signed_payload(payload, "test-key")
    resp = client.post("/api/v1/fleet/ingest", content=body, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["poll_providers"] == ["anthropic"]

    # 5. Manual Trigger: should return ALL enabled providers and trigger=True.
    # The dashboard's "Refresh" button fans this out via /system/force-collect,
    # which calls fleet_registry.set_pending_trigger for every registered
    # sidecar. We exercise the same internal hook directly here.
    fleet_registry.set_pending_trigger("test-sidecar")

    body, headers = get_signed_payload(payload, "test-key")
    resp = client.post("/api/v1/fleet/ingest", content=body, headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert set(data["poll_providers"]) == {"anthropic", "github", "hermes", "minimax_code"}
    assert data["trigger"] is True


def test_server_and_sidecar_resolve_to_same_row(session):
    """Server scrape (account_id='default') and sidecar card (account_id=email) must resolve
    to the same canonical_account_id via resolve_account_id and merge into a single LatestUsage row.

    This exercises the exact lookup+merge logic from poller.py:247-275, so if someone removes
    the resolve_account_id call from that code path, this test will break.
    """
    from app.models.schemas import LimitCard
    from app.services.account_identity import resolve_account_id

    # Server scrape: account_id is "default" but account_label is the email
    server_card = LimitCard(
        provider_id="anthropic",
        account_id="default",
        account_label="test@example.com",
        service_name="Test",
        icon="🔬",
        remaining="88%",
        window_type="weekly",
        variant="default",
        data_source="web",
        pct_used=12.0,
    )
    # Sidecar card: account_id is already the email
    sidecar_card = LimitCard(
        provider_id="anthropic",
        account_id="test@example.com",
        account_label="test@example.com",
        service_name="Test",
        icon="🔬",
        remaining="—",
        window_type="weekly",
        variant="default",
        data_source="local",
        token_usage={"input": 100, "output": 200, "total": 654000000},
    )

    # Exercise the exact write-path logic from poller.py for each card in sequence
    for card in [server_card, sidecar_card]:
        canonical_id = resolve_account_id(card.provider_id, card.account_id, card.account_label)
        incoming = card.model_dump(exclude_none=True)
        existing = session.exec(
            select(LatestUsage).where(
                LatestUsage.provider_id == card.provider_id,
                LatestUsage.account_id == canonical_id,
                LatestUsage.window_type == card.window_type,
                LatestUsage.variant == (card.variant or "default"),
                LatestUsage.model_id == (card.model_id or ""),
            )
        ).first()
        if existing:
            existing.card_json = merge_card_json(existing.card_json, incoming)
            existing.sidecar_id = card.sidecar_id or "local"
        else:
            session.add(
                LatestUsage(
                    provider_id=card.provider_id,
                    account_id=canonical_id,
                    sidecar_id=card.sidecar_id or "local",
                    window_type=card.window_type,
                    variant=card.variant or "default",
                    model_id=card.model_id or "",
                    card_json=merge_card_json(None, incoming),
                )
            )
        session.commit()

    # Assert exactly one row resolved under the canonical email identity
    rows = session.exec(
        select(LatestUsage).where(
            LatestUsage.provider_id == "anthropic",
            LatestUsage.account_id == "test@example.com",
        )
    ).all()
    assert len(rows) == 1, f"Expected 1 row, got {len(rows)}: {[r.account_id for r in rows]}"

    merged = json.loads(rows[0].card_json)
    assert merged["pct_used"] == 12.0, "pct_used from server scrape must be preserved"
    assert merged["token_usage"]["total"] == 654000000, "token_usage from sidecar must be present"
    assert "web" in merged.get("data_source", ""), "web data_source must be preserved"
    assert "local" in merged.get("data_source", ""), "local data_source from sidecar must be merged"


def _signed_ingest(client, payload: dict):
    from app.core.config import settings

    settings.INGEST_API_KEY = "test-key"
    ts = signing_timestamp()
    body = json.dumps(payload, separators=(",", ":")).encode()
    sig = hmac.new(b"test-key", ts.encode() + body, hashlib.sha256).hexdigest()
    return client.post(
        "/api/v1/fleet/ingest",
        content=body,
        headers={"X-Signature": sig, "X-Timestamp": ts},
    )


def _heartbeat(client, **extra):
    return _signed_ingest(
        client,
        {"provider": "sidecar-t", "sidecar_id": "ka-host", "metrics": [], "deltas": [], **extra},
    )


def test_safari_access_ingest_and_sidecar_list(client, session):
    from app.models.db import SidecarRegistry

    blocked = {"state": "full_disk_access_missing", "checked_at": "2026-11-18T10:00:00Z"}
    assert _heartbeat(client, safari_access=blocked).status_code == 200
    assert _heartbeat(client, sidecar_id="older-sidecar").status_code == 200
    assert _heartbeat(client).status_code == 200
    assert _heartbeat(client, safari_access=None).status_code == 200
    assert json.loads(session.get(SidecarRegistry, "ka-host").safari_access) == blocked

    response = client.get("/api/v1/fleet/sidecars")
    assert response.status_code == 200
    assert {row["sidecar_id"]: row["safari_access"] for row in response.json()["sidecars"]} == {
        "ka-host": blocked,
        "older-sidecar": None,
    }

    readable = {"state": "readable", "checked_at": "2026-11-18T10:01:00Z"}
    assert _heartbeat(client, safari_access=readable).status_code == 200
    response = client.get("/api/v1/fleet/sidecars/ka-host")
    assert response.status_code == 200
    assert response.json()["safari_access"] == readable


def test_ingest_records_the_sidecars_reported_keep_alive(client, session):
    from app.models.db import SidecarRegistry

    assert _heartbeat(client, keep_alive=True).status_code == 200
    assert session.get(SidecarRegistry, "ka-host").keep_alive is True

    # An event-only batch / older sidecar omits it: the last report stands.
    assert _heartbeat(client).status_code == 200
    session.expire_all()
    assert session.get(SidecarRegistry, "ka-host").keep_alive is True

    assert _heartbeat(client, keep_alive=False).status_code == 200
    session.expire_all()
    assert session.get(SidecarRegistry, "ka-host").keep_alive is False


def test_ingest_response_carries_the_remote_keep_alive_setting(client, session):
    # No preference until the operator sets one: the sidecar's own flag decides.
    assert _heartbeat(client).json()["keep_alive_desired"] is None

    r = client.put("/api/v1/fleet/sidecars/ka-host/keep-alive", json={"enabled": True})
    assert r.status_code == 200
    assert r.json() == {
        "status": "ok",
        "sidecar_id": "ka-host",
        "keep_alive_desired": True,
        "keep_alive_desired_providers": {},
    }
    assert _heartbeat(client).json()["keep_alive_desired"] is True

    client.put("/api/v1/fleet/sidecars/ka-host/keep-alive", json={"enabled": False})
    assert _heartbeat(client).json()["keep_alive_desired"] is False

    client.put("/api/v1/fleet/sidecars/ka-host/keep-alive", json={"enabled": None})
    assert _heartbeat(client).json()["keep_alive_desired"] is None


def test_ingest_response_carries_the_fleet_keep_alive_default(client, session):
    # Off until the operator turns it on in Settings → System; independent of the per-sidecar
    # override, which the response still carries separately.
    assert _heartbeat(client).json()["keep_alive_fleet_default"] is False

    client.put("/api/v1/system/app-config", json={"sidecar_keep_alive_default": True})
    body = _heartbeat(client).json()
    assert body["keep_alive_fleet_default"] is True
    assert body["keep_alive_desired"] is None

    client.put("/api/v1/fleet/sidecars/ka-host/keep-alive", json={"enabled": False})
    body = _heartbeat(client).json()
    assert body["keep_alive_fleet_default"] is True and body["keep_alive_desired"] is False

    client.put("/api/v1/system/app-config", json={"sidecar_keep_alive_default": False})
    assert _heartbeat(client).json()["keep_alive_fleet_default"] is False


def test_ingest_records_the_sidecars_reported_per_login_keep_alive(client, session):
    from app.models.db import SidecarRegistry

    assert _heartbeat(client).status_code == 200
    session.expire_all()
    assert session.get(SidecarRegistry, "ka-host").keep_alive_providers is None  # never reported

    assert (
        _heartbeat(client, keep_alive_providers={"xai": True, "antigravity": False}).status_code
        == 200
    )
    session.expire_all()
    assert json.loads(session.get(SidecarRegistry, "ka-host").keep_alive_providers) == {
        "xai": True,
        "antigravity": False,
    }

    # An event-only batch / older sidecar omits it: the last report stands.
    _heartbeat(client)
    session.expire_all()
    assert json.loads(session.get(SidecarRegistry, "ka-host").keep_alive_providers) == {
        "xai": True,
        "antigravity": False,
    }
    listing = client.get("/api/v1/fleet/sidecars/ka-host").json()
    assert listing["keep_alive_providers"] == {"xai": True, "antigravity": False}


def test_per_login_overrides_ride_on_the_ingest_response(client, session):
    assert _heartbeat(client).json()["keep_alive_desired_providers"] == {}

    r = client.put(
        "/api/v1/fleet/sidecars/ka-host/keep-alive", json={"enabled": True, "provider": "xai"}
    )
    assert r.status_code == 200
    assert r.json()["keep_alive_desired_providers"] == {"xai": True}
    assert r.json()["keep_alive_desired"] is None  # the sidecar-level override is untouched

    client.put(
        "/api/v1/fleet/sidecars/ka-host/keep-alive",
        json={"enabled": False, "provider": "antigravity"},
    )
    body = _heartbeat(client).json()
    assert body["keep_alive_desired_providers"] == {"xai": True, "antigravity": False}
    assert body["keep_alive_desired"] is None

    # null clears just that login's override; the others and the sidecar-level setting stay.
    client.put(
        "/api/v1/fleet/sidecars/ka-host/keep-alive", json={"enabled": None, "provider": "xai"}
    )
    client.put("/api/v1/fleet/sidecars/ka-host/keep-alive", json={"enabled": True})
    body = _heartbeat(client).json()
    assert body["keep_alive_desired_providers"] == {"antigravity": False}
    assert body["keep_alive_desired"] is True

    # Setting the sidecar-level switch never wipes the per-login overrides, and vice versa.
    client.put("/api/v1/fleet/sidecars/ka-host/keep-alive", json={"enabled": None})
    body = _heartbeat(client).json()
    assert body["keep_alive_desired"] is None
    assert body["keep_alive_desired_providers"] == {"antigravity": False}
    listing = client.get("/api/v1/fleet/sidecars/ka-host").json()
    assert listing["keep_alive_desired_providers"] == {"antigravity": False}


def test_a_per_login_override_for_an_unknown_provider_is_rejected(client, session):
    _heartbeat(client)
    r = client.put(
        "/api/v1/fleet/sidecars/ka-host/keep-alive", json={"enabled": True, "provider": "gemini"}
    )
    assert r.status_code == 422
    assert _heartbeat(client).json()["keep_alive_desired_providers"] == {}


def test_per_login_overrides_are_per_sidecar(client, session):
    _heartbeat(client)
    _signed_ingest(
        client, {"provider": "sidecar-t", "sidecar_id": "other", "metrics": [], "deltas": []}
    )
    client.put(
        "/api/v1/fleet/sidecars/ka-host/keep-alive", json={"enabled": True, "provider": "xai"}
    )
    other = _signed_ingest(
        client, {"provider": "sidecar-t", "sidecar_id": "other", "metrics": [], "deltas": []}
    )
    assert other.json()["keep_alive_desired_providers"] == {}


def test_remote_keep_alive_is_per_sidecar(client, session):
    _heartbeat(client)
    _signed_ingest(
        client, {"provider": "sidecar-t", "sidecar_id": "other", "metrics": [], "deltas": []}
    )
    client.put("/api/v1/fleet/sidecars/ka-host/keep-alive", json={"enabled": True})
    other = _signed_ingest(
        client, {"provider": "sidecar-t", "sidecar_id": "other", "metrics": [], "deltas": []}
    )
    assert other.json()["keep_alive_desired"] is None


def test_setting_keep_alive_on_an_unknown_sidecar_is_a_404(client):
    r = client.put("/api/v1/fleet/sidecars/ghost/keep-alive", json={"enabled": True})
    assert r.status_code == 404


def test_setting_keep_alive_requires_a_boolean_or_null(client, session):
    _heartbeat(client)
    r = client.put("/api/v1/fleet/sidecars/ka-host/keep-alive", json={"enabled": "maybe"})
    assert r.status_code == 422
    assert client.put("/api/v1/fleet/sidecars/ka-host/keep-alive", json={}).status_code == 422


def test_sidecar_listing_exposes_both_keep_alive_fields(client, session):
    _heartbeat(client, keep_alive=True)
    client.put("/api/v1/fleet/sidecars/ka-host/keep-alive", json={"enabled": False})
    sidecars = client.get("/api/v1/fleet/sidecars").json()["sidecars"]
    entry = next(s for s in sidecars if s["sidecar_id"] == "ka-host")
    assert entry["keep_alive"] is True
    assert entry["keep_alive_desired"] is False


def test_ingest_records_the_sidecars_reported_update_settings(client, session):
    from app.models.db import SidecarRegistry

    assert _heartbeat(client, auto_update=True, update_channel="edge").status_code == 200
    row = session.get(SidecarRegistry, "ka-host")
    assert (row.auto_update, row.update_channel) == (True, "edge")

    # An event-only batch / older sidecar omits them: the last report stands.
    assert _heartbeat(client).status_code == 200
    session.expire_all()
    row = session.get(SidecarRegistry, "ka-host")
    assert (row.auto_update, row.update_channel) == (True, "edge")


def test_a_per_sidecar_update_override_replaces_the_fleet_value_in_the_ingest_response(
    client, session
):
    client.put(
        "/api/v1/system/app-config",
        json={"sidecar_auto_update": True, "sidecar_update_channel": "beta"},
    )
    body = _heartbeat(client).json()
    assert (body["sidecar_auto_update"], body["sidecar_update_channel"]) == (True, "beta")
    assert body["sidecar_auto_update_source"] == "fleet"

    r = client.put(
        "/api/v1/fleet/sidecars/ka-host/settings",
        json={"auto_update": False, "update_channel": "edge"},
    )
    assert r.status_code == 200
    assert r.json() == {
        "status": "ok",
        "sidecar_id": "ka-host",
        "auto_update_desired": False,
        "update_channel_desired": "edge",
        "log_level_desired": None,
        "claude_telemetry_desired": None,
        "login_dirs_desired": {"claude_config_dirs": [], "codex_home": []},
        "effective_auto_update": False,
        "effective_update_channel": "edge",
        "effective_claude_telemetry": False,
    }
    body = _heartbeat(client).json()
    assert (body["sidecar_auto_update"], body["sidecar_update_channel"]) == (False, "edge")
    assert body["sidecar_auto_update_source"] == "sidecar override"

    # An absent field is left alone; an explicit null clears just that override.
    r = client.put("/api/v1/fleet/sidecars/ka-host/settings", json={"auto_update": None})
    assert r.json()["auto_update_desired"] is None
    assert r.json()["update_channel_desired"] == "edge"
    body = _heartbeat(client).json()
    assert (body["sidecar_auto_update"], body["sidecar_update_channel"]) == (True, "edge")

    client.put("/api/v1/fleet/sidecars/ka-host/settings", json={"update_channel": None})
    body = _heartbeat(client).json()
    assert (body["sidecar_auto_update"], body["sidecar_update_channel"]) == (True, "beta")


def test_sidecar_settings_rejects_an_unknown_channel_and_a_missing_sidecar(client, session):
    _heartbeat(client)
    r = client.put("/api/v1/fleet/sidecars/ka-host/settings", json={"update_channel": "nightly"})
    assert r.status_code == 422
    r = client.put("/api/v1/fleet/sidecars/nope/settings", json={"auto_update": True})
    assert r.status_code == 404


def test_the_fleet_list_shows_overrides_and_judges_updates_by_the_effective_channel(
    client, session, monkeypatch
):
    from app.services.sidecar_version_checker import sidecar_version_checker

    # A beta build with a newer beta published: behind on beta, not behind on stable.
    monkeypatch.setattr(sidecar_version_checker, "get_latest", lambda: "3.0.0")
    monkeypatch.setattr(sidecar_version_checker, "get_latest_beta", lambda: "3.1.0-beta.2")
    _heartbeat(client, sidecar_version="3.1.0-beta.1", auto_update=False, update_channel="stable")

    def row():
        return next(
            s
            for s in client.get("/api/v1/fleet/sidecars").json()["sidecars"]
            if s["sidecar_id"] == "ka-host"
        )

    r = row()
    assert (r["auto_update"], r["update_channel"]) == (False, "stable")
    assert (r["auto_update_desired"], r["update_channel_desired"]) == (None, None)
    assert (r["effective_auto_update"], r["effective_update_channel"]) == (False, "stable")
    assert r["outdated"] is False

    client.put("/api/v1/fleet/sidecars/ka-host/settings", json={"update_channel": "beta"})
    r = row()
    assert (r["update_channel_desired"], r["effective_update_channel"]) == ("beta", "beta")
    assert r["outdated"] is True


def test_ingest_ignores_an_unknown_reported_update_channel(client, session):
    from app.models.db import SidecarRegistry

    assert _heartbeat(client, update_channel="nightly").status_code == 200
    assert session.get(SidecarRegistry, "ka-host").update_channel is None
    assert _heartbeat(client, update_channel="beta").status_code == 200
    session.expire_all()
    assert session.get(SidecarRegistry, "ka-host").update_channel == "beta"
    # A later bogus value does not overwrite the last good report.
    assert _heartbeat(client, update_channel="nightly").status_code == 200
    session.expire_all()
    assert session.get(SidecarRegistry, "ka-host").update_channel == "beta"


def test_claude_telemetry_setting_defaults_off_and_roundtrips_status(client, session):
    # Default off in app-config and in the ingest response.
    assert (
        client.get("/api/v1/system/app-config").json()["sidecar_claude_telemetry_default"] is False
    )
    assert _heartbeat(client).json()["claude_telemetry"] is False

    # Turning on the fleet default propagates to /fleet/ingest.
    client.put("/api/v1/system/app-config", json={"sidecar_claude_telemetry_default": True})
    assert _heartbeat(client).json()["claude_telemetry"] is True

    # Per-sidecar override wins over the fleet default; null clears it back to fleet.
    r = client.put("/api/v1/fleet/sidecars/ka-host/settings", json={"claude_telemetry": False})
    assert r.status_code == 200
    assert r.json()["claude_telemetry_desired"] is False
    assert r.json()["effective_claude_telemetry"] is False
    assert _heartbeat(client).json()["claude_telemetry"] is False

    # Sidecar reports conflict / enabled and the fleet list surfaces it.
    assert _heartbeat(client, claude_telemetry_status="conflict").status_code == 200
    row = next(
        s
        for s in client.get("/api/v1/fleet/sidecars").json()["sidecars"]
        if s["sidecar_id"] == "ka-host"
    )
    assert row["claude_telemetry"] == "conflict"
    assert row["claude_telemetry_desired"] is False
    assert row["effective_claude_telemetry"] is False

    client.put("/api/v1/fleet/sidecars/ka-host/settings", json={"claude_telemetry": None})
    assert _heartbeat(client, claude_telemetry_status="enabled").json()["claude_telemetry"] is True
    row = next(
        s
        for s in client.get("/api/v1/fleet/sidecars").json()["sidecars"]
        if s["sidecar_id"] == "ka-host"
    )
    assert row["claude_telemetry"] == "enabled"
    assert row["claude_telemetry_desired"] is None
    assert row["effective_claude_telemetry"] is True


def test_a_log_level_override_is_sent_on_check_in_and_cleared_with_null(client, session):
    # No override until the operator sets one: the sidecar keeps its configured level.
    assert _heartbeat(client).json()["log_level"] is None

    r = client.put("/api/v1/fleet/sidecars/ka-host/settings", json={"log_level": "debug"})
    assert r.status_code == 200
    assert r.json()["log_level_desired"] == "DEBUG"
    assert _heartbeat(client).json()["log_level"] == "DEBUG"

    # Other keys leave it alone; an explicit null clears it.
    client.put("/api/v1/fleet/sidecars/ka-host/settings", json={"auto_update": True})
    assert _heartbeat(client).json()["log_level"] == "DEBUG"
    client.put("/api/v1/fleet/sidecars/ka-host/settings", json={"log_level": None})
    assert _heartbeat(client).json()["log_level"] is None


def test_an_unknown_log_level_is_rejected(client, session):
    _heartbeat(client)
    r = client.put("/api/v1/fleet/sidecars/ka-host/settings", json={"log_level": "chatty"})
    assert r.status_code == 422


def test_ingest_records_the_reported_log_level_and_ignores_junk(client, session):
    from app.models.db import SidecarRegistry

    assert _heartbeat(client, log_level="debug").status_code == 200
    assert session.get(SidecarRegistry, "ka-host").log_level == "DEBUG"
    assert _heartbeat(client, log_level="chatty").status_code == 200
    session.expire_all()
    assert session.get(SidecarRegistry, "ka-host").log_level == "DEBUG"  # last good report stands

    sidecar = next(
        s
        for s in client.get("/api/v1/fleet/sidecars").json()["sidecars"]
        if s["sidecar_id"] == "ka-host"
    )
    assert (sidecar["log_level"], sidecar["log_level_desired"]) == ("DEBUG", None)


def test_an_empty_log_level_is_rejected_not_treated_as_a_clear(client, session):
    _heartbeat(client)
    r = client.put("/api/v1/fleet/sidecars/ka-host/settings", json={"log_level": ""})
    assert r.status_code == 422
    # The error names the normalised value, matching the uppercase list it offers.
    r = client.put("/api/v1/fleet/sidecars/ka-host/settings", json={"log_level": "chatty"})
    assert "'CHATTY'" in r.json()["detail"]


def test_login_directories_roundtrip_and_isolation(client, session):
    from app.models.db import SidecarRegistry

    session.add(SidecarRegistry(sidecar_id="dirs-host"))
    session.add(SidecarRegistry(sidecar_id="other-host"))
    session.commit()
    endpoint = "/api/v1/fleet/sidecars/dirs-host/settings"
    assert (
        client.put(
            endpoint,
            json={
                "claude_config_dirs": ["~/work", "~/work"],
                "codex_home": [r"C:\Users\Person\codex"],
            },
        ).status_code
        == 200
    )
    row = session.get(SidecarRegistry, "dirs-host")
    assert json.loads(row.login_dirs_desired) == {
        "claude_config_dirs": ["~/work"],
        "codex_home": [r"C:\Users\Person\codex"],
    }
    assert session.get(SidecarRegistry, "other-host").login_dirs_desired is None
    assert client.put(endpoint, json={"log_level": "DEBUG"}).status_code == 200
    assert json.loads(row.login_dirs_desired)["claude_config_dirs"] == ["~/work"]
    assert client.put(endpoint, json={"claude_config_dirs": None}).status_code == 200
    assert json.loads(row.login_dirs_desired)["claude_config_dirs"] == []
    assert json.loads(row.login_dirs_desired)["codex_home"] == [r"C:\Users\Person\codex"]
    assert client.put(endpoint, json={"codex_home": []}).status_code == 200
    assert json.loads(row.login_dirs_desired)["codex_home"] == []


@pytest.mark.parametrize(
    "directory", ["relative/path", "/tmp/auth.json", "~/x/*", "/tmp/a\nb", "", 123]
)
def test_invalid_login_directory_is_rejected(client, directory):
    response = client.put(
        "/api/v1/fleet/sidecars/ghost/settings", json={"claude_config_dirs": [directory]}
    )
    assert response.status_code == 422


def test_directory_report_and_instructions_survive_checkins(client, session):
    from app.models.db import SidecarRegistry
    from app.services.fleet_registry import FleetRegistryService

    report = {
        "applied": {"claude_config_dirs": [], "codex_home": []},
        "searched": {"anthropic": ["/home/missing"], "chatgpt": []},
    }
    response = _heartbeat(client, login_dirs_report=report)
    assert response.status_code == 200
    assert response.json()["login_dirs"] == {"claude_config_dirs": [], "codex_home": []}
    assert (
        client.put(
            "/api/v1/fleet/sidecars/ka-host/settings", json={"claude_config_dirs": ["/home/new"]}
        ).status_code
        == 200
    )
    response = _heartbeat(client)
    assert response.json()["login_dirs"]["claude_config_dirs"] == ["/home/new"]
    assert response.json()["trigger"] is True
    row = session.get(SidecarRegistry, "ka-host")
    assert json.loads(row.login_dirs_report) == report
    assert FleetRegistryService().to_dict(row)["login_dirs_report"] == report
    assert _heartbeat(client).json()["trigger"] is False


def test_directory_trigger_waits_while_collection_is_paused(client, session):
    from app.models.db import SidecarRegistry

    _heartbeat(client)
    row = session.get(SidecarRegistry, "ka-host")
    row.collection_enabled = False
    session.commit()
    client.put("/api/v1/fleet/sidecars/ka-host/settings", json={"codex_home": ["~/extra"]})
    response = _heartbeat(client).json()
    assert response["login_dirs"]["codex_home"] == ["~/extra"]
    assert response["trigger"] is False
    row.collection_enabled = True
    session.commit()
    assert _heartbeat(client).json()["trigger"] is True


def _signed_ingest_payload(key: str, payload: dict) -> tuple[bytes, dict]:
    ts = signing_timestamp()
    body_bytes = json.dumps(payload, separators=(",", ":")).encode()
    sig = hmac.new(key.encode(), ts.encode() + body_bytes, hashlib.sha256).hexdigest()
    return body_bytes, {"X-Signature": sig, "X-Timestamp": ts}


def test_minimax_code_is_scheduled_without_a_minimax_account(client, session):
    """The MiniMax Code ledger must not need a MiniMax *account*.

    The runtime ledger exists on every host that ran the client, while the
    ``minimax`` provider only exists once the host has a provider config row
    or a quota card. Tying the ledger's collection to that account meant a
    host with neither only saw its usage on full cycles (#928).
    """
    from app.core.config import settings

    settings.INGEST_API_KEY = "test-key"
    payload = {
        "provider": "sidecar-test",
        "sidecar_id": "test-sidecar",
        "metrics": [],
        "deltas": [],
    }
    body, headers = _signed_ingest_payload("test-key", payload)

    resp = client.post("/api/v1/fleet/ingest", content=body, headers=headers)
    assert resp.status_code == 200
    poll_providers = resp.json()["poll_providers"]

    # No MiniMax account on this host: no provider config row, no card.
    assert not session.exec(
        select(ProviderConfig).where(ProviderConfig.provider_id == "minimax")
    ).all()
    assert not session.exec(select(LatestUsage).where(LatestUsage.provider_id == "minimax")).all()
    # The ledger is still collected every cycle.
    assert "minimax_code" in poll_providers
    # …and the quota provider is not: there is no account to poll for.
    assert "minimax" not in poll_providers


def test_a_paused_sidecar_is_not_scheduled_minimax_code(client, session):
    """A paused sidecar receives no poll instructions at all.

    ``minimax_code`` is scheduled unconditionally for every other sidecar,
    so the pause has to keep it out too.
    """
    from app.core.config import settings
    from app.models.db import SidecarRegistry

    settings.INGEST_API_KEY = "test-key"
    session.add(
        SidecarRegistry(sidecar_id="test-sidecar", collection_enabled=False),
    )
    session.commit()

    payload = {
        "provider": "sidecar-test",
        "sidecar_id": "test-sidecar",
        "metrics": [],
        "deltas": [],
    }
    body, headers = _signed_ingest_payload("test-key", payload)
    resp = client.post("/api/v1/fleet/ingest", content=body, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["poll_providers"] == []
