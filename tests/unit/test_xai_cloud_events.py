"""Grok cloud billing items -> per-account usage events (fake payloads and ids only)."""

import base64
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.core.db import SQLITE_CONNECT_ARGS, configure_sqlite_engine
from app.models.db import PendingUsageEvent, UsageEvent, XaiCloudState
from app.services import xai_cloud_coverage as coverage_mod
from app.services import xai_cloud_events as cloud
from app.services.collectors import xai_cursor
from app.services.maintenance import xai_cloud_overlap as overlap

ACCOUNT = "a@example.com"
NOW_MS = 1_800_000_000_000
ITEM_TS = "2027-01-15T07:59:00.000Z"


def _b64(obj: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")


def _jwt(claims: dict) -> str:
    return f"{_b64({'alg': 'none'})}.{_b64(claims)}.sig"


def cursor_token(subject: str = "user_FAKE") -> str:
    return _jwt({"iss": xai_cursor.CURSOR_ISSUER, "sub": subject, "exp": NOW_MS // 1000 + 3600})


def xai_token() -> str:
    return _jwt({"iss": "https://auth.x.ai", "sub": "xai_FAKE", "exp": NOW_MS // 1000 + 3600})


def iso_ms(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=UTC).isoformat().replace("+00:00", "Z")


def item(item_id: str = "item_1", *, event: str = ITEM_TS, **overrides):
    base = {
        "billingItemId": item_id,
        "eventTime": event,
        "product": "cursor",
        "usageType": "included",
        "hasTokenMeters": True,
        "usage": {
            "prompt-text-tokens": "1000",
            "completion-text-tokens": "200",
            "cached-prompt-text-tokens": "300",
            "cache-write-text-tokens": "40",
        },
        "pricing": {"currency": "USD", "contracted": "0.0000000000"},
        "displayExtras": {"model": "grok-4.7-xhigh"},
    }
    return {**base, **overrides}


def page(*items, next_cursor=None, has_more=None):
    return {
        "data": list(items),
        "pagination": {
            "hasMore": bool(next_cursor) if has_more is None else has_more,
            "nextCursor": next_cursor,
        },
        "usageTypeVisible": True,
    }


def client_for(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=5)


def billing_handler(body, calls: list[httpx.Request], *, email: str = ACCOUNT, me_status=200):
    """Answer GetMe with `email` and billing GETs with `body` (a dict or a callable)."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api2.cursor.sh" and request.url.path.endswith("/GetMe"):
            if me_status != 200:
                return httpx.Response(me_status, json={})
            return httpx.Response(200, json={"email": email})
        if request.url.host == "cursor.com" and request.url.path.endswith("/query-billing-items"):
            calls.append(request)
            payload = body(request) if callable(body) else body
            if isinstance(payload, httpx.Response):
                return payload
            return httpx.Response(200, json=payload)
        raise AssertionError(f"unexpected request: {request.method} {request.url.host}")

    return handler


@pytest.fixture
def engine(monkeypatch):
    engine = create_engine("sqlite://", connect_args=SQLITE_CONNECT_ARGS, poolclass=StaticPool)
    configure_sqlite_engine(engine)
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(cloud, "engine", engine)
    monkeypatch.setattr(cloud.time, "time", lambda: NOW_MS / 1000)
    return engine


def stored(engine):
    with Session(engine) as session:
        return list(session.exec(select(UsageEvent)).all()), session.get(XaiCloudState, ACCOUNT)


class TestMapping:
    def test_a_billing_item_becomes_a_usage_event(self):
        event = cloud.event_from_item(item(), ACCOUNT)
        assert event is not None
        assert (event.provider_id, event.account_id, event.account_source) == (
            "xai",
            ACCOUNT,
            "cloud",
        )
        assert event.event_id == "xai-cloud|item_1"
        assert event.source_app == "grok_build"
        assert (event.model_id, event.effort) == ("grok-4.7", "xhigh")
        assert (
            event.tokens_input,
            event.tokens_output,
            event.tokens_cache_read,
            event.tokens_cache_create,
        ) == (1000, 200, 300, 40)
        assert event.kind == "message"
        assert event.cost_usd is None
        assert event.ts == "2027-01-15T07:59:00+00:00"

    def test_product_selects_the_source_app_and_paid_charge_is_kept(self):
        event = cloud.event_from_item(
            item(
                product="grok-bot",
                displayExtras={"model": "claude-sonnet-5-5-high"},
                pricing={"currency": "USD", "contracted": "0.0123000000"},
            ),
            ACCOUNT,
        )
        assert event is not None
        assert (event.source_app, event.model_id, event.effort) == (
            "grok_bot",
            "claude-sonnet-5-5",
            "high",
        )
        assert event.cost_usd == pytest.approx(0.0123)

    @pytest.mark.parametrize(
        "pricing",
        [
            {"currency": "EUR", "contracted": "1.0"},
            {"currency": "USD", "contracted": "-0.5"},
            {"currency": "USD", "contracted": "nope"},
            {"currency": "USD", "contracted": "0.0000000000"},
        ],
    )
    def test_non_usd_or_non_positive_contracted_is_not_a_reported_cost(self, pricing):
        event = cloud.event_from_item(item(pricing=pricing), ACCOUNT)
        assert event is not None and event.cost_usd is None

    @pytest.mark.parametrize(
        "overrides",
        [
            {"billingItemId": None},
            {"eventTime": None},
            {"eventTime": "not-a-time"},
            {
                "usage": {
                    "prompt-text-tokens": "0",
                    "completion-text-tokens": "0",
                    "cached-prompt-text-tokens": "0",
                    "cache-write-text-tokens": "0",
                }
            },
            {"usage": None},
        ],
    )
    def test_items_without_token_meters_are_skipped(self, overrides):
        assert cloud.event_from_item(item(**overrides), ACCOUNT) is None

    def test_negative_tokens_are_clamped(self):
        event = cloud.event_from_item(
            item(
                usage={
                    "prompt-text-tokens": "-5",
                    "completion-text-tokens": "7",
                    "cached-prompt-text-tokens": "-1",
                    "cache-write-text-tokens": "2",
                }
            ),
            ACCOUNT,
        )
        assert event is not None
        assert (
            event.tokens_input,
            event.tokens_output,
            event.tokens_cache_read,
            event.tokens_cache_create,
        ) == (0, 7, 0, 2)

    def test_an_unknown_product_falls_back_to_xai_cloud(self):
        assert cloud.source_app_for("other") == "xai_cloud"
        assert cloud.source_app_for(None) == "xai_cloud"

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("grok-4.7-xhigh-fast", ("grok-4.7-fast", "xhigh")),
            ("grok-4.7-xhigh", ("grok-4.7", "xhigh")),
            ("claude-sonnet-5-5-high", ("claude-sonnet-5-5", "high")),
            ("composer-2.5-fast", ("composer-2.5-fast", None)),
            ("claude-opus-4.7-fast", ("claude-opus-4.7-fast", None)),
            ("grok-bot-default", ("grok-bot-default", None)),
            ("Grok-4.7-XHIGH", ("grok-4.7", "xhigh")),
            (None, ("unknown", None)),
        ],
    )
    def test_model_slugs_are_normalized_for_pricing(self, raw, expected):
        assert cloud.normalize_model(raw) == expected


class TestCookie:
    def test_the_cookie_is_the_jwt_subject_plus_the_key(self):
        token = cursor_token("user_FAKE")
        header = xai_cursor.session_cookie_header(token)
        assert header == f"WorkosCursorSessionToken=user_FAKE%3A%3A{token}"

    def test_a_non_cursor_or_subjectless_token_has_no_cookie(self):
        assert xai_cursor.session_cookie_header(xai_token()) is None
        assert xai_cursor.session_cookie_header(_jwt({"iss": xai_cursor.CURSOR_ISSUER})) is None

    def test_request_headers_carry_the_cookie_and_origin(self):
        headers = cloud.request_headers(cursor_token())
        assert headers["Cookie"].startswith("WorkosCursorSessionToken=")
        assert headers["Origin"] == "https://cursor.com"
        assert headers["Referer"] == "https://cursor.com/dashboard/usage"

    def test_request_headers_refuse_a_non_cursor_login(self):
        with pytest.raises(ValueError):
            cloud.request_headers(xai_token())


class TestFetch:
    async def test_pages_follow_next_cursor_with_the_endpoint_query(self):
        calls: list[httpx.Request] = []
        bodies = [
            page(item("a"), next_cursor="c2"),
            page(item("b")),
        ]

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return httpx.Response(200, json=bodies.pop(0))

        headers = cloud.request_headers(cursor_token())
        report = cloud.CycleReport()
        async with client_for(handler) as client:
            read = await cloud.fetch_items(
                client, headers, start_ms=NOW_MS - 3_600_000, end_ms=NOW_MS, report=report
            )
        assert [i["billingItemId"] for i in read.items] == ["a", "b"]
        assert read.floor_ms == NOW_MS - 3_600_000
        assert report.pages == 2 and not report.capped
        first, second = calls
        assert first.headers["Cookie"] == headers["Cookie"]
        assert dict(first.url.params)["scope"] == "user"
        assert dict(first.url.params)["pageSize"] == "100"
        assert dict(first.url.params)["startTime"] == "2027-01-15T07:00:00.000Z"
        assert dict(first.url.params)["endTime"] == "2027-01-15T08:00:00.000Z"
        assert "cursor" not in dict(first.url.params)
        assert second.url.params["cursor"] == "c2"

    async def test_a_window_over_the_endpoint_limit_is_split_newest_first(self):
        calls: list[httpx.Request] = []
        start = NOW_MS - 75 * 24 * 3600 * 1000

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return httpx.Response(200, json=page())

        report = cloud.CycleReport()
        async with client_for(handler) as client:
            read = await cloud.fetch_items(
                client,
                cloud.request_headers(cursor_token()),
                start_ms=start,
                end_ms=NOW_MS,
                report=report,
            )
        assert read.items == [] and read.floor_ms == start
        assert len(calls) == 3
        ends = [
            datetime.fromisoformat(c.url.params["endTime"].replace("Z", "+00:00")) for c in calls
        ]
        starts = [
            datetime.fromisoformat(c.url.params["startTime"].replace("Z", "+00:00")) for c in calls
        ]
        assert ends[0] == datetime.fromtimestamp(NOW_MS / 1000, tz=UTC)
        for chunk_start, chunk_end in zip(starts, ends, strict=True):
            assert timedelta(0) < chunk_end - chunk_start <= timedelta(days=30)
        assert ends[0] - starts[0] == timedelta(days=30)
        assert starts[0] == ends[1] and starts[1] == ends[2]

    async def test_a_runaway_log_is_capped_and_keeps_the_continuous_floor(self, monkeypatch):
        monkeypatch.setattr(cloud, "MAX_PAGES", 2)
        older = "2027-01-15T07:58:00.000Z"
        bodies = [
            page(item("a", event=ITEM_TS), next_cursor="c"),
            page(item("b", event=older), next_cursor="c"),
        ]

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json=bodies.pop(0))

        report = cloud.CycleReport()
        async with client_for(handler) as client:
            read = await cloud.fetch_items(
                client,
                cloud.request_headers(cursor_token()),
                start_ms=NOW_MS - 3_600_000,
                end_ms=NOW_MS,
                report=report,
            )
        assert len(read.items) == 2 and report.capped
        assert (
            read.floor_ms
            == int(datetime.fromisoformat(older.replace("Z", "+00:00")).timestamp() * 1000) + 1
        )

    @pytest.mark.parametrize(
        "body",
        [
            {"oops": True},
            {"data": [], "pagination": {"hasMore": True, "nextCursor": None}},
            {"data": [], "pagination": {"hasMore": True, "nextCursor": "c"}},
        ],
    )
    async def test_malformed_or_stalled_pagination_is_an_error(self, body):
        async with client_for(lambda _request: httpx.Response(200, json=body)) as client:
            with pytest.raises(ValueError):
                await cloud.fetch_items(
                    client,
                    cloud.request_headers(cursor_token()),
                    start_ms=NOW_MS - 60_000,
                    end_ms=NOW_MS,
                    report=cloud.CycleReport(),
                )

    async def test_an_empty_window_makes_no_request(self):
        calls: list[httpx.Request] = []
        async with client_for(lambda request: calls.append(request)) as client:
            read = await cloud.fetch_items(
                client,
                cloud.request_headers(cursor_token()),
                start_ms=NOW_MS,
                end_ms=NOW_MS,
                report=cloud.CycleReport(),
            )
        assert read.items == [] and read.floor_ms == NOW_MS and calls == []


class TestCollectAccount:
    async def test_items_land_on_the_account_and_a_rerun_adds_nothing(self, engine, monkeypatch):
        monkeypatch.setattr(cloud, "MAX_WINDOW_MS", cloud.RETENTION_MS)
        calls: list[httpx.Request] = []
        body = page(item("a"), item("b", event="2027-01-15T07:58:00.000Z"))
        async with client_for(billing_handler(body, calls)) as client:
            first = await cloud.collect_account(client, ACCOUNT, cursor_token())
            second = await cloud.collect_account(client, ACCOUNT, cursor_token())
        assert (first.outcome, first.inserted, first.events) == ("ok", 2, 2)
        assert (second.outcome, second.inserted, second.events) == ("ok", 0, 2)
        events, state = stored(engine)
        assert {e.account_id for e in events} == {ACCOUNT}
        assert {e.sidecar_id for e in events} == {"xai-cloud"}
        assert {e.attribution_source for e in events} == {"cloud"}
        assert {e.source_app for e in events} == {"grok_build"}
        assert sum(e.tokens_input for e in events) == 2000
        assert state is not None
        assert state.high_water_ms == NOW_MS
        assert state.covered_since_ms == NOW_MS - cloud.RETENTION_MS
        assert (state.cycles, state.last_outcome, state.consecutive_failures) == (2, "ok", 0)
        starts = [
            datetime.fromisoformat(c.url.params["startTime"].replace("Z", "+00:00")) for c in calls
        ]
        first_start = datetime.fromtimestamp((NOW_MS - cloud.RETENTION_MS) / 1000, tz=UTC)
        second_start = datetime.fromtimestamp((NOW_MS - cloud.OVERLAP_MS) / 1000, tz=UTC)
        assert starts == [first_start, second_start]

    async def test_an_identity_mismatch_reads_nothing(self, engine):
        calls: list[httpx.Request] = []
        async with client_for(
            billing_handler(page(item()), calls, email="other@example.com")
        ) as client:
            report = await cloud.collect_account(client, ACCOUNT, cursor_token())
        assert report.outcome == "account_mismatch"
        assert calls == []
        events, state = stored(engine)
        assert events == []
        assert state is not None and state.last_outcome == "account_mismatch"

    @pytest.mark.parametrize(
        ("me_status", "outcome"), [(401, "session_invalid"), (500, "api_error")]
    )
    async def test_a_refused_identity_check_is_recorded(self, engine, me_status, outcome):
        calls: list[httpx.Request] = []
        async with client_for(billing_handler(page(item()), calls, me_status=me_status)) as client:
            report = await cloud.collect_account(client, ACCOUNT, cursor_token())
        assert report.outcome == outcome and calls == []
        events, state = stored(engine)
        assert events == [] and state.last_outcome == outcome

    async def test_a_failed_billing_read_is_recorded_not_raised(self, engine):
        calls: list[httpx.Request] = []

        def refuse(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return httpx.Response(500, json={})

        async with client_for(billing_handler(refuse, calls)) as client:
            report = await cloud.collect_account(client, ACCOUNT, cursor_token())
        assert report.outcome == "api_error"
        events, state = stored(engine)
        assert events == [] and state.last_outcome == "api_error"
        assert state.consecutive_failures == 1

    async def test_a_direct_xai_login_has_no_cloud_events(self, engine):
        calls: list[httpx.Request] = []
        async with client_for(billing_handler(page(item()), calls)) as client:
            report = await cloud.collect_account(client, ACCOUNT, xai_token())
        assert report.outcome == "no_credentials"
        assert calls == []
        assert stored(engine) == ([], None)

    async def test_an_account_with_stored_unified_sidecar_events_starts_from_now(self, engine):
        calls: list[httpx.Request] = []
        with Session(engine) as session:
            session.add(
                UsageEvent(
                    provider_id="xai",
                    account_id=ACCOUNT,
                    source_app="xai_cli",
                    sidecar_id="laptop",
                    credential_origin="file:/home/a/.grok/auth.json#abc123",
                    event_id="xai|grok|s|p|m",
                    ts=datetime.fromtimestamp((NOW_MS - 3600_000) / 1000, tz=UTC),
                    model_id="grok-4.7",
                )
            )
            session.commit()
        async with client_for(billing_handler(page(), calls)) as client:
            report = await cloud.collect_account(client, ACCOUNT, cursor_token())
        assert report.outcome == "ok"
        assert calls == []  # reads from now, so the empty window makes no request
        events, state = stored(engine)
        assert len(events) == 1
        assert state.covered_since_ms == NOW_MS and state.backfill_from_ms == 0

    async def test_a_failure_after_a_long_pause_opens_the_hole_at_the_lapse(self, engine):
        last_good = NOW_MS / 1000 - 3 * 24 * 3600
        high_water = int(last_good * 1000)
        lapse_ms = high_water + coverage_mod.FRESH_SECONDS * 1000
        covered_since = high_water - 7 * 24 * 3600 * 1000
        sidecar_ts = lapse_ms + 3600_000
        calls: list[httpx.Request] = []
        with Session(engine) as session:
            session.add(
                XaiCloudState(
                    account_id=ACCOUNT,
                    high_water_ms=high_water,
                    covered_since_ms=covered_since,
                    cycles=1,
                    last_cycle_at=last_good,
                    last_outcome="ok",
                )
            )
            session.add(
                UsageEvent(
                    provider_id="xai",
                    account_id=ACCOUNT,
                    source_app="xai_cli",
                    sidecar_id="laptop",
                    credential_origin="file:/home/a/.grok/auth.json#abc123",
                    event_id="sidecar-pause",
                    ts=datetime.fromtimestamp(sidecar_ts / 1000, tz=UTC),
                    model_id="grok-4.7",
                )
            )
            session.commit()
        async with client_for(billing_handler(httpx.Response(500, json={}), calls)) as client:
            failed = await cloud.collect_account(client, ACCOUNT, cursor_token())
        assert failed.outcome == "api_error"
        _events, state = stored(engine)
        assert state is not None and state.last_outcome == "api_error"
        assert coverage_mod.holes_of(state) == ((lapse_ms, 0),)
        before_hole = iso_ms(high_water + 3600_000)
        in_hole = iso_ms(sidecar_ts)
        async with client_for(
            billing_handler(
                page(item("before-hole", event=before_hole), item("in-hole", event=in_hole)),
                calls,
            )
        ) as client:
            recovered = await cloud.collect_account(client, ACCOUNT, cursor_token())
        assert recovered.outcome == "ok"
        events, state = stored(engine)
        assert {e.event_id for e in events} == {"sidecar-pause", "xai-cloud|before-hole"}
        assert state is not None and coverage_mod.holes_of(state) == ((lapse_ms, NOW_MS),)

    async def test_a_capped_first_read_schedules_backfill_for_the_unread_stretch(
        self, engine, monkeypatch
    ):
        monkeypatch.setattr(cloud, "MAX_PAGES", 1)
        monkeypatch.setattr(cloud, "MAX_WINDOW_MS", cloud.RETENTION_MS)
        normal_ts = "2027-01-15T07:00:00.000Z"
        calls: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "api2.cursor.sh":
                return httpx.Response(200, json={"email": ACCOUNT})
            calls.append(request)
            end = datetime.fromisoformat(request.url.params["endTime"].replace("Z", "+00:00"))
            if end == datetime.fromtimestamp(NOW_MS / 1000, tz=UTC):
                return httpx.Response(
                    200, json=page(item("new", event=normal_ts), next_cursor="c2")
                )
            # The backfill step fails so the scheduled state stays observable.
            return httpx.Response(200, json={"oops": True})

        async with client_for(handler) as client:
            report = await cloud.collect_account(client, ACCOUNT, cursor_token())
        assert report.outcome == "truncated"
        events, state = stored(engine)
        assert {e.event_id for e in events} == {"xai-cloud|new"}
        assert (
            state.covered_since_ms
            == int(datetime.fromisoformat(normal_ts.replace("Z", "+00:00")).timestamp() * 1000) + 1
        )
        assert state.backfill_from_ms == NOW_MS - cloud.RETENTION_MS

    async def test_a_scheduled_backfill_replaces_unified_sidecar_rows(self, engine, monkeypatch):
        monkeypatch.setattr(cloud, "MAX_PAGES", 1)
        monkeypatch.setattr(cloud, "MAX_WINDOW_MS", cloud.RETENTION_MS)
        normal_ts = "2027-01-15T07:59:00.000Z"
        old_ts = "2027-01-14T07:00:00.000Z"
        calls: list[httpx.Request] = []

        def body(request: httpx.Request) -> dict:
            end = datetime.fromisoformat(request.url.params["endTime"].replace("Z", "+00:00"))
            if end == datetime.fromtimestamp(NOW_MS / 1000, tz=UTC):
                return page(item("new", event=normal_ts))
            return page(item("old", event=old_ts))

        with Session(engine) as session:
            session.add(
                XaiCloudState(
                    account_id=ACCOUNT,
                    high_water_ms=NOW_MS,
                    covered_since_ms=int(
                        datetime.fromisoformat(normal_ts.replace("Z", "+00:00")).timestamp() * 1000
                    ),
                    backfill_from_ms=NOW_MS - cloud.RETENTION_MS,
                    cycles=1,
                    last_cycle_at=NOW_MS / 1000,
                    last_outcome="truncated",
                )
            )
            for event_id, origin in (
                ("unified-sidecar", "file:/home/a/.grok/auth.json#abc123"),
                ("direct-sidecar", "path:/home/a/.grok/auth.json#abc123"),
            ):
                session.add(
                    UsageEvent(
                        provider_id="xai",
                        account_id=ACCOUNT,
                        source_app="xai_cli",
                        sidecar_id="laptop",
                        credential_origin=origin,
                        event_id=event_id,
                        ts=datetime.fromtimestamp((NOW_MS - 2 * 24 * 3600 * 1000) / 1000, tz=UTC),
                        model_id="grok-4.7",
                    )
                )
            session.commit()
        async with client_for(billing_handler(body, calls)) as client:
            report = await cloud.collect_account(client, ACCOUNT, cursor_token())
        assert report.outcome == "ok"
        assert report.inserted == 2  # one new item, one backfilled item
        events, state = stored(engine)
        ids = {e.event_id for e in events}
        assert {"xai-cloud|new", "xai-cloud|old", "direct-sidecar"} <= ids
        assert "unified-sidecar" not in ids
        assert state.covered_since_ms == NOW_MS - cloud.RETENTION_MS
        assert state.backfill_from_ms == 0

    async def test_a_capped_steady_state_read_schedules_a_pending_gap(self, engine, monkeypatch):
        monkeypatch.setattr(cloud, "MAX_PAGES", 1)
        high_water = NOW_MS - 600_000
        floor = NOW_MS - 29_999
        covered_since = NOW_MS - 7 * 24 * 3600 * 1000
        calls: list[httpx.Request] = []
        with Session(engine) as session:
            session.add(
                XaiCloudState(
                    account_id=ACCOUNT,
                    high_water_ms=high_water,
                    covered_since_ms=covered_since,
                    cycles=1,
                    last_cycle_at=NOW_MS / 1000,
                    last_outcome="ok",
                )
            )
            session.commit()

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "api2.cursor.sh":
                return httpx.Response(200, json={"email": ACCOUNT})
            calls.append(request)
            end = datetime.fromisoformat(request.url.params["endTime"].replace("Z", "+00:00"))
            if end == datetime.fromtimestamp(NOW_MS / 1000, tz=UTC):
                return httpx.Response(
                    200, json=page(item("new", event=iso_ms(NOW_MS - 30_000)), next_cursor="c2")
                )
            # The pending-gap read fails so the scheduled state stays observable.
            return httpx.Response(200, json={"oops": True})

        async with client_for(handler) as client:
            report = await cloud.collect_account(client, ACCOUNT, cursor_token())
        assert report.outcome == "truncated"
        events, state = stored(engine)
        assert {e.event_id for e in events} == {"xai-cloud|new"}
        assert state is not None
        assert cloud.pending_gaps_of(state) == ((high_water, floor),)
        assert state.high_water_ms == NOW_MS
        assert coverage_mod.holes_of(state) == ()
        with Session(engine) as session:
            cov = coverage_mod.cloud_coverage(session, now=NOW_MS / 1000)
            assert cov.covers(ACCOUNT, high_water + 1000, account_known=True)

    async def test_a_pending_gap_read_fills_the_gap_and_replaces_sidecar_rows(self, engine):
        high_water = NOW_MS - 600_000
        gap_end = NOW_MS - 300_000
        covered_since = NOW_MS - 7 * 24 * 3600 * 1000
        gap_ts = iso_ms(high_water + 60_000)
        calls: list[httpx.Request] = []
        with Session(engine) as session:
            session.add(
                XaiCloudState(
                    account_id=ACCOUNT,
                    high_water_ms=high_water,
                    covered_since_ms=covered_since,
                    pending_gaps_json=json.dumps([[high_water, gap_end]]),
                    cycles=1,
                    last_cycle_at=NOW_MS / 1000,
                    last_outcome="truncated",
                )
            )
            for event_id, origin in (
                ("unified-sidecar", "file:/home/a/.grok/auth.json#abc123"),
                ("direct-sidecar", "path:/home/a/.grok/auth.json#abc123"),
            ):
                session.add(
                    UsageEvent(
                        provider_id="xai",
                        account_id=ACCOUNT,
                        source_app="xai_cli",
                        sidecar_id="laptop",
                        credential_origin=origin,
                        event_id=event_id,
                        ts=datetime.fromtimestamp((high_water + 60_000) / 1000, tz=UTC),
                        model_id="grok-4.7",
                    )
                )
            session.commit()

        def body(request: httpx.Request) -> dict:
            end = datetime.fromisoformat(request.url.params["endTime"].replace("Z", "+00:00"))
            end_ms = int(end.timestamp() * 1000)
            if end_ms == NOW_MS:
                return page(item("new", event=iso_ms(NOW_MS - 1000)))
            assert end_ms == gap_end
            return page(item("gap", event=gap_ts))

        async with client_for(billing_handler(body, calls)) as client:
            report = await cloud.collect_account(client, ACCOUNT, cursor_token())
        assert report.outcome == "ok"
        events, state = stored(engine)
        ids = {e.event_id for e in events}
        assert {"xai-cloud|new", "xai-cloud|gap", "direct-sidecar"} <= ids
        assert "unified-sidecar" not in ids
        assert state is not None and cloud.pending_gaps_of(state) == ()

    async def test_a_good_cycle_retires_only_unified_pending_copies(self, engine):
        calls: list[httpx.Request] = []
        with Session(engine) as session:
            for event_id, origin in (
                ("held-unified", "file:/home/a/.grok/auth.json#abc123"),
                ("held-direct", "path:/home/a/.grok/auth.json#abc123"),
            ):
                session.add(
                    PendingUsageEvent(
                        provider_id="xai",
                        event_id=event_id,
                        sidecar_id="laptop",
                        ts=datetime.fromtimestamp((NOW_MS - 1000) / 1000, tz=UTC),
                        payload_json=json.dumps(
                            {"source_app": "xai_cli", "credential_origin": origin}
                        ),
                    )
                )
            session.commit()
        async with client_for(billing_handler(page(item()), calls)) as client:
            report = await cloud.collect_account(client, ACCOUNT, cursor_token())
        assert report.outcome == "ok"
        with Session(engine) as session:
            left = {p.event_id for p in session.exec(select(PendingUsageEvent)).all()}
        assert left == {"held-direct"}

    def test_overlap_window_selects_only_the_accounts_unified_sidecar_rows(self, engine):
        with Session(engine) as session:
            for name, origin, account in (
                ("unified", "file:/h/auth.json#a", ACCOUNT),
                ("direct", "path:/h/auth.json#a", ACCOUNT),
                ("other", "file:/h/auth.json#b", "b@example.com"),
            ):
                session.add(
                    UsageEvent(
                        provider_id="xai",
                        account_id=account,
                        source_app="xai_cli",
                        sidecar_id="laptop",
                        credential_origin=origin,
                        event_id=name,
                        ts=datetime.fromtimestamp((NOW_MS - 3600_000) / 1000, tz=UTC),
                        model_id="grok-4.7",
                    )
                )
            session.commit()
            deleted, touched = overlap.replace_sidecar_window(
                session, ACCOUNT, NOW_MS - 86_400_000, NOW_MS
            )
            session.commit()
            left = {e.event_id for e in session.exec(select(UsageEvent)).all()}
        assert deleted == 1 and touched == {("xai", ACCOUNT)}
        assert left == {"direct", "other"}


class TestCollectAll:
    async def test_skips_direct_logins_and_lapses_coverage_for_lost_credentials(
        self, engine, monkeypatch
    ):
        calls: list[httpx.Request] = []

        async def candidates(_provider):
            return [
                {
                    "source_id": "src_a",
                    "account_slot": ACCOUNT,
                    "tokens": {"xai_access": cursor_token()},
                },
                {
                    "source_id": "src_b",
                    "account_slot": "b@example.com",
                    "tokens": {"xai_access": xai_token()},
                },
            ]

        monkeypatch.setattr(cloud.token_cache, "get_account_source_candidates", candidates)
        with Session(engine) as session:
            session.add(
                XaiCloudState(
                    account_id="b@example.com",
                    covered_since_ms=NOW_MS - 1000,
                    high_water_ms=NOW_MS,
                    last_outcome="ok",
                    last_cycle_at=NOW_MS / 1000,
                )
            )
            session.commit()
        async with client_for(billing_handler(page(item()), calls)) as client:
            reports = await cloud.collect_all(client)
        assert reports[ACCOUNT].outcome == "ok"
        assert reports["b@example.com"].outcome == "no_credentials"
        with Session(engine) as session:
            state_b = session.get(XaiCloudState, "b@example.com")
            assert state_b is not None and state_b.last_outcome == "no_credentials"
            assert json.loads(state_b.holes_json or "[]")[-1][1] == 0
