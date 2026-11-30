"""Token Health and the credential inventory must agree on every credential's status.

They are built from different sources (the merged cache + config + server scan vs
``credential_sources``) but share one set of status rules. These tests drive both on the
same world so a divergence — e.g. one view honouring a refresh token or a rejection flag
and the other not — fails here instead of showing up as two screens disagreeing.
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta

import pytest

from app.services import auth_failures
from app.services import token_health as th
from app.services.credentials import inventory as credential_inventory
from app.services.token_health import (
    TokenHealthService,
    apply_rejection,
    credential_status,
)
from tests.unit._collector_manager_helpers import manager_fixture  # noqa: F401 — fixture
from tests.unit.token_health_world import ALICE, BOB, build_world


async def _both_views(monkeypatch):
    await build_world(monkeypatch)

    monkeypatch.setattr(credential_inventory, "engine", th.engine)
    monkeypatch.setattr(credential_inventory, "token_cache", th.token_cache)
    monkeypatch.setattr(credential_inventory, "scan_server_credentials", lambda: ({}, set()))
    health = {
        (r["provider"], r["account_id"], r["source_id"]): r["status"]
        for r in await TokenHealthService().get_health()
        if r.get("source_id")
    }
    inv = await credential_inventory.build_inventory()
    inventory = {
        (p.provider_id, a.account_id, s.source_id): s.status
        for p in inv.providers
        for a in p.accounts
        for s in a.sources
        if s.origin_kind == "machine"
    }
    return health, inventory


@pytest.mark.asyncio
async def test_both_views_agree_on_every_machine_credential(monkeypatch):
    health, inventory = await _both_views(monkeypatch)

    # Pending Claude (cache only) has no durable row, so only Token Health lists it.
    shared = {k for k in health if k[2] != "sidecar:pending"}
    assert shared == set(inventory) and shared
    assert {k: health[k] for k in shared} == {k: inventory[k] for k in shared}
    # Spot-check that agreement isn't vacuous: the world covers four distinct outcomes.
    assert {
        ("gemini", ALICE, "sidecar:g1"): "valid",  # refresh token: rolled by the server
        ("gemini", ALICE, "sidecar:g3"): "stale",  # machine went away
        ("openrouter", BOB, "sidecar:o1"): "invalid",  # provider rejected it
    }.items() <= inventory.items()


@pytest.mark.asyncio
async def test_a_durable_auth_failure_marks_the_credential_invalid_in_both_views(monkeypatch):
    """The last collection's auth failure is persisted on the source row; it used to
    colour only the inventory while Token Health (in-memory flags only) said "valid"."""
    await build_world(monkeypatch)
    from sqlmodel import select

    # The suite-wide autouse ``mock_db_session`` fixture replaces ``sqlmodel.Session``, so a
    # call-time ``from sqlmodel import Session`` would hand back a mock and silently write nothing.
    from sqlmodel.orm.session import Session

    from app.models.db import CredentialSource

    auth_failures.reset()  # no in-memory flag: only the durable row says it failed
    with Session(th.engine) as s:
        row = s.exec(
            select(CredentialSource).where(CredentialSource.source_id == "sidecar:g1")
        ).one()
        row.health = "auth_failed"
        s.add(row)
        s.commit()

    monkeypatch.setattr(credential_inventory, "engine", th.engine)
    monkeypatch.setattr(credential_inventory, "token_cache", th.token_cache)
    monkeypatch.setattr(credential_inventory, "scan_server_credentials", lambda: ({}, set()))
    key = ("gemini", ALICE, "sidecar:g1")
    health = {
        (r["provider"], r["account_id"], r.get("source_id")): r["status"]
        for r in await TokenHealthService().get_health()
    }
    inv = await credential_inventory.build_inventory()
    inventory = {
        (p.provider_id, a.account_id, s.source_id): s.status
        for p in inv.providers
        for a in p.accounts
        for s in a.sources
    }
    assert health[key] == inventory[key] == "invalid"


def test_apply_rejection_upgrades_usable_statuses_only():
    for usable in ("valid", "expiring", "unknown"):
        assert apply_rejection(usable, True) == "invalid"
        assert apply_rejection(usable, False) == usable
    # Already as bad as it gets, or no evidence either way: unchanged.
    assert apply_rejection("expired", True) == "expired"
    assert apply_rejection("stale", True) == "stale"
    assert apply_rejection("invalid", True) == "invalid"


def test_a_rejected_expiring_credential_is_invalid():
    """An "expiring" credential the provider rejected is invalid, not merely expiring.
    (Token Health used to leave it "expiring", so it never alerted.)"""
    soon = datetime.now(UTC).timestamp() + 3600
    kw = {
        "token_types": ["api_key"],
        "rollable": False,
        "live": True,
        "machine_sourced": True,
        "last_seen": datetime.now(UTC),
    }
    assert credential_status(exp=soon, rejected=False, **kw) == "expiring"
    assert credential_status(exp=soon, rejected=True, **kw) == "invalid"


def test_stale_wins_over_everything_for_an_unreported_machine_credential():
    kw = {
        "token_types": ["oauth_token"],
        "rollable": False,
        "live": False,
        "machine_sourced": True,
        "last_seen": datetime.now(UTC) - timedelta(days=2),
    }
    assert credential_status(exp=None, rejected=True, **kw) == "stale"


@pytest.mark.asyncio
async def test_a_rejection_flag_upgrades_usable_credentials_but_not_expired_or_stale(monkeypatch):
    """Through the real get_health: flagging an account marks each of its usable credentials
    ``invalid`` while ``expired`` and ``stale`` rows keep their (already bad / unknown)
    status — the one rule, applied to every row kind."""
    await build_world(monkeypatch)
    auth_failures.mark("gemini", ALICE)
    auth_failures.mark("chatgpt", ALICE)

    rows = {
        (r["provider"], r["account_id"], r.get("source_id")): r["status"]
        for r in await TokenHealthService().get_health()
    }
    assert rows[("gemini", ALICE, "sidecar:g1")] == "invalid"  # was valid
    assert rows[("gemini", ALICE, "sidecar:g2")] == "invalid"  # was valid
    assert rows[("gemini", ALICE, "sidecar:g3")] == "stale"  # unreported: unchanged
    assert rows[("chatgpt", ALICE, None)] == "expired"  # already expired: unchanged


# --- a durable auth failure only counts while it is still the account's story -----------


def _src(source_id="a", **kw):
    from app.models.db import CredentialSource

    return CredentialSource(
        provider_id="gemini",
        account_id=ALICE,
        source_id=source_id,
        source_type="file",
        source_label="creds.json",
        **kw,
    )


def test_is_durably_rejected_truth_table():
    from app.services.token_health import is_durably_rejected

    now = datetime.now(UTC)
    failed = _src("a", health="auth_failed", last_attempt_at=now - timedelta(minutes=5))

    assert is_durably_rejected(failed, []) is True  # nothing else to fall back on
    assert is_durably_rejected(_src("a", health="healthy"), []) is False
    # A disabled source is never tried again, so its last failure must not stand forever.
    assert is_durably_rejected(_src("a", health="auth_failed", enabled=False), []) is False

    working_later = _src("b", last_success_at=now)
    working_earlier = _src("b", last_success_at=now - timedelta(hours=1))
    disabled_sibling = _src("b", last_success_at=now, enabled=False)
    # Failover moved on to a sibling that has succeeded since: collection works.
    assert is_durably_rejected(failed, [working_later]) is False
    # ...but a success from *before* the failure doesn't vouch for the account now.
    assert is_durably_rejected(failed, [working_earlier]) is True
    # A disabled sibling isn't being collected, so its old success proves nothing.
    assert is_durably_rejected(failed, [disabled_sibling]) is True
    # The source itself (same id) is never its own sibling.
    assert is_durably_rejected(failed, [failed]) is True
    # A row from before provenance existed has no attempt time: any success supersedes it.
    legacy = _src("a", health="auth_failed")
    assert is_durably_rejected(legacy, [working_earlier]) is False
    assert is_durably_rejected(legacy, [_src("b")]) is True  # sibling never succeeded
    # Naive datetimes (what SQLite hands back) compare fine against aware ones.
    naive = _src("b", last_success_at=now.replace(tzinfo=None))
    assert is_durably_rejected(failed, [naive]) is False


async def _set_health(th, source_id, **fields):
    from sqlmodel import select
    from sqlmodel.orm.session import Session

    from app.models.db import CredentialSource

    with Session(th.engine) as s:
        row = s.exec(select(CredentialSource).where(CredentialSource.source_id == source_id)).one()
        for key, value in fields.items():
            setattr(row, key, value)
        s.add(row)
        s.commit()


async def _statuses():
    return {
        r.get("source_id"): r["status"]
        for r in await TokenHealthService().get_health()
        if r["provider"] == "gemini"
    }


@pytest.mark.asyncio
async def test_failed_over_source_does_not_stay_invalid_while_a_sibling_works(monkeypatch):
    """Source A is rejected, failover moves to B which succeeds. A keeps ``auth_failed`` (only
    A's own attempt rewrites it) but the account collects fine — banners and alerts must not
    report a rejected credential forever."""
    await build_world(monkeypatch)

    auth_failures.reset()
    now = datetime.now(UTC)
    await _set_health(
        th, "sidecar:g1", health="auth_failed", last_attempt_at=now - timedelta(minutes=2)
    )
    assert (await _statuses())["sidecar:g1"] == "invalid"  # nothing else has worked yet

    await _set_health(th, "sidecar:g2", last_success_at=now)
    statuses = await _statuses()
    assert statuses["sidecar:g1"] == "valid"  # superseded by g2's later success
    assert statuses["sidecar:g2"] == "valid"


@pytest.mark.asyncio
async def test_disabled_source_with_a_stored_auth_failure_is_not_invalid(monkeypatch):
    await build_world(monkeypatch)

    auth_failures.reset()
    await _set_health(th, "sidecar:g1", health="auth_failed", enabled=False)
    assert (await _statuses())["sidecar:g1"] == "valid"


@pytest.mark.asyncio
async def test_stale_source_with_a_stored_auth_failure_stays_stale(monkeypatch):
    await build_world(monkeypatch)

    auth_failures.reset()
    await _set_health(th, "sidecar:g3", health="auth_failed")
    assert (await _statuses())["sidecar:g3"] == "stale"


@pytest.mark.asyncio
async def test_no_internal_keys_leak_into_the_rows(monkeypatch):
    """``_rejected`` / ``_assumed`` / ``_rollable`` are scaffolding for the status passes."""
    await build_world(monkeypatch)

    await _set_health(th, "sidecar:g1", health="auth_failed")
    rows = await TokenHealthService().get_health()
    assert rows
    assert [k for r in rows for k in r if k.startswith("_")] == []


@pytest.mark.asyncio
async def test_inventory_applies_the_same_supersession_rule(monkeypatch):
    """Both views must treat a failed-over source identically (the original divergence)."""
    await build_world(monkeypatch)

    auth_failures.reset()
    now = datetime.now(UTC)
    await _set_health(
        th, "sidecar:g1", health="auth_failed", last_attempt_at=now - timedelta(minutes=2)
    )
    await _set_health(th, "sidecar:g2", last_success_at=now)
    monkeypatch.setattr(credential_inventory, "engine", th.engine)
    monkeypatch.setattr(credential_inventory, "token_cache", th.token_cache)
    monkeypatch.setattr(credential_inventory, "scan_server_credentials", lambda: ({}, set()))

    inv = await credential_inventory.build_inventory()
    inventory = {
        s.source_id: s.status for p in inv.providers for a in p.accounts for s in a.sources
    }
    assert inventory["sidecar:g1"] == (await _statuses())["sidecar:g1"] == "valid"


# --- is_flagged's "sole account" rule fed from two different row sets ------------------
#
# A flagged ``default`` (a pasted/env key was rejected) matches the default/config/server
# rows, and a non-default account only when it is the provider's sole account. Token Health
# builds "the provider's accounts" from the rows it emits; the inventory from durable
# ``credential_sources``. These pin that the two sets give the same answer end to end.


async def _openrouter_views(monkeypatch, *, with_config: bool):
    """Both views' statuses for openrouter's machine key (BOB) and its pasted config key."""
    from sqlmodel import select
    from sqlmodel.orm.session import Session

    from app.models.db import CredentialSource, ProviderConfig

    await build_world(monkeypatch)
    auth_failures.reset()
    auth_failures.mark("openrouter", "default")  # the pasted/env key was rejected
    with Session(th.engine) as s:
        if with_config:
            # Mirrors what saving a key does: a durable config source beside the ProviderConfig.
            s.add(
                CredentialSource(
                    provider_id="openrouter",
                    account_id="default",
                    source_id="config:openrouter:default",
                    source_type="config",
                    source_label="Manual configuration",
                )
            )
        else:
            for cfg in s.exec(
                select(ProviderConfig).where(ProviderConfig.provider_id == "openrouter")
            ):
                s.delete(cfg)
        s.commit()
    monkeypatch.setattr(credential_inventory, "engine", th.engine)
    monkeypatch.setattr(credential_inventory, "token_cache", th.token_cache)
    monkeypatch.setattr(credential_inventory, "scan_server_credentials", lambda: ({}, set()))

    health = {
        (r["account_id"], r.get("source_id")): r["status"]
        for r in await TokenHealthService().get_health()
        if r["provider"] == "openrouter"
    }
    inv = await credential_inventory.build_inventory()
    inventory = {
        (a.account_id, s.source_id): s.status
        for p in inv.providers
        if p.provider_id == "openrouter"
        for a in p.accounts
        for s in a.sources
    }
    return health, inventory


@pytest.mark.asyncio
async def test_flagged_default_beside_a_config_key_does_not_flag_the_machine_account(monkeypatch):
    health, inventory = await _openrouter_views(monkeypatch, with_config=True)

    # Token Health names the pasted key "config:default"; the inventory files it under the
    # real account id with its config source id.
    assert health[("config:default", None)] == "invalid"
    assert inventory[("default", "config:openrouter:default")] == "invalid"
    # The provider has two accounts, so bob is not "the sole account" in either view.
    assert health[(BOB, "sidecar:o1")] == inventory[(BOB, "sidecar:o1")] == "valid"


@pytest.mark.asyncio
async def test_flagged_default_flags_a_providers_sole_machine_account(monkeypatch):
    """With no config key, bob is openrouter's only account, so a rejected ``default`` (the
    unscoped credential a lone opaque key was pushed under) applies to it — in both views."""
    health, inventory = await _openrouter_views(monkeypatch, with_config=False)

    assert health[(BOB, "sidecar:o1")] == inventory[(BOB, "sidecar:o1")] == "invalid"


@pytest.mark.asyncio
async def test_both_views_agree_a_machines_rotating_login_has_no_server_refresh(monkeypatch):
    """A machine-owned Claude login is renewed by that machine's CLI: neither view offers a
    server Refresh, both still call it "valid" between rolls (an 8h access token must not
    sit at "expiring"), and the inventory says who renews it."""
    import time

    from sqlmodel.orm.session import Session

    from app.models.db import CredentialSource

    await build_world(monkeypatch)
    with Session(th.engine) as s:
        s.add(
            CredentialSource(
                provider_id="anthropic",
                account_id=ALICE,
                source_id="sidecar:c1",
                source_type="file",
                source_label=".credentials.json",
                credential_origin="path:/c1",
                sidecar_id="dev-01",
            )
        )
        s.commit()
    await th.token_cache.store(
        "anthropic",
        {
            "oauth_token": "claude-access",
            "refresh_token": "claude-rt",
            "expiry_date": str(int((time.time() + 8 * 3600) * 1000)),
        },
        account_id=ALICE,
        source_id="sidecar:c1",
        source="dev-01",
        source_metadata={"sidecar_id": "dev-01", "credential_origin": "path:/c1"},
    )
    monkeypatch.setattr(credential_inventory, "engine", th.engine)
    monkeypatch.setattr(credential_inventory, "token_cache", th.token_cache)
    monkeypatch.setattr(credential_inventory, "scan_server_credentials", lambda: ({}, set()))

    health = {
        (r["provider"], r["account_id"], r.get("source_id")): r
        for r in await TokenHealthService().get_health()
    }
    inv = await credential_inventory.build_inventory()
    inventory = {
        (p.provider_id, a.account_id, s.source_id): s
        for p in inv.providers
        for a in p.accounts
        for s in a.sources
    }

    claude = ("anthropic", ALICE, "sidecar:c1")
    assert health[claude]["can_refresh"] is False
    assert inventory[claude].can_refresh is False
    assert inventory[claude].refreshed_by == "machine"
    assert inventory[claude].rollable is True
    assert health[claude]["status"] == inventory[claude].status == "valid"

    # Gemini does not rotate: the server still refreshes it, in both views.
    gemini = ("gemini", ALICE, "sidecar:g1")
    assert health[gemini]["can_refresh"] is True
    assert inventory[gemini].can_refresh is True
    assert inventory[gemini].refreshed_by == "server"


@pytest.mark.asyncio
async def test_both_views_agree_on_the_servers_own_credentials(monkeypatch):
    """The host's env/file credentials: a dead OAuth JWT reads expired, a key the provider
    rejected reads invalid, a plain key is valid — in Token Health's ``server`` rows and in
    the inventory's server sources alike (the inventory used to say "valid" for all three)."""
    import base64
    import json
    import time

    def jwt(payload: dict) -> str:
        def b64(d: dict) -> str:
            return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()

        return f"{b64({'alg': 'none'})}.{b64(payload)}.sig"

    await build_world(monkeypatch)
    expired_exp = time.time() - 600
    monkeypatch.setattr(
        th,
        "_collect_server_credentials",
        lambda: {
            "github": {"api_key": "ghp_env"},  # pragma: allowlist secret
            "gemini": {"oauth_token": jwt({"exp": expired_exp})},
            "zai": {"api_key": "zk-env"},  # pragma: allowlist secret
        },
    )

    def origin(label, key, source_type="env", exp=None):
        return {
            "source_type": source_type,
            "label": label,
            "keys": [key],
            "managed": False,
            "shadowed": False,
            "exp": exp,
            "rollable": False,
        }

    found = {
        "github": [origin("GITHUB_TOKEN", "api_key")],
        "gemini": [origin("oauth_creds.json", "oauth_token", "file", expired_exp)],
        "zai": [origin("ZAI_API_KEY", "api_key")],
    }
    monkeypatch.setattr(credential_inventory, "engine", th.engine)
    monkeypatch.setattr(credential_inventory, "token_cache", th.token_cache)
    monkeypatch.setattr(
        credential_inventory, "scan_server_credentials", lambda: (found, set(found))
    )
    auth_failures.mark("zai", "default")  # the provider rejected the unscoped key

    health = {
        r["provider"]: r["status"]
        for r in await TokenHealthService().get_health()
        if r["account_id"] == "server"
    }
    inv = await credential_inventory.build_inventory()
    inventory = {
        p.provider_id: s.status
        for p in inv.providers
        for a in p.accounts
        for s in a.sources
        if s.origin_kind == "server"
    }

    assert health == inventory == {"github": "valid", "gemini": "expired", "zai": "invalid"}


def test_is_superseded_truth_table():
    from app.services.token_health import is_superseded

    now = datetime.now(UTC)
    attempted = now - timedelta(minutes=5)
    # "a" sorts before "b", so with equal priority failover tries the sibling "a" first.
    ahead_later = _src("a", last_success_at=now)
    ahead_earlier = _src("a", last_success_at=now - timedelta(hours=1))

    for health in ("unavailable", "auth_failed"):
        failed = _src("b", health=health, last_attempt_at=attempted)
        # A sibling tried first that succeeded at or after the failed attempt supersedes it.
        assert is_superseded(failed, [ahead_later]) is True
        assert is_superseded(failed, [_src("a", last_success_at=attempted)]) is True
        # ...one whose success is older than the attempt does not.
        assert is_superseded(failed, [ahead_earlier]) is False
        # A disabled sibling isn't collected, so its success proves nothing.
        assert is_superseded(failed, [_src("a", last_success_at=now, enabled=False)]) is False
        assert is_superseded(failed, []) is False
        assert is_superseded(failed, [failed]) is False  # never its own sibling
        # A disabled source is never tried; its failure isn't "superseded", just off.
        assert is_superseded(_src("b", health=health, enabled=False), [ahead_later]) is False

        # Ranked ahead of the working sibling, the failing source is retried every cycle and
        # the sibling succeeds right after it: that failure is current, not superseded.
        first = _src("a", health=health, priority=0, last_attempt_at=attempted)
        fallback = _src("b", priority=1, last_success_at=attempted + timedelta(seconds=2))
        assert is_superseded(first, [fallback]) is False
        # The operator's priority outranks the source id.
        promoted = _src("b", priority=-1, last_success_at=now)
        assert (
            is_superseded(_src("a", health=health, last_attempt_at=attempted), [promoted]) is True
        )

        # A sibling that succeeded but has expired since is tried last now, so the source
        # it outranks this way is retried every cycle: not superseded.
        expired = _src(
            "a",
            last_success_at=now,
            credential_expires_at=now - timedelta(minutes=1),
        )
        assert is_superseded(failed, [expired]) is False
        live = _src("a", last_success_at=now, credential_expires_at=now + timedelta(hours=1))
        assert is_superseded(failed, [live]) is True

    # Only a failure can be superseded.
    for health in ("healthy", "degraded", "untried"):
        assert (
            is_superseded(_src("b", health=health, last_attempt_at=attempted), [ahead_later])
            is False
        )
    # No attempt time (a row from before provenance existed): any earlier-ranked success supersedes.
    assert is_superseded(_src("b", health="unavailable"), [ahead_earlier]) is True


def test_is_superseded_follows_claudes_oauth_first_failover_order():
    """For ``anthropic`` failover tries an OAuth source before a cookie-only one at equal
    priority, whatever their ids: a Settings cookie behind a working keychain login is
    superseded, and that login failing ahead of a working cookie is not."""
    from app.models.db import CredentialSource
    from app.services.token_health import is_superseded

    now = datetime.now(UTC)
    attempted = now - timedelta(minutes=5)

    def claude(source_id, token_types, **kw):
        return CredentialSource(
            provider_id="anthropic",
            account_id=ALICE,
            source_id=source_id,
            source_type="config",
            source_label="x",
            token_types_json=json.dumps(token_types),
            **kw,
        )

    cookie = claude(
        "config:anthropic:a", ["session_cookie"], health="unavailable", last_attempt_at=attempted
    )
    oauth = claude("sidecar:z", ["oauth_token"], last_success_at=now)
    assert is_superseded(cookie, [oauth]) is True

    failing_oauth = claude(
        "sidecar:z", ["oauth_token"], health="unavailable", last_attempt_at=attempted
    )
    working_cookie = claude("config:anthropic:a", ["session_cookie"], last_success_at=now)
    assert is_superseded(failing_oauth, [working_cookie]) is False


def test_failover_rank_prefers_the_live_bundle_over_the_stored_row():
    """Failover ranks the live bundle: its tokens override the row's recorded token types
    and stored expiry, which can lag (a keychain row may record none)."""
    from app.models.db import CredentialSource
    from app.services.token_health import is_superseded
    from app.services.token_health_status import failover_rank

    now = datetime.now(UTC)
    attempted = now - timedelta(minutes=5)
    cookie = CredentialSource(
        provider_id="anthropic",
        account_id=ALICE,
        source_id="config:anthropic:a",
        source_type="config",
        source_label="Settings",
        health="unavailable",
        last_attempt_at=attempted,
    )
    login = CredentialSource(
        provider_id="anthropic",
        account_id=ALICE,
        source_id="sidecar:z",
        source_type="keychain",
        source_label="Claude Code",
        token_types_json="[]",
        last_success_at=now,
    )
    # Stored row only: no OAuth recorded, so the login ranks behind the cookie by id.
    assert is_superseded(cookie, [login]) is False
    # Its live bundle holds an OAuth token: failover tries it first.
    live = {"sidecar:z": {"oauth_token": "x"}}  # pragma: allowlist secret
    assert is_superseded(cookie, [login], live_tokens=live) is True
    # A live bundle whose access token has expired goes behind every live one.
    expired = {
        "oauth_token": "x",
        "expiry_date": int((now.timestamp() - 60) * 1000),
    }  # pragma: allowlist secret
    assert failover_rank(login, expired)[0] is True
    assert is_superseded(cookie, [login], live_tokens={"sidecar:z": expired}) is False


def test_is_failing_needs_a_streak_a_recent_verdict_and_no_working_sibling():
    from app.services.token_health import apply_failure, is_failing

    now = datetime.now(UTC)
    streak = {
        "health": "unavailable",
        "consecutive_failures": 3,
        "last_attempt_at": now - timedelta(minutes=5),
        "failing_since": now - timedelta(hours=2),
    }
    assert is_failing(_src("a", **streak), []) is True
    # One bad cycle, or a blip, is not a verdict.
    assert is_failing(_src("a", **{**streak, "consecutive_failures": 2}), []) is False
    # A provider outage or rate-limit burst fails every source for a few cycles: not yet.
    short = {**streak, "failing_since": now - timedelta(minutes=20)}
    assert is_failing(_src("a", **short), []) is False
    assert is_failing(_src("a", **{**streak, "failing_since": None}), []) is False
    # A rejection is `invalid`'s business, not this rule's.
    assert is_failing(_src("a", **{**streak, "health": "auth_failed"}), []) is False
    assert is_failing(_src("a", **{**streak, "enabled": False}), []) is False
    # Too old to vouch for.
    assert (
        is_failing(_src("a", **{**streak, "last_attempt_at": now - timedelta(days=2)}), []) is False
    )
    # A sibling that has collected since: the account still works.
    assert is_failing(_src("a", **streak), [_src("b", last_success_at=now)]) is False
    assert (
        is_failing(_src("a", **streak), [_src("b", last_success_at=now - timedelta(hours=1))])
        is True
    )

    # It only demotes credentials that otherwise look usable.
    assert [apply_failure(x, True) for x in ("valid", "expiring", "unknown")] == ["failing"] * 3
    assert [apply_failure(x, True) for x in ("expired", "invalid", "stale")] == [
        "expired",
        "invalid",
        "stale",
    ]
    assert apply_failure("valid", False) == "valid"


@pytest.mark.asyncio
async def test_both_views_report_a_failing_source_the_same_way(monkeypatch):
    await build_world(monkeypatch)
    auth_failures.reset()
    now = datetime.now(UTC)
    await _set_health(
        th,
        "sidecar:g1",
        health="unavailable",
        consecutive_failures=5,
        failing_since=now - timedelta(hours=3),
        last_attempt_at=now - timedelta(minutes=2),
    )
    monkeypatch.setattr(credential_inventory, "engine", th.engine)
    monkeypatch.setattr(credential_inventory, "token_cache", th.token_cache)
    monkeypatch.setattr(credential_inventory, "scan_server_credentials", lambda: ({}, set()))

    inv = await credential_inventory.build_inventory()
    inventory = {
        s.source_id: s.status for p in inv.providers for a in p.accounts for s in a.sources
    }
    assert inventory["sidecar:g1"] == (await _statuses())["sidecar:g1"] == "failing"


@pytest.mark.parametrize(
    "priorities",
    [(0, 0, 0, 0), (1, 0, 0, 0), (0, 2, 1, 0), (3, 2, 1, 0), (0, 1, 1, 2)],
)
def test_failover_rank_orders_sources_as_failover_does(manager, priorities):
    """``failover_rank`` claims to mirror ``CollectorFailover.ordered_candidates``. Drive both
    over the same sources so a sort key added on one side fails here instead of drifting."""
    from app.models.db import CredentialSource
    from app.services.token_health_status import failover_rank

    past_ms = int((time.time() - 60) * 1000)
    shapes = {
        "src:live-oauth": {"oauth_token": "a"},  # pragma: allowlist secret
        "src:expired-oauth": {
            "oauth_token": "b",
            "expiry_date": past_ms,
        },  # pragma: allowlist secret
        "src:cookie": {"session_cookie": "c"},  # pragma: allowlist secret
        "src:empty": {},
    }
    candidates = [
        {"source_id": source_id, "enabled": True, "priority": priority, "tokens": tokens}
        for (source_id, tokens), priority in zip(shapes.items(), priorities, strict=True)
    ]
    rows = {
        c["source_id"]: CredentialSource(
            provider_id="anthropic",
            account_id=ALICE,
            source_id=c["source_id"],
            source_type="keychain",
            source_label="x",
            priority=c["priority"],
            token_types_json="[]",  # the stored row lags; the live tokens decide
        )
        for c in candidates
    }

    failover_order = [
        c["source_id"] for c in manager.ordered_candidates("anthropic", ALICE, candidates)
    ]
    rank_order = sorted(rows, key=lambda sid: failover_rank(rows[sid], shapes[sid]))
    assert rank_order == failover_order
