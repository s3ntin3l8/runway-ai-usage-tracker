"""
Pytest configuration and shared fixtures for AI Usage Tracker tests.

Provides:
- Async test support via pytest-asyncio
- Mock httpx.AsyncClient for API testing
- Temporary environment variables for isolation
- Mock response data for various providers
"""

import atexit
import getpass
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import traceback
import uuid
import warnings
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from scripts.coverage_floors import CoverageFloors
from scripts.isolation_env import LIVE_STATE_ENV_VARS
from tests.fixtures.isolation import worker_paths


def _pytest_user() -> str:
    """The name pytest files its per-run temp directories under."""
    try:
        return getpass.getuser() or "unknown"
    except (ImportError, KeyError, OSError):
        return "unknown"


def _pytest_root_dir(temproot: Path) -> Path:
    """Where pytest keeps its per-run temp directories."""
    return temproot / f"pytest-of-{_pytest_user()}"


def _current_uid() -> int | None:
    """The current user's id, or None on a platform that has no such concept."""
    if os.name == "nt":
        return None
    try:
        return os.getuid()
    except AttributeError:  # pragma: no cover - platform dependent
        return None


def _pytest_root_usable(pytest_root: Path) -> bool:
    """Whether pytest can use this root for its per-run directories.

    Mirrors pytest's own rules (``_pytest/tmpdir.py``): the root must not be
    a symlink, must belong to the current user, and must accept a new
    directory. The write is actually attempted — a root left behind by an
    elevated process is typically readable but *not* writable, and a read
    check would wave it through.

    A missing root is fine: pytest creates it itself.
    """
    try:
        info = pytest_root.stat(follow_symlinks=False)
    except FileNotFoundError:
        try:
            pytest_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError:
            return False
        try:
            info = pytest_root.stat(follow_symlinks=False)
        except OSError:
            return False
    except OSError:
        return False
    if stat.S_ISLNK(info.st_mode):
        return False
    uid = _current_uid()
    if uid is not None and info.st_uid != uid:
        return False
    # A direct mkdir, not tempfile.mkdtemp: on Windows tempfile retries a
    # PermissionError up to TMP_MAX times (it cannot tell an unusable
    # directory from a reserved device name), which turns "this directory is
    # unusable" into a multi-minute hang.
    probe = pytest_root / f".write-probe-{os.getpid()}-{uuid.uuid4().hex}"
    try:
        probe.mkdir()
    except OSError:
        return False
    try:
        probe.rmdir()
    except OSError:
        return False
    return True


def _mkdir_private(path: Path) -> None:
    """Create ``path`` and any missing parent, all with private permissions.

    ``mkdir(parents=True)`` would leave the intermediate directories at the
    default 0755 — readable by every user on a shared host, which is exactly
    what a temp root must not be.
    """
    missing: list[Path] = []
    current = path
    while not current.exists():
        missing.append(current)
        if current.parent == current:
            break
        current = current.parent
    for directory in reversed(missing):
        try:
            directory.mkdir(mode=0o700)
        except FileExistsError:  # created concurrently
            pass


def _ensure_writable_pytest_root(temproot: Path | None = None) -> None:
    """Point pytest at a temp root this user can actually use.

    pytest keeps its per-run directories in ``%TEMP%\\pytest-of-<user>``. A
    directory left behind by another user's (or an elevated) process can carry
    an ACL that leaves this user unable to use it — pytest then fails *every*
    test with ``PermissionError`` before a single one runs. The repo's own
    runner sidesteps this with a unique ``--basetemp``
    (``scripts/dev_checks.py``); this keeps a bare ``pytest`` working too.

    The fallback is a fresh directory per run, not a shared one: pytest
    allocates its per-run directories under the root it is given, and a
    per-run root keeps concurrent runs from sharing anything. The cost is
    that a killed run can leave its fallback behind — pytest's own numbered
    directories are cleaned up on exit, this one only on a normal exit.

    An explicit ``PYTEST_DEBUG_TEMPROOT`` is left alone: the operator has
    already chosen a root, and pytest reads that variable itself. The
    directory is created if it is missing — pytest's own ``mkdir`` has no
    ``parents=True``, so a root that does not exist yet would fail every
    test.
    """
    chosen = os.environ.get("PYTEST_DEBUG_TEMPROOT")
    if chosen:
        try:
            _mkdir_private(Path(chosen))
        except OSError as exc:
            # Nothing left to do: pytest will fail every test with a
            # FileNotFoundError on <chosen>/pytest-of-<user>, and nothing
            # would hint that this variable was the cause.
            warnings.warn(
                f"PYTEST_DEBUG_TEMPROOT={chosen!r} could not be created ({exc}); "
                "pytest will fail to allocate its temp directories",
                RuntimeWarning,
                stacklevel=2,
            )
        return
    root = Path(tempfile.gettempdir()) if temproot is None else temproot
    if _pytest_root_usable(_pytest_root_dir(root)):
        return
    fallback = root / f"runway-pytest-{os.getpid()}-{uuid.uuid4().hex}"
    try:
        fallback.mkdir()
    except OSError:
        return  # Nothing left to try — let pytest report the real error.
    # PYTEST_DEBUG_TEMPROOT is the env var pytest reads for its temp root.
    os.environ["PYTEST_DEBUG_TEMPROOT"] = str(fallback)
    atexit.register(shutil.rmtree, fallback, True)


_ensure_writable_pytest_root()

# Force a localhost / un-secured configuration for tests, BEFORE any app
# module is imported. config.py runs _validate_security_invariants at import
# time, so an operator's .env that legitimately sets APP_HOST=0.0.0.0 would
# otherwise refuse to load the test suite. Tests that want to exercise the
# multi-host gates monkeypatch the live settings explicitly.
os.environ["APP_HOST"] = "127.0.0.1"
os.environ.pop("CORS_ORIGINS", None)
os.environ.pop("TLS_TERMINATED", None)
# An operator's .env may configure the admin and encryption keys. The
# EncryptionService singleton is built from them when the app is imported, and
# several modules hold that instance, so the suite has to neutralise them
# before the import instead of patching them afterwards. An empty value
# normalises to None (config.py), which keeps every keyless path keyless and
# leaves a keyed checkout behaving exactly like CI.
os.environ["ADMIN_API_KEY"] = ""
os.environ["DB_ENCRYPTION_KEY"] = ""
# pystray's dummy backend allows tray menu tests on headless Linux CI.
os.environ["PYSTRAY_BACKEND"] = "dummy"

# The test environment is isolated: a throwaway HOME, XDG directories and
# config root, so the suite never reads the operator's or the runner's real
# files. The runner (scripts/dev_checks.py locally, the shared CI workflow)
# points the whole run at one throwaway root and exports it as
# TEST_ISOLATION_ROOT.
#
# Each xdist worker then gets its own root. Without that, the four workers
# of a parallel run share a single app database file -- and two tests writing
# to the app engine at the same time would contend on it. The worker id is
# only known inside the worker, so the split happens here, before the app is
# imported and its settings singleton reads the paths.
_worker = os.environ.get("PYTEST_XDIST_WORKER", "").strip()
_isolation_root = os.environ.get("TEST_ISOLATION_ROOT", "").strip()
if not _isolation_root:
    # A bare ``pytest`` run (no runner exported a root) is isolated too: with
    # nothing to point HOME elsewhere, anything that resolves a home-relative
    # path writes into the operator's real one -- a Hermes extractor test did
    # exactly that and filled a live sidecar watermark with fixture keys. The
    # root is exported so xdist workers, which inherit this environment, split
    # it per worker instead of creating roots of their own; only this process
    # removes it.
    _isolation_root = tempfile.mkdtemp(prefix="runway-pytest-")
    os.environ["TEST_ISOLATION_ROOT"] = _isolation_root
    atexit.register(shutil.rmtree, _isolation_root, True)
_home, _config = worker_paths(Path(_isolation_root), _worker)
_home.mkdir(parents=True, exist_ok=True)
_config.mkdir(parents=True, exist_ok=True)
# State paths exported in the operator's shell would still reach live files
# (the app database, the CLI logins, the Hermes profiles) from a bare run, so
# they are scrubbed the same way the runner scrubs them.
for _name in LIVE_STATE_ENV_VARS:
    os.environ.pop(_name, None)
os.environ["HOME"] = str(_home)
os.environ["USERPROFILE"] = str(_home)
os.environ["APPDATA"] = str(_home / "AppData/Roaming")
os.environ["LOCALAPPDATA"] = str(_home / "AppData/Local")
os.environ["XDG_CONFIG_HOME"] = str(_home / ".config")
os.environ["XDG_DATA_HOME"] = str(_home / ".local/share")
os.environ["RUNWAY_CONFIG_DIR"] = str(_config)


def _inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    return True


import httpx
import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine

from app.core.config import Settings, settings
from app.core.net import LOOPBACK_HOSTS
from app.main import app
from app.services.token_cache import token_cache
from tests.fixtures.mock_data import (
    ANTHROPIC_OAUTH_RESPONSE,
    BIGMODEL_ZAI_RESPONSE,
    CHATGPT_USAGE_RESPONSE,
    CLAUDE_WEB_API_ORGS_RESPONSE,
    CLAUDE_WEB_API_USAGE_RESPONSE,
    GEMINI_QUOTA_RESPONSE,
    KIMI_RESPONSE,
    OPENCODE_GO_RESPONSE,
)
from tests.fixtures.sqlite import disable_fsync, skip_fsync_requested
from tests.fixtures.worker_death import (
    worker_death_diagnosis,
    worker_death_report,
)
from tests.windows_socketpair import install_windows_socketpair


@pytest.fixture(autouse=True)
def _fresh_token_cache_lock():
    """Give every test its own token-cache lock.

    The cache's `asyncio.Lock` binds to the first loop that contends for it, and a test that ends
    while a background task holds it (the durable reload now awaits a thread under the lock) would
    leave it locked and bound to a closed loop for every later test.
    """
    from app.services.token_cache import token_cache

    token_cache.reset_lock()
    yield
    token_cache.reset_lock()


@pytest.fixture(autouse=True)
def _no_database_work_on_the_event_loop(request):
    """Fail a test whose app code ran a database checkout on the event loop thread (#1480).

    `RUNWAY_LOOP_DB_GUARD=report` appends the call sites to `RUNWAY_LOOP_DB_GUARD_FILE`
    and fails nothing; `off` skips the guard.
    """
    from tests.fixtures import loop_db_guard

    mode = os.environ.get("RUNWAY_LOOP_DB_GUARD", "fail")
    if mode == "off":
        yield
        return
    loop_db_guard.install()
    loop_db_guard.drain()
    yield
    found = loop_db_guard.drain()
    if not found:
        return
    if mode == "report":
        out = loop_db_guard.report_file()
        if out is not None:
            with out.open("a") as fh:
                for site, count in sorted(found.items()):
                    fh.write(f"{count}\t{site}\t{request.node.nodeid}\n")
        return
    lines = "\n".join(f"  {count}x {site}" for site, count in sorted(found.items()))
    pytest.fail(
        "database work ran on the event loop thread (blocks every other request; see #1480):\n"
        + lines,
        pytrace=False,
    )


@pytest.fixture(scope="session", autouse=True)
def _guard_real_home_is_isolated():
    """Fail the whole run if it could still reach the operator's real home.

    The isolation above is what keeps a test from writing into the real
    ``~/.config/runway``; this proves the environment it set is still in
    force when the first test runs, so a later change to ``HOME`` or
    ``RUNWAY_CONFIG_DIR`` (a plugin, a fixture) cannot silently undo it. It
    cannot see a module that captured a home path before the block ran.
    """
    isolation_root = Path(os.environ["TEST_ISOLATION_ROOT"])
    problems: list[str] = []
    for label, path in (
        ("Path.home()", Path.home()),
        ("RUNWAY_CONFIG_DIR", Path(os.environ["RUNWAY_CONFIG_DIR"])),
    ):
        if not _inside(path, isolation_root):
            problems.append(f"{label} = {path}")
    if problems:
        pytest.exit(
            "tests are not isolated from the real home directory ("
            + "; ".join(problems)
            + f"); expected everything under {isolation_root}",
            returncode=3,
        )
    yield


@pytest.fixture(autouse=True)
def _restore_config_settings():
    """Undo an ``importlib.reload(app.core.config)`` that outlives its test.

    ``importlib.reload`` re-instantiates the module's ``settings`` attribute,
    while every consumer that bound ``from app.core.config import settings``
    at the top of its file keeps the pre-reload instance. Leave the fresh one
    in place and the two diverge for the rest of the session: a later test
    that patches its own top-level binding silently misses the live object
    the late-import consumers read - the fleet source protocol's shared-key
    check then fails on the mismatch (401 where it expects 403).

    Snapshotting the module and putting it back after every test retires the
    class of leak, not the instances of it - and it puts back the whole module,
    because the reload rebinds more than ``settings`` (the ``Settings`` class
    among them). The module is looked up directly: a guard that quietly
    disables itself when the import order changes is worse than one that fails
    loudly.
    """
    config_module = sys.modules["app.core.config"]
    snapshot = dict(config_module.__dict__)
    yield
    # Put the module back whole: the reload rebinds more than ``settings``
    # (the ``Settings`` class among them), so restoring one attribute would
    # leave the module half-reloaded - ``type(config.settings) is
    # config.Settings`` would be False.
    config_module.__dict__.clear()
    config_module.__dict__.update(snapshot)


def _install_stack_dump() -> None:
    """Dump every thread's stack every two minutes, when asked to.

    A worker that stalls takes the whole xdist run down with it, and the
    stack that says where it stalled is the only thing that names the cause.
    ``RUNWAY_TEST_STACKDUMP=1`` turns this on; it is off by default because
    it writes to stderr on a timer.
    """
    if os.environ.get("RUNWAY_TEST_STACKDUMP") != "1":
        return
    import faulthandler

    faulthandler.dump_traceback_later(120, repeat=True)


# This module is imported before any event loop exists -- in every xdist
# worker, which loads this same conftest -- so the replacement is in place
# before the first socketpair is created. CPython's Windows fallback can
# block a worker inside ``accept()`` forever (#830).
install_windows_socketpair()
_install_stack_dump()


@pytest.fixture(scope="session", autouse=True)
def _fast_sqlite_writes():
    """Stop SQLite from fsyncing every write the suite makes.

    The suite builds its own throwaway SQLite engines (a per-test
    ``SQLModel.metadata.create_all()`` plus a commit or two), and those
    engines never go through ``app.core.db.configure_sqlite_engine``. They
    therefore keep SQLite's default ``synchronous=FULL`` and fsync on every
    commit, which made the suite I/O-bound: profiling showed ~80% of the
    local run's wall time spent waiting on the filesystem rather than running
    code.

    The app engine is exempt -- it sets ``synchronous=NORMAL`` and WAL on
    purpose, and those are production decisions the suite must not change
    behind our back. See ``tests/fixtures/sqlite.py``.

    Set ``RUNWAY_TEST_SQLITE_SYNC=1`` to restore the durable default.
    """
    if skip_fsync_requested():
        yield
        return

    event.listen(Engine, "connect", disable_fsync)
    try:
        yield
    finally:
        event.remove(Engine, "connect", disable_fsync)


@pytest.fixture(scope="session", autouse=True)
def guard_implicit_text_encodings():
    """Refuse to write non-ASCII text without an explicit encoding.

    ``Path.write_text`` without an ``encoding`` argument uses the locale's
    preferred encoding, which on a default Windows install is cp1252. Text
    with a character outside cp1252 -- an arrow, an em-dash -- then raises
    ``UnicodeEncodeError``, and the error names neither the encoding nor the
    file. That is how ``tests/unit/test_gitignore_symlinked_dirs.py`` reported
    16 errors on a Windows checkout while passing on the Linux runner.

    The check runs at write time rather than in the source, because a static
    scan cannot tell which of the suite's implicit-encoding writes can
    produce non-ASCII: 219 of them omit the argument, and most write a value
    a scanner cannot read. What matters is the text that is actually written.

    The guard is deliberately narrow. ASCII is always safe, so it is left
    alone; writing non-ASCII with an explicit ``encoding="utf-8"`` is the
    supported way to do it. See ``tests/fixtures/encoding_guard.py``.
    """
    from tests.fixtures.encoding_guard import encoding_guard

    with encoding_guard():
        yield


@pytest.fixture(autouse=True)
def setup_test_settings(monkeypatch):
    """Ensure consistent settings for all tests, isolating them from the local .env."""
    monkeypatch.setattr(settings, "ADMIN_API_KEY", None)
    monkeypatch.setattr(
        "app.core.http_security.local_request_hosts",
        lambda: LOOPBACK_HOSTS | frozenset({"testserver", "test"}),
    )
    # An operator's .env may configure real forward-auth values (e.g. Authentik
    # header names, TRUSTED_PROXY_IPS) for their deployment; reset to the
    # Settings model's own defaults (not re-hardcoded here) so proxy-trust
    # tests aren't at the mercy of the local environment.
    for field in (
        "TRUSTED_PROXY_IPS",
        "FORWARD_AUTH_ENABLED",
        "RATE_LIMIT_PROXY_IPS",
        "FORWARD_AUTH_USER_HEADER",
        "FORWARD_AUTH_EMAIL_HEADER",
        "FORWARD_AUTH_GROUPS_HEADER",
        "FORWARD_AUTH_ALLOWED_GROUPS",
        "FORWARD_AUTH_ALLOWED_USERS",
        "FORWARD_AUTH_JWT_SECRET",
        "FORWARD_AUTH_JWT_ISSUER",
        "FORWARD_AUTH_JWT_AUDIENCE",
        "FORWARD_AUTH_JWT_HEADER",
        # The encryption key is neutralised before the app import above, so the
        # singleton and the modules holding it stay keyless; resetting the
        # setting keeps the per-test state at the model default as well.
        "DB_ENCRYPTION_KEY",
    ):
        monkeypatch.setattr(settings, field, Settings.model_fields[field].default)
    # The cloud collector is on by default, but no test should start its background loop
    # (and so never reach the provider); tests of the flag itself build a fresh Settings.
    monkeypatch.setattr(settings, "CLAUDE_CLOUD_COLLECTOR_ENABLED", False)
    # The Grok cloud events loop is also on by default; tests exercise it explicitly.
    monkeypatch.setattr(settings, "XAI_CLOUD_EVENTS_ENABLED", False)


@pytest.fixture(autouse=True)
def _reset_worktree_patterns_cache():
    """The worktree-pattern getter caches per process; tests use separate databases."""
    from app.services.worktree_patterns import invalidate_worktree_patterns

    invalidate_worktree_patterns()
    yield
    invalidate_worktree_patterns()


class ClaudeProofStub:
    """What the Claude credential proof answers in a test. Never reaches Claude.

    Unset, every proof fails as if Claude were unreachable, so a test that saves a
    Claude credential must say which account that credential proves (``identity``)
    or which failure Claude reports (``error``). ``calls`` records what was proven.
    A test that serves Claude's HTTP endpoints itself sets ``passthrough`` to run the
    real proof against them. ``organizations`` makes the cookie reach several
    organizations (#1427): unchosen, the proof binds none; chosen, it binds that one, and
    an organization outside the list is refused the way Claude refuses it.
    """

    def __init__(self, real=None) -> None:
        self.real = real
        self.passthrough = False
        self.identity: str | None = None
        self.organization_id: str | None = None
        self.account_label: str | None = None
        self.billing_type: str | None = None
        self.organizations: list[dict[str, str]] = []
        self.error: tuple[str, int] | None = None
        self.calls: list[dict[str, str | None]] = []

    async def __call__(self, *, cookie=None, oauth_token=None, organization_id=None, client=None):
        from app.services.claude_credential_proof import ClaudeCredentialProof, ClaudeProofError

        call: dict[str, str | None] = {"cookie": cookie, "oauth_token": oauth_token}
        if organization_id is not None:
            call["organization_id"] = organization_id
        self.calls.append(call)
        if self.passthrough:
            return await self.real(
                cookie=cookie,
                oauth_token=oauth_token,
                organization_id=organization_id,
                client=client,
            )
        if self.error is not None:
            raise ClaudeProofError(*self.error)
        if self.identity is None:
            raise ClaudeProofError("Claude is not reachable in tests", 503)
        bound = self.organization_id
        if organization_id is not None:
            if not any(org["id"] == organization_id for org in self.organizations):
                raise ClaudeProofError(
                    "This Claude session cannot read usage from the chosen organization", 422
                )
            bound = organization_id
        return ClaudeCredentialProof(
            identity=self.identity,
            organization_id=bound,
            account_label=self.account_label,
            billing_type=self.billing_type,  # type: ignore[arg-type]
            organizations=tuple(self.organizations),
        )


@pytest.fixture(autouse=True)
def claude_proof(monkeypatch):
    """Stub the Claude credential proof everywhere; see ``ClaudeProofStub``.

    A developer's own ``CLAUDE_SESSION_TOKEN`` must not start environment proofs across
    the suite either: tests of that path set it themselves.
    """
    from app.services import claude_credential_proof, claude_server_sources

    monkeypatch.delenv("CLAUDE_SESSION_TOKEN", raising=False)
    claude_server_sources.reset_state()
    stub = ClaudeProofStub(real=claude_credential_proof.prove_claude_credential)
    claude_credential_proof.clear_proof_cache()
    monkeypatch.setattr(claude_credential_proof, "prove_claude_credential", stub)
    yield stub
    claude_credential_proof.clear_proof_cache()
    claude_server_sources.reset_state()


@pytest.fixture(autouse=True)
async def clear_token_cache(monkeypatch):
    """Clear the global token cache before each test to ensure isolation."""
    from app.services import source_controls

    monkeypatch.setattr(source_controls, "_ENABLED", False)
    await token_cache.reset()


@pytest.fixture(autouse=True)
def isolate_token_health_state():
    """Keep Token Health tests independent of the host machine.

    ``get_health`` scans the server's own env vars / credential files and reads
    the process-wide auth-failure registry; without this, whatever the dev box
    exports (``GITHUB_TOKEN`` ...) or a previous test flagged would leak in.
    Tests exercising either path override the patch or mark the registry.
    """
    from app.services import auth_failures

    auth_failures.reset()
    with (
        patch("app.services.token_health._collect_server_credentials", return_value={}),
    ):
        yield
    auth_failures.reset()


@pytest.fixture(autouse=True)
def clear_response_cache():
    """Clear the process-wide TTL response cache before each test.

    app/core/cache.py backs resolve_user_tz + the /fleet, /global-stats,
    /top-*, and /forecast response caches with a module-level dict keyed by
    strings like "fleet" or "user_tz" — without this, a value cached by one
    test (e.g. a resolved timezone) would leak into the next test's assertions.
    """
    from app.core.cache import cache_clear

    cache_clear()
    yield
    cache_clear()


# The modules that can hold a reference to the mocked ``Session``.
#
# A module captures the mock by reading ``sqlmodel.Session`` at runtime, and
# the only ones that do are the ones this repository owns. The scan used to
# walk every module in ``sys.modules`` -- about 1900 of them, all cold, so
# 1.2ms a test: 5.3 seconds of CPU and 1.9 seconds of wall clock for a run
# of the suite, which is 5% of it. The scan is what keeps a captured mock
# from outliving the test that captured it.
#
# These are package *roots*. A module belongs to one of them when its name
# is the root itself or starts with it and a dot: ``app`` and ``app.models``
# are both the ``app`` package, and ``application`` is not.
#
# The narrowed walk is measured, not assumed: against a live ``sys.modules``
# of 1192 entries (median of 9 interleaved reps x 400 calls) it is 161-170
# us, against 214-227 us for the old walk over every module.
_REPOSITORY_MODULES = (
    "app",
    "installer",
    "scratch",
    "scripts",
    "sidecar_app",
    "sqlmodel",
    "tests",
    "webapp",
)
# The roots' submodules, for the one ``startswith`` that covers them, and the
# roots themselves as a set. Both tests are C-level, and both are inlined in
# the scan below rather than routed through a predicate: a call per module,
# ~1100 of them per test, costs more than the walk it saves.
_REPOSITORY_MODULE_ROOTS = frozenset(_REPOSITORY_MODULES)
_REPOSITORY_MODULE_PREFIXES = tuple(f"{root}." for root in _REPOSITORY_MODULES)


def is_repository_module(name: str) -> bool:
    """Whether ``name`` is a module this repository owns.

    The guard that pins the scan imports this, so the two cannot drift
    apart: they read the same two constants. A prefix that matched the
    submodules but not the package root would skip ``sys.modules["app"]``
    -- and a capture of the mocked ``Session`` in ``app/__init__.py`` would
    survive the teardown.
    """
    return name in _REPOSITORY_MODULE_ROOTS or name.startswith(_REPOSITORY_MODULE_PREFIXES)


def repair_captured_session(mock_session: MagicMock, session: type) -> None:
    """Put the real ``Session`` back in any module that captured the mock.

    A module that reads ``sqlmodel.Session`` at runtime captures the mock,
    and the capture outlives the test that made it. This walks the modules
    this repository owns and restores the real one in any of them that
    still holds the mock.

    The walk is the expensive part, so it is narrowed to those modules --
    and the narrowing is inlined here rather than routed through
    ``is_repository_module``: the call per module costs more than the walk
    it saves. The two read the same constants.
    """
    for name, module in tuple(sys.modules.items()):
        if module is None or (
            name not in _REPOSITORY_MODULE_ROOTS
            and not name.startswith(_REPOSITORY_MODULE_PREFIXES)
        ):
            continue
        if vars(module).get("Session") is mock_session:
            module.Session = session


@pytest.fixture(autouse=True)
def mock_db_session(monkeypatch):
    """Mock DB access without leaking patched Session classes across tests."""
    from sqlmodel import Session

    mock_session = MagicMock()
    mock_db = MagicMock()
    mock_db.exec.return_value.all.return_value = []
    mock_db.exec.return_value.first.return_value = None
    mock_db.query.return_value.filter.return_value.first.return_value = None
    mock_session.return_value.__enter__.return_value = mock_db
    # Share the undo stack with tests which temporarily restore real Session.
    # A separate patch context can otherwise undo before monkeypatch teardown,
    # leaving its mock installed globally for subsequent tests.
    monkeypatch.setattr("sqlmodel.Session", mock_session)
    yield mock_db
    repair_captured_session(mock_session, Session)


@pytest.fixture(autouse=True)
def close_managed_test_clients():
    """Close the TestClients a test created (see tests/fixtures/test_client).

    The clients in ``tests/fixtures/test_client`` share one event loop, so
    this releases the clients and leaves the loop alone. The loop itself
    belongs to the worker and is closed once, by
    ``close_shared_test_client_portal`` below.
    """
    from tests.fixtures.test_client import close_open_clients

    yield
    close_open_clients()


@pytest.fixture(scope="session", autouse=True)
def close_shared_test_client_portal():
    """Close the worker's event loop when the worker finishes.

    The clients in ``tests/fixtures/test_client`` share one event loop, so
    the loop outlives every test and has to be closed once — here — rather
    than per client. An event loop is a socket pair, and the Windows
    ephemeral-port range is about 16k sockets; a loop per client filled it.
    """
    yield
    from tests.fixtures.test_client import close_shared_portal

    close_shared_portal()


@pytest.fixture
def env_vars(monkeypatch):
    """Provide a helper to set environment variables during tests using monkeypatch."""

    def set_vars(**kwargs):
        for key, value in kwargs.items():
            monkeypatch.setenv(key, value)

    return set_vars


@pytest.fixture
async def api_client():
    """Provide an asynchronous httpx client for testing the FastAPI application."""
    async with httpx.AsyncClient(app=app, base_url="http://testserver") as client:
        yield client


@pytest.fixture
def mock_http_client():
    """Provide a mock httpx.AsyncClient for testing API calls."""
    client = AsyncMock(spec=httpx.AsyncClient)
    return client


@pytest.fixture
def temp_env_file():
    """Create a temporary .env file for testing configuration loading."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".env", delete=False) as f:
        f.write("CLAUDE_CODE_OAUTH_TOKEN=test_token\n")
        f.write("GITHUB_TOKEN=github_test_token\n")
        temp_path = f.name

    yield temp_path

    # Cleanup
    if os.path.exists(temp_path):
        os.unlink(temp_path)


@pytest.fixture
def mock_anthropic_oauth_response():
    """Mock response from Anthropic OAuth API."""
    return ANTHROPIC_OAUTH_RESPONSE


@pytest.fixture
def mock_claude_web_api_orgs_response():
    """Mock response from Claude Web API organizations endpoint."""
    return CLAUDE_WEB_API_ORGS_RESPONSE


@pytest.fixture
def mock_claude_web_api_usage_response():
    """Mock response from Claude Web API usage endpoint."""
    return CLAUDE_WEB_API_USAGE_RESPONSE


@pytest.fixture
def mock_gemini_quota_response():
    """Mock response from Gemini quota API."""
    return GEMINI_QUOTA_RESPONSE


@pytest.fixture
def mock_chatgpt_usage_response():
    """Mock response from ChatGPT wham/usage API."""
    return CHATGPT_USAGE_RESPONSE


@pytest.fixture
def mock_opencode_go_response():
    """Mock response from OpenCode Go API."""
    return OPENCODE_GO_RESPONSE


@pytest.fixture
def mock_zai_response():
    """Mock response from zAI (Zhipu) API."""
    return BIGMODEL_ZAI_RESPONSE


@pytest.fixture
def mock_kimi_response():
    """Mock response from Kimi (Moonshot) API."""
    return KIMI_RESPONSE


@pytest.fixture
def error_response():
    """Provide common error response mocks."""

    def _create(status_code=500, detail="Internal Server Error"):
        response = MagicMock(spec=httpx.Response)
        response.status_code = status_code
        response.json.return_value = {"detail": detail}
        response.text = json.dumps({"detail": detail})
        return response

    return _create


@pytest.fixture
def mock_http_response(monkeypatch):
    """Factory fixture to create mock httpx.Response objects."""

    def create_response(status_code=200, json_data=None, text=""):
        response = MagicMock(spec=httpx.Response)
        response.status_code = status_code
        response.json.return_value = json_data or {}
        response.text = text
        return response

    return create_response


@pytest.fixture
def mock_keyring():
    """Provide a mock keyring module for testing token retrieval."""
    with patch("app.core.config.keyring") as mock_keyring:
        mock_keyring.get_password.return_value = None
        yield mock_keyring


# Pytest asyncio configuration
def pytest_configure(config):
    """Configure pytest with asyncio mode."""
    config.addinivalue_line("markers", "asyncio: mark test as asyncio")
    config.pluginmanager.register(CoverageFloors(), "runway-coverage-floors")


def pytest_testnodedown(node, error):
    """Report a worker that died.

    xdist calls this for every worker that goes down: with ``error=None``
    for one that finished normally, and with the error for one that died.
    It is the first moment the master knows anything, and the only place the
    worker's id and the error the master saw are still available.

    The master is deliberately left alone. xdist replaces a crashed worker
    by default (up to ``--max-worker-restart`` times), so a run that can
    still finish must be allowed to finish: aborting here would turn a
    recoverable death into a failed run. The run-loop wrapper below is the
    backstop for the case where the master cannot recover.
    """
    if error is None:
        return  # a worker that finished normally

    print(worker_death_report(node, error), file=sys.stderr)


@pytest.hookimpl(wrapper=True)
def pytest_runtestloop(session):
    """Name the xdist worker-death crash instead of leaving an internal error.

    A worker that dies leaves the master unable to reschedule its nodes, and
    xdist's own ``KeyError`` then takes the master down with an
    ``INTERNALERROR`` that names neither the worker nor the cause. The verdict
    does not change -- the run still fails -- but the log says what happened
    and what to check.

    This is a strict no-op unless that specific ``KeyError`` escapes the run
    loop, including on the ordinary path and in the xdist workers, which load
    this same conftest.
    """
    try:
        result = yield
    except Exception as exc:
        diagnosis = worker_death_diagnosis(
            exc,
            (frame.filename for frame in traceback.extract_tb(exc.__traceback__)),
        )
        if diagnosis:
            print(diagnosis, file=sys.stderr)
        raise
    return result


@pytest.fixture(autouse=True)
def isolated_replay_receipts(monkeypatch, tmp_path):
    """Replay auth must never read/write the developer's real database."""
    from sqlmodel import create_engine

    from app.models.db import SidecarRequestReceipt

    replay_engine = None

    def get_engine():
        nonlocal replay_engine
        if replay_engine is None:
            replay_engine = create_engine(
                f"sqlite:///{tmp_path / 'replay.db'}",
                connect_args={"check_same_thread": False, "timeout": 30},
            )
            SidecarRequestReceipt.__table__.create(replay_engine)
        return replay_engine

    monkeypatch.setattr("app.core.replay.receipt_engine", get_engine)
    yield
    if replay_engine is not None:
        replay_engine.dispose()


@pytest.fixture
def make_symlink():
    """Skip only a missing Windows symlink privilege, never an application failure."""

    def create(link, target, *, target_is_directory=None):
        try:
            link.symlink_to(
                target,
                target_is_directory=target.is_dir()
                if target_is_directory is None
                else target_is_directory,
            )
        except OSError as exc:
            if os.name == "nt" and exc.winerror == 1314:
                pytest.skip(
                    "Windows symlink privilege unavailable (Developer Mode or elevation required)"
                )
            raise

    return create


@pytest.fixture
def isolated_git(tmp_path: Path):
    """Run git with every user-level ignore source taken out of the way.

    ``git check-ignore`` consults the system config, the global config and the
    default excludes file (``$XDG_CONFIG_HOME/git/ignore``). A developer's own
    ignore rules would otherwise decide the answer, and an assertion about
    this repository's .gitignore would pass for the wrong reason.

    The pre-commit hooks export ``GIT_DIR`` so that their own staging does not
    touch the checkout; in a worktree ``.git`` is a file, so an inherited
    ``GIT_DIR`` makes git refuse to run outside a work tree, and an inherited
    ``GIT_DIR`` would also make ``git init`` reinitialise the checkout running
    the test. Every ``GIT_*`` variable is therefore dropped.
    """
    empty_config = tmp_path / "gitconfig"
    empty_config.write_text("", encoding="utf-8")
    empty_excludes = tmp_path / "gitignore"
    empty_excludes.write_text("", encoding="utf-8")
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = str(empty_config)

    def run(
        *args: str,
        cwd: Path | None = None,
        stdin: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        command = ["git", "-c", f"core.excludesFile={empty_excludes}", *args]
        return subprocess.run(
            command,
            cwd=cwd,
            input=stdin,
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )

    return run


@pytest.fixture(autouse=True)
def forbid_native_keychain_access(monkeypatch):
    """Unit/integration tests must explicitly supply synthetic credential IO."""
    from scripts.sidecar_pkg import keychain_authorization, keychain_client, source_consent

    monkeypatch.setattr(source_consent, "POLICY", source_consent.SourcePolicy({}))
    from scripts.sidecar_pkg import source_protocol

    monkeypatch.setattr(source_protocol, "CLIENT", None)
    from scripts.sidecar_pkg.macos_keychain_store import KeychainError, _WorkerAPI

    monkeypatch.setattr(keychain_client, "_CLIENT", None)
    original = subprocess.run

    def guarded_run(command, *args, **kwargs):
        if (
            isinstance(command, list | tuple)
            and command
            and Path(str(command[0])).name == "security"
        ):
            raise AssertionError("Native Keychain lookup prohibited in tests")
        return original(command, *args, **kwargs)

    def forbidden(*args, **kwargs):
        raise KeychainError("unavailable")

    monkeypatch.setattr(subprocess, "run", guarded_run)
    monkeypatch.setattr(_WorkerAPI, "call", forbidden)
    monkeypatch.setattr(keychain_authorization, "HelperReadAPI", forbidden)
    yield
    keychain_client.close_keychain_client()
