"""One client must not hold up the others, and concurrent saves must not lose writes."""

import http.client
import json
import socket
import threading
from urllib.parse import urlencode

import pytest

from sidecar_app import settings_server as ss

NEW_KEY = "new-key"  # pragma: allowlist secret


@pytest.fixture
def config():
    return {"api_url": "https://old.example.com"}


@pytest.fixture
def server(config):
    srv = ss.SettingsServer(
        get_config=lambda: config,
        get_status=lambda: {"version": "9.9.9"},
        save_config=config.update,
        open_dashboard=lambda: None,
        open_logs=lambda: None,
        open_config=lambda: None,
        port=0,
    )
    srv.start()
    yield srv
    srv.stop()


def _request(server, method, path, body=None):
    origin = f"http://127.0.0.1:{server.port}"
    cookie = server.auth.session_cookie(server.port).split(";")[0]
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
    try:
        connection.request(method, path, body=body, headers={"Origin": origin, "Cookie": cookie})
        response = connection.getresponse()
        response.read()
        return response.status
    finally:
        connection.close()


def test_idle_connection_blocks_neither_requests_nor_stop(server):
    with socket.create_connection(("127.0.0.1", server.port), timeout=5):
        assert _request(server, "GET", "/status") == 200
        stopper = threading.Thread(target=server.stop, daemon=True)
        stopper.start()
        stopper.join(timeout=5)
        assert not stopper.is_alive()


def test_idle_connection_is_closed_after_the_read_timeout(server, monkeypatch):
    assert ss._Handler.timeout == 30
    # A handler still inside a request must not hold the interpreter at Quit.
    assert ss._SettingsServer.daemon_threads is True
    monkeypatch.setattr(ss._Handler, "timeout", 0.2)
    with socket.create_connection(("127.0.0.1", server.port), timeout=5) as idle:
        assert idle.recv(1) == b""


@pytest.mark.parametrize(
    ("path", "fields"),
    [
        ("/pair", {"server": "https://paired.example.com", "code": "ABCD-EFGH"}),
        ("/sources", {}),
    ],
)
def test_save_waits_for_another_handlers_write(server, config, monkeypatch, path, fields):
    """/pair and /sources share /save's lock."""
    from scripts.sidecar_pkg import pairing, source_settings

    monkeypatch.setattr(
        pairing,
        "redeem",
        lambda *args, **kwargs: {"api_url": "https://a.example.com", "device_id": "d1"},
    )
    monkeypatch.setattr(source_settings, "update", lambda cfg, command: {**cfg, "flag": True})
    saving, release, overlapped = threading.Event(), threading.Event(), threading.Event()

    def slow_save(new_config):
        if saving.is_set():
            overlapped.set()
        else:
            saving.set()
            release.wait(timeout=5)
        config.update(new_config)

    server._server.save_config = slow_save
    body = json.dumps(fields) if path == "/sources" else urlencode(fields)
    statuses = []

    def post(target, payload):
        statuses.append(_request(server, "POST", target, payload))

    first = threading.Thread(target=post, args=(path, body))
    second = threading.Thread(
        target=post, args=("/save", urlencode({"api_url": "https://b.example.com"}))
    )
    first.start()
    assert saving.wait(timeout=5)
    second.start()
    assert not overlapped.wait(timeout=0.5)
    release.set()
    first.join(timeout=5)
    second.join(timeout=5)

    assert statuses == [200, 200]
    assert config["api_url"] == "https://b.example.com"
    assert config["device_id" if path == "/pair" else "flag"]


def test_page_render_waits_for_a_save_in_progress(server, config):
    cleared, release = threading.Event(), threading.Event()

    def in_place_save(new_config):
        # As the tray app's reload does: clear the live dict, then refill it.
        config.clear()
        cleared.set()
        release.wait(timeout=5)
        config.update(new_config)

    server._server.save_config = in_place_save
    statuses = []
    saver = threading.Thread(
        target=_request,
        args=(server, "POST", "/save", urlencode({"api_url": "https://new.example.com"})),
    )
    reader = threading.Thread(target=lambda: statuses.append(_request(server, "GET", "/")))
    saver.start()
    assert cleared.wait(timeout=5)
    reader.start()
    reader.join(timeout=0.5)
    assert reader.is_alive()
    release.set()
    saver.join(timeout=5)
    reader.join(timeout=5)

    assert statuses == [200]


def test_concurrent_saves_do_not_lose_a_write(server, config):
    saving, release, overlapped = threading.Event(), threading.Event(), threading.Event()

    def slow_save(new_config):
        if saving.is_set():
            overlapped.set()
        else:
            saving.set()
            release.wait(timeout=5)
        config.update(new_config)

    server._server.save_config = slow_save

    def save(**fields):
        assert _request(server, "POST", "/save", urlencode(fields)) == 200

    first = threading.Thread(
        target=save, kwargs={"api_url": "https://a.example.com", "api_key": NEW_KEY}
    )
    second = threading.Thread(target=save, kwargs={"api_url": "https://b.example.com"})
    first.start()
    assert saving.wait(timeout=5)
    second.start()
    assert not overlapped.wait(timeout=0.5)
    release.set()
    first.join(timeout=5)
    second.join(timeout=5)

    assert config == {"api_url": "https://b.example.com", "api_key": NEW_KEY}
