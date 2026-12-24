"""Console-cookie replay tests. Moved from test_pending_identity_verification.py."""

from __future__ import annotations

import asyncio
import json
import sqlite3

import httpx
import pytest
from sqlalchemy import event
from sqlmodel import Session, select

from app.models.db import CredentialSource, PendingCredentialTag
from app.services.collector_manager import CollectorManager
from app.services.credential_tags import CredentialTagRepo
from tests.integration._pending_identity_helpers import (
    _verify,
    world_fixture,  # noqa: F401 — fixture
)


def _console_cookie_replay_setup(world, monkeypatch) -> dict:
    """Shared enrolled-macOS-device harness for Console cookie rotation replays."""
    from cryptography.fernet import Fernet

    from app.core import config, db
    from app.core.db import get_session
    from app.core.encryption import EncryptionService
    from app.main import app
    from app.models.db import SidecarDevice, SidecarSourceContribution
    from app.services import sidecar_devices, source_controls
    from app.services.credential_sources import pending_cache_slot, sidecar_source_id
    from scripts.sidecar_pkg.source_catalog import catalog
    from scripts.sidecar_pkg.source_protocol import signed_headers
    from scripts.sidecar_pkg.transport import signing_timestamp
    from tests.fixtures.test_client import TestClient

    engine, cache = world
    encryption = EncryptionService(Fernet.generate_key().decode())
    monkeypatch.setattr("app.services.token_cache.token_cache", cache)
    monkeypatch.setattr("app.api.endpoints.fleet_ingest.token_cache", cache)
    monkeypatch.setattr("app.api.endpoints.fleet_credentials.token_cache", cache)
    monkeypatch.setattr(sidecar_devices, "encryption_service", encryption)
    monkeypatch.setattr(source_controls, "encryption_service", encryption)
    monkeypatch.setattr(config.settings, "INGEST_API_KEY", "synthetic-shared")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(source_controls, "_ENABLED", True)

    org_x = "11111111-1111-4111-8111-111111111111"
    origin_1 = "cookie:anthropic_console/Chrome/Default/Cookies#b73300000001"
    origin_2 = "cookie:anthropic_console/Chrome/Default/Cookies#489f00000002"

    with Session(engine) as session:
        device, secret = sidecar_devices.enroll(session, "macbook")
        dev = session.get(SidecarDevice, device.device_id)
        assert dev is not None
        dev.platform = "Darwin"
        session.add(dev)
        session.commit()
        device_id = device.device_id
    sidecar_id = sidecar_devices.registry_id(device_id)
    source_id_1 = sidecar_source_id(sidecar_id, origin_1)
    source_id_2 = sidecar_source_id(sidecar_id, origin_2)

    local = {
        "api_url": "https://runway.example",
        "device_api_url": "https://runway.example",
        "api_key": "synthetic-shared",  # pragma: allowlist secret
        "device_id": device_id,
        "device_key": secret,
    }
    descriptor = catalog()["anthropic_console.chrome"]
    proof = {"source_id": descriptor.id, "revision": descriptor.revision, "generation": 1}

    def post(client: TestClient, path: str, purpose: str, body_obj: dict):
        body = json.dumps(body_obj).encode()
        headers = signed_headers(
            local, local["api_url"] + path, local["api_key"], signing_timestamp(), purpose, body
        )
        return client.post(path, content=body, headers=headers)

    def sync_chrome_source(client: TestClient) -> None:
        sync_resp = post(
            client,
            "/api/v1/fleet/source-sync",
            "source-sync",
            {
                "sources": [
                    {
                        "source_id": descriptor.id,
                        "provider_id": descriptor.provider,
                        "label": descriptor.label,
                        "revision": descriptor.revision,
                        "generation": 1,
                        "read": True,
                        "state": "Limited",
                    }
                ]
            },
        )
        assert sync_resp.status_code == 200, sync_resp.text

    def assert_source_and_payload(source_id: str, expected_account: str | None = None) -> None:
        with Session(engine) as session:
            rows = session.exec(
                select(CredentialSource).where(
                    CredentialSource.provider_id == "anthropic_console",
                    CredentialSource.source_id == source_id,
                )
            ).all()
            assert rows, f"missing CredentialSource for {source_id}"
            if expected_account is not None:
                assert any(r.account_id == expected_account for r in rows), (
                    f"expected {expected_account} in {[r.account_id for r in rows]}"
                )
            contrib = session.exec(
                select(SidecarSourceContribution).where(
                    SidecarSourceContribution.device_id == device_id,
                    SidecarSourceContribution.provider_id == "anthropic_console",
                    SidecarSourceContribution.credential_source_id == source_id,
                )
            ).one()
            assert contrib.payload_encrypted is not None, f"NULL payload for {source_id}"

    def assert_console_source_count(expected: int) -> None:
        with Session(engine) as session:
            count = len(
                session.exec(
                    select(CredentialSource).where(
                        CredentialSource.provider_id == "anthropic_console"
                    )
                ).all()
            )
            assert count == expected, f"expected {expected} anthropic_console rows, got {count}"

    def assert_no_pending_slot(source_id: str) -> None:
        slot = pending_cache_slot("anthropic_console", source_id)
        with Session(engine) as session:
            pending_row = session.exec(
                select(CredentialSource).where(
                    CredentialSource.provider_id == "anthropic_console",
                    CredentialSource.source_id == source_id,
                    CredentialSource.account_id == slot,
                )
            ).first()
            assert pending_row is None, f"pending-slot row {slot} still exists for {source_id}"

    def console_upstream(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/organizations":
            return httpx.Response(
                200,
                json=[{"uuid": org_x, "name": "Org X", "capabilities": ["api"]}],
            )
        if request.url.path == f"/api/organizations/{org_x}/prepaid/credits":
            return httpx.Response(200, json={"amount": 1234, "currency": "USD"})
        return httpx.Response(404)

    def override_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    return {
        "org_x": org_x,
        "origin_1": origin_1,
        "origin_2": origin_2,
        "device_id": device_id,
        "sidecar_id": sidecar_id,
        "source_id_1": source_id_1,
        "source_id_2": source_id_2,
        "local": local,
        "proof": proof,
        "post": post,
        "sync_chrome_source": sync_chrome_source,
        "assert_source_and_payload": assert_source_and_payload,
        "assert_console_source_count": assert_console_source_count,
        "assert_no_pending_slot": assert_no_pending_slot,
        "console_upstream": console_upstream,
        "cleanup": lambda: app.dependency_overrides.pop(get_session, None),
    }


@pytest.mark.asyncio
async def test_console_cookie_fingerprint_rotation_preserves_source_and_contribution(
    world, monkeypatch
):
    """Replay (#1342): Console cookie rotates to a new fingerprint on an enrolled device.

    Exercises promotion (including the ``existing_target`` branch that calls
    ``session.delete(source)``), concurrent + sequential sidecar ingest, and
    ``reconcile_token_cache_from_durable_tags``, asserting after every step
    that both the pre-rotation and rotated ``CredentialSource`` rows and their
    non-NULL ``SidecarSourceContribution`` payloads survive.

    Per-path negative result (#1342):
    - Promotion (``_commit_source_identity``): ``existing_target`` deletes only the
      pending-slot duplicate while the ``org_x`` row survives with the same
      ``(provider_id, source_id)``, so ``_retire_removed_origins`` keeps
      ``payload_encrypted`` non-NULL.
    - Ingest (``_can_reconcile_row`` / phantom handling): ``_can_reconcile_row``
      special-cases ``anthropic`` only, but pending-slot rows are phantom accounts
      and are moved/deleted only when ``target_exists`` is True; ``touch_source``
      always leaves a surviving row for ``source_id_2`` and never touches ``source_id_1``.
    - Durable-tag reconciliation (``reconcile_token_cache_from_durable_tags``):
      moves ``source.account_id`` or deletes only the duplicate pending row while
      ``existing_target`` survives.
    - Note: ``_retire_missing_claude_sources`` (manifest endpoint, exercised in
      ``test_console_cookie_manifest_retires_missing_same_store_fingerprint``)
      is the path that deletes a missing same-store fingerprint (``origin_1``)
      and NULLs its contribution payload when a manifest reports ``origin_2``
      under ``completed_providers`` (while keeping ``origin_2`` and its
      contribution intact).
    """
    env = _console_cookie_replay_setup(world, monkeypatch)
    engine, cache = world
    org_x = env["org_x"]
    origin_1, origin_2 = env["origin_1"], env["origin_2"]
    device_id, sidecar_id = env["device_id"], env["sidecar_id"]
    source_id_1, source_id_2 = env["source_id_1"], env["source_id_2"]
    local, proof = env["local"], env["proof"]
    post = env["post"]
    console_upstream = env["console_upstream"]
    assert_source_and_payload = env["assert_source_and_payload"]
    assert_console_source_count = env["assert_console_source_count"]
    assert_no_pending_slot = env["assert_no_pending_slot"]

    from app.main import app
    from app.models.db import SidecarSourceContribution
    from app.services.credential_sources import pending_cache_slot
    from scripts.sidecar_pkg.source_protocol import signed_headers
    from scripts.sidecar_pkg.transport import signing_timestamp
    from tests.fixtures.test_client import TestClient

    try:
        client = TestClient(app)
        env["sync_chrome_source"](client)

        # 1. Initial verified Console cookie on org X
        resp1 = post(
            client,
            "/api/v1/fleet/ingest",
            "ingest",
            {
                "provider": "sidecar",
                "sidecar_id": sidecar_id,
                "metrics": [
                    {
                        "provider_id": "anthropic_console",
                        "service_name": "Claude Console",
                        "remaining": "Token",
                        "unit": "cookie",
                        "metadata": {
                            "credential_origin": origin_1,
                            "session_cookie": "sk-ant-sid01-console-old",  # pragma: allowlist secret
                            "identity_pending": True,
                            "keychain_consent": proof,
                        },
                    }
                ],
            },
        )
        assert resp1.status_code == 200, resp1.text
        assert_source_and_payload(source_id_1, pending_cache_slot("anthropic_console", source_id_1))
        assert_console_source_count(1)

        cards1 = await _verify("anthropic_console", console_upstream)
        assert cards1
        assert_no_pending_slot(source_id_1)
        assert_source_and_payload(source_id_1, org_x)
        assert_console_source_count(1)

        # 2. Fingerprint rotates to origin_2 (new source_id_2)
        resp2 = post(
            client,
            "/api/v1/fleet/ingest",
            "ingest",
            {
                "provider": "sidecar",
                "sidecar_id": sidecar_id,
                "metrics": [
                    {
                        "provider_id": "anthropic_console",
                        "service_name": "Claude Console",
                        "remaining": "Token",
                        "unit": "cookie",
                        "metadata": {
                            "credential_origin": origin_2,
                            "session_cookie": "sk-ant-sid01-console-new",  # pragma: allowlist secret
                            "identity_pending": True,
                            "keychain_consent": proof,
                        },
                    }
                ],
            },
        )
        assert resp2.status_code == 200, resp2.text
        assert_source_and_payload(source_id_1, org_x)
        assert_source_and_payload(source_id_2, pending_cache_slot("anthropic_console", source_id_2))
        assert_console_source_count(2)

        # 3. Seed an existing target CredentialSource row on org X for source_id_2
        # so promotion hits the ``existing_target`` branch (``session.delete(source)``),
        # and run promotion concurrently with an ingest from the same sidecar.
        with Session(engine) as session:
            session.add(
                CredentialSource(
                    provider_id="anthropic_console",
                    account_id=org_x,
                    source_id=source_id_2,
                    source_type="cookie",
                    source_label=sidecar_id,
                    credential_origin=origin_2,
                    sidecar_id=sidecar_id,
                )
            )
            session.commit()

        concurrent_ingest_body = {
            "provider": "sidecar",
            "sidecar_id": sidecar_id,
            "metrics": [
                {
                    "provider_id": "anthropic_console",
                    "service_name": "Claude Console",
                    "remaining": "Token",
                    "unit": "cookie",
                    "account_id": None,
                    "metadata": {
                        "credential_origin": origin_2,
                        "session_cookie": "sk-ant-sid01-console-new",  # pragma: allowlist secret
                        "identity_pending": True,
                        "keychain_consent": proof,
                    },
                }
            ],
        }

        async def async_post(path: str, purpose: str, body_obj: dict) -> httpx.Response:
            body = json.dumps(body_obj).encode()
            headers = signed_headers(
                local, local["api_url"] + path, local["api_key"], signing_timestamp(), purpose, body
            )
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://testserver",
            ) as async_client:
                return await async_client.post(path, content=body, headers=headers)

        async def ingest_while_promoting() -> httpx.Response:
            # The race under test is an ingest arriving while the verifier promotes. Ingest now
            # runs its database work in threads, so who reaches the identity lock first is no
            # longer fixed by the event loop; start the ingest once the verifier holds it (or
            # after a second, if this verification never promotes).
            from app.services.identity_lock import identity_lock

            for _ in range(100):
                if identity_lock().locked():
                    break
                await asyncio.sleep(0.01)
            return await async_post("/api/v1/fleet/ingest", "ingest", concurrent_ingest_body)

        cards2, concurrent_resp = await asyncio.gather(
            _verify("anthropic_console", console_upstream),
            ingest_while_promoting(),
        )
        assert cards2
        assert concurrent_resp.status_code == 200, concurrent_resp.text
        assert_no_pending_slot(source_id_2)
        assert_source_and_payload(source_id_1, org_x)
        assert_source_and_payload(source_id_2, org_x)
        assert_console_source_count(2)
        with Session(engine) as session:
            tag = CredentialTagRepo.get(
                session,
                provider_id="anthropic_console",
                credential_origin=origin_2,
                sidecar_id=sidecar_id,
            )
            assert tag is not None
            assert tag.account_id == org_x
            assert tag.set_by == "identity_verification"
            pending_tag = session.exec(
                select(PendingCredentialTag).where(
                    PendingCredentialTag.sidecar_id == sidecar_id,
                    PendingCredentialTag.provider_id == "anthropic_console",
                    PendingCredentialTag.credential_origin == origin_2,
                )
            ).first()
            assert pending_tag is None
        assert await cache.get_pending_sources("anthropic_console") == []
        promoted_candidates = await cache.get_source_candidates("anthropic_console", org_x)
        assert any(
            c["source_id"] == source_id_2 and c.get("identity_pending") is False
            for c in promoted_candidates
        )

        # 4. Subsequent ingest from the same sidecar (with stale pending flag, then resolved)
        for pending_flag in (True, False):
            resp3 = post(
                client,
                "/api/v1/fleet/ingest",
                "ingest",
                {
                    "provider": "sidecar",
                    "sidecar_id": sidecar_id,
                    "metrics": [
                        {
                            "provider_id": "anthropic_console",
                            "service_name": "Claude Console",
                            "remaining": "Token",
                            "unit": "cookie",
                            "account_id": None if pending_flag else org_x,
                            "metadata": {
                                "credential_origin": origin_2,
                                "session_cookie": "sk-ant-sid01-console-new",  # pragma: allowlist secret
                                "identity_pending": pending_flag,
                                "keychain_consent": proof,
                            },
                        }
                    ],
                },
            )
            assert resp3.status_code == 200, resp3.text
            assert_source_and_payload(source_id_1, org_x)
            assert_source_and_payload(source_id_2, org_x)
            assert_console_source_count(2)
        with Session(engine) as session:
            contrib_2 = session.exec(
                select(SidecarSourceContribution).where(
                    SidecarSourceContribution.device_id == device_id,
                    SidecarSourceContribution.provider_id == "anthropic_console",
                    SidecarSourceContribution.credential_source_id == source_id_2,
                )
            ).one()
            assert contrib_2.account_id == org_x

        # 5. Durable-tag reconciliation
        await CollectorManager().reconcile_token_cache_from_durable_tags(
            provider_id="anthropic_console"
        )
        assert_source_and_payload(source_id_1, org_x)
        assert_source_and_payload(source_id_2, org_x)
        assert_console_source_count(2)
    finally:
        env["cleanup"]()


@pytest.mark.asyncio
async def test_console_cookie_manifest_retires_missing_same_store_fingerprint(world, monkeypatch):
    """Replay (#1342): manifest retirement deletes the replaced fingerprint and NULLs its payload.

    When ``POST /api/v1/fleet/credentials/manifest`` reports ``origin_2`` under
    ``completed_providers=["anthropic_console"]`` without ``origin_1``,
    ``_retire_missing_claude_sources`` deletes the pre-rotation ``origin_1``
    ``CredentialSource`` row and ``source_controls`` NULLs its contribution's
    ``payload_encrypted``, while ``origin_2`` and its contribution survive.
    """
    from app.main import app
    from app.models.db import SidecarSourceContribution
    from tests.fixtures.test_client import TestClient

    env = _console_cookie_replay_setup(world, monkeypatch)
    engine, _cache = world
    org_x = env["org_x"]
    origin_1, origin_2 = env["origin_1"], env["origin_2"]
    device_id, sidecar_id = env["device_id"], env["sidecar_id"]
    source_id_1, source_id_2 = env["source_id_1"], env["source_id_2"]
    proof = env["proof"]
    post = env["post"]
    console_upstream = env["console_upstream"]
    assert_source_and_payload = env["assert_source_and_payload"]
    assert_console_source_count = env["assert_console_source_count"]

    try:
        client = TestClient(app)
        env["sync_chrome_source"](client)

        for origin, sid, cookie_val in (
            (origin_1, source_id_1, "sk-ant-sid01-console-old"),  # pragma: allowlist secret
            (origin_2, source_id_2, "sk-ant-sid01-console-new"),  # pragma: allowlist secret
        ):
            ingest_resp = post(
                client,
                "/api/v1/fleet/ingest",
                "ingest",
                {
                    "provider": "sidecar",
                    "sidecar_id": sidecar_id,
                    "metrics": [
                        {
                            "provider_id": "anthropic_console",
                            "service_name": "Claude Console",
                            "remaining": "Token",
                            "unit": "cookie",
                            "metadata": {
                                "credential_origin": origin,
                                "session_cookie": cookie_val,
                                "identity_pending": True,
                                "keychain_consent": proof,
                            },
                        }
                    ],
                },
            )
            assert ingest_resp.status_code == 200, ingest_resp.text
            cards = await _verify("anthropic_console", console_upstream)
            assert cards
            assert_source_and_payload(sid, org_x)

        assert_console_source_count(2)

        manifest_resp = post(
            client,
            "/api/v1/fleet/credentials/manifest",
            "manifest",
            {
                "sidecar_id": sidecar_id,
                "completed_providers": ["anthropic_console"],
                "entries": [
                    {
                        "provider_id": "anthropic_console",
                        "credential_origin": origin_2,
                        "keychain_consent": proof,
                    }
                ],
            },
        )
        assert manifest_resp.status_code == 200, manifest_resp.text

        with Session(engine) as session:
            retired_rows = session.exec(
                select(CredentialSource).where(
                    CredentialSource.provider_id == "anthropic_console",
                    CredentialSource.source_id == source_id_1,
                )
            ).all()
            assert retired_rows == []
            contrib_1 = session.exec(
                select(SidecarSourceContribution).where(
                    SidecarSourceContribution.device_id == device_id,
                    SidecarSourceContribution.provider_id == "anthropic_console",
                    SidecarSourceContribution.credential_source_id == source_id_1,
                )
            ).one()
            assert contrib_1.payload_encrypted is None

        assert_source_and_payload(source_id_2, org_x)
        assert_console_source_count(1)
    finally:
        env["cleanup"]()


@pytest.mark.asyncio
async def test_ingest_queued_behind_a_promotion_does_not_recreate_the_pending_row(
    world, monkeypatch
):
    """A heartbeat that arrives while the verifier holds the identity lock must see the
    tag that promotion commits, not the pending state from before it waited (#1759)."""
    env = _console_cookie_replay_setup(world, monkeypatch)
    engine, _cache = world
    org_x, origin, source_id = env["org_x"], env["origin_1"], env["source_id_1"]
    local, sidecar_id = env["local"], env["sidecar_id"]

    from app.main import app
    from app.services.collector_claude_identity import CollectorClaudeIdentity
    from app.services.credential_sources import pending_cache_slot
    from app.services.identity_lock import identity_lock
    from scripts.sidecar_pkg.source_protocol import signed_headers
    from scripts.sidecar_pkg.transport import signing_timestamp
    from tests.fixtures.test_client import TestClient

    body = json.dumps(
        {
            "provider": "sidecar",
            "sidecar_id": sidecar_id,
            "metrics": [
                {
                    "provider_id": "anthropic_console",
                    "service_name": "Claude Console",
                    "remaining": "Token",
                    "unit": "cookie",
                    "metadata": {
                        "credential_origin": origin,
                        "session_cookie": "sk-ant-sid01-console-old",  # pragma: allowlist secret
                        "identity_pending": True,
                        "keychain_consent": env["proof"],
                    },
                }
            ],
        }
    ).encode()

    async def ingest() -> httpx.Response:
        path = "/api/v1/fleet/ingest"
        headers = signed_headers(
            local,
            local["api_url"] + path,
            local["api_key"],
            signing_timestamp(),
            "ingest",
            body,
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            return await client.post(path, content=body, headers=headers)

    try:
        env["sync_chrome_source"](TestClient(app))
        assert (await ingest()).status_code == 200

        async with identity_lock():
            queued = asyncio.create_task(ingest())
            # Wait until it is parked on *this* lock, not merely unfinished.
            for _ in range(500):
                if identity_lock()._waiters:
                    break
                await asyncio.sleep(0.01)
            assert identity_lock()._waiters, "the ingest never queued on the identity lock"
            # The promotion itself, as the verifier commits it under this lock.
            assert await asyncio.to_thread(
                CollectorClaudeIdentity()._commit_source_identity,
                "anthropic_console",
                pending_cache_slot("anthropic_console", source_id),
                source_id,
                org_x,
            )
        assert (await queued).status_code == 200

        env["assert_no_pending_slot"](source_id)
        env["assert_source_and_payload"](source_id, org_x)
        env["assert_console_source_count"](1)
    finally:
        env["cleanup"]()


@pytest.mark.asyncio
async def test_the_heartbeat_survives_a_writer_arriving_between_its_read_and_write(
    world, monkeypatch
):
    """The registry upsert reads, then writes. A commit in between would make SQLite refuse
    the upgrade ("database is locked") at once, unless the upsert holds the writer (#1759)."""
    env = _console_cookie_replay_setup(world, monkeypatch)
    engine, _cache = world

    from app.models.db import SidecarRegistry
    from app.services.fleet_registry import fleet_registry
    from tests.fixtures.test_client import TestClient

    body = {"provider": "sidecar", "sidecar_id": env["sidecar_id"], "metrics": []}
    in_upsert: list[bool] = []
    intruder: list[str] = []
    upsert = type(fleet_registry).upsert_sidecar

    def marked(self, *args, **kwargs):
        in_upsert.append(True)
        try:
            return upsert(self, *args, **kwargs)
        finally:
            in_upsert.clear()

    def write_after_the_read(conn, cursor, statement, *args):
        if intruder or not in_upsert or "FROM sidecar_registry" not in statement:
            return
        other = sqlite3.connect(engine.url.database, timeout=0)
        try:
            other.execute("UPDATE sidecar_registry SET ingest_count = ingest_count")
            other.commit()
            intruder.append("committed")
        except sqlite3.OperationalError as exc:
            intruder.append(str(exc))
        finally:
            other.close()

    def heartbeats() -> int:
        with Session(engine) as session:
            return session.get(SidecarRegistry, env["sidecar_id"]).ingest_count

    try:
        from app.main import app

        client = TestClient(app)
        assert env["post"](client, "/api/v1/fleet/ingest", "ingest", body).status_code == 200
        before = heartbeats()

        monkeypatch.setattr(type(fleet_registry), "upsert_sidecar", marked)
        event.listen(engine, "after_cursor_execute", write_after_the_read)
        try:
            assert env["post"](client, "/api/v1/fleet/ingest", "ingest", body).status_code == 200
        finally:
            event.remove(engine, "after_cursor_execute", write_after_the_read)

        assert intruder == ["database is locked"]
        assert heartbeats() == before + 1
    finally:
        env["cleanup"]()
