"""The real transport talks only to synthetic subprocesses, never Security.framework."""

import contextlib
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from scripts.sidecar_pkg import macos_keychain_store as store

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="Darwin native transport uses POSIX pipes"
)


@pytest.fixture
def client_factory(tmp_path):
    clients = []

    def make(mode="echo", timeout=1):
        from scripts.sidecar_pkg.keychain_client import KeychainClient

        script = tmp_path / (mode + ".py")
        script.write_text("""import os,sys,time,struct,plistlib
while True:
    header=sys.stdin.buffer.read(4)
    if not header: break
    request=plistlib.loads(sys.stdin.buffer.read(struct.unpack('>I',header)[0]))
    mode=sys.argv[1]
    if mode=='hang': time.sleep(20)
    if mode=='eof': sys.exit(0)
    if mode=='oversize': sys.stdout.buffer.write(struct.pack('>I',4194305)); sys.stdout.buffer.flush(); continue
    if mode=='malformed': data=b'private-secret'
    else: data=plistlib.dumps({'error':'denied'} if mode=='deny' else {'result':{'pid':os.getpid(),'value':request['query']}})
    frame=struct.pack('>I',len(data))+data
    for byte in frame:
        sys.stdout.buffer.write(bytes([byte])); sys.stdout.buffer.flush()
""")
        client = KeychainClient(command=[sys.executable, str(script), mode], timeout=timeout)
        clients.append(client)
        return client

    yield make
    for client in clients:
        client.close()


def test_many_operations_reuse_one_worker(client_factory):
    client = client_factory()
    results = [client.call("copy", {"index": i}, {}, group="code") for i in range(21)]
    assert len({r["pid"] for r in results}) == 1
    assert [r["value"]["index"] for r in results] == list(range(21))


def test_concurrent_frames_are_not_interleaved(client_factory):
    client = client_factory()

    def call(i):
        return client.call("copy", {"index": i}, {}, group="code")["value"]["index"]

    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(call, range(16))) == list(range(16))


@pytest.mark.parametrize(
    "mode,reason,timeout",
    [
        # The child sleeps 20 s before it answers, so the client's own deadline
        # has to expire first - and that does not depend on the child booting.
        ("hang", "timed_out", 0.15),
        # These children answer as soon as they are up. The client's budget
        # covers the spawn *and* the cold interpreter start, so it has to be
        # wide enough for that on a loaded machine; otherwise the call ends on
        # its own deadline ("timed_out") instead of reporting the child's
        # failure.
        ("eof", "unavailable", 5),
        ("oversize", "unavailable", 5),
        ("malformed", "unavailable", 5),
        ("deny", "denied", 5),
    ],
)
def test_failed_worker_is_retired_and_group_latched(client_factory, mode, reason, timeout):
    client = client_factory(mode, timeout=timeout)
    with pytest.raises(store.KeychainError, match="^" + reason + "$"):
        client.call("copy", {}, {}, group="code")
    assert client.access_blocked("code")
    with pytest.raises(store.KeychainError):
        client.call("copy", {}, {}, group="code")


def test_denial_groups_are_independent(client_factory):
    client = client_factory()
    client.block_access("code")
    with pytest.raises(store.KeychainError):
        client.call("copy", {}, {}, group="code")
    assert client.call("copy", {}, {}, group="storage")["pid"] > 0


def test_permission_rechecked_after_waiting_for_request_lock(client_factory):
    client = client_factory()
    allowed = [True]
    started = threading.Event()

    def mutate():
        started.set()
        return client.call(
            "update", {}, {"data": b"synthetic"}, group="code", allowed=lambda: allowed[0]
        )

    with client._request_lock:
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(mutate)
            assert started.wait(1)
            allowed[0] = False
            client._request_lock.release()
            try:
                with pytest.raises(store.KeychainError, match="permission disabled"):
                    future.result(1)
            finally:
                client._request_lock.acquire()
    assert client._process is None


def test_shutdown_interrupts_active_io(client_factory):
    import time

    # The child's "hang" mode sleeps 20s before it answers, so a client
    # timeout below that is what makes an uninterrupted call fail with
    # "timed_out" instead of succeeding. The difference between that and
    # "cancelled" is what the assertion below turns on.
    timeout = 10
    client = client_factory("hang", timeout=timeout)
    # The wait for the worker has to outlast the client's own deadline, so a
    # call that dies on that deadline is reported as a call that ended rather
    # than as a worker that never came up.
    worker_wait = timeout + 5

    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(client.call, "copy", {}, {}, group="code")

        # A shutdown can only interrupt a request that is still in flight, so
        # wait for the worker to come up first - but not past the call itself:
        # if the call has already ended, there is no in-flight request left to
        # interrupt.
        deadline = time.monotonic() + worker_wait
        while client._process is None:
            if future.done():
                pytest.fail(
                    f"the call ended before the shutdown could interrupt it: {future.exception()!r}"
                )
            if time.monotonic() >= deadline:
                pytest.fail("the keychain worker never started")
            time.sleep(0.005)
        process = client._process

        client.close()

        # Every path a shutdown can take ends in "cancelled": close() sets
        # _closed and bumps _generation, so KeychainClient._cancelled() holds
        # in both the OSError handler and the KeychainError handler. Asserting
        # that reason is what tells "the shutdown interrupted the call" apart
        # from "the call timed out on its own" -- and the latter is a
        # KeychainError too, so raising any KeychainError would not.
        try:
            future.result(timeout)
        except TimeoutError:
            pytest.fail(f"the shutdown did not interrupt the call within {timeout}s")
        except store.KeychainError as exc:
            assert exc.reason == "cancelled", (
                f"the call ended with reason {exc.reason!r}; the shutdown has to "
                "interrupt the request, not time it out"
            )
        else:
            pytest.fail("the call succeeded; the shutdown did not interrupt it")
        assert process.poll() is not None


def test_shutdown_does_not_close_streams_while_call_uses_raw_fd(client_factory):
    import selectors

    client = client_factory("hang", timeout=5)
    before_read_select = threading.Event()
    resume_read_select = threading.Event()
    original_ready = client._ready

    def paused_ready(fd, event, deadline, generation):
        if event == selectors.EVENT_READ:
            before_read_select.set()
            assert resume_read_select.wait(5)
        return original_ready(fd, event, deadline, generation)

    client._ready = paused_ready

    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(client.call, "copy", {}, {}, group="code")
        assert before_read_select.wait(5)
        process = client._process
        assert process is not None
        client.close()
        assert process.poll() is not None
        # The in-flight call still owns the pipe descriptors until it exits,
        # so a concurrent close() cannot release their numbers for reuse.
        assert not process.stdin.closed
        assert not process.stdout.closed
        resume_read_select.set()
        with pytest.raises(store.KeychainError, match="^cancelled$"):
            future.result(2)
        assert process.stdin.closed
        assert process.stdout.closed


def test_close_and_reopen_during_inflight_call_preserves_new_worker(client_factory):
    import selectors

    client = client_factory("echo", timeout=5)
    before_read_select = threading.Event()
    resume_read_select = threading.Event()
    paused = False
    original_ready = client._ready

    def paused_ready(fd, event, deadline, generation):
        nonlocal paused
        if event == selectors.EVENT_READ and not paused:
            paused = True
            before_read_select.set()
            assert resume_read_select.wait(5)
        return original_ready(fd, event, deadline, generation)

    client._ready = paused_ready

    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(client.call, "copy", {"index": 0}, {}, group="code")
        assert before_read_select.wait(5)
        first_process = client._process
        assert first_process is not None
        client.close()
        client.reopen()
        assert first_process.poll() is not None
        assert not first_process.stdin.closed
        assert not first_process.stdout.closed
        resume_read_select.set()
        with pytest.raises(store.KeychainError, match="^cancelled$"):
            future.result(2)
        assert first_process.stdin.closed
        assert first_process.stdout.closed
        assert client._in_use is None

    result = client.call("copy", {"index": 1}, {}, group="code")
    new_process = client._process
    assert result["pid"] != first_process.pid
    assert new_process is not None
    assert new_process.pid == result["pid"]
    assert not new_process.stdin.closed
    assert not new_process.stdout.closed
    assert client._in_use is None


def test_waiting_timeout_does_not_kill_another_request(client_factory):
    # The client's deadline is 0.2 s, so the wait for its outcome has to
    # outlast that: on a loaded machine the thread that raises the timeout can
    # be scheduled late, and a bare TimeoutError here would hide the reason
    # the call actually ended with.
    client = client_factory("hang", timeout=0.2)
    with ThreadPoolExecutor(1) as pool:
        with client._request_lock:
            future = pool.submit(client.call, "copy", {}, {}, group="other")
            with pytest.raises(store.KeychainError, match="timed_out"):
                future.result(5)
        assert client._process is None
        assert not client.access_blocked("other")


def test_stalled_request_write_is_bounded(client_factory):
    import time

    client = client_factory(timeout=0.15)
    client._command = [sys.executable, "-c", "import time; time.sleep(20)"]
    start = time.monotonic()
    with pytest.raises(store.KeychainError, match="timed_out"):
        client.call("update", {}, {"data": b"x" * 1000000}, group="code", allowed=lambda: True)
    assert time.monotonic() - start < 2
    assert client._process is None


def test_failed_protocol_does_not_leak_payload(client_factory):
    client = client_factory("malformed")
    with pytest.raises(store.KeychainError) as caught:
        client.call("copy", {"service": "synthetic-private"}, {}, group="code")
    assert str(caught.value) == "unavailable"
    assert "private" not in repr(caught.value)


def test_worker_native_watchdog_terminates_stalled_call(tmp_path, monkeypatch):
    from scripts.sidecar_pkg.keychain_client import KeychainClient

    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[2]))
    marker = tmp_path / "native-call-started"
    script = tmp_path / "worker.py"
    # The watchdog starts before the native call does, so on a busy machine it can
    # fire before the marker is written. Hold its exit until the call has started;
    # the pause outlasts the watchdog, so every run covers that order.
    script.write_text("""import os,sys,threading,time
from pathlib import Path
from scripts.sidecar_pkg import keychain_worker as w
started=threading.Event()
exit_now=os._exit
def exit_once_started(code):
    started.wait(10)
    exit_now(code)
os._exit=exit_once_started
class API:
    def call(self,*args):
        Path(sys.argv[1]).touch()
        time.sleep(.2)
        Path(sys.argv[1]).write_text("started")
        started.set()
        time.sleep(20)
w._NativeAPI=API
w.TIMEOUT=.1
w.worker_main()
""")
    # Long enough for a slow worker start, but shorter than the stalled call: only
    # the watchdog ends it as "unavailable", the client's deadline is "timed_out".
    with_cleanup = KeychainClient(command=[sys.executable, str(script), str(marker)], timeout=10)
    try:
        with pytest.raises(store.KeychainError, match="unavailable"):
            with_cleanup.call("copy", {}, {}, group="synthetic")
    finally:
        with_cleanup.close()
    assert marker.read_text() == "started"


def test_worker_exits_when_parent_dies_during_native_call(tmp_path):
    import subprocess

    marker = tmp_path / "started"
    worker = tmp_path / "stalled_worker.py"
    # Expose file creation before readiness so existence alone cannot pass the handshake.
    worker.write_text("""import sys,time
from pathlib import Path
from scripts.sidecar_pkg import keychain_worker as w
class API:
    def call(self,*args):
        Path(sys.argv[1]).touch()
        time.sleep(.1)
        Path(sys.argv[1]).write_text('started')
        time.sleep(20)
w._NativeAPI=API
w.worker_main()
""")
    controller = tmp_path / "parent.py"
    controller.write_text("""import os,subprocess,sys,time
from pathlib import Path
from scripts.sidecar_pkg.keychain_client import encode_frame
p=subprocess.Popen([sys.executable,sys.argv[1],sys.argv[2]],stdin=subprocess.PIPE)
p.stdin.write(encode_frame({'operation':'copy','query':{},'values':{}})); p.stdin.flush()
deadline=time.monotonic()+2
while not Path(sys.argv[2]).exists() or Path(sys.argv[2]).read_text() != 'started':
    if time.monotonic()>deadline: raise RuntimeError('synthetic worker did not start')
    time.sleep(.005)
print('started',flush=True)
os._exit(0)
""")
    result = subprocess.run(
        [sys.executable, str(controller), str(worker), str(marker)],
        capture_output=True,
        timeout=4,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2])},
    )
    assert result.returncode == 0 and result.stdout == b"started\n" and result.stderr == b""
    assert marker.read_text() == "started"


def test_lifecycle_restart_preserves_denial_groups(client_factory):
    client = client_factory()
    first = client.call("copy", {}, {}, group="healthy")["pid"]
    client.block_access("blocked")
    client.close()
    client.reopen()
    assert client.call("copy", {}, {}, group="healthy")["pid"] != first
    assert client.access_blocked("blocked")


def test_cancelled_request_does_not_latch_permission_denial(client_factory):
    import time

    timeout = 5
    client = client_factory("hang", timeout=timeout)
    # The wait for the worker has to outlast the client's own deadline, so a
    # call that dies on that deadline is reported as a call that ended rather
    # than as a worker that never came up.
    worker_wait = timeout + 5

    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(client.call, "copy", {}, {}, group="code")
        deadline = time.monotonic() + worker_wait
        while client._process is None:
            if future.done():
                pytest.fail(
                    f"the call ended before the shutdown could interrupt it: {future.exception()!r}"
                )
            if time.monotonic() >= deadline:
                pytest.fail("the keychain worker never started")
            threading.Event().wait(0.005)
        client.close()
        with pytest.raises(store.KeychainError, match="cancelled"):
            future.result(worker_wait)
    assert not client.access_blocked("code")


def test_pipe_setup_failure_reaps_unpublished_worker(client_factory, monkeypatch):
    import subprocess

    from scripts.sidecar_pkg import keychain_client as module

    client = client_factory()
    spawned = []
    original = subprocess.Popen

    def spawn(*args, **kwargs):
        process = original(*args, **kwargs)
        spawned.append(process)
        return process

    monkeypatch.setattr(module.subprocess, "Popen", spawn)

    def fail(*args):
        raise OSError("synthetic pipe setup failure")

    monkeypatch.setattr(module.os, "set_blocking", fail)
    try:
        with pytest.raises(store.KeychainError, match="unavailable"):
            client.call("copy", {}, {}, group="code")
        assert client._process is None
        assert spawned[0].poll() is not None
    finally:
        client.close()


def test_daemon_config_reload_reopens_transport(client_factory, monkeypatch):
    from scripts import sidecar
    from scripts.sidecar_pkg import keychain_client as module

    client = client_factory()
    monkeypatch.setattr(module, "_CLIENT", client)
    first = client.call("copy", {}, {}, group="healthy")["pid"]

    class Thread:
        def __init__(self, **kwargs):
            pass

        def start(self):
            pass

        def join(self, **kwargs):
            pass

        def is_alive(self):
            return False

    monkeypatch.setattr(sidecar.threading, "Thread", Thread)
    runner = sidecar.DaemonRunner({"api_url": "http://localhost", "api_key": "synthetic"})
    runner.stop()
    runner.start()
    assert client.call("copy", {}, {}, group="healthy")["pid"] != first
    runner.stop()


def test_failed_update_exec_reopens_transport(client_factory, monkeypatch, tmp_path):
    from scripts.sidecar_pkg import keychain_client as module
    from scripts.sidecar_pkg import self_update

    client = client_factory()
    monkeypatch.setattr(module, "_CLIENT", client)
    first = client.call("copy", {}, {}, group="healthy")["pid"]
    monkeypatch.setattr(self_update, "_systemd_restart_exit_code", lambda: None)
    monkeypatch.setattr(self_update, "_release_lock", lambda: None)
    monkeypatch.setattr(self_update, "_run_pre_exec_hooks", lambda: None)
    monkeypatch.setattr(self_update, "_undo_pre_exec_hooks", lambda: None)
    monkeypatch.setattr(self_update, "_fresh_runtime_env", lambda **kwargs: {})

    def fail(*args):
        raise OSError("synthetic exec failure")

    monkeypatch.setattr(self_update.os, "execve", fail)
    with pytest.raises(OSError, match="synthetic exec failure"):
        self_update._relaunch_posix("cli", tmp_path / "synthetic")
    assert client.call("copy", {}, {}, group="healthy")["pid"] != first


def test_block_reason_accessor_and_logging_once_per_change(client_factory, monkeypatch, caplog):
    import logging

    from scripts.sidecar_pkg import keychain_client as module

    monkeypatch.setattr(module, "_CLIENT", None)
    assert module.access_groups_block_reason(["github-cli"]) is None

    client = client_factory()
    monkeypatch.setattr(module, "_CLIENT", client)

    with caplog.at_level(logging.WARNING, logger=module.__name__):
        client.block_access("github-cli", "denied")
        client.block_access("github-cli", "denied")
        client.block_access("github-cli", "denied")

    assert client.access_block_reason("github-cli") == "denied"
    assert module.access_groups_block_reason(["other", "github-cli"]) == "denied"
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "github-cli" in warnings[0].message
    assert "denied" in warnings[0].message

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger=module.__name__):
        client.block_access("github-cli", "timed_out")
        client.block_access("claude-code", "unavailable")

    assert client.access_block_reason("github-cli") == "timed_out"
    assert client.access_block_reason("claude-code") == "unavailable"
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 2
    assert any("github-cli" in w.message and "timed_out" in w.message for w in warnings)
    assert any("claude-code" in w.message and "unavailable" in w.message for w in warnings)

    # Clearing and re-blocking logs again.
    client.clear_access("github-cli")
    assert client.access_block_reason("github-cli") is None
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger=module.__name__):
        client.block_access("github-cli", "denied")
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1


def test_block_reason_vocabulary_is_fixed_and_strips_error_text(
    client_factory, monkeypatch, caplog, tmp_path
):
    import logging

    from scripts.sidecar_pkg import keychain_client as module

    script = tmp_path / "leaky_worker.py"
    script.write_text(
        "import plistlib, struct, sys\n"
        "header = sys.stdin.buffer.read(4)\n"
        "sys.stdin.buffer.read(struct.unpack('>I', header)[0])\n"
        "data = plistlib.dumps({'error': 'item=gh:github.com acct=alice-secret-msg'})\n"
        "sys.stdout.buffer.write(struct.pack('>I', len(data)) + data)\n"
        "sys.stdout.buffer.flush()\n",
        encoding="utf-8",
    )
    client = module.KeychainClient(command=[sys.executable, str(script)], timeout=5)
    try:
        monkeypatch.setattr(module, "_CLIENT", client)
        with caplog.at_level(logging.WARNING, logger=module.__name__):
            with pytest.raises(store.KeychainError, match="^unavailable$"):
                client.call("copy", {}, {}, group="github-cli")
            client.block_access("other-group", "raw error: acct=bob-secret-detail")

        assert client.access_block_reason("github-cli") == "unavailable"
        assert client.access_block_reason("other-group") == "unavailable"
        assert module.BLOCK_REASONS == frozenset({"denied", "timed_out", "unavailable"})
        for rec in caplog.records:
            assert "alice-secret-msg" not in rec.message
            assert "bob-secret-detail" not in rec.message
            assert "gh:github.com" not in rec.message
    finally:
        client.close()


def test_block_reasons_stay_within_protocol_and_server_contract():
    from typing import Literal, get_args, get_origin

    from app.models.source_controls import ScraperReport
    from scripts.sidecar_pkg.keychain_client import BLOCK_REASONS
    from scripts.sidecar_pkg.keychain_protocol import KEYCHAIN_REASONS

    annotation = ScraperReport.model_fields["state_reason"].annotation
    server_reasons = frozenset(
        val for arg in get_args(annotation) if get_origin(arg) is Literal for val in get_args(arg)
    )
    assert BLOCK_REASONS <= server_reasons
    assert BLOCK_REASONS <= KEYCHAIN_REASONS


def test_renewal_denial_suppresses_renewal_without_blocking_reads(client_factory):
    from scripts.sidecar_pkg.keychain_client import CLAUDE_CODE_GROUP, CLAUDE_CODE_RENEWAL_GROUP

    client = client_factory("echo", timeout=5)
    renewal = client_factory("deny", timeout=5)
    client._renewal = renewal
    renewal._blocked = client._blocked
    renewal._state_lock = client._state_lock

    with pytest.raises(store.KeychainError, match="^denied$"):
        client.call(
            "update",
            {"persistent": b"ref"},
            {"data": b"new"},
            group=CLAUDE_CODE_GROUP,
            allowed=lambda: True,
        )

    assert client.access_blocked(CLAUDE_CODE_RENEWAL_GROUP)
    assert client.access_block_reason(CLAUDE_CODE_RENEWAL_GROUP) == "denied"
    assert not client.access_blocked(CLAUDE_CODE_GROUP)

    # Subsequent renewal calls are suppressed under the renewal group.
    with pytest.raises(store.KeychainError, match="^denied$"):
        client.call(
            "copy",
            {"service": "Runway Claude Code renewal"},
            {},
            group=CLAUDE_CODE_GROUP,
            allowed=lambda: True,
        )

    # Read-only kc_helper copy calls under CLAUDE_CODE_GROUP keep succeeding.
    result = client.call(
        "copy",
        {"service": "Claude Code-credentials"},
        {},
        group=CLAUDE_CODE_GROUP,
        allowed=lambda: True,
    )
    assert result["value"] == {"service": "Claude Code-credentials"}


@pytest.mark.parametrize(
    "mode,reason,timeout", [("hang", "timed_out", 0.15), ("eof", "unavailable", 5)]
)
def test_renewal_persistent_ref_and_failures_use_renewal_group(
    client_factory, mode, reason, timeout
):
    from scripts.sidecar_pkg.keychain_client import CLAUDE_CODE_GROUP, CLAUDE_CODE_RENEWAL_GROUP

    client = client_factory("echo", timeout=5)
    renewal = client_factory(mode, timeout=timeout)
    client._renewal = renewal
    renewal._blocked = client._blocked
    renewal._state_lock = client._state_lock
    client._renewal_references.add(b"journal-ref")

    assert client.routes_to_renewal("copy", {"persistent": b"journal-ref"}) is True
    assert client.routes_to_renewal("copy", {"service": "Claude Code-credentials"}) is False

    with pytest.raises(store.KeychainError, match=f"^{reason}$"):
        client.call(
            "copy",
            {"persistent": b"journal-ref"},
            {},
            group=CLAUDE_CODE_GROUP,
            allowed=lambda: True,
        )

    assert client.access_block_reason(CLAUDE_CODE_RENEWAL_GROUP) == reason
    assert not client.access_blocked(CLAUDE_CODE_GROUP)
    assert (
        client.call(
            "copy",
            {"service": "Claude Code-credentials"},
            {},
            group=CLAUDE_CODE_GROUP,
            allowed=lambda: True,
        )["pid"]
        > 0
    )


def test_shutdown_wakes_call_when_pipe_stays_open_after_worker_dies(tmp_path, client_factory):
    """close() must cancel a blocked call even when the worker's death gives no EOF.

    The fake worker leaves a grandchild holding its stdout write end, so killing
    the worker never hangs up the pipe: the caller's selector gets no event and,
    before the fix, slept until the call's own 10 s deadline.
    """
    import signal
    import time

    from scripts.sidecar_pkg.keychain_client import KeychainClient

    grandchild_pid_file = tmp_path / "grandchild.pid"
    script = tmp_path / "holder.py"
    script.write_text(f"""import subprocess,sys,time
sys.stdin.buffer.read(4)
child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(30)'],
    stdin=subprocess.DEVNULL, stdout=sys.stdout.fileno(), stderr=subprocess.DEVNULL)
open({str(grandchild_pid_file)!r},'w').write(str(child.pid))
time.sleep(20)
""")
    timeout = 10
    client = KeychainClient(command=[sys.executable, str(script)], timeout=timeout)
    try:
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(client.call, "copy", {}, {}, group="code")
            deadline = time.monotonic() + 8
            while not grandchild_pid_file.exists() or not grandchild_pid_file.read_text():
                assert time.monotonic() < deadline, "the fake worker never spawned its grandchild"
                time.sleep(0.01)
            process = client._process
            assert process is not None

            started = time.monotonic()
            client.close()
            with pytest.raises(store.KeychainError) as caught:
                future.result(timeout)
            elapsed = time.monotonic() - started

        # (b) the caller got "cancelled", not "timed_out", and well inside its deadline.
        assert caught.value.reason == "cancelled"
        assert elapsed < timeout / 2
        # (a) the worker itself was terminated and reaped.
        assert process.poll() is not None
        assert process.stdin.closed and process.stdout.closed
        assert client._in_use is None
    finally:
        client.close()
        with contextlib.suppress(OSError, ValueError):
            os.kill(int(grandchild_pid_file.read_text()), signal.SIGKILL)
