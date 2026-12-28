"""Hermes slices that differ only by billing route get their own event ids (#1680).

Every test drives ``DaemonRunner.run_once`` over a real ``state.db``, and the server
side is the real ``EventIngestor``.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlmodel import select

from app.models.db import PendingUsageEvent, UsageEvent
from app.models.schemas import UsageEventPush
from app.services.event_ingestor import EventIngestor
from tests.unit._sidecar_helpers import isolate_host_credentials  # noqa: F401 — fixture
from tests.unit.test_event_ingestor import _seeded_session
from tests.unit.test_sidecar_hermes_confirm import EVENTS_ERROR, OK, Host, make_host  # noqa: F401

GO = "https://opencode.ai/zen/go/v1"
ZEN = "https://opencode.ai/zen/v1?key=synthetic-secret"  # pragma: allowlist secret


def _add_route(
    host: Host, base_url: str, tokens: int, provider: str = "hermes", mode: str = ""
) -> None:
    """A usage row for one billing route, with one call whatever the route."""
    now = datetime.now(UTC).timestamp()
    conn = sqlite3.connect(host.db)
    conn.execute(
        "INSERT INTO session_model_usage (session_id, model, billing_provider, billing_base_url, "
        "billing_mode, api_call_count, input_tokens, first_seen, last_seen) "
        "VALUES ('s', 'glm', ?, ?, ?, 1, ?, ?, ?)",
        (provider, base_url, mode, tokens, now, now),
    )
    conn.commit()
    conn.close()


def test_two_routes_with_equal_call_counts_are_both_stored(make_host, monkeypatch):  # noqa: F811
    import sidecar

    session = _seeded_session()

    def ingest(url: str, payload: dict[str, Any], *args: Any, **kwargs: Any) -> Any:
        pushes = [UsageEventPush(**event) for event in payload.get("events") or []]
        EventIngestor(session).ingest(pushes, sidecar_id="dev-01")
        return OK

    host = make_host(sessions=0)
    monkeypatch.setattr(sidecar, "http_post_signed_with_retry", ingest)
    _add_route(host, GO, 100, provider="opencode-go")
    _add_route(host, ZEN, 700, provider="opencode-zen")
    host.cycle()

    # Events without a proven account are held as pending instead.
    rows = [*session.exec(select(UsageEvent)), *session.exec(select(PendingUsageEvent))]
    assert len(rows) == 2
    assert len({row.event_id for row in rows}) == 2
    assert not any("opencode.ai" in row.event_id for row in rows)


@pytest.mark.parametrize(
    "other",
    [{"provider": "opencode-go"}, {"base_url": ZEN}, {"mode": "api"}],
    ids=["provider", "base_url", "mode"],
)
def test_each_route_field_alone_tells_routes_apart(make_host, other):  # noqa: F811
    host = make_host(sessions=0)
    _add_route(host, GO, 100)
    _add_route(host, **{"base_url": GO, "tokens": 700, **other})
    host.cycle()

    assert len(set(host.sent[0])) == 2


def test_a_single_route_keeps_the_plain_id(make_host):  # noqa: F811
    host = make_host(sessions=0)
    _add_route(host, GO, 100)
    host.cycle()

    assert host.sent[0] == ["hermes|default|s|glm|main|c1s1"]


def test_a_second_route_does_not_change_an_id_already_sent(make_host):  # noqa: F811
    host = make_host(sessions=0)
    _add_route(host, GO, 100)
    host.cycle(EVENTS_ERROR)
    _add_route(host, ZEN, 700)
    host.cycle()

    first, second = host.sent
    assert first[0] in second and len(second) == 2
    assert host.total == 800


def test_a_route_whose_row_is_gone_still_counts(make_host):  # noqa: F811
    host = make_host(sessions=0)
    _add_route(host, GO, 100)
    host.cycle()
    conn = sqlite3.connect(host.db)
    conn.execute("DELETE FROM session_model_usage")
    conn.commit()
    conn.close()
    _add_route(host, ZEN, 700)
    host.cycle()

    assert host.total == 800
