"""Tests for app/services/maintenance/reasoning_double_count.py."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import select

from app.api.endpoints.fleet_pending_events import _promote_pending_event_rows
from app.models.db import (
    PendingUsageEvent,
    ProviderConfig,
    UsageEvent,
    UsagePeriodRollup,
    UsageWindow,
)
from app.services.cost_calculator import compute_event_cost_breakdown
from app.services.data_health.checks.reasoning_double_count import ReasoningDoubleCountCheck
from app.services.event_ingestor import EventIngestor
from app.services.maintenance import reasoning_double_count as repair
from app.services.maintenance.reasoning_double_count import (
    FIX_EPOCH,
    apply_reasoning_double_count,
    is_raw_release,
    plan_reasoning_double_count,
)
from app.services.window_closer import close_window
from scripts import split_reasoning_tokens as cli
from tests.unit.test_event_ingestor import _make_push, _seeded_session

ACCOUNT = "u@codex.test"
TS = datetime(2026, 5, 8, 10, 0, tzinfo=UTC)


def _push(n: int, output: int = 300, **kw):
    base = {
        "provider_id": "chatgpt",
        "source_app": "codex",
        "account_id": ACCOUNT,
        "model_id": "gpt-5-codex",
        "tokens_output": output,
        "tokens_reasoning": 200,
    }
    base.update(kw)
    ts = (TS + timedelta(minutes=n)).isoformat()
    return _make_push(f"rollout-a|line_{n}", ts, **base)


def _ingest(session, pushes, version="3.3.2", sidecar_id="host"):
    EventIngestor(session).ingest(pushes, sidecar_id=sidecar_id, sidecar_version=version)


def _events(session):
    session.expire_all()
    return {e.event_id: e for e in session.exec(select(UsageEvent))}


def _close(session):
    close_window(
        session,
        provider_id="chatgpt",
        account_id=ACCOUNT,
        window_type="session",
        window_start=TS - timedelta(hours=1),
        window_end=TS + timedelta(hours=4),
        limit_value=100.0,
        pct_used=40.0,
    )
    session.commit()


def _derived(session):
    session.expire_all()
    events = session.exec(select(UsageEvent)).all()
    output = sum(e.tokens_output for e in events)
    cost = sum(e.cost_usd for e in events)
    rollups = [
        r
        for r in session.exec(select(UsagePeriodRollup))
        if r.period_type == "lifetime" and r.model_id == "" and r.sidecar_id == ""
    ]
    windows = [
        w for w in session.exec(select(UsageWindow)) if w.model_id == "" and w.sidecar_id == ""
    ]
    assert sum(r.tokens_output for r in rollups) == output
    assert sum(r.cost_usd for r in rollups) == pytest.approx(cost)
    assert [w.tokens_output for w in windows] == [output]
    assert windows[0].cost_usd == pytest.approx(cost)
    assert (windows[0].limit_value, windows[0].pct_used) == (100.0, 40.0)
    return output, cost


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        ("3.3.2", True),
        ("v3.0.0", True),
        ("3.3.3", False),
        ("3.4.0", False),
        ("3.3.2+edge.abc1234", False),
        ("3.3.2-beta.1", False),
        (None, False),
        ("", False),
    ],
)
def test_only_a_plain_old_release_is_proof_of_raw_counts(version, expected):
    assert is_raw_release(version) is expected


def test_repairs_a_mix_once_and_keeps_derived_tables_in_step():
    with _seeded_session() as session:
        _ingest(session, [_push(1)])  # old sidecar
        _ingest(session, [_push(2, output=100, reasoning_split=True)], "3.3.2+edge.abc")
        _ingest(session, [_push(3, output=100)], "3.3.2+edge.abc")  # unproven
        _close(session)
        output_before, cost_before = _derived(session)

        plan = plan_reasoning_double_count(session)
        assert (plan.events, plan.tokens, plan.unproven) == (1, 200, 1)
        assert _derived(session) == (output_before, cost_before)  # planning writes nothing

        result = apply_reasoning_double_count(session)
        assert (result.events_updated, result.rollup_pairs_rebuilt) == (1, 1)
        assert result.windows_rebuilt == 1
        events = _events(session)
        assert [events[f"rollout-a|line_{n}"].tokens_output for n in (1, 2, 3)] == [100] * 3
        fixed = events["rollout-a|line_1"]
        expected = compute_event_cost_breakdown(
            session,
            provider_id="chatgpt",
            model_id="gpt-5-codex",
            ts=fixed.ts,
            tokens_input=fixed.tokens_input,
            tokens_output=100,
            tokens_cache_read=0,
            tokens_cache_create=0,
            tokens_reasoning=200,
        )
        assert expected.total > 0
        assert fixed.cost_usd == pytest.approx(expected.total)
        assert fixed.cost_output == pytest.approx(expected.output)
        output, cost = _derived(session)
        assert output == output_before - 200
        assert cost < cost_before

        again = apply_reasoning_double_count(session)
        assert (again.events_updated, again.rollup_pairs_rebuilt) == (0, 0)
        assert _derived(session) == (output, cost)
        assert plan_reasoning_double_count(session).work == 0


def test_rows_stored_before_the_marker_are_judged_by_ingest_time():
    with _seeded_session() as session:
        _ingest(session, [_push(1), _push(2)], version=None)
        old = _events(session)["rollout-a|line_1"]
        old.ingested_at = FIX_EPOCH - timedelta(seconds=1)
        session.add(old)
        session.commit()

        assert apply_reasoning_double_count(session).events_updated == 1
        events = _events(session)
        assert events["rollout-a|line_1"].tokens_output == 100
        assert events["rollout-a|line_2"].tokens_output == 300


def test_only_clients_that_count_reasoning_inside_output_are_touched():
    with _seeded_session() as session:
        _ingest(
            session,
            [
                # OpenCode's buckets were always disjoint, also under chatgpt.
                _make_push(
                    "msg_oc",
                    provider_id="chatgpt",
                    source_app="opencode",
                    account_id=ACCOUNT,
                    tokens_output=300,
                    tokens_reasoning=200,
                ),
                _make_push(
                    "hermes|p|s|m|t|c1s0",
                    provider_id="gemini",
                    source_app="hermes",
                    account_id=ACCOUNT,
                    tokens_output=300,
                    tokens_reasoning=200,
                ),
                _make_push(
                    "mcode:s:t:1:1:300:0",
                    provider_id="minimax",
                    source_app="minimax_code",
                    account_id=ACCOUNT,
                    tokens_output=300,
                    tokens_reasoning=200,
                ),
                # A row from before source_app named the client.
                _push(9, source_app=None),
            ],
        )
        assert apply_reasoning_double_count(session).events_updated == 3
        assert _events(session)["msg_oc"].tokens_output == 300


def test_reported_cost_is_kept_for_pay_as_you_go():
    with _seeded_session() as session:
        session.add(
            ProviderConfig(provider_id="chatgpt", account_id=ACCOUNT, billing_type="pay_as_you_go")
        )
        session.commit()
        _ingest(session, [_push(1, cost_usd=1.25)])
        apply_reasoning_double_count(session)
        event = _events(session)["rollout-a|line_1"]
        assert (event.tokens_output, event.cost_usd, event.cost_reported_usd) == (100, 1.25, 1.25)


def test_both_sidecar_versions_pushing_the_same_event_never_subtract_twice():
    with _seeded_session() as session:
        _ingest(session, [_push(1)], sidecar_id="old")
        _ingest(session, [_push(1, output=100, reasoning_split=True)], "3.4.0", sidecar_id="new")
        _ingest(session, [_push(2, output=100, reasoning_split=True)], "3.4.0", sidecar_id="new")
        _ingest(session, [_push(2)], sidecar_id="old")

        assert apply_reasoning_double_count(session).events_updated == 1
        assert [e.tokens_output for e in _events(session).values()] == [100, 100]


def test_a_reattributed_event_takes_the_marker_of_the_counts_it_now_holds():
    with _seeded_session() as session:
        _ingest(session, [_push(1)])
        apply_reasoning_double_count(session)
        # The same host, still on the old release, re-reports it under another account.
        _ingest(session, [_push(1, account_id="other@codex.test")])
        assert _events(session)["rollout-a|line_1"].tokens_output == 300
        apply_reasoning_double_count(session)
        assert _events(session)["rollout-a|line_1"].tokens_output == 100


def test_a_failed_batch_still_rebuilds_what_was_committed(monkeypatch):
    with _seeded_session() as session:
        _ingest(session, [_push(1), _push(2)])
        _close(session)
        real = repair._lower_batch
        calls = []

        def fail_second(*args):
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("boom")
            return real(*args)

        monkeypatch.setattr(repair, "_lower_batch", fail_second)
        with pytest.raises(RuntimeError):
            apply_reasoning_double_count(session, batch_size=1)
        assert _derived(session)[0] == 400
        monkeypatch.setattr(repair, "_lower_batch", real)

        assert apply_reasoning_double_count(session, batch_size=1).events_updated == 1
        assert _derived(session)[0] == 200


def test_an_interrupted_rebuild_is_finished_by_the_next_run(monkeypatch):
    with _seeded_session() as session:
        _ingest(session, [_push(1)])
        _close(session)

        def die(*args, **kwargs):
            raise RuntimeError("killed")

        with monkeypatch.context() as patched:
            patched.setattr(repair, "rebuild_windows_overlapping", die)
            with pytest.raises(RuntimeError):
                apply_reasoning_double_count(session)
        plan = plan_reasoning_double_count(session)
        assert (plan.events, plan.pending_rebuild) == (0, 1)
        preview = ReasoningDoubleCountCheck().plan(session, "reasoning", {})
        assert preview.summary.startswith("Rebuild the affected rollups")
        assert "1 event(s) lowered by an interrupted run" in preview.summary

        result = apply_reasoning_double_count(session)
        assert (result.events_updated, result.windows_rebuilt) == (0, 1)
        assert _derived(session)[0] == 100
        assert plan_reasoning_double_count(session).work == 0


def test_data_health_check_detects_previews_and_fixes():
    check = ReasoningDoubleCountCheck()
    with _seeded_session() as session:
        assert check.detect(session).total_count == 0
        _ingest(session, [_push(1)])
        _ingest(session, [_push(2, output=100)], "3.3.2+edge.abc")

        report = check.detect(session)
        assert report.total_count == 1
        assert report.groups[0].detail["left_unproven"] == 1
        preview = check.plan(session, "reasoning", {})
        assert preview.counts["tokens_output"] == 200
        assert "left as they are" in preview.summary
        result, hooks = check.apply(session, "reasoning", {})
        assert (result.counts["events_updated"], hooks) == (1, [])
        assert check.detect(session).total_count == 0


def test_the_cli_reports_then_applies(monkeypatch, capsys):
    with _seeded_session() as session:
        _ingest(session, [_push(1)])
        monkeypatch.setattr(cli, "engine", session.get_bind())
        monkeypatch.setattr(cli, "init_db", lambda: None)

        session.commit()
        cli.main([])
        assert "Report only" in capsys.readouterr().out
        assert _events(session)["rollout-a|line_1"].tokens_output == 300
        session.commit()
        cli.main(["--apply", "--no-snapshot"])
        assert "corrected 1 event(s)" in capsys.readouterr().out
        assert _events(session)["rollout-a|line_1"].tokens_output == 100


@pytest.mark.parametrize(("age", "expected"), [(timedelta(days=1), 100), (timedelta(0), 300)])
def test_a_held_back_event_keeps_the_proof_of_its_counts(age, expected):
    with _seeded_session() as session:
        push = _push(1, account_id="default", account_source="default")
        session.add(
            PendingUsageEvent(
                provider_id="chatgpt",
                event_id=push.event_id,
                sidecar_id="host",
                ts=TS,
                # A payload written before the field existed.
                payload_json=push.model_dump_json(exclude={"reasoning_split"}),
                last_seen=FIX_EPOCH - age,
            )
        )
        session.commit()
        rows = list(session.exec(select(PendingUsageEvent)))
        _promote_pending_event_rows(None, session, rows, "chatgpt", ACCOUNT, record_audit=False)
        apply_reasoning_double_count(session)
        assert _events(session)[push.event_id].tokens_output == expected


def test_unmarked_console_events_are_lowered_once_whatever_their_client_or_age():
    def push(name, output=300, source_app="opencode", **kw):
        return _make_push(
            f"opencode-console|{name}",
            TS.isoformat(),
            provider_id="opencode",
            source_app=source_app,
            model_id="deepseek-v4.1-flash",
            account_id=ACCOUNT,
            tokens_output=output,
            tokens_reasoning=200,
            cost_usd=0.5,
            **kw,
        )

    raw = [f"{app}-{age}" for app in ("opencode", "hermes") for age in ("old", "new")]
    with _seeded_session() as session:
        _ingest(
            session,
            [push(name, source_app=name.split("-")[0]) for name in raw]
            + [
                push("split", output=100, reasoning_split=True),
                push("disjoint-old", output=50, source_app="hermes"),
                push("disjoint-new", output=50),
            ],
            version=None,
            sidecar_id="opencode-console",
        )
        for event_id, event in _events(session).items():
            age = -1 if event_id.endswith("-old") else 1
            event.ingested_at = FIX_EPOCH + timedelta(seconds=age)
            session.add(event)
        session.commit()
        close_window(
            session,
            provider_id="opencode",
            account_id=ACCOUNT,
            window_type="session",
            window_start=TS - timedelta(hours=1),
            window_end=TS + timedelta(hours=4),
            limit_value=100.0,
            pct_used=40.0,
        )
        session.commit()
        before = {k: (e.tokens_output, e.cost_usd) for k, e in _events(session).items()}

        plan = plan_reasoning_double_count(session)
        assert (plan.events, plan.tokens, plan.unproven) == (4, 800, 0)

        result = apply_reasoning_double_count(session)
        assert (result.events_updated, result.rollup_pairs_rebuilt) == (4, 1)
        assert result.windows_rebuilt == 1
        events = _events(session)
        for name in raw:
            event = events[f"opencode-console|{name}"]
            assert (event.tokens_output, event.cost_reported_usd) == (100, 0.5)
            assert event.cost_usd < before[event.event_id][1]
        for name in ("split", "disjoint-old", "disjoint-new"):
            event = events[f"opencode-console|{name}"]
            assert (event.tokens_output, event.cost_usd) == before[event.event_id]
        assert _derived(session)[0] == 4 * 100 + 100 + 50 + 50

        assert apply_reasoning_double_count(session).events_updated == 0
        assert plan_reasoning_double_count(session).work == 0
