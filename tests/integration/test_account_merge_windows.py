"""A merge and its un-merge rebuild the closed windows of both accounts (#1683)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlmodel import Session, select

from app.models.db import UsageEvent, UsageWindow
from app.services.window_closer import close_window
from tests.integration.test_account_merge import (
    _add_provider_config,
    _admin_headers,
    _merge,
    client_fixture,  # noqa: F401 — fixture
    session_fixture,  # noqa: F401 — fixture
)

ALICE, BOB = "alice@example.com", "bob@example.com"
START = datetime(2026, 12, 1, 8, tzinfo=UTC)
END = datetime(2026, 12, 1, 13, tzinfo=UTC)


def _account(session: Session, account_id: str, sidecar_id: str, limit: float) -> None:
    """One account with one event and the closed window that counts it."""
    _add_provider_config(session, provider_id="openrouter", account_id=account_id)
    session.add(
        UsageEvent(
            provider_id="openrouter",
            account_id=account_id,
            sidecar_id=sidecar_id,
            event_id=f"event-{account_id}",
            ts=datetime(2026, 12, 1, 10, tzinfo=UTC),
            tokens_input=10,
        )
    )
    session.flush()
    close_window(
        session,
        provider_id="openrouter",
        account_id=account_id,
        window_type="session",
        window_start=START,
        window_end=END,
        limit_value=limit,
    )
    session.commit()


def _totals(session: Session) -> dict[str, tuple[int, float | None]]:
    session.expire_all()
    rows = session.exec(
        select(UsageWindow).where(UsageWindow.model_id == "", UsageWindow.sidecar_id == "")
    ).all()
    return {row.account_id: (row.msgs, row.limit_value) for row in rows}


def _window_rows(session: Session) -> set[tuple[int | None, str, str, int]]:
    session.expire_all()
    return {
        (row.id, row.account_id, row.sidecar_id, row.msgs)
        for row in session.exec(select(UsageWindow)).all()
    }


def _unmerge(client):
    return client.post(
        "/api/v1/system/provider-account-unmerge/apply",
        json={"provider_id": "openrouter", "source_account_id": ALICE},
        headers=_admin_headers(),
    )


def _confirmed_merge(client):
    return client.post(
        "/api/v1/system/provider-account-merge/apply",
        json={
            "provider_id": "openrouter",
            "source_account_id": ALICE,
            "destination_account_id": BOB,
            "confirm_collisions": True,
        },
        headers=_admin_headers(),
    )


def test_a_merge_and_its_unmerge_recount_the_shared_window(client, session):
    _account(session, ALICE, "laptop", 50.0)
    _account(session, BOB, "desktop", 100.0)

    assert _confirmed_merge(client).status_code == 200
    assert _totals(session) == {BOB: (2, 100.0)}

    assert _unmerge(client).status_code == 200
    assert _totals(session)[BOB] == (1, 100.0)


def test_an_unmerge_takes_back_a_window_the_merge_rebuilt(client, session):
    """The journal names window rows by id, so a rebuild must keep the ids."""
    _account(session, ALICE, "laptop", 50.0)
    _add_provider_config(session, provider_id="openrouter", account_id=BOB)
    before = _window_rows(session)

    assert _merge(client, "openrouter", ALICE, BOB).status_code == 200
    assert {row[0] for row in _window_rows(session)} == {row[0] for row in before}
    assert _unmerge(client).status_code == 200

    assert _window_rows(session) == before
    assert _totals(session) == {ALICE: (1, 50.0)}


@pytest.mark.parametrize("unmerge", [False, True])
def test_a_failed_rebuild_keeps_the_committed_change(client, session, monkeypatch, caplog, unmerge):
    _account(session, ALICE, "laptop", 50.0)
    _account(session, BOB, "desktop", 100.0)
    if unmerge:
        assert _confirmed_merge(client).status_code == 200

    def _fail(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(
        "app.services.maintenance.account_merge_windows.rebuild_windows_overlapping", _fail
    )
    response = _unmerge(client) if unmerge else _confirmed_merge(client)

    assert response.status_code == 200, response.text
    assert "Could not rebuild closed windows" in caplog.text
    session.expire_all()
    owners = sorted(row.account_id for row in session.exec(select(UsageEvent)).all())
    assert owners == ([ALICE, BOB] if unmerge else [BOB, BOB])
