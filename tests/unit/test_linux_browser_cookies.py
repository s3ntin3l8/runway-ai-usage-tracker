"""Synthetic Linux Chromium stores, read through ``get_cookie``; no real keyring."""

import hashlib
import sqlite3
import sys
from contextlib import closing
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from scripts import sidecar
from scripts.sidecar_pkg import browser_store

HOST = ".example.com"


def _encrypt(prefix, password, value="session-value", digest_host=None):
    key = hashlib.pbkdf2_hmac("sha1", password, b"saltysalt", 1, 16)
    plain = value.encode()
    if digest_host:
        plain = hashlib.sha256(digest_host.encode()).digest() + plain
    padder = padding.PKCS7(128).padder()
    plain = padder.update(plain) + padder.finalize()
    encryptor = Cipher(algorithms.AES(key), modes.CBC(b" " * 16)).encryptor()
    return prefix + encryptor.update(plain) + encryptor.finalize()


def _keyring(monkeypatch, secrets):
    items = [
        SimpleNamespace(get_label=lambda label=label: label, get_secret=lambda s=s: s)
        for label, s in secrets.items()
    ]
    monkeypatch.setitem(
        sys.modules,
        "secretstorage",
        SimpleNamespace(
            dbus_init=lambda: SimpleNamespace(close=lambda: None),
            get_default_collection=lambda conn: SimpleNamespace(get_all_items=lambda: items),
        ),
    )


def _get_cookie(tmp_path, monkeypatch, blob, version=23, browser="Chrome"):
    path = tmp_path / "Cookies"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE meta (key TEXT, value TEXT)")
        conn.execute("INSERT INTO meta VALUES ('version', ?)", (str(version),))
        conn.execute("CREATE TABLE cookies (host_key TEXT, name TEXT, encrypted_value BLOB)")
        conn.execute("INSERT INTO cookies VALUES (?, 'session', ?)", (HOST, blob))
    target = {
        "browser": browser,
        "type": "chromium",
        "path": path,
        "profile": "Default",
        "store": "Cookies",
    }
    monkeypatch.setattr(sidecar.platform, "system", lambda: "Linux")
    monkeypatch.setattr(sidecar.BrowserCookieExtractor, "get_all_paths", lambda: [target])
    browser_store.reset_store_probe_cache()
    return sidecar.BrowserCookieExtractor.get_cookie("example.com", "session")


def test_v10_uses_the_fixed_password_without_a_keyring(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "secretstorage", None)  # importing it fails
    blob = _encrypt(b"v10", b"peanuts")
    assert _get_cookie(tmp_path, monkeypatch, blob) == "session-value"


@pytest.mark.parametrize("version,digest_host", [(23, None), (24, HOST)])
def test_v11_uses_the_keyring_secret(tmp_path, monkeypatch, version, digest_host):
    _keyring(monkeypatch, {"Chrome Safe Storage": b"synthetic-secret"})
    blob = _encrypt(b"v11", b"synthetic-secret", digest_host=digest_host)
    assert _get_cookie(tmp_path, monkeypatch, blob, version) == "session-value"


@pytest.mark.parametrize("browser", ["Chrome", "Chromium (Snap)", "Edge"])
def test_v11_is_found_when_several_browsers_have_a_secret(tmp_path, monkeypatch, browser):
    own = {"Chrome": "Chrome", "Chromium (Snap)": "Chromium", "Edge": "Microsoft Edge"}[browser]
    secrets = {
        f"{name} Safe Storage": name.encode() for name in ("Chrome", "Chromium", "Microsoft Edge")
    }
    _keyring(monkeypatch, secrets)
    blob = _encrypt(b"v11", own.encode(), digest_host=HOST)
    assert _get_cookie(tmp_path, monkeypatch, blob, 24, browser) == "session-value"


@pytest.mark.parametrize(
    "version,password,digest_host",
    [
        (23, b"wrong-secret", None),
        (24, b"wrong-secret", HOST),
        (24, b"synthetic-secret", "other.example.org"),
        (24, b"synthetic-secret", None),
    ],
)
def test_a_wrong_key_or_host_gives_no_cookie(tmp_path, monkeypatch, version, password, digest_host):
    _keyring(monkeypatch, {"Chrome Safe Storage": b"synthetic-secret"})
    blob = _encrypt(b"v11", password, digest_host=digest_host)
    assert _get_cookie(tmp_path, monkeypatch, blob, version) is None


@pytest.mark.parametrize("blob", [b"v11" + b"x" * 16, b"v12" + b"x" * 16, b"v10short"])
def test_unreadable_ciphertext_is_never_returned_as_text(tmp_path, monkeypatch, blob):
    _keyring(monkeypatch, {})
    assert _get_cookie(tmp_path, monkeypatch, blob) is None
