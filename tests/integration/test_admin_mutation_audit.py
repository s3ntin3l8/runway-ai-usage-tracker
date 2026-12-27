"""Every successful admin mutation leaves an audit row (docs/SECURITY.md, "Audit log").

The route walk fails when a new mutating admin route neither writes a row nor is
listed below with the reason it needs none. The behavioural tests check what the
rows carry: names of changed fields, never a credential or a webhook URL.
"""

from __future__ import annotations

import ast
import inspect
import json
import sys
import textwrap
from typing import Any

import pytest
from fastapi.routing import iter_route_contexts
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.core.db import get_session
from app.core.security import require_admin_key
from app.main import app
from app.models.db import AuditLog
from tests.fixtures.test_client import TestClient

_MUTATING = {"POST", "PUT", "PATCH", "DELETE"}

_DIAGNOSTIC = "operator diagnostic; changes no configuration, credential or usage data"
_PREVIEW = "preview only; writes nothing"
_COLLECT = "asks for an earlier collection; changes no configuration or credential"

EXEMPT: dict[str, str] = {
    "POST /api/v1/system/debug/claude-chat-fixture": _DIAGNOSTIC,
    "POST /api/v1/system/debug/claude-cloud": _DIAGNOSTIC,
    "POST /api/v1/system/debug/claude-cloud-list-boundary": _DIAGNOSTIC,
    "POST /api/v1/system/debug/claude-cloud-verification": _DIAGNOSTIC,
    "POST /api/v1/system/debug/sources/{provider_id}": _DIAGNOSTIC,
    "POST /api/v1/system/data-health/rescan": "read-only scan of stored data",
    "POST /api/v1/system/data-health/{check_id}/preview": _PREVIEW,
    "POST /api/v1/system/provider-account-merge/preview": _PREVIEW,
    "POST /api/v1/system/provider-account-unmerge/preview": _PREVIEW,
    "POST /api/v1/system/provider-config/preview-account": _PREVIEW,
    "POST /api/v1/system/provider-config/console-organizations": _PREVIEW,
    "POST /api/v1/system/force-collect": _COLLECT,
    "POST /api/v1/system/wake": _COLLECT,
    "POST /api/v1/usage/collect/{provider}": _COLLECT,
    "POST /api/v1/system/credentials/migration-notice/dismiss": "hides a one-time UI notice",
}


def _is_admin(dependant: Any) -> bool:
    return dependant.call is require_admin_key or any(map(_is_admin, dependant.dependencies))


def _mutating_admin_routes() -> dict[str, Any]:
    return {
        f"{method} {context.path}": context.endpoint
        for context in iter_route_contexts(app.routes)
        if getattr(context, "dependant", None) is not None and _is_admin(context.dependant)
        for method in (context.methods or set()) & _MUTATING
    }


def _writes_audit_row(function: Any, seen: set[Any] | None = None) -> bool:
    """Whether the handler, or an endpoint-module helper it names, calls audit_log."""
    seen = set() if seen is None else seen
    function = inspect.unwrap(function)
    if function in seen:
        return False
    seen.add(function)
    module = sys.modules[function.__module__]
    for node in ast.walk(ast.parse(textwrap.dedent(inspect.getsource(function)))):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id == "audit_log" and node.attr in {"record", "record_as"}:
                return True
        if isinstance(node, ast.Name):
            helper = getattr(module, node.id, None)
            if (
                inspect.isfunction(helper)
                and helper.__module__.startswith("app.api.endpoints")
                and _writes_audit_row(helper, seen)
            ):
                return True
    return False


def test_every_mutating_admin_route_is_audited_or_exempt():
    routes = _mutating_admin_routes()
    assert len(routes) > 40  # the walk must actually reach the admin surface
    missing = sorted(
        name
        for name, endpoint in routes.items()
        if name not in EXEMPT and not _writes_audit_row(endpoint)
    )
    assert not missing, f"record an audit row, or add to EXEMPT with a reason: {missing}"


def test_exemption_list_has_no_stale_entries():
    routes = _mutating_admin_routes()
    assert not sorted(set(EXEMPT) - set(routes)), "exempt routes that no longer exist"
    assert not sorted(n for n in EXEMPT if _writes_audit_row(routes[n])), "exempt but audited"


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


@pytest.fixture(name="client")
def client_fixture(session):
    app.dependency_overrides[get_session] = lambda: session
    yield TestClient(app)
    app.dependency_overrides.clear()


def _rows(session: Session, action: str) -> list[AuditLog]:
    return list(session.exec(select(AuditLog).where(AuditLog.action == action)).all())


def _fields(row: AuditLog) -> list[str]:
    return json.loads(row.payload_json or "{}")["fields"]


def _assert_absent(session: Session, *secrets: str) -> None:
    stored = " ".join(
        f"{r.target_id} {r.payload_json} {r.actor_meta_json}"
        for r in session.exec(select(AuditLog)).all()
    )
    for secret in secrets:
        assert secret not in stored


_WEBHOOK_URL = "https://hooks.slack.com/services/T000/B000/secret-token-one"
_NEW_WEBHOOK_URL = "https://hooks.slack.com/services/T000/B000/secret-token-two"


def _create_webhook(client) -> int:
    response = client.post(
        "/api/v1/system/webhooks",
        json={
            "provider_id": "anthropic",
            "threshold_pct": 80,
            "url": _WEBHOOK_URL,
            "channel": "slack",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_webhook_create_is_audited_without_the_url(client, session):
    webhook_id = _create_webhook(client)

    (row,) = _rows(session, "webhook.create")
    assert row.target_id == str(webhook_id)
    assert _fields(row) == ["channel", "provider_id", "threshold_pct", "url"]
    _assert_absent(session, "secret-token")


def test_webhook_update_names_only_the_changed_fields(client, session):
    webhook_id = _create_webhook(client)

    response = client.patch(
        f"/api/v1/system/webhooks/{webhook_id}",
        json={"threshold_pct": 80, "url": _NEW_WEBHOOK_URL},
    )
    assert response.status_code == 200, response.text

    (row,) = _rows(session, "webhook.update")
    assert _fields(row) == ["url"]
    _assert_absent(session, "secret-token")


def test_webhook_delete_is_audited(client, session):
    webhook_id = _create_webhook(client)

    response = client.delete(f"/api/v1/system/webhooks/{webhook_id}")
    assert response.status_code == 204, response.text

    (row,) = _rows(session, "webhook.delete")
    assert row.target_id == str(webhook_id)
    _assert_absent(session, "secret-token")


def test_provider_config_put_names_changed_fields_only(client, session):
    url = "/api/v1/system/provider-config/chatgpt/person@example.com"

    first = client.put(url, json={"api_key": "sk-secret-first", "account_label": "Work"})
    assert first.status_code == 200, first.text
    (created,) = _rows(session, "provider_config.create")
    assert created.target_id == "chatgpt/person@example.com"
    assert _fields(created) == ["account_label", "api_key"]

    # The unchanged label is sent again: only the replaced key is named.
    second = client.put(url, json={"api_key": "sk-secret-second", "account_label": "Work"})
    assert second.status_code == 200, second.text
    (updated,) = _rows(session, "provider_config.update")
    assert _fields(updated) == ["api_key"]
    _assert_absent(session, "sk-secret")


def test_app_config_put_names_changed_fields_only(client, session):
    body = {"sidecar_update_channel": "edge", "sidecar_auto_update": False}

    response = client.put("/api/v1/system/app-config", json=body)
    assert response.status_code == 200, response.text

    (row,) = _rows(session, "app_config.update")
    assert _fields(row) == ["sidecar_update_channel"]


def test_rejected_app_config_put_is_not_audited(client, session):
    response = client.put("/api/v1/system/app-config", json={"sidecar_update_channel": "nightly"})
    assert response.status_code == 400
    assert _rows(session, "app_config.update") == []


def test_audit_log_endpoint_returns_actor_type_and_metadata(client, session):
    session.add(
        AuditLog(
            actor="person",
            actor_type="proxy",
            actor_meta_json='{"email":"person@example.com"}',
            action="sidecar.pause",
            target_id="host",
        )
    )
    session.commit()

    (entry,) = client.get("/api/v1/system/audit-log").json()["entries"]
    assert entry["actor_type"] == "proxy"
    assert json.loads(entry["actor_meta_json"]) == {"email": "person@example.com"}
