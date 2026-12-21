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
