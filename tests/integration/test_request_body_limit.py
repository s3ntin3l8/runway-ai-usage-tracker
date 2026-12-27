"""The request body cap, against a real uvicorn server (issue #1671).

Raw sockets, because the point is what the server answers while the client has
not finished sending: a response to a chunked body with no terminating chunk
proves the server did not wait to buffer the whole of it.
"""

import json
import socket
import threading
import time

import pytest
import uvicorn
from fastapi.routing import iter_route_contexts

from app.core.body_limit import MAX_REQUEST_BODY_BYTES, SELF_CAPPED_BODY
from app.main import app

HMAC_ROUTES = [
    "/api/v1/fleet/ingest",
    "/api/v1/fleet/source-sync",
    "/api/v1/fleet/credentials/manifest",
]
# One anonymous route and one admin route, both with a JSON body model.
BODY_MODEL_ROUTES = ["/api/v1/auth/session", "/api/v1/system/api-keys"]


@pytest.fixture(scope="module")
def port():
    # lifespan off: no collectors or pollers; the cap acts before any of them.
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=0, lifespan="off", log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert thread.is_alive() and time.monotonic() < deadline, "uvicorn did not start"
        time.sleep(0.01)
    yield server.servers[0].sockets[0].getsockname()[1]
    server.should_exit = True
    thread.join(10)


def _post(port: int, path: str, headers: dict[str, str], body_size: int = 0) -> tuple[int, bytes]:
    """Send the head and *body_size* bytes of chunks, never finishing the body."""
    head = {"Host": "localhost", "Content-Type": "application/json", "Connection": "close"}
    head.update(headers)
    lines = [f"POST {path} HTTP/1.1", *(f"{k}: {v}" for k, v in head.items()), "", ""]
    piece = b" " * (1024 * 1024)
    with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
        sock.sendall("\r\n".join(lines).encode())
        for start in range(0, body_size, len(piece)):
            piece = piece[: body_size - start]
            sock.sendall(b"%x\r\n%s\r\n" % (len(piece), piece))
        response = b""
        while data := sock.recv(65536):
            response += data
    status = int(response.split(b" ", 2)[1])
    return status, response.partition(b"\r\n\r\n")[2]


def _declared(length: int = MAX_REQUEST_BODY_BYTES + 1) -> dict[str, str]:
    return {"Content-Length": str(length)}


_CHUNKED = {"Transfer-Encoding": "chunked"}
# One byte over, so nothing is still in flight when the server answers and closes
# (unread bytes would turn the close into a reset that can lose the response).
_OVERSIZED = MAX_REQUEST_BODY_BYTES + 1


@pytest.mark.parametrize("path", BODY_MODEL_ROUTES)
def test_oversized_content_length_is_413(port, path):
    status, _ = _post(port, path, _declared())
    assert status == 413


@pytest.mark.parametrize("path", BODY_MODEL_ROUTES)
def test_oversized_chunked_body_is_413_before_it_ends(port, path):
    status, _ = _post(port, path, _CHUNKED, _OVERSIZED)
    assert status == 413


@pytest.mark.parametrize("chunked", [False, True])
@pytest.mark.parametrize("path", HMAC_ROUTES)
def test_hmac_routes_keep_their_413_body(port, monkeypatch, path, chunked):
    monkeypatch.setattr("app.core.config.settings.INGEST_API_KEY", "safe-ingest-secret")
    headers = {"X-Signature": "invalid", "X-Timestamp": str(time.time())}
    headers.update(_CHUNKED if chunked else _declared())
    status, body = _post(port, path, headers, _OVERSIZED if chunked else 0)
    assert status == 413
    assert json.loads(body) == {"detail": "Request body too large"}


@pytest.mark.parametrize("path", HMAC_ROUTES)
def test_hmac_routes_still_check_headers_before_size(port, monkeypatch, path):
    monkeypatch.setattr("app.core.config.settings.INGEST_API_KEY", "safe-ingest-secret")
    status, _ = _post(port, path, _declared())
    assert status == 401


def test_only_the_hmac_routes_override_the_cap():
    """A route that lifts the cap and takes a body parameter would have no limit."""
    lifted = [
        context
        for context in iter_route_contexts(app.routes)
        if getattr(context, "max_body_size", None) not in (None, MAX_REQUEST_BODY_BYTES)
    ]
    assert sorted(context.path for context in lifted) == sorted(HMAC_ROUTES)
    assert {context.max_body_size for context in lifted} == {SELF_CAPPED_BODY}
    assert all(context.body_field is None for context in lifted)
