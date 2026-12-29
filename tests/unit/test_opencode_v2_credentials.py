"""opencode v2 keeps credentials in ``opencode.db`` (``credential`` table).

v2 imports ``auth.json`` once and never reads it again, leaving the file behind
stale. These tests pin that the sidecar serves the table through the legacy
rules (same mappings, same origin), gates account binding on it, and that the
xAI keep-alive never touches a superseded file.
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest

import scripts.sidecar as sc
from scripts.sidecar_pkg import opencode_credentials as oc
from scripts.sidecar_pkg.identity import credential_fingerprint
from scripts.sidecar_pkg.xai_renewer import XaiRenewer

KEY_NEW = "oc_sk_v2_table_key"  # pragma: allowlist secret
KEY_STALE = "oc_sk_stale_authjson_key"  # pragma: allowlist secret
KEY_OTHER = "oc_sk_other_account_key"  # pragma: allowlist secret


def _make_db(
    directory: Path,
    credentials: list[dict[str, Any]],
    *,
    v2: bool = True,
) -> Path:
    """An ``opencode.db`` with a ``credential`` table (and ``session_v2`` when v2)."""
    directory.mkdir(parents=True, exist_ok=True)
    db = directory / "opencode.db"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE credential (id TEXT PRIMARY KEY, integration_id TEXT, label TEXT NOT NULL, "
        "value TEXT NOT NULL, connector_id TEXT, method_id TEXT, active INTEGER, "
        "time_created INTEGER NOT NULL, time_updated INTEGER NOT NULL)"
    )
    if v2:
        conn.execute("CREATE TABLE session_v2 (id TEXT PRIMARY KEY)")
    for i, c in enumerate(credentials):
        conn.execute(
            "INSERT INTO credential VALUES (?,?,?,?,?,?,?,?,?)",
            (
                f"cred_{i}",
                c["integration"],
                "API key",
                json.dumps(c["value"]),
                None,
                None,
                c.get("active"),
                1,
                c.get("updated", 1),
            ),
        )
    conn.commit()
    conn.close()
    return db


def _key(integration: str, key: str, **extra: Any) -> dict[str, Any]:
    return {"integration": integration, "value": {"type": "key", "key": key}, **extra}


def _auth_stale(directory: Path, key: str = KEY_STALE) -> Path:
    path = directory / "auth.json"
    path.write_text(json.dumps({"opencode-go": {"type": "api", "key": key}}), encoding="utf-8")
    return path


def _file_config(auth_path: Path) -> dict[str, Any]:
    return {
        "name": "OpenCode",
        "icon": "⚡",
        "rules": [
            {
                "type": "file",
                "paths": [str(auth_path)],
                "format": "json",
                "mapping": {"opencode-go.key": "api_key"},
            }
        ],
    }


@pytest.fixture
def oc_dir(tmp_path: Path) -> Path:
    # sibling_db() only trusts directories named like opencode's own data dir.
    d = tmp_path / ".local" / "share" / "opencode"
    d.mkdir(parents=True)
    return d


class TestLoader:
    def test_keys_and_oauth_keep_the_legacy_field_names(self, oc_dir: Path) -> None:
        oauth = {"type": "oauth", "methodID": "m", "refresh": "r1", "access": "a1", "expires": 5}
        db = _make_db(
            oc_dir,
            [_key("opencode-go", KEY_NEW), {"integration": "xai", "value": oauth}],
        )
        view = oc.load_auth_view(db)
        assert view is not None
        assert view["opencode-go"]["key"] == KEY_NEW
        assert (view["xai"]["access"], view["xai"]["refresh"], view["xai"]["expires"]) == (
            "a1",
            "r1",
            5,
        )

    def test_prefers_the_active_row(self, oc_dir: Path) -> None:
        db = _make_db(
            oc_dir,
            [
                _key("opencode-go", KEY_OTHER, updated=99),
                _key("opencode-go", KEY_NEW, active=1, updated=1),
            ],
        )
        assert oc.load_auth_view(db)["opencode-go"]["key"] == KEY_NEW  # type: ignore[index]

    def test_unreadable_db_returns_none(self, tmp_path: Path) -> None:
        junk = tmp_path / "opencode.db"
        junk.write_bytes(b"not sqlite")
        assert oc.load_auth_view(junk) is None

    def test_opens_read_only(self, oc_dir: Path) -> None:
        db = _make_db(oc_dir, [_key("opencode-go", KEY_NEW)])
        before = db.stat().st_mtime_ns
        oc.load_auth_view(db)
        oc.key_binding(db, "opencode-go", KEY_NEW)
        assert db.stat().st_mtime_ns == before
        assert not (oc_dir / "opencode.db-wal").exists()


class TestV2Detection:
    def test_v2_needs_session_v2_not_just_the_credential_table(self, oc_dir: Path) -> None:
        # opencode 1.19 already ships an (empty) credential table.
        _make_db(oc_dir, [], v2=False)
        assert oc.v2_db_for_auth(oc_dir / "auth.json") is None

    def test_v2_db_detected_even_when_auth_json_is_gone(self, oc_dir: Path) -> None:
        db = _make_db(oc_dir, [_key("opencode-go", KEY_NEW)])
        assert oc.v2_db_for_auth(oc_dir / "auth.json") == db

    def test_unrelated_auth_json_is_never_matched(self, tmp_path: Path) -> None:
        other = tmp_path / ".codex"
        other.mkdir()
        _make_db(other, [_key("opencode-go", KEY_NEW)])
        assert oc.v2_db_for_auth(other / "auth.json") is None


class TestKeyBinding:
    def test_single_when_discovered_key_is_the_active_credential(self, oc_dir: Path) -> None:
        db = _make_db(oc_dir, [_key("opencode-go", KEY_NEW)])
        assert oc.key_binding(db, "opencode-go", KEY_NEW) == "single"

    def test_ambiguous_when_the_active_credential_differs(self, oc_dir: Path) -> None:
        db = _make_db(oc_dir, [_key("opencode-go", KEY_NEW, active=1)])
        assert oc.key_binding(db, "opencode-go", KEY_OTHER) == "ambiguous"

    def test_ambiguous_when_several_unflagged_credentials_compete(self, oc_dir: Path) -> None:
        db = _make_db(oc_dir, [_key("opencode-go", KEY_NEW), _key("opencode-go", KEY_OTHER)])
        assert oc.key_binding(db, "opencode-go", KEY_NEW) == "ambiguous"

    def test_unknown_without_a_credential_for_the_service(self, oc_dir: Path) -> None:
        db = _make_db(oc_dir, [_key("openrouter", KEY_NEW)])
        assert oc.key_binding(db, "opencode-go", KEY_NEW) == "unknown"


class TestSidecarFileRule:
    def test_reads_the_table_not_the_stale_auth_json(
        self, oc_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(sc, "_opencode_account_json_paths", lambda: [])
        auth = _auth_stale(oc_dir)
        _make_db(oc_dir, [_key("opencode-go", KEY_NEW)])

        _, blocked = sc.GenericCollector.collect_provider("opencode", _file_config(auth))

        # Origin keeps the legacy path form (so existing tag hints still bind) but the
        # fingerprint is of the table's key, proving the file was not the source.
        assert blocked == [
            {
                "provider_id": "opencode",
                "credential_origin": f"path:{auth.resolve()}#{credential_fingerprint(KEY_NEW)}",
            }
        ]

    def test_fresh_v2_install_with_no_auth_json_still_discovers(
        self, oc_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(sc, "_opencode_account_json_paths", lambda: [])
        _make_db(oc_dir, [_key("opencode-go", KEY_NEW)])
        auth = oc_dir / "auth.json"  # never written by v2
        assert not auth.exists()

        _, blocked = sc.GenericCollector.collect_provider("opencode", _file_config(auth))

        assert [b["credential_origin"].rsplit("#", 1)[1] for b in blocked] == [
            credential_fingerprint(KEY_NEW)
        ]

    def test_v1_install_still_reads_auth_json(
        self, oc_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(sc, "_opencode_account_json_paths", lambda: [])
        auth = _auth_stale(oc_dir, KEY_STALE)
        _make_db(oc_dir, [_key("opencode-go", KEY_NEW)], v2=False)

        _, blocked = sc.GenericCollector.collect_provider("opencode", _file_config(auth))

        assert blocked[0]["credential_origin"].endswith(credential_fingerprint(KEY_STALE))

    def test_binding_gate_uses_the_table_on_v2(self, oc_dir: Path) -> None:
        auth = _auth_stale(oc_dir)
        _make_db(oc_dir, [_key("opencode-go", KEY_NEW, active=1)])
        origin = f"path:{auth.resolve()}#{credential_fingerprint(KEY_NEW)}"
        assert sc._opencode_local_key_binding(KEY_NEW, auth_origin=origin) == "single"
        assert sc._opencode_local_key_binding(KEY_STALE, auth_origin=origin) == "ambiguous"


def _jwt(exp: float) -> str:
    import base64

    def seg(obj: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

    return f"{seg({'alg': 'none'})}.{seg({'exp': exp})}.sig"


def _xai_row(access: str, refresh: str, expires_ms: int, **extra: Any) -> dict[str, Any]:
    value = {
        "type": "oauth",
        "methodID": "device",
        "refresh": refresh,
        "access": access,
        "expires": expires_ms,
        "metadata": {"keep": True},
    }
    return {"integration": "xai", "value": value, **extra}


def _xai_value(db: Path) -> dict[str, Any]:
    conn = sqlite3.connect(db)
    try:
        return json.loads(
            conn.execute("SELECT value FROM credential WHERE integration_id='xai'").fetchone()[0]
        )
    finally:
        conn.close()


class TestXaiRenewerOnV2:
    @pytest.fixture
    def setup(self, oc_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        import time

        from scripts.sidecar_pkg import xai_renewer

        auth = oc_dir / "auth.json"
        monkeypatch.setattr(xai_renewer, "OPENCODE_PATHS", (auth,))
        monkeypatch.setenv("GROK_HOME", str(tmp_path / "grok"))
        now = time.time()
        calls: list[str] = []
        monkeypatch.setattr(
            xai_renewer,
            "request_refresh",
            lambda refresh: (
                calls.append(refresh)
                or {"access_token": _jwt(now + 21600), "refresh_token": "r-new"}
            ),
        )
        return auth, calls, now

    def _write_file(self, auth: Path, refresh: str, exp: float) -> bytes:
        auth.write_text(
            json.dumps({"xai": {"access": _jwt(exp), "refresh": refresh, "expires": exp * 1000}}),
            encoding="utf-8",
        )
        return auth.read_bytes()

    def test_db_row_is_the_target_and_the_file_is_not(self, setup, oc_dir: Path) -> None:
        auth, _, now = setup
        self._write_file(auth, "r-file", now + 5)
        db = _make_db(oc_dir, [])
        kinds = [(p, k) for p, k in XaiRenewer()._targets() if k != "grok"]
        assert kinds == [(db, "opencode-db")]

    def test_v1_opencode_login_is_still_renewed_in_the_file(
        self, oc_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from scripts.sidecar_pkg import xai_renewer

        monkeypatch.setattr(xai_renewer, "OPENCODE_PATHS", (oc_dir / "auth.json",))
        monkeypatch.setenv("GROK_HOME", str(tmp_path / "grok"))
        _make_db(oc_dir, [], v2=False)
        assert "opencode" in {kind for _, kind in XaiRenewer()._targets()}

    def test_renews_into_the_row_and_leaves_the_rest(self, setup, oc_dir: Path) -> None:
        auth, calls, now = setup
        before = self._write_file(auth, "r-file", now + 5)
        db = _make_db(
            oc_dir,
            [
                _key("opencode-go", KEY_NEW),
                _xai_row(_jwt(now + 60), "r-db", int((now + 60) * 1000), updated=5),
            ],
        )
        assert XaiRenewer().renew() is True
        value = _xai_value(db)
        assert calls == ["r-db"]
        assert value["refresh"] == "r-new"
        assert value["methodID"] == "device" and value["metadata"] == {"keep": True}
        assert value["expires"] > (now + 3600) * 1000
        conn = sqlite3.connect(db)
        try:
            go = conn.execute("SELECT value FROM credential WHERE integration_id='opencode-go'")
            assert json.loads(go.fetchone()[0])["key"] == KEY_NEW
            assert (
                conn.execute(
                    "SELECT time_updated FROM credential WHERE integration_id='xai'"
                ).fetchone()[0]
                > 5
            )
        finally:
            conn.close()
        assert auth.read_bytes() == before

    def test_not_due_while_valid(self, setup, oc_dir: Path) -> None:
        _, calls, now = setup
        _make_db(oc_dir, [_xai_row(_jwt(now + 7200), "r-db", int((now + 7200) * 1000))])
        assert XaiRenewer().due() is False
        assert XaiRenewer().renew() is True
        assert calls == []

    def test_cas_loses_to_a_concurrent_opencode_renewal(self, setup, oc_dir: Path) -> None:
        from scripts.sidecar_pkg import xai_renewer as xr

        _, _, now = setup
        db = _make_db(oc_dir, [_xai_row(_jwt(now + 60), "r-db", int((now + 60) * 1000))])
        login = xr.read_login(db, "opencode-db")
        assert login is not None
        conn = sqlite3.connect(db)
        value = _xai_value(db) | {"refresh": "r-opencode"}
        conn.execute("UPDATE credential SET value=?", (json.dumps(value),))
        conn.commit()
        conn.close()
        assert xr.write_back(login, {"access_token": _jwt(now + 99), "refresh_token": "x"}) == (
            "superseded"
        )
        assert _xai_value(db)["refresh"] == "r-opencode"

    def test_api_key_row_is_not_a_login(self, setup, oc_dir: Path) -> None:
        _, calls, _ = setup
        _make_db(oc_dir, [_key("xai", "xai-api-key")])
        assert XaiRenewer().due() is False
        assert calls == []

    def test_rejection_backs_off_until_a_relogin(
        self, setup, oc_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from scripts.sidecar_pkg import xai_renewer as xr

        _, _, now = setup
        db = _make_db(oc_dir, [_xai_row(_jwt(now + 60), "r-db", int((now + 60) * 1000))])
        attempts: list[str] = []

        def reject(refresh: str) -> dict[str, Any]:
            attempts.append(refresh)
            raise xr.RefreshRejectedError("HTTP 400 invalid_grant")

        monkeypatch.setattr(xr, "request_refresh", reject)
        renewer = XaiRenewer()
        assert renewer.renew() is False
        assert renewer.due() is False
        assert attempts == ["r-db"]
        conn = sqlite3.connect(db)
        conn.execute(
            "UPDATE credential SET value=?",
            (json.dumps(_xai_value(db) | {"refresh": "r-relogin"}),),
        )
        conn.commit()
        conn.close()
        assert renewer.due() is True

    def test_heals_from_a_newer_superseded_file_lineage(self, setup, oc_dir: Path, monkeypatch):
        from scripts.sidecar_pkg import xai_renewer as xr

        auth, _, now = setup
        before = self._write_file(auth, "r-file", now + 300)
        db = _make_db(oc_dir, [_xai_row(_jwt(now - 9999), "r-db", int((now - 9999) * 1000))])
        seen: list[str] = []

        def refresh(token: str) -> dict[str, Any]:
            seen.append(token)
            if token == "r-db":
                raise xr.RefreshRejectedError("HTTP 400 invalid_grant")
            return {"access_token": _jwt(now + 21600), "refresh_token": "r-healed"}

        monkeypatch.setattr(xr, "request_refresh", refresh)
        assert XaiRenewer().renew() is True
        assert seen == ["r-db", "r-file"]
        assert _xai_value(db)["refresh"] == "r-healed"
        assert auth.read_bytes() == before

    def test_older_file_lineage_is_not_a_fallback(self, setup, oc_dir: Path) -> None:
        from scripts.sidecar_pkg import xai_renewer as xr

        auth, _, now = setup
        self._write_file(auth, "r-file", now - 99999)
        db = _make_db(oc_dir, [_xai_row(_jwt(now + 60), "r-db", int((now + 60) * 1000))])
        login = xr.read_login(db, "opencode-db")
        assert login is not None and login.fallback_refresh is None

    def test_both_lineages_rejected_blocks_and_warns(
        self, setup, oc_dir: Path, monkeypatch: pytest.MonkeyPatch, caplog
    ) -> None:
        from scripts.sidecar_pkg import xai_renewer as xr

        auth, _, now = setup
        self._write_file(auth, "r-file", now + 300)
        db = _make_db(oc_dir, [_xai_row(_jwt(now - 9), "r-db", int((now - 9) * 1000))])

        def reject(_refresh: str) -> dict[str, Any]:
            raise xr.RefreshRejectedError("HTTP 400")

        monkeypatch.setattr(xr, "request_refresh", reject)
        renewer = XaiRenewer()
        assert renewer.renew() is False
        assert renewer.due() is False
        assert _xai_value(db)["refresh"] == "r-db"
        assert "log in again" in caplog.text

    def test_locked_db_fails_with_a_warning(
        self, setup, oc_dir: Path, caplog: pytest.LogCaptureFixture, monkeypatch
    ) -> None:
        _, _, now = setup
        db = _make_db(oc_dir, [_xai_row(_jwt(now + 60), "r-db", int((now + 60) * 1000))])
        monkeypatch.setattr(
            oc, "_connect_rw", lambda _p: (_ for _ in ()).throw(sqlite3.OperationalError("locked"))
        )
        assert XaiRenewer().renew() is False
        assert "could not write" in caplog.text
        assert _xai_value(db)["refresh"] == "r-db"

    def test_heal_without_a_rotated_token_keeps_the_exchanged_one(
        self, setup, oc_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from scripts.sidecar_pkg import xai_renewer as xr

        auth, _, now = setup
        self._write_file(auth, "r-file", now + 300)
        db = _make_db(oc_dir, [_xai_row(_jwt(now - 9999), "r-db", int((now - 9999) * 1000))])

        def refresh(token: str) -> dict[str, Any]:
            if token == "r-db":
                raise xr.RefreshRejectedError("HTTP 400")
            return {"access_token": _jwt(now + 21600)}

        monkeypatch.setattr(xr, "request_refresh", refresh)
        assert XaiRenewer().renew() is True
        assert _xai_value(db)["refresh"] == "r-file"


def test_keep_alive_retries_a_failed_database_save_without_a_second_exchange(
    oc_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts.sidecar_pkg import xai_renewer as xr

    now = time.time()
    db = _make_db(oc_dir, [_xai_row(_jwt(now - 10), "r-db", int((now - 10) * 1000))])
    new_access = _jwt(now + 21600)
    calls: list[str] = []

    def refresh(token: str) -> dict[str, Any]:
        calls.append(token)
        return {"access_token": new_access, "refresh_token": "r-new"}

    monkeypatch.setattr(xr, "request_refresh", refresh)
    renewer = XaiRenewer([(db, "opencode-db")])
    with monkeypatch.context() as m:
        m.setattr(xr, "update_oauth_value", lambda *a: "failed")
        assert renewer.renew() is False
    assert renewer.due() is True
    assert renewer.renew() is True

    assert calls == ["r-db"]
    assert (_xai_value(db)["access"], _xai_value(db)["refresh"]) == (new_access, "r-new")


class TestUpdateOauthValue:
    def _db(self, oc_dir: Path) -> Path:
        return _make_db(oc_dir, [_xai_row("a", "r-1", 1)])

    def test_merges_into_the_row_as_it_is_in_the_transaction(self, oc_dir: Path) -> None:
        db = self._db(oc_dir)
        conn = sqlite3.connect(db)
        conn.execute(
            "UPDATE credential SET value=?",
            (json.dumps(_xai_value(db) | {"metadata": {"changed": True}}),),
        )
        conn.commit()
        conn.close()
        assert oc.update_oauth_value(db, "cred_0", "r-1", {"access": "b", "refresh": "r-2"}) == (
            "written"
        )
        value = _xai_value(db)
        assert value["metadata"] == {"changed": True} and value["access"] == "b"

    def test_superseded_inside_the_transaction_changes_nothing(self, oc_dir: Path) -> None:
        db = self._db(oc_dir)
        assert oc.update_oauth_value(db, "cred_0", "r-other", {"refresh": "x"}) == "superseded"
        assert _xai_value(db)["refresh"] == "r-1"
        assert oc.update_oauth_value(db, "cred_missing", "r-1", {"refresh": "x"}) == "superseded"

    def test_busy_database_is_retried_then_fails(
        self, oc_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        db = self._db(oc_dir)
        monkeypatch.setattr(
            oc, "_connect_rw", lambda p: sqlite3.connect(p, timeout=0.05, isolation_level=None)
        )
        monkeypatch.setattr(oc, "_WRITE_RETRY_SECONDS", 0)
        holder = sqlite3.connect(db, isolation_level=None)
        holder.execute("BEGIN IMMEDIATE")
        try:
            assert oc.update_oauth_value(db, "cred_0", "r-1", {"refresh": "x"}) == "failed"
        finally:
            holder.execute("ROLLBACK")
            holder.close()
        assert oc.update_oauth_value(db, "cred_0", "r-1", {"refresh": "x"}) == "written"

    def test_read_oauth_row_skips_api_keys_and_ambiguity(self, oc_dir: Path) -> None:
        db = _make_db(oc_dir, [_key("xai", "k", active=1), _xai_row("a", "r", 1)])
        assert oc.read_oauth_row(db, "xai") is None
        db2 = _make_db(
            oc_dir / "b", [_xai_row("a", "r-a", 1, updated=2), _xai_row("b", "r-b", 1, updated=3)]
        )
        assert oc.read_oauth_row(db2, "xai") is None


class TestXaiRecoveryOnV2:
    """A renewed login that could not be written to ``opencode.db`` survives a restart."""

    @pytest.fixture
    def pending(self, tmp_path, monkeypatch):
        from scripts.sidecar_pkg import xai_renewer as xr

        monkeypatch.setenv("RUNWAY_CONFIG_DIR", str(tmp_path / "runway"))
        db = _make_db(tmp_path, [_xai_row(_jwt(1), "db-old", 1000)])
        calls: list[str] = []

        def refresh(token):
            calls.append(token)
            return {"access_token": _jwt(time.time() + 3600), "refresh_token": "db-new"}

        monkeypatch.setattr(xr, "request_refresh", refresh)
        with monkeypatch.context() as m:
            m.setattr(xr, "update_oauth_value", lambda *a: "failed")
            assert XaiRenewer([(db, "opencode-db")]).renew() is False
        return db, calls

    def test_new_renewer_saves_it_without_a_second_request(self, pending):
        db, calls = pending
        assert XaiRenewer([(db, "opencode-db")]).renew() is True
        assert calls == ["db-old"]
        assert _xai_value(db)["refresh"] == "db-new"
        assert XaiRenewer([(db, "opencode-db")]).due() is False

    def test_logged_out_row_discards_it(self, pending):
        db, _ = pending
        conn = sqlite3.connect(db)
        conn.execute("DELETE FROM credential")
        conn.commit()
        conn.close()
        assert XaiRenewer([(db, "opencode-db")]).due() is False

    def test_unreadable_database_keeps_it(self, pending, monkeypatch):
        from scripts.sidecar_pkg import xai_renewer as xr

        db, calls = pending

        def busy(*args):
            raise OSError("busy")

        monkeypatch.setattr(xr, "read_row_value", busy)
        assert XaiRenewer([(db, "opencode-db")]).renew() is False
        assert calls == ["db-old"]
