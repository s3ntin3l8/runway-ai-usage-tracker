"""The ingestor labels events with the repository their directory reported before,
and moves a directory's older rows when it reports a new one."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.core.db import SQLITE_CONNECT_ARGS, configure_sqlite_engine
from app.models.db import UsageEvent
from app.models.schemas import UsageEventPush
from app.services.event_ingestor import EventIngestor
from app.services.maintenance import known_repositories
from app.services.maintenance.project_labels import (
    apply_repo_relabels,
    apply_session_relabels,
    plan_repo_relabels,
    plan_session_relabels,
    plan_worktree_relabels,
    reported_repositories,
)

ROOT = "/home/u/folder"
TREE = f"{ROOT}/.wt/x"


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args=SQLITE_CONNECT_ARGS, poolclass=StaticPool)
    configure_sqlite_engine(engine)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def _push(
    event_id: str, cwd: str | None, ref: str | None = None, *, day: int = 1, **kw
) -> UsageEventPush:
    base = {
        "provider_id": "anthropic",
        "account_id": "user@x.com",
        "event_id": event_id,
        "session_id": f"s-{event_id}",
        "ts": f"2026-12-{day:02d}T10:00:00+00:00",
        "model_id": "haiku",
        "tokens_input": 1,
        "tokens_output": 1,
        "cwd": cwd,
        "project_ref": ref,
    }
    return UsageEventPush(**{**base, **kw})


def _ingest(session, *batches, sidecar_id="dev-01") -> dict[str, str | None]:
    for batch in batches:
        EventIngestor(session).ingest(batch, sidecar_id=sidecar_id)
    session.expire_all()
    return {e.event_id: e.project for e in session.exec(select(UsageEvent)).all()}


def _assert_no_findings(session):
    assert plan_repo_relabels(session).total == 0
    assert plan_worktree_relabels(session).rows_to_relabel == 0


@pytest.mark.parametrize("cwd", [ROOT, TREE, f"{TREE}/web/src"])
def test_an_event_without_a_repository_takes_the_one_its_checkout_reported(session, cwd):
    projects = _ingest(session, [_push("a", ROOT, "repo")], [_push("b", cwd, day=2)])

    assert projects["b"] == "repo"
    row = session.exec(select(UsageEvent).where(UsageEvent.event_id == "b")).one()
    assert (row.project_ref, row.cwd) == (None, cwd)
    _assert_no_findings(session)


def test_the_directorys_own_repository_beats_the_main_checkouts(session):
    projects = _ingest(
        session,
        [_push("a", ROOT, "repo"), _push("b", f"{TREE}/vendor", "other")],
        [_push("c", f"{TREE}/vendor", day=2)],
    )
    assert projects["c"] == "other"


def test_a_parent_folder_is_never_guessed_from(session):
    projects = _ingest(
        session, [_push("a", "/home/u", "dotfiles")], [_push("b", "/home/u/scratch", day=2)]
    )
    assert projects["b"] == "scratch"


def test_another_hosts_directory_is_not_used(session):
    _ingest(session, [_push("a", ROOT, "repo")], sidecar_id="laptop")
    assert _ingest(session, [_push("b", ROOT, day=2)])["b"] == "folder"


def test_the_first_reported_name_moves_the_older_rows(session):
    old = [
        _push("root", ROOT),
        _push("tree", TREE),
        _push("mixed", f"{TREE}/web", session_id="s-tree"),
        _push("otel|call", None, session_id="s-tree"),
        _push("neighbour", f"{ROOT}-two"),
    ]
    assert set(_ingest(session, old).values()) == {"folder", "folder-two"}

    projects = _ingest(session, [_push("new", ROOT, "repo", day=2)])

    neighbour = projects.pop("neighbour")
    assert neighbour == "folder-two"
    assert set(projects.values()) == {"repo"}
    _assert_no_findings(session)


def test_a_worktree_that_reports_first_takes_its_sessions_side_calls_along(session):
    """No other directory is stale here, but the session's rows without one are."""
    _ingest(session, [_push("tree", TREE), _push("otel|call", None, session_id="s-tree")])

    projects = _ingest(session, [_push("new", TREE, "repo", day=2)])

    assert set(projects.values()) == {"repo"}


def test_a_name_first_reported_in_the_same_batch_applies_to_the_whole_batch(session):
    projects = _ingest(session, [_push("a", TREE), _push("b", ROOT, "repo"), _push("c", TREE)])
    assert set(projects.values()) == {"repo"}


def test_a_rename_moves_only_rows_that_reported_no_repository(session):
    projects = _ingest(
        session,
        [_push("silent", ROOT), _push("named", ROOT, "old")],
        [_push("new", ROOT, "new", day=2)],
    )
    assert projects == {"silent": "new", "named": "old", "new": "new"}
    _assert_no_findings(session)


def test_a_replayed_backlog_does_not_bring_the_old_name_back(session):
    projects = _ingest(
        session,
        [_push("silent", ROOT, day=2)],
        [_push("new", ROOT, "new", day=3)],
        [_push("backlog", ROOT, "old", day=1)],
    )
    assert projects["silent"] == "new"


def test_a_known_name_runs_no_relabel(session, monkeypatch):
    _ingest(session, [_push("a", ROOT, "repo")])
    monkeypatch.setattr(
        known_repositories.KnownRepositories,
        "_relabel",
        lambda *_: pytest.fail("nothing new was reported"),
    )
    _ingest(session, [_push("b", ROOT, "repo", day=2)])


def test_a_failed_relabel_keeps_the_events_and_logs_no_path(session, monkeypatch, caplog):
    _ingest(session, [_push("old", ROOT)])

    def boom(*_args, **_kw):
        raise RuntimeError(ROOT)

    monkeypatch.setattr(known_repositories, "plan_repo_relabels", boom)
    result = EventIngestor(session).ingest([_push("new", ROOT, "repo", day=2)], sidecar_id="dev-01")

    assert result.events_inserted == 1
    assert "RuntimeError" in caplog.text
    assert ROOT not in caplog.text
    assert not session.in_transaction()
    assert plan_repo_relabels(session).total == 1  # Data Health still offers it


def test_ingest_leaves_no_transaction_open(session):
    EventIngestor(session).ingest([_push("a", ROOT, "repo")], sidecar_id="dev-01")
    assert not session.in_transaction()


def test_a_sibling_worktree_pattern_is_followed(session, monkeypatch):
    monkeypatch.setattr("app.services.event_ingestor.get_worktree_patterns", lambda _s: ["*-wt"])
    monkeypatch.setattr(
        "app.services.maintenance.project_labels.get_worktree_patterns", lambda _s: ["*-wt"]
    )
    projects = _ingest(session, [_push("old", f"{ROOT}-wt/x")], [_push("new", ROOT, "repo", day=2)])
    assert projects["old"] == "repo"


def test_no_keys_reads_nothing(session):
    _ingest(session, [_push("a", ROOT, "repo")])
    assert reported_repositories(session, set()) == {}
    assert reported_repositories(session, {("dev-01", ROOT)}) == reported_repositories(session)


def test_the_directory_lookup_uses_its_index_on_an_upgraded_database(session):
    from app.core.db import _add_indexes_if_missing

    conn = session.connection()
    conn.execute(text("DROP INDEX ix_usage_events_sidecar_cwd_ref_ts"))
    _add_indexes_if_missing(conn)
    plan = session.connection().execute(
        text(
            "EXPLAIN QUERY PLAN SELECT project_ref, max(ts) FROM usage_events "
            "WHERE sidecar_id = 'h' AND cwd IN (SELECT value FROM json_each('[\"/a\"]')) "
            "AND project_ref IS NOT NULL GROUP BY sidecar_id, cwd, project_ref"
        )
    )
    assert "ix_usage_events_sidecar_cwd_ref_ts" in " ".join(str(r) for r in plan)


def _relabelled(session, label: str, *event_ids: str) -> None:
    """Give rows the label a session relabel once wrote."""
    for event_id in event_ids:
        row = session.exec(select(UsageEvent).where(UsageEvent.event_id == event_id)).one()
        row.project = label
        session.add(row)
    session.commit()


def test_subfolder_rows_with_the_folders_name_follow_the_folder(session):
    _ingest(
        session,
        [
            _push("web", f"{ROOT}/web"),
            _push("deep", f"{ROOT}/web/src"),
            _push("own", f"{ROOT}/web/docs"),
            _push("two", f"{ROOT}-two/web"),
        ],
    )
    _relabelled(session, "folder", "web", "deep")
    _relabelled(session, "folder-two", "two")

    projects = _ingest(session, [_push("new", ROOT, "repo", day=2)])

    assert projects == {
        "web": "repo",
        "deep": "repo",
        "own": "docs",  # its own folder's name says nothing about the parent
        "two": "folder-two",
        "new": "repo",
    }
    _assert_no_findings(session)


def test_the_repair_finds_subfolder_rows_that_predate_it(session):
    _ingest(session, [_push("root", ROOT, "repo"), _push("web", f"{ROOT}/web")])
    _relabelled(session, "folder", "web")

    plan = plan_repo_relabels(session)

    assert [(r.cwd, r.project_ref, r.rows, r.stale_rows) for r in plan.relabels] == [
        (f"{ROOT}/web", "repo", 1, 1)
    ]
    apply_repo_relabels(session, plan)
    _assert_no_findings(session)


def test_a_windows_subfolder_follows_its_folder(session):
    _ingest(session, [_push("root", r"D:\x\folder", "repo"), _push("web", r"D:\x\folder\web")])
    _relabelled(session, "folder", "web")
    assert [r.project_ref for r in plan_repo_relabels(session).relabels] == ["repo"]


@pytest.mark.parametrize(
    ("reported", "cwd", "label"),
    [
        # The nearest folder of that name is another one, which reported nothing.
        ({"/a/x": "repo"}, "/a/x/x/web", "x"),
        # Its own folder's name, below a parent that happens to share it.
        ({"/a/x": "repo"}, "/a/x/x", "x"),
        # Already the name a parent reports: two folders named after each other's
        # repository must not swap the row back and forth.
        ({"/a/x": "y", "/a/x/y": "x"}, "/a/x/y/web", "x"),
        # The directory reported a repository of its own.
        ({"/a/x": "repo", "/a/x/web": "x"}, "/a/x/web", "x"),
    ],
)
def test_subfolder_rows_that_stay(session, reported, cwd, label):
    _ingest(session, [_push(f"r{i}", path, ref) for i, (path, ref) in enumerate(reported.items())])
    _ingest(session, [_push("row", cwd, day=2)])
    _relabelled(session, label, "row")
    assert plan_repo_relabels(session).total == 0


def test_another_hosts_folder_does_not_move_subfolder_rows(session):
    _ingest(session, [_push("root", ROOT, "repo")], sidecar_id="laptop")
    _ingest(session, [_push("web", f"{ROOT}/web")])
    _relabelled(session, "folder", "web")
    assert plan_repo_relabels(session).total == 0


def test_the_session_relabel_does_not_undo_a_subfolder_move(session):
    """The session's root is another folder `x`; the row's own `x` reported a name."""
    _ingest(session, [_push("ref", "/a/b/x", "repo")])
    _ingest(
        session,
        [
            _push("root", "/x", session_id="s", day=2),
            _push("row", "/a/b/x/web", session_id="s", day=2),
        ],
    )
    apply_session_relabels(session, plan_session_relabels(session))
    session.expire_all()

    labels = {e.event_id: e.project for e in session.exec(select(UsageEvent)).all()}
    assert (labels["root"], labels["row"]) == ("x", "repo")
    assert plan_repo_relabels(session).total == 0
    assert plan_session_relabels(session).label_map == []


def test_a_subfolder_with_its_own_repository_follows_that_one(session):
    _ingest(session, [_push("own", f"{ROOT}/web", "web-repo"), _push("old", f"{ROOT}/web")])
    _relabelled(session, "folder", "old")

    projects = _ingest(session, [_push("new", ROOT, "repo", day=2)])

    assert projects["old"] == "web-repo"
    _assert_no_findings(session)
