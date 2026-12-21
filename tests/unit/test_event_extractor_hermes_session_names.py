"""Hermes session titles: provider ids follow the usage extractor, blank titles are skipped."""

import sqlite3
from pathlib import Path

import pytest

from scripts import sidecar
from scripts.sidecar_pkg import session_names
from scripts.sidecar_pkg.event_extractors.hermes import parse_hermes_session_names
from tests.fixtures.hermes_fixture import make_hermes_db


@pytest.fixture(autouse=True)
def _clean_state():
    session_names.clear_state()
    yield
    session_names.clear_state()


def _db(tmp_path: Path, titles: dict[str, str | None]) -> Path:
    path = tmp_path / "state.db"
    make_hermes_db(str(path)).close()
    conn = sqlite3.connect(path)
    for session_id, title in titles.items():
        conn.execute("UPDATE sessions SET title = ? WHERE id = ?", (title, session_id))
    conn.commit()
    conn.close()
    return path


def test_titles_are_reported_under_the_provider_each_session_bills_to(tmp_path):
    path = _db(
        tmp_path,
        {"api-sess-kimi-01": "  Review the PR  ", "api-sess-minimax-02": "Fix the build"},
    )
    records = parse_hermes_session_names([path])
    assert {(r["provider_id"], r["session_id"], r["name"]) for r in records or []} == {
        ("kimi_coding", "api-sess-kimi-01", "Review the PR"),
        ("minimax", "api-sess-minimax-02", "Fix the build"),
    }
    assert {r["kind"] for r in records or []} == {"generated"}
    assert {r["source_app"] for r in records or []} == {"hermes"}


@pytest.mark.parametrize("blank", [None, "", "   "])
def test_a_blank_title_yields_no_record(tmp_path, blank):
    path = _db(tmp_path, {"api-sess-kimi-01": blank, "api-sess-minimax-02": "Kept"})
    records = parse_hermes_session_names([path])
    assert [r["session_id"] for r in records or []] == ["api-sess-minimax-02"]


def test_a_database_without_titles_is_a_successful_empty_scan(tmp_path):
    path = tmp_path / "state.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY)")
    conn.execute("CREATE TABLE session_model_usage (session_id TEXT)")
    conn.commit()
    conn.close()
    assert parse_hermes_session_names([path]) == []


def test_no_databases_is_an_empty_scan():
    assert parse_hermes_session_names([]) == []


def test_an_unreadable_database_is_not_a_scan(tmp_path):
    path = tmp_path / "state.db"
    path.write_bytes(b"not a sqlite file" * 64)
    assert parse_hermes_session_names([path]) is None


def test_the_sidecar_collects_titles_and_skips_unchanged_stores(tmp_path, monkeypatch):
    path = _db(tmp_path, {"api-sess-kimi-01": "Review the PR"})
    monkeypatch.setattr(sidecar, "_discover_hermes_db_paths", lambda: [path])
    out: list[dict] = []
    sidecar._collect_session_names_for_provider("hermes", out)
    assert [(r["provider_id"], r["name"]) for r in out] == [("kimi_coding", "Review the PR")]

    session_names.commit(session_names.select_for_push(out))
    again: list[dict] = []
    sidecar._collect_session_names_for_provider("hermes", again)
    assert again == []


def test_one_unreadable_profile_store_does_not_hide_the_others(tmp_path, monkeypatch):
    good_dir = tmp_path / "good"
    good_dir.mkdir()
    good = _db(good_dir, {"api-sess-kimi-01": "Review the PR"})
    bad = tmp_path / "bad.db"
    bad.write_bytes(b"not a sqlite file" * 64)
    monkeypatch.setattr(sidecar, "_discover_hermes_db_paths", lambda: [bad, good])
    out: list[dict] = []
    sidecar._collect_session_names_for_provider("hermes", out)
    assert [r["name"] for r in out] == ["Review the PR"]

    # only the healthy store is staged: the broken one is retried next cycle
    session_names.commit(session_names.select_for_push(out))
    again: list[dict] = []
    sidecar._collect_session_names_for_provider("hermes", again)
    assert again == []
    assert not session_names.file_unchanged(bad)


# sha256("api_server|agent:main:api_server:thread-1|")[:24] and the same with generation "2".
_GWK_NO_GENERATION = "gwk_fb14c0ea93906eb9e5432e47"
_GWK_GENERATION_2 = "gwk_67a747966371743f2dafb51b"
_KEY = "agent:main:api_server:thread-1"


def _opencode_session(
    conn: sqlite3.Connection,
    session_id: str,
    title: str,
    started_at: float,
    *,
    session_key: str | None = None,
    parent: str | None = None,
    source: str = "api_server",
    end_reason: str | None = None,
    model_config: str | None = None,
) -> None:
    conn.execute(
        "INSERT INTO sessions (id, source, model, billing_provider, started_at, title, "
        "session_key, parent_session_id, end_reason, model_config) "
        "VALUES (?, ?, 'deepseek-v4-flash', 'opencode-go', ?, ?, ?, ?, ?, ?)",
        (session_id, source, started_at, title, session_key, parent, end_reason, model_config),
    )
    conn.execute(
        "INSERT INTO session_model_usage (session_id, model, billing_provider) "
        "VALUES (?, 'deepseek-v4-flash', 'opencode-go')",
        (session_id,),
    )


def _names(path: Path) -> dict[tuple[str, str], str]:
    return {
        (r["provider_id"], r["session_id"]): r["name"]
        for r in parse_hermes_session_names([path]) or []
    }


def test_a_gateway_session_is_also_named_under_its_gwk_scope(tmp_path):
    path = _db(tmp_path, {})
    conn = sqlite3.connect(path)
    _opencode_session(conn, "gw-1", "Gateway chat", 1.0, session_key=_KEY)
    conn.commit()
    conn.close()
    names = _names(path)
    assert names[("opencode", "gw-1")] == "Gateway chat"
    assert names[("opencode", _GWK_NO_GENERATION)] == "Gateway chat"


def test_the_gwk_scope_hashes_the_conversation_generation(tmp_path):
    path = _db(tmp_path, {})
    conn = sqlite3.connect(path)
    _opencode_session(conn, "gw-1", "Gateway chat", 1.0, session_key=_KEY)
    conn.execute("INSERT INTO conversation_generations VALUES ('api_server', ?, 2)", (_KEY,))
    conn.commit()
    conn.close()
    names = _names(path)
    assert names[("opencode", _GWK_GENERATION_2)] == "Gateway chat"
    assert ("opencode", _GWK_NO_GENERATION) not in names


def test_a_lineage_child_names_its_root_and_the_newest_title_wins(tmp_path):
    path = _db(tmp_path, {})
    conn = sqlite3.connect(path)
    _opencode_session(conn, "root", "Old title", 1.0, end_reason="compression")
    _opencode_session(conn, "mid", "Middle", 2.0, parent="root", end_reason="compression")
    _opencode_session(conn, "leaf", "Newest title", 3.0, parent="mid")
    conn.commit()
    conn.close()
    names = _names(path)
    assert names[("opencode", "root")] == "Newest title"
    assert names[("opencode", "leaf")] == "Newest title"
    assert names[("opencode", "mid")] == "Middle"


def test_a_session_without_a_key_or_parent_is_unchanged(tmp_path):
    path = _db(tmp_path, {"api-sess-kimi-01": "Review the PR"})
    assert _names(path) == {("kimi_coding", "api-sess-kimi-01"): "Review the PR"}


def test_a_parent_that_did_not_end_by_compression_is_not_a_lineage(tmp_path):
    path = _db(tmp_path, {})
    conn = sqlite3.connect(path)
    _opencode_session(conn, "root", "Parent", 1.0, end_reason="user_exit")
    _opencode_session(conn, "child", "Child", 2.0, parent="root")
    conn.commit()
    conn.close()
    names = _names(path)
    assert names[("opencode", "root")] == "Parent"
    assert names[("opencode", "child")] == "Child"


@pytest.mark.parametrize(
    ("source", "model_config"),
    [
        ("tool", None),
        ("api_server", '{"_branched_from": "root"}'),
        ("api_server", '{"_delegate_from": "root"}'),
    ],
)
def test_a_fork_child_never_overwrites_its_parents_ids(tmp_path, source, model_config):
    path = _db(tmp_path, {})
    conn = sqlite3.connect(path)
    _opencode_session(conn, "root", "Parent", 1.0, session_key=_KEY, end_reason="compression")
    _opencode_session(
        conn,
        "fork",
        "Fork",
        2.0,
        session_key=_KEY,
        parent="root",
        source=source,
        model_config=model_config,
    )
    conn.commit()
    conn.close()
    names = _names(path)
    assert names[("opencode", _GWK_NO_GENERATION)] == "Parent"
    assert names[("opencode", "fork")] == "Fork"


def test_a_fork_child_without_a_key_keeps_the_root_title(tmp_path):
    path = _db(tmp_path, {})
    conn = sqlite3.connect(path)
    _opencode_session(conn, "root", "Parent", 1.0, end_reason="compression")
    _opencode_session(
        conn, "fork", "Fork", 2.0, parent="root", model_config='{"_branched_from": "root"}'
    )
    conn.commit()
    conn.close()
    assert _names(path)[("opencode", "root")] == "Parent"


def test_a_zero_generation_hashes_like_no_generation(tmp_path):
    path = _db(tmp_path, {})
    conn = sqlite3.connect(path)
    _opencode_session(conn, "gw-1", "Gateway chat", 1.0, session_key=_KEY)
    conn.execute("INSERT INTO conversation_generations VALUES ('api_server', ?, 0)", (_KEY,))
    conn.commit()
    conn.close()
    assert _names(path)[("opencode", _GWK_NO_GENERATION)] == "Gateway chat"


def test_a_reset_child_is_its_own_conversation_not_a_lineage_hop(tmp_path):
    path = _db(tmp_path, {})
    conn = sqlite3.connect(path)
    _opencode_session(conn, "root", "Parent", 1.0, end_reason="compression")
    _opencode_session(
        conn, "reset", "Reset", 2.0, parent="root", model_config='{"_reset_from": "root"}'
    )
    conn.commit()
    conn.close()
    assert _names(path)[("opencode", "root")] == "Parent"


def test_an_orphaned_fork_marker_keeps_the_child_out_of_the_gwk_scope(tmp_path):
    path = _db(tmp_path, {})
    conn = sqlite3.connect(path)
    _opencode_session(conn, "root", "Parent", 1.0, session_key=_KEY)
    _opencode_session(
        conn, "orphan", "Orphan", 2.0, session_key=_KEY, model_config='{"_branched_from": "gone"}'
    )
    conn.commit()
    conn.close()
    assert _names(path)[("opencode", _GWK_NO_GENERATION)] == "Parent"
