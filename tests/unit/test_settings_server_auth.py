"""Other local users can forge Host and Origin; only the tray's user has the token."""

import http.client
import os
import socket
import sys
from urllib.parse import urlsplit

import pytest

from sidecar_app import settings_auth
from sidecar_app import settings_server as ss


@pytest.fixture
def tray(monkeypatch):
    opened: list[str] = []
    saved: list[dict] = []
    actions: list[str] = []
    monkeypatch.setattr(ss.webbrowser, "open", opened.append)
    server = ss.SettingsServer(
        get_config=lambda: {"api_url": "https://current.example.com"},
        get_status=lambda: {"version": "9.9.9", "sidecar_id": "laptop"},
        save_config=saved.append,
        open_dashboard=lambda: actions.append("dashboard"),
        open_logs=lambda: None,
        open_config=lambda: None,
        port=0,
    )
    server.start()
    server.opened, server.saved, server.actions = opened, saved, actions  # type: ignore[attr-defined]
    yield server
    server.stop()


def _request(tray, method, path, body=None, cookie=None):
    """One request with a correct Origin, as any local program can send it."""
    connection = http.client.HTTPConnection("127.0.0.1", tray.port, timeout=5)
    headers = {"Origin": f"http://127.0.0.1:{tray.port}"}
    if cookie:
        headers["Cookie"] = cookie
    connection.request(method, path, body=body, headers=headers)
    response = connection.getresponse()
    result = response.status, dict(response.getheaders()), response.read().decode()
    connection.close()
    return result


def _open_tray_url(tray, url):
    """Follow the URL the tray opened and return (redirect target, cookie)."""
    parts = urlsplit(url)
    status, headers, _ = _request(tray, "GET", f"{parts.path}?{parts.query}")
    assert status == 303
    cookie = headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie
    return headers["Location"], cookie.split(";")[0]


@pytest.mark.parametrize(
    "path", ["/save", "/pair", "/sources", "/action/dashboard", "/action/full_disk_access"]
)
def test_post_without_token_is_refused_and_changes_nothing(tray, path):
    # No body: the gate decides on the headers, and an unread one resets on Windows.
    assert _request(tray, "POST", path)[0] == 403
    assert tray.saved == []
    assert tray.actions == []


@pytest.mark.parametrize("path", ["/", "/pair", "/sources", "/logs", "/status"])
@pytest.mark.parametrize("credential", ["none", "wrong", "launch", "non-ascii"])
def test_get_without_session_is_refused(tray, path, credential):
    name = f"runway_sidecar_{tray.port}"
    cookie = {
        "none": None,
        "wrong": f"{name}=nope",
        # The launch token shows up in process lists; it must not work as a cookie.
        "launch": f"{name}={tray.auth.launch_token}",
        "non-ascii": f"{name}=\xe9",
    }[credential]
    status, _, body = _request(tray, "GET", path, cookie=cookie)
    assert status == 403
    for secret in (tray.auth.launch_token, tray.auth.session_token, "current.example.com"):
        assert secret not in body


def test_the_trays_own_url_works(tray):
    tray.open()
    location, cookie = _open_tray_url(tray, tray.opened[0])
    assert location == "/"
    status, _, html = _request(tray, "GET", location, cookie=f"other=a b; {cookie}")
    assert status == 200 and 'value="https://current.example.com"' in html
    assert tray.auth.launch_token not in html and tray.auth.session_token not in html
    assert _request(tray, "GET", "/status", cookie=cookie)[0] == 200
    assert _request(tray, "POST", "/action/dashboard", cookie=cookie)[0] == 200
    assert tray.actions == ["dashboard"]
    status, _, _ = _request(
        tray, "POST", "/save", body=b"api_url=https://new.example.com", cookie=cookie
    )
    assert status == 200 and tray.saved[-1]["api_url"] == "https://new.example.com"


def test_pairing_url_keeps_its_query_through_the_redirect(tray):
    tray.open_pair("runway-sidecar://pair?server=https%3A%2F%2Fr.example.com&code=AB3DE-7XYZ9")
    location, cookie = _open_tray_url(tray, tray.opened[0])
    assert location == "/pair?server=https%3A%2F%2Fr.example.com&code=AB3DE-7XYZ9"
    status, _, html = _request(tray, "GET", location, cookie=cookie)
    assert status == 200 and 'id="target">https://r.example.com</div>' in html


def test_wrong_launch_token_gets_no_cookie(tray):
    status, headers, _ = _request(tray, "GET", "/?token=nope")
    assert status == 403
    assert "Set-Cookie" not in headers


def test_another_users_connection_cannot_use_the_launch_token(tray, monkeypatch):
    monkeypatch.setattr(ss, "peer_is_own_user", lambda peer, local: False)
    status, headers, _ = _request(tray, "GET", f"/?token={tray.auth.launch_token}")
    assert status == 403
    assert "Set-Cookie" not in headers


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc/net/tcp")
def test_peer_owner_is_read_from_the_socket_table(monkeypatch):
    with socket.create_server(("127.0.0.1", 0)) as listener:
        with socket.create_connection(listener.getsockname()) as client:
            peer, local = client.getsockname(), listener.getsockname()
            assert settings_auth.peer_is_own_user(peer, local)
            # A port nothing is connected from is refused, not assumed to be ours.
            assert not settings_auth.peer_is_own_user(("127.0.0.1", 1), local)
            uid = os.getuid()
            monkeypatch.setattr(settings_auth.os, "getuid", lambda: uid + 1)
            assert not settings_auth.peer_is_own_user(peer, local)


def test_peer_check_passes_where_the_table_is_unavailable(monkeypatch, tmp_path):
    monkeypatch.setattr(settings_auth.sys, "platform", "linux")
    monkeypatch.setattr(settings_auth, "_PROC_TABLES", (str(tmp_path / "missing"),))
    assert settings_auth.peer_is_own_user(("127.0.0.1", 1), ("127.0.0.1", 2))
    monkeypatch.setattr(settings_auth.sys, "platform", "darwin")
    assert settings_auth.peer_is_own_user(("127.0.0.1", 1), ("127.0.0.1", 2))
