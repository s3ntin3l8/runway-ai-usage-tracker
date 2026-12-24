# ruff: noqa: F811 — the shared console-test `engine` fixture is imported, then requested by name
"""Replacing an account's sidecar OpenCode history with the console log (the
`opencode_console_overlap` fixer): plan counts, the scheduling apply, and the collector's swap."""

from datetime import UTC, datetime

import httpx
import pytest
from sqlmodel import Session, select

from app.models.db import (
    CredentialSource,
    OpenCodeConsoleState,
    ProviderConfig,
    UsageEvent,
    UsagePeriodRollup,
)
from app.services import opencode_console_events as console
from app.services.data_health.registry import get_check
from app.services.maintenance.opencode_console_overlap import (
    apply_opencode_console_overlap,
    plan_opencode_console_overlap,
)
from tests.unit.test_opencode_console_events import (  # noqa: F401 — engine is a fixture
    NOW_MS,
    FakeCollector,
    client_for,
    engine,
    item,
)

ACCOUNT = "a@example.com"
DAY = 24 * 3600 * 1000
COVERED = NOW_MS - 10 * DAY  # the console has read from here on
BACKFILL = NOW_MS - 20 * DAY


def _ev(session, event_id, ts_ms, *, account=ACCOUNT, sidecar="dev-01", raw=None, tokens=100):
    session.add(
        UsageEvent(
            provider_id="opencode",
            account_id=account,
            sidecar_id=sidecar,
            event_id=event_id,
            ts=datetime.fromtimestamp(ts_ms / 1000, tz=UTC),
            kind="message",
            model_id="deepseek-v4.1-flash",
            tokens_input=tokens,
            cost_usd=0.01,
            raw_provider_id=raw,
            attribution_source="default",
        )
    )


def _enable(session, account=ACCOUNT, **overrides):
    session.add(ProviderConfig(provider_id="opencode", account_id=account, **overrides))
    session.commit()


def _state(session, *, configured=True, **overrides):
    if configured:
        _enable(session)
    base = {
        "account_id": ACCOUNT,
        "high_water_ms": NOW_MS - 1000,
        "covered_since_ms": COVERED,
        "last_outcome": "ok",
        "last_cycle_at": NOW_MS / 1000,
    }
    session.add(OpenCodeConsoleState(**{**base, **overrides}))
    session.commit()


def _seed_history(session):
    """Three replaceable rows plus one of every kind that must stay."""
    for i, offset in enumerate((20, 15, 12)):
        _ev(session, f"sc{i}", NOW_MS - offset * DAY)
    _ev(session, "zen", NOW_MS - 15 * DAY, raw="opencode-zen")
    _ev(session, "console", NOW_MS - 15 * DAY, sidecar="opencode-console")
    _ev(session, "go-raw", NOW_MS - 14 * DAY, raw="opencode-go")
    _ev(session, "other", NOW_MS - 15 * DAY, account="b@example.com")
    _ev(session, "newer", NOW_MS - 5 * DAY)  # inside the console's window
    _ev(session, "ancient", NOW_MS - 45 * DAY)  # beyond the 30-day retention
    session.commit()


@pytest.fixture
def session(engine):  # noqa: F811
    with Session(engine) as s:
        yield s


def _ids(source):
    if isinstance(source, Session):
        return {e.event_id for e in source.exec(select(UsageEvent)).all()}
    with Session(source) as s:
        return _ids(s)


def _console_log(started, *, fail_below=False):
    """A console holding one request per ``started`` (ms), filtering and paging like the real one:
    newest first, ``since``/``until``/``limit``, an offset cursor. ``fail_below`` makes reads with
    ``until`` (the backfill's) answer 500."""
    log = [item(f"r{i}", started=ts) for i, ts in enumerate(sorted(started, reverse=True), 1)]
    calls: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/orgs/current"):
            return httpx.Response(200, json={"userId": "u1"})
        q = dict(request.url.params)
        calls.append(q)
        if fail_below and "until" in q:
            return httpx.Response(500, json={})
        found = [
            i for i in log if int(q["since"]) <= i["startedAt"] < int(q.get("until", NOW_MS + DAY))
        ]
        start, limit = int(q.get("cursor", 0)), int(q["limit"])
        more = str(start + limit) if start + limit < len(found) else None
        return httpx.Response(200, json={"items": found[start : start + limit], "nextCursor": more})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), calls


async def _cycle(client):
    return await console.collect_account(client, FakeCollector())


def _progress(engine):
    with Session(engine) as s:
        state = s.get(OpenCodeConsoleState, ACCOUNT)
        return state.backfill_from_ms, state.covered_since_ms


class TestPlanAndApply:
    def test_the_plan_counts_only_this_accounts_sidecar_go_rows_before_the_window(self, session):
        _seed_history(session)
        _state(session)
        [plan] = plan_opencode_console_overlap(session, now_ms=NOW_MS)
        assert (plan.account_id, plan.events, plan.tokens) == (ACCOUNT, 4, 400)
        assert plan.cost_usd == pytest.approx(0.04)
        assert plan.covered_since_ms == COVERED
        assert abs(plan.backfill_from_ms - (NOW_MS - 20 * DAY)) <= 1  # the oldest row it replaces

    def test_no_state_or_a_failed_account_or_nothing_to_replace_is_not_a_finding(self, session):
        _seed_history(session)
        assert plan_opencode_console_overlap(session, now_ms=NOW_MS) == []
        _state(session, last_outcome="session_invalid")
        assert plan_opencode_console_overlap(session, now_ms=NOW_MS) == []

    def test_a_console_that_already_covers_the_retention_has_nothing_to_replace(self, session):
        _seed_history(session)
        _state(session, covered_since_ms=NOW_MS - 31 * DAY)
        assert plan_opencode_console_overlap(session, now_ms=NOW_MS) == []

    def test_apply_only_sets_the_flag(self, session):
        _seed_history(session)
        _state(session)
        before = _ids(session)
        result = apply_opencode_console_overlap(session, ACCOUNT, now_ms=NOW_MS)
        assert result.scheduled
        state = session.get(OpenCodeConsoleState, ACCOUNT)
        assert abs(state.backfill_from_ms - (NOW_MS - 20 * DAY)) <= 1
        assert (state.covered_since_ms, state.high_water_ms) == (COVERED, NOW_MS - 1000)
        assert _ids(session) == before

    def test_the_check_previews_and_schedules_through_the_data_health_contract(self, session):
        _seed_history(session)
        _state(session)
        check = get_check("opencode_console_overlap")
        report = check.detect(session)
        assert (report.total_count, [g.key for g in report.groups]) == (4, [ACCOUNT])
        assert report.groups[0].fixable
        plan = check.plan(session, ACCOUNT, {})
        assert "Replace 4 sidecar event(s)" in plan.summary
        result, hooks = check.apply(session, ACCOUNT, {})
        assert result.counts == {"scheduled": 1} and hooks == []

    def test_a_hole_is_left_alone_and_a_disabled_account_is_not_listed(self, session):
        _seed_history(session)
        hole = (NOW_MS - 16 * DAY, NOW_MS - 13 * DAY)  # holds the 15- and 14-day rows
        _state(session, hole_start_ms=hole[0], hole_end_ms=hole[1])
        [plan] = plan_opencode_console_overlap(session, now_ms=NOW_MS)
        assert plan.events == 2  # the 20- and 12-day rows
        session.get(ProviderConfig, 1).enabled = False
        session.commit()
        assert plan_opencode_console_overlap(session, now_ms=NOW_MS) == []
        assert not apply_opencode_console_overlap(session, ACCOUNT, now_ms=NOW_MS).scheduled

    def test_a_sidecar_discovered_account_without_a_config_is_listed(self, session):
        _seed_history(session)
        _state(session, configured=False)
        assert plan_opencode_console_overlap(session, now_ms=NOW_MS) == []
        session.add(
            CredentialSource(
                provider_id="opencode",
                account_id=ACCOUNT,
                source_id="s1",
                source_type="sidecar",
                source_label="dev-01",
            )
        )
        session.commit()
        assert [p.account_id for p in plan_opencode_console_overlap(session, now_ms=NOW_MS)] == [
            ACCOUNT
        ]

    def test_the_backfill_column_is_added_to_existing_databases(self):
        from app.core.db import _DEFERRED_COLUMNS

        assert (
            "opencode_console_state",
            "backfill_from_ms",
            "INTEGER NOT NULL DEFAULT 0",
        ) in _DEFERRED_COLUMNS


class TestCollectorSwap:
    async def test_a_flagged_backfill_replaces_the_sidecar_rows_with_the_consoles(self, engine):
        with Session(engine) as s:
            _seed_history(s)
            _state(s, backfill_from_ms=BACKFILL)
            # the sidecar rows are in the rollups too, so the swap must rebuild them
            from app.services.maintenance.rollups import rebuild_rollups_for_pairs

            rebuild_rollups_for_pairs(s, {("opencode", ACCOUNT)})
            s.commit()
        client, calls = _console_log([NOW_MS - 18 * DAY, NOW_MS - 14 * DAY])
        async with client:
            report = await _cycle(client)
        assert (report.outcome, report.inserted) == ("ok", 2)
        # the normal read, then one step below the covered window
        [normal, step] = calls
        assert "until" not in normal
        assert (int(step["since"]), int(step["until"])) == (BACKFILL, COVERED + 1)
        # none of the sidecar rows survive; Zen, console, other account, newer and ancient do
        assert _ids(engine) == {
            "zen",
            "console",
            "other",
            "newer",
            "ancient",
            "opencode-console|r1",
            "opencode-console|r2",
        }
        with Session(engine) as s:
            state = s.get(OpenCodeConsoleState, ACCOUNT)
            assert (state.backfill_from_ms, state.covered_since_ms) == (0, BACKFILL)
            rollup = s.exec(
                select(UsagePeriodRollup).where(
                    UsagePeriodRollup.account_id == ACCOUNT,
                    UsagePeriodRollup.period_type == "lifetime",
                    UsagePeriodRollup.model_id == "",
                    UsagePeriodRollup.sidecar_id == "",
                )
            ).all()
            events = s.exec(
                select(UsageEvent).where(
                    UsageEvent.provider_id == "opencode", UsageEvent.account_id == ACCOUNT
                )
            ).all()
        assert sum(r.tokens_input for r in rollup) == sum(e.tokens_input for e in events)
        # completed: nothing left to do, so a second apply is a no-op
        with Session(engine) as s:
            assert plan_opencode_console_overlap(s, now_ms=NOW_MS) == []
            assert not apply_opencode_console_overlap(s, ACCOUNT, now_ms=NOW_MS).scheduled

    @pytest.mark.parametrize("status", [401, 500])
    async def test_a_failing_cycle_deletes_nothing_and_keeps_the_flag(self, engine, status):
        with Session(engine) as s:
            _seed_history(s)
            _state(s, backfill_from_ms=BACKFILL)
        before = _ids(engine)
        async with client_for({}, [], status=status) as client:
            report = await console.collect_account(client, FakeCollector())
        assert report.outcome != "ok"
        assert _ids(engine) == before
        with Session(engine) as s:
            state = s.get(OpenCodeConsoleState, ACCOUNT)
            assert (state.backfill_from_ms, state.covered_since_ms) == (BACKFILL, COVERED)

    async def test_a_capped_backfill_continues_over_cycles_until_it_reaches_the_target(
        self, engine, monkeypatch
    ):
        monkeypatch.setattr(console, "MAX_PAGES", 1)
        monkeypatch.setattr(console, "PAGE_SIZE", 2)
        with Session(engine) as s:
            _seed_history(s)
            _state(s, backfill_from_ms=BACKFILL)
        client, calls = _console_log([NOW_MS - d * DAY for d in (13, 14, 18)])
        async with client:
            await _cycle(client)
            # one step: back to the 14-day request only, so the 15/20-day rows stay
            assert _progress(engine) == (BACKFILL, NOW_MS - 14 * DAY)
            ids = _ids(engine)
            assert {"sc0", "sc1"} <= ids and "sc2" not in ids
            await _cycle(client)
        assert _progress(engine) == (0, BACKFILL)
        ids = _ids(engine)
        assert not {"sc0", "sc1", "sc2", "go-raw"} & ids
        assert {f"opencode-console|r{i}" for i in (1, 2, 3)} | {"newer", "ancient"} <= ids
        # each step reads only below what the last one covered
        assert [int(c["until"]) for c in calls if "until" in c] == [
            COVERED + 1,
            NOW_MS - 14 * DAY + 1,
        ]

    async def test_a_failing_backfill_step_keeps_the_account_healthy_and_the_rows(self, engine):
        with Session(engine) as s:
            _seed_history(s)
            _state(s, backfill_from_ms=BACKFILL)
        before = _ids(engine)
        client, _calls = _console_log([NOW_MS - 18 * DAY], fail_below=True)
        async with client:
            report = await _cycle(client)
        assert report.outcome == "ok"
        assert _ids(engine) == before
        assert _progress(engine) == (BACKFILL, COVERED)
        with Session(engine) as s:
            state = s.get(OpenCodeConsoleState, ACCOUNT)
            assert (state.last_outcome, state.hole_start_ms) == ("ok", 0)

    async def test_a_first_read_cut_short_by_the_cap_backfills_the_rest(self, engine, monkeypatch):
        monkeypatch.setattr(console, "MAX_PAGES", 1)
        monkeypatch.setattr(console, "PAGE_SIZE", 2)
        with Session(engine) as s:
            _enable(s)
        client, _calls = _console_log([NOW_MS - d * DAY for d in (2, 9, 17, 25)])
        async with client:
            await _cycle(client)
            assert _progress(engine) == (NOW_MS - 30 * DAY, NOW_MS - 17 * DAY)
            await _cycle(client)
        assert _ids(engine) == {f"opencode-console|r{i}" for i in (1, 2, 3, 4)}
        assert _progress(engine) == (0, NOW_MS - 30 * DAY)

    async def test_a_flag_with_nothing_left_below_the_window_is_cleared(self, engine):
        with Session(engine) as s:
            _seed_history(s)
            _state(s, backfill_from_ms=COVERED)
        before = _ids(engine)
        client, calls = _console_log([NOW_MS - 18 * DAY])
        async with client:
            await _cycle(client)
        assert [c for c in calls if "until" in c] == []
        assert _ids(engine) == before
        assert _progress(engine) == (0, COVERED)

    async def test_the_swap_leaves_sidecar_rows_inside_a_hole(self, engine):
        hole = (NOW_MS - 16 * DAY, NOW_MS - 13 * DAY)
        with Session(engine) as s:
            _seed_history(s)
            _state(s, backfill_from_ms=BACKFILL, hole_start_ms=hole[0], hole_end_ms=hole[1])
        client, _calls = _console_log([NOW_MS - 18 * DAY])
        async with client:
            await _cycle(client)
        ids = _ids(engine)
        assert {"sc1", "go-raw"} <= ids  # 15 and 14 days: in the hole
        assert not ({"sc0", "sc2"} & ids)
