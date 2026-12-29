"""Claude Console cookies on Windows and Linux, through ``collect_provider``.

Temporary stores under a fake home, found by the real store discovery.
"""

import hashlib
import json
import logging
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from scripts import sidecar
from scripts.sidecar_pkg import browser_store

PROVIDER = "anthropic_console"
HOST = ".platform.claude.com"
CONFIG = {
    "name": "Claude Console",
    "rules": [
        {
            "type": "cookie",
            "name": "sessionKey",
            "domains": ["platform.claude.com", "console.anthropic.com"],
            "mapping": {"value": "session_cookie"},
        }
    ],
}
FIREFOX = {"Windows": "AppData/Roaming/Mozilla/Firefox/Profiles", "Linux": ".mozilla/firefox"}
CHROME = {"Windows": "AppData/Local/Google/Chrome/User Data", "Linux": ".config/google-chrome"}


@pytest.fixture(params=["Windows", "Linux"])
def system(request, tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "AppData/Local"))
    monkeypatch.setattr(sidecar.platform, "system", lambda: request.param)
    browser_store.reset_store_probe_cache()
    sidecar.reset_cookie_store_tracking()
    yield request.param
    browser_store.reset_store_probe_cache()
    sidecar.reset_cookie_store_tracking()


def _firefox(home, system, profile, *rows):
    """``rows`` are ``(value, expiry)`` pairs."""
    path = home / FIREFOX[system] / profile / "cookies.sqlite"
    path.parent.mkdir(parents=True)
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE moz_cookies (host TEXT, name TEXT, value TEXT, expiry INTEGER)")
        for value, expiry in rows:
            conn.execute(
                "INSERT INTO moz_cookies VALUES (?, 'sessionKey', ?, ?)", (HOST, value, expiry)
            )
    return path


def _chromium(home, system, profile, *rows):
    """``rows`` are ``(encrypted_value, expires_utc)`` pairs."""
    path = home / CHROME[system] / profile / "Cookies"
    path.parent.mkdir(parents=True)
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE meta (key TEXT, value TEXT)")
        conn.execute("INSERT INTO meta VALUES ('version', '23')")
        conn.execute(
            "CREATE TABLE cookies "
            "(host_key TEXT, name TEXT, encrypted_value BLOB, expires_utc INTEGER)"
        )
        for blob, expires in rows:
            conn.execute(
                "INSERT INTO cookies VALUES (?, 'sessionKey', ?, ?)", (HOST, blob, expires)
            )
    return path


def _v10(value):
    key = hashlib.pbkdf2_hmac("sha1", b"peanuts", b"saltysalt", 1, 16)
    padder = padding.PKCS7(128).padder()
    plain = padder.update(value.encode()) + padder.finalize()
    encryptor = Cipher(algorithms.AES(key), modes.CBC(b" " * 16)).encryptor()
    return b"v10" + encryptor.update(plain) + encryptor.finalize()


def _collect(hints=None):
    cards, blocked = sidecar.GenericCollector.collect_provider(
        PROVIDER, CONFIG, account_label_hints={PROVIDER: hints or {}}
    )
    return (
        {c["metadata"]["session_cookie"]: c["metadata"]["credential_origin"] for c in cards},
        cards,
        blocked,
    )


def test_each_firefox_profile_is_its_own_candidate(tmp_path, system):
    later = int(time.time()) + 3600
    _firefox(tmp_path, system, "aaa.default", ("key-one", later))
    _firefox(tmp_path, system, "bbb.work", ("key-two", later * 1000))  # Firefox 142+ uses ms

    origins, cards, _ = _collect()

    assert len(cards) == 2
    assert origins["key-one"].startswith(f"cookie:{PROVIDER}/Firefox/aaa.default/cookies.sqlite#")
    assert origins["key-two"].startswith(f"cookie:{PROVIDER}/Firefox/bbb.work/cookies.sqlite#")


def test_a_tag_on_one_profile_reaches_no_other(tmp_path, system):
    _firefox(tmp_path, system, "aaa.default", ("key-one", 0))
    first, _, _ = _collect()
    base = first["key-one"].split("#")[0]
    browser_store.reset_store_probe_cache()

    # A rotated value, with tags left on the unfingerprinted and provider origins.
    _, cards, _ = _collect({base: "other-org", f"cookie:{PROVIDER}": "other-org"})

    assert [card["account_id"] for card in cards] == [None]


def test_expired_cookies_are_skipped_and_a_profile_counts_a_value_once(tmp_path, system):
    past = int(time.time()) - 60
    _firefox(tmp_path, system, "aaa.default", ("expired", past), ("live", 0), ("live", 0))
    chromium_past = (past + 11644473600) * 1_000_000
    _chromium(tmp_path, system, "Default", (b"v20" + b"\x01" * 32, chromium_past))

    _, cards, _ = _collect()

    assert [card["metadata"]["session_cookie"] for card in cards] == ["live"]
    assert sidecar.blocked_source_entries() == []


def test_an_app_bound_store_is_blocked_once(tmp_path, system):
    _chromium(tmp_path, system, "Default", (b"v20" + b"\x01" * 32, 0))

    _, cards, _ = _collect()
    _collect()

    assert cards == []
    entries = sidecar.blocked_source_entries()
    assert [(e["provider_id"], e["reason"]) for e in entries] == [(PROVIDER, "source_unsupported")]


def test_a_locked_store_does_not_stop_the_others(tmp_path, system, monkeypatch):
    locked = _chromium(tmp_path, system, "Default", (b"v10" + b"\x01" * 32, 0))
    _firefox(tmp_path, system, "aaa.default", ("key-one", 0))

    real_open = browser_store._open_ro

    def _open(path, timeout=0.0):
        if path == locked:
            return None, browser_store.StoreState.LOCKED, "held open by another process", None
        return real_open(path, timeout)

    monkeypatch.setattr(browser_store, "_open_ro", _open)

    origins, _, _ = _collect()

    assert list(origins) == ["key-one"]
    assert [e["reason"] for e in sidecar.blocked_source_entries()] == ["source_locked"]


@pytest.mark.parametrize("system", ["Linux"], indirect=True)
def test_every_linux_chromium_profile_is_read(tmp_path, system):
    _chromium(tmp_path, system, "Default", (_v10("key-one"), 0))
    _chromium(tmp_path, system, "Profile 7", (_v10("key-two"), 0))

    origins, _, _ = _collect()

    assert origins["key-one"].startswith(f"cookie:{PROVIDER}/Chrome/Default/Cookies#")
    assert origins["key-two"].startswith(f"cookie:{PROVIDER}/Chrome/Profile 7/Cookies#")


def test_no_value_or_profile_name_is_logged(tmp_path, system, caplog):
    caplog.set_level(logging.DEBUG)
    _firefox(tmp_path, system, "zzz.private-name", ("secret-value", 0))
    # A value sqlite cannot decode is quoted in its error message.
    path = _firefox(tmp_path, system, "yyy.broken-name", ("x", 0))
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("UPDATE moz_cookies SET value = CAST(X'736563726574FF' AS TEXT)")

    _, cards, blocked = _collect()

    assert len(cards) == 1
    everything = caplog.text + json.dumps([blocked, sidecar.blocked_source_entries()])
    assert "secret" not in everything
    info = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert any("cookie source: Firefox #" in line for line in info)
    assert not any("-name" in line for line in info)


def test_the_subscription_cookie_still_takes_the_first_value(tmp_path, system):
    for profile, value in [("aaa.default", "one"), ("bbb.default", "two")]:
        path = _firefox(tmp_path, system, profile, (value, 0))
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.execute("UPDATE moz_cookies SET host = '.claude.ai'")

    cards, _ = sidecar.GenericCollector.collect_provider(
        "anthropic",
        {
            "rules": [
                {
                    "type": "cookie",
                    "name": "sessionKey",
                    "domains": ["claude.ai"],
                    "mapping": {"value": "cookie_sessionKey"},
                }
            ]
        },
    )

    assert [c["metadata"]["credential_origin"] for c in cards] == ["cookie:anthropic/session"]
