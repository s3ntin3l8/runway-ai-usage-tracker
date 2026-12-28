"""OpenCode console request log -> per-account usage events (fake payloads and ids only)."""

import httpx
import pytest
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.core.db import SQLITE_CONNECT_ARGS, configure_sqlite_engine
from app.models.db import OpenCodeConsoleState, UsageEvent
from app.models.schemas import UsageEventPush
from app.services import opencode_console_events as console
from app.services.credential_provider import credential_provider

ORG = "org_FAKE"
USER = "user_FAKE"
NOW_MS = 1_800_000_000_000


def item(request_id="req_1", *, started=NOW_MS - 60_000, finished=None, **overrides):
    base = {
        "id": request_id,
        "requestID": request_id,
        "product": "go",
        "category": "inference",
        "model": "deepseek-v4.1-flash",
        "outcome": "succeeded",
        "statusCode": 200,
        "startedAt": started,
        "finishedAt": started + 4_000 if finished is None else finished,
        "durationMs": 4_000,
        "cost": 0.0012,
        "inputTokens": 1969,
        "outputTokens": 78,
        "reasoningTokens": 5,
        "cacheReadTokens": 278272,
        "cacheWriteTokens": 7,
        "reasoningEffort": "medium",
        "sessionID": "gwk_fake",
        "userAgent": "HermesAgent/1.0.4",
        "finish": {"reason": "stop"},
    }
    return {**base, **overrides}


def holes(state):
    return console.coverage_mod.holes_of(state)


class TestMapping:
    def test_negative_token_counts_are_clamped_to_zero(self):
        event = console.event_from_item(
            item(inputTokens=-1000, outputTokens=-200, reasoningTokens=-50, cacheReadTokens=-500),
            "a@example.com",
        )
        assert event is not None
        assert (event.tokens_input, event.tokens_output) == (0, 0)
        assert (event.tokens_reasoning, event.tokens_cache_read) == (0, 0)

    def test_a_finished_go_request_becomes_a_message_event(self):
        event = console.event_from_item(item(), "a@example.com")
        assert event is not None
        assert (event.provider_id, event.account_id, event.account_source) == (
            "opencode",
            "a@example.com",
            "console",
        )
        assert event.event_id == "opencode-console|req_1"
        assert event.kind == "message"
        assert (event.tokens_input, event.tokens_output, event.tokens_reasoning) == (1969, 73, 5)
        assert event.reasoning_split is True
        assert (event.tokens_cache_read, event.tokens_cache_create) == (278272, 7)
        assert event.cost_usd == pytest.approx(0.0012)
        assert (event.model_id, event.effort, event.stop_reason) == (
            "deepseek-v4.1-flash",
            "medium",
            "stop",
        )
        assert (event.session_id, event.latency_ms, event.source_app) == (
            "gwk_fake",
            4000,
            "hermes",
        )
        assert event.raw_provider_id == "opencode-go"

    def test_the_client_decides_the_source_app(self):
        event = console.event_from_item(item(userAgent="opencode/1.2.3"), "a")
        assert event is not None and event.source_app == "opencode"

    def test_a_failed_request_is_an_error_event_without_usage(self):
        event = console.event_from_item(
            item(outcome="failed", statusCode=429, errorCode="rate_limited", inputTokens=9), "a"
        )
        assert event is not None
        assert (event.kind, event.error_reason) == ("error", "rate_limited")
        assert (event.tokens_input, event.cost_usd) == (0, None)

    @pytest.mark.parametrize(
        "overrides",
        [
            {"product": "zen"},
            {"requestID": None, "id": None},
            {"startedAt": None, "finishedAt": None},
        ],
    )
    def test_requests_without_a_go_usage_are_skipped(self, overrides):
        assert console.event_from_item(item(**overrides), "a") is None

    def test_an_unknown_effort_is_dropped(self):
        event = console.event_from_item(item(reasoningEffort="whatever"), "a")
        assert event is not None and event.effort is None


class TestHighWater:
    def test_the_mark_is_the_newest_finished_request(self):
        events, mark = console.events_from_items(
            [item("a", started=300), item("b", started=200)], "acc"
        )
        assert [e.event_id for e in events] == ["opencode-console|a", "opencode-console|b"]
        assert mark == 300

    def test_a_running_request_holds_the_mark_below_it(self):
        events, mark = console.events_from_items(
            [
                item("new", started=500),
                item("run", started=400, finished=0),
                item("old", started=300),
            ],
            "acc",
        )
        assert [e.event_id for e in events] == ["opencode-console|new", "opencode-console|old"]
        assert mark == 399

    def test_only_a_running_request_gives_no_mark(self):
        events, mark = console.events_from_items([item("run", started=400, finished=0)], "acc")
        assert (events, mark) == ([], None)


def client_for(pages, calls, *, member=USER, status=200):
    """A client answering the console: ``pages`` maps a cursor (or None) to a response body."""

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path.endswith("/orgs/current"):
            return httpx.Response(status, json={"userId": member} if member else {})
        if request.url.path.endswith("/request-logs"):
            if status != 200:
                return httpx.Response(status, json={})
            return httpx.Response(200, json=pages[request.url.params.get("cursor")])
        return httpx.Response(404)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


class TestFetch:
    async def test_pages_are_followed_with_the_member_and_workspace(self):
        calls: list[httpx.Request] = []
        pages = {
            None: {"items": [item("a")], "nextCursor": "c2"},
            "c2": {"items": [item("b")], "nextCursor": None},
        }
        report = console.CycleReport()
        async with client_for(pages, calls) as client:
            items = await console.fetch_items(
                client, {"Cookie": "x"}, ORG, since_ms=123, user_id=USER, report=report
            )
        assert [i["id"] for i in items] == ["a", "b"]
        assert report.pages == 2 and not report.capped
        first, second = calls
        assert first.headers["x-org-id"] == ORG
        assert dict(first.url.params) == {
            "since": "123",
            "category": "inference",
            "limit": "100",
            "userID": USER,
        }
        assert second.url.params["cursor"] == "c2"

    async def test_a_runaway_log_is_capped(self, monkeypatch):
        monkeypatch.setattr(console, "MAX_PAGES", 2)
        pages = {
            None: {"items": [item("a")], "nextCursor": "c"},
            "c": {"items": [item("b")], "nextCursor": "c"},
        }
        report = console.CycleReport()
        async with client_for(pages, []) as client:
            items = await console.fetch_items(
                client, {}, ORG, since_ms=1, user_id=USER, report=report
            )
        assert len(items) == 2 and report.capped

    async def test_a_body_without_items_is_an_error(self):
        async with client_for({None: {"oops": True}}, []) as client:
            with pytest.raises(ValueError):
                await console.fetch_items(
                    client, {}, ORG, since_ms=1, user_id=USER, report=console.CycleReport()
                )


class FakeCollector:
    def __init__(self, account_id="a@example.com", headers=None):
        self.account_id = account_id
        self.credential_account_id = account_id
        self._headers = {"Cookie": "auth=x"} if headers is None else headers
        self.workspaces = [(ORG, "ws")]
        self.go_status: dict[str, object] = {}

    key: str | None = None

    async def resolve_api_key(self):
        return self.key, "config"

    async def console_session_headers(self):
        return (self._headers or None), "config"

    async def console_workspace_id(self, client, headers):
        saved = credential_provider.get_opencode_workspace_id(account_id=self.account_id)
        if saved:
            return saved
        if len(self.workspaces) == 1:
            return self.workspaces[0][0]
        usable = [w for w, _ in self.workspaces if self.go_status.get(w) is not None]
        if len(usable) == 1:
            return usable[0]
        raise LookupError("workspace_ambiguous" if usable else "no_workspace")


@pytest.fixture
def engine(monkeypatch):
    engine = create_engine("sqlite://", connect_args=SQLITE_CONNECT_ARGS, poolclass=StaticPool)
    configure_sqlite_engine(engine)
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(console, "engine", engine)
    monkeypatch.setattr(credential_provider, "get_opencode_workspace_id", lambda **_kw: None)
    monkeypatch.setattr(console.time, "time", lambda: NOW_MS / 1000)
    return engine


def stored(engine):
    with Session(engine) as session:
        return list(session.exec(select(UsageEvent)).all()), session.get(
            OpenCodeConsoleState, "a@example.com"
        )


class TestCollectAccount:
    async def test_requests_land_on_the_account_and_a_rerun_adds_nothing(self, engine):
        pages = {
            None: {"items": [item("a", started=NOW_MS - 1000), item("b", started=NOW_MS - 9000)]}
        }
        async with client_for(pages, []) as client:
            first = await console.collect_account(client, FakeCollector())
            second = await console.collect_account(client, FakeCollector())
        assert (first.outcome, first.inserted) == ("ok", 2)
        assert (second.outcome, second.inserted) == ("ok", 0)
        events, state = stored(engine)
        assert {e.account_id for e in events} == {"a@example.com"}
        assert {e.attribution_source for e in events} == {"console"}
        assert {e.sidecar_id for e in events} == {"opencode-console"}
        assert sum(e.tokens_input for e in events) == 2 * 1969
        assert state.high_water_ms == NOW_MS - 1000 + 0 and state.last_outcome == "ok"
        assert state.cycles == 2 and state.consecutive_failures == 0

    @pytest.mark.parametrize(
        ("output", "reasoning", "stored_output"),
        [
            (78, 5, 73),  # inside output: subtracted
            (78, 78, 0),  # all of the output was reasoning
            (5, 78, 5),  # more reasoning than output: already disjoint
            (78, 0, 78),
        ],
    )
    async def test_stored_buckets_are_disjoint_and_the_cost_is_kept(
        self, engine, output, reasoning, stored_output
    ):
        pages = {None: {"items": [item(outputTokens=output, reasoningTokens=reasoning)]}}
        async with client_for(pages, []) as client:
            await console.collect_account(client, FakeCollector())
        (event,), _state = stored(engine)
        assert (event.tokens_output, event.tokens_reasoning) == (stored_output, reasoning)
        assert event.reasoning_split == 1
        assert event.cost_reported_usd == pytest.approx(0.0012)

    async def test_the_next_cycle_reads_from_the_mark_with_an_overlap(self, engine):
        calls: list[httpx.Request] = []
        pages = {None: {"items": [item("a", started=NOW_MS - 1000)]}}
        async with client_for(pages, calls) as client:
            await console.collect_account(client, FakeCollector())
            await console.collect_account(client, FakeCollector())
        since = [int(c.url.params["since"]) for c in calls if c.url.path.endswith("/request-logs")]
        assert since == [NOW_MS - console.RETENTION_MS, NOW_MS - 1000 - console.OVERLAP_MS]

    async def test_an_account_without_cookies_is_a_quiet_no_op(self, engine):
        calls: list[httpx.Request] = []
        async with client_for({}, calls) as client:
            report = await console.collect_account(client, FakeCollector(headers={}))
        assert report.outcome == "no_credentials" and calls == []
        assert stored(engine) == ([], None)

    @pytest.mark.parametrize(("status", "outcome"), [(401, "session_invalid"), (500, "api_error")])
    async def test_a_failed_read_is_recorded_not_raised(self, engine, status, outcome):
        async with client_for({}, [], status=status) as client:
            report = await console.collect_account(client, FakeCollector())
        assert report.outcome == outcome
        events, state = stored(engine)
        assert events == [] and (state.last_outcome, state.consecutive_failures) == (outcome, 1)

    async def test_an_unknown_member_stops_before_reading_other_members(self, engine):
        calls: list[httpx.Request] = []
        async with client_for({None: {"items": [item()]}}, calls, member=None) as client:
            report = await console.collect_account(client, FakeCollector())
        assert report.outcome == "member_unknown"
        assert not any(c.url.path.endswith("/request-logs") for c in calls)
        assert stored(engine)[0] == []

    async def test_two_go_workspaces_without_a_saved_one_is_ambiguous(self, engine):
        collector = FakeCollector()
        collector.workspaces = [("org_1", "a"), ("org_2", "b")]
        collector.go_status = {"org_1": {"access": {}}, "org_2": {"access": {}}}
        async with client_for({}, []) as client:
            report = await console.collect_account(client, collector)
        assert report.outcome == "workspace_ambiguous"

    async def test_the_saved_workspace_wins(self, engine, monkeypatch):
        monkeypatch.setattr(credential_provider, "get_opencode_workspace_id", lambda **_kw: "org_2")
        calls: list[httpx.Request] = []
        collector = FakeCollector()
        collector.workspaces = [("org_1", "a"), ("org_2", "b")]
        async with client_for({None: {"items": []}}, calls) as client:
            report = await console.collect_account(client, collector)
        assert report.outcome == "ok"
        assert {c.headers["x-org-id"] for c in calls} == {"org_2"}


class TestConsoleWorkspaceId:
    """The real collector picks the Go workspace without guessing from list order."""

    def collector(self, monkeypatch, workspaces, go):
        from app.services.collectors.opencode import OpenCodeCollector

        collector = OpenCodeCollector(account_id="a@example.com")

        async def fetch_workspaces(client, headers):
            return workspaces

        async def fetch_go_status(client, headers, workspace_id):
            return go.get(workspace_id)

        monkeypatch.setattr(collector, "_fetch_workspaces", fetch_workspaces)
        monkeypatch.setattr(collector, "_fetch_go_status", fetch_go_status)
        monkeypatch.setattr(credential_provider, "get_opencode_workspace_id", lambda **_kw: None)
        return collector

    async def test_a_single_workspace_is_used(self, monkeypatch):
        collector = self.collector(monkeypatch, [("org_1", "a")], {})
        assert await collector.console_workspace_id(None, {}) == "org_1"

    async def test_the_only_go_workspace_wins_over_a_free_one(self, monkeypatch):
        collector = self.collector(
            monkeypatch, [("org_1", "a"), ("org_2", "b")], {"org_2": {"x": 1}}
        )
        assert await collector.console_workspace_id(None, {}) == "org_2"

    async def test_two_go_workspaces_are_ambiguous(self, monkeypatch):
        collector = self.collector(
            monkeypatch, [("org_1", "a"), ("org_2", "b")], {"org_1": {"x": 1}, "org_2": {"x": 1}}
        )
        with pytest.raises(LookupError, match="workspace_ambiguous"):
            await collector.console_workspace_id(None, {})

    async def test_no_workspace_is_reported(self, monkeypatch):
        collector = self.collector(monkeypatch, [], {})
        with pytest.raises(LookupError, match="no_workspace"):
            await collector.console_workspace_id(None, {})


def since_of(calls):
    return [int(c.url.params["since"]) for c in calls if c.url.path.endswith("/request-logs")]


def sidecar_event(account="a@example.com", *, ts_ms=NOW_MS - 3600_000):
    from datetime import UTC, datetime

    return UsageEventPush(
        provider_id="opencode",
        source_app="opencode",
        account_id=account,
        account_source="local",
        event_id="msg_local",
        ts=datetime.fromtimestamp(ts_ms / 1000, tz=UTC).isoformat(),
        model_id="m",
        tokens_input=5,
    )


class TestRestartPoint:
    """The console owns only the period after a restart: nothing older is read twice."""

    async def test_an_account_with_sidecar_events_is_read_from_now_on(self, engine):
        from app.services.event_ingestor import EventIngestor

        with Session(engine) as session:
            EventIngestor(session).ingest([sidecar_event()], sidecar_id="hermes-01")
        calls: list[httpx.Request] = []
        pages = {None: {"items": [item("a", started=NOW_MS - 1000)]}}
        async with client_for(pages, calls) as client:
            await console.collect_account(client, FakeCollector())
        assert since_of(calls) == [NOW_MS]
        events, state = stored(engine)
        assert state.covered_since_ms == NOW_MS
        # the cycle moved on although the window held nothing it kept: the next one resumes here
        assert state.high_water_ms >= NOW_MS - 1000

    async def test_an_account_without_sidecar_events_is_backfilled(self, engine):
        calls: list[httpx.Request] = []
        async with client_for({None: {"items": []}}, calls) as client:
            await console.collect_account(client, FakeCollector())
        assert since_of(calls) == [NOW_MS - console.RETENTION_MS]
        assert stored(engine)[1].covered_since_ms == NOW_MS - console.RETENTION_MS

    async def test_an_empty_cycle_still_advances_the_mark(self, engine):
        async with client_for({None: {"items": []}}, []) as client:
            await console.collect_account(client, FakeCollector())
        assert stored(engine)[1].high_water_ms == NOW_MS - console.RETENTION_MS

    async def test_recovery_resumes_from_the_mark_and_skips_the_hole(self, engine, monkeypatch):
        calls: list[httpx.Request] = []
        t0 = NOW_MS
        first = {None: {"items": [item("a", started=t0 - 5000)]}}
        async with client_for(first, calls) as client:
            await console.collect_account(client, FakeCollector())
        # the account fails 30 s later; the sidecar keeps its events from here
        monkeypatch.setattr(console.time, "time", lambda: (t0 + 30_000) / 1000)
        async with client_for({}, [], status=401) as client:
            await console.collect_account(client, FakeCollector())
        # it recovers an hour later: one request from before the failure, one inside the hole
        monkeypatch.setattr(console.time, "time", lambda: (t0 + 3_600_000) / 1000)
        after = {
            None: {
                "items": [
                    item("in-hole", started=t0 + 600_000),
                    item("pre-failure", started=t0 + 20_000),
                ]
            }
        }
        async with client_for(after, calls) as client:
            report = await console.collect_account(client, FakeCollector())
        assert report.outcome == "ok"
        events, state = stored(engine)
        assert {e.event_id for e in events} == {
            "opencode-console|a",
            "opencode-console|pre-failure",
        }
        assert holes(state) == ((t0 + 30_000, t0 + 3_600_000),)
        assert since_of(calls)[-1] == t0 - 5000 - console.OVERLAP_MS
        assert state.covered_since_ms == NOW_MS - console.RETENTION_MS

    async def test_a_hole_keeps_filtering_on_later_cycles(self, engine, monkeypatch):
        t0 = NOW_MS
        async with client_for({None: {"items": [item("a", started=t0 - 5000)]}}, []) as client:
            await console.collect_account(client, FakeCollector())
        monkeypatch.setattr(console.time, "time", lambda: (t0 + 30_000) / 1000)
        async with client_for({}, [], status=401) as client:
            await console.collect_account(client, FakeCollector())
        monkeypatch.setattr(console.time, "time", lambda: (t0 + 3_600_000) / 1000)
        late = {None: {"items": [item("in-hole", started=t0 + 3_599_000)]}}
        async with client_for(late, []) as client:
            await console.collect_account(client, FakeCollector())
            monkeypatch.setattr(console.time, "time", lambda: (t0 + 3_660_000) / 1000)
            await console.collect_account(client, FakeCollector())
        assert "opencode-console|in-hole" not in {e.event_id for e in stored(engine)[0]}

    async def test_a_long_pause_leaves_the_freshness_window_as_a_hole(self, engine, monkeypatch):
        t0 = NOW_MS
        async with client_for({None: {"items": [item("a", started=t0 - 5000)]}}, []) as client:
            await console.collect_account(client, FakeCollector())
            later = t0 / 1000 + console.coverage_mod.FRESH_SECONDS + 60
            monkeypatch.setattr(console.time, "time", lambda: later)
            await console.collect_account(client, FakeCollector())
        state = stored(engine)[1]
        start = t0 + console.coverage_mod.FRESH_SECONDS * 1000
        assert holes(state) == ((start, int(later * 1000)),)

    async def test_an_unexpected_error_still_ends_coverage(self, engine):
        async with client_for({None: {"items": [item("a", started=NOW_MS - 5000)]}}, []) as client:
            await console.collect_account(client, FakeCollector())

            class Broken(FakeCollector):
                async def console_workspace_id(self, client, headers):
                    raise RuntimeError("boom")

            report = await console.collect_account(client, Broken())
        assert report.outcome == "error"
        assert stored(engine)[1].last_outcome == "error"

    async def test_a_failed_first_cycle_does_not_claim_coverage(self, engine):
        async with client_for({}, [], status=401) as client:
            await console.collect_account(client, FakeCollector())
        calls: list[httpx.Request] = []
        async with client_for({None: {"items": []}}, calls) as client:
            await console.collect_account(client, FakeCollector())
        assert since_of(calls) == [NOW_MS - console.RETENTION_MS]

    async def test_losing_the_cookies_ends_coverage_at_once(self, engine):
        pages = {None: {"items": [item("a", started=NOW_MS - 5000)]}}
        async with client_for(pages, []) as client:
            await console.collect_account(client, FakeCollector())
            report = await console.collect_account(client, FakeCollector(headers={}))
        assert report.outcome == "no_credentials"
        assert stored(engine)[1].last_outcome == "no_credentials"
        with Session(engine) as session:
            cov = console.coverage_mod.console_coverage(session, now=NOW_MS / 1000)
        assert cov.healthy == {}


class TestAbandonedRequests:
    def test_a_request_unfinished_for_hours_no_longer_holds_the_mark(self):
        old = item("stuck", started=NOW_MS - 3 * console.ABANDONED_MS, finished=0)
        fresh = item("done", started=NOW_MS - 1000)
        events, mark = console.events_from_items([fresh, old], "a", now_ms=NOW_MS)
        assert [e.event_id for e in events] == ["opencode-console|done"]
        assert mark == NOW_MS - 1000


class TestKeyAuth:
    """The account's workspace key is tried first and names its own workspace."""

    def spy(self, pages, calls, *, key_status=200):
        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            bearer = request.headers.get("authorization", "").startswith("Bearer ")
            if bearer and key_status != 200:
                return httpx.Response(key_status, json={"_tag": "Forbidden"})
            if request.url.path.endswith("/orgs/current"):
                return httpx.Response(200, json={"userId": USER})
            return httpx.Response(200, json=pages[request.url.params.get("cursor")])

        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    async def test_a_key_reads_the_log_without_a_workspace_or_cookies(self, engine):
        calls: list[httpx.Request] = []
        collector = FakeCollector(headers={})  # no cookies at all
        collector.key = "oc_sk_fake"
        async with self.spy({None: {"items": [item("a", started=NOW_MS - 1000)]}}, calls) as client:
            report = await console.collect_account(client, collector)
        assert (report.outcome, report.inserted) == ("ok", 1)
        assert all(c.headers["authorization"] == "Bearer oc_sk_fake" for c in calls)
        assert all("x-org-id" not in c.headers for c in calls)
        assert all("cookie" not in c.headers for c in calls)

    @pytest.mark.parametrize("refused", [401, 403])
    async def test_a_refused_key_falls_back_to_the_cookies(self, engine, refused):
        calls: list[httpx.Request] = []
        collector = FakeCollector()
        collector.key = "oc_sk_account_level"
        pages = {None: {"items": [item("a", started=NOW_MS - 1000)]}}
        async with self.spy(pages, calls, key_status=refused) as client:
            report = await console.collect_account(client, collector)
        assert (report.outcome, report.inserted) == ("ok", 1)
        assert calls[-1].headers["x-org-id"] == ORG
        assert calls[-1].headers["cookie"] == "auth=x"

    async def test_a_refused_key_without_cookies_is_a_credential_gap(self, engine):
        collector = FakeCollector(headers={})
        collector.key = "oc_sk_account_level"
        async with self.spy({}, [], key_status=403) as client:
            report = await console.collect_account(client, collector)
        assert report.outcome == "no_credentials"

    async def test_a_server_error_on_the_key_is_not_a_reason_to_switch(self, engine):
        calls: list[httpx.Request] = []
        collector = FakeCollector()
        collector.key = "oc_sk_fake"
        async with self.spy({}, calls, key_status=500) as client:
            report = await console.collect_account(client, collector)
        assert report.outcome == "api_error"
        assert not any("cookie" in c.headers for c in calls)

    async def test_a_key_wins_when_cookies_are_also_saved(self, engine):
        calls: list[httpx.Request] = []
        collector = FakeCollector()  # cookies present
        collector.key = "oc_sk_fake"
        pages = {None: {"items": [item("a", started=NOW_MS - 1000)]}}
        async with self.spy(pages, calls) as client:
            report = await console.collect_account(client, collector)
        assert report.outcome == "ok"
        assert all(c.headers["authorization"] == "Bearer oc_sk_fake" for c in calls)
        assert all("cookie" not in c.headers for c in calls)
