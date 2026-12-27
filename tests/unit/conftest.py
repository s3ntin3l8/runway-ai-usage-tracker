import asyncio

import pytest

from app.services import credential_alerts as credential_alerts_module
from app.services import webhooks as webhooks_module

# Phase 1 schema reset: these test files reference deleted DB models
# (UsageSnapshot, UsageSnapshotModel, CumulativeUsage) and will be
# rewritten in later phases. Excluded from collection until then.
collect_ignore = [
    "test_accumulator.py",
    "test_compaction.py",
    "test_db_token_fields.py",
    "test_history_deltas.py",
    "test_history_helpers.py",
    "test_new_db_schemas.py",
    "test_poller_tokens.py",
]


@pytest.fixture(autouse=True)
def _fresh_alert_locks(monkeypatch):
    """A module-level asyncio.Lock binds to whichever event loop first awaits
    it; pytest-asyncio spins up a fresh loop per test, so a lock left over
    from a previous test's loop raises "bound to a different event loop".
    Give every test its own unbound Lock for both check_credential_alerts's
    and check_and_fire's dedup locks — shared here (rather than duplicated
    per test file) so the two fixtures can't drift apart. Harmless no-op for
    tests that never touch either module.
    """
    monkeypatch.setattr(credential_alerts_module, "_check_lock", asyncio.Lock())
    monkeypatch.setattr(webhooks_module, "_fire_lock", asyncio.Lock())


@pytest.fixture(autouse=True)
def _own_sidecar_dir(monkeypatch, tmp_path):
    """Give every test its own sidecar state directory: queue, watermarks, config.

    The tests of a worker otherwise share one, so a cycle flushes the payloads that
    an earlier test's failed push left in the offline queue (#1815). The directory is
    not created here; a test that sets RUNWAY_CONFIG_DIR itself overrides this.
    """
    monkeypatch.setenv("RUNWAY_CONFIG_DIR", str(tmp_path / ".runway-test-config"))


@pytest.fixture
def unhurried_lock(monkeypatch):
    """Give racing writers a lock budget a loaded test runner cannot exhaust.

    A checkpoint write or read waits at most LOCK_WAIT_SECONDS (250 ms) for SQLite's
    lock. On a busy runner the winner can hold it longer, so the loser was refused with
    checkpoint_unavailable instead of seeing the winner's result (#1415, #1834). The
    race tests check which outcomes are possible, not the bound; the bound has its own
    tests, which keep the real value, so this fixture is not autouse.
    """
    from app.services import claude_cloud_checkpoints as checkpoints

    monkeypatch.setattr(checkpoints, "LOCK_WAIT_SECONDS", 10.0)
