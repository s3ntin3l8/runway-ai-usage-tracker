"""Durable device/source consent, revocation and encrypted credential contributions."""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import event
from sqlmodel import Session, col, select

from app.core.encryption import DecryptionError, encryption_service
from app.models.db import (
    CredentialSource,
    SidecarDevice,
    SidecarSourceContribution,
    SidecarSourceRevision,
    SidecarSourceState,
)
from app.models.source_controls import ScraperReport
from app.services import sidecar_devices
from app.services.account_identity import canonical_account_id
from app.services.credentials.sources import sidecar_source_id
from app.services.source_commands import (
    acknowledge,
    pending_commands,
    prune_commands,
    queue_command,
)
from app.services.source_controls_rev import bump, reserve_source_writes, state, withdraw
from app.services.token_cache_sources import is_staler
from scripts.sidecar_pkg.source_catalog import (
    control_catalog as catalog,
)
from scripts.sidecar_pkg.source_catalog import (
    source_for_origin,
    windows_source_for_origin,
)

_ENABLED = False
SnapshotCache = dict[str, tuple[str, dict[str, Any]]]

# The command queue lives in source_commands; callers reach it through this module too.
__all__ = [
    "SnapshotCache",
    "acknowledge",
    "allowed",
    "apply_report",
    "contribution_proof",
    "current_controls",
    "initialize",
    "move_contributions_for_account",
    "pending_commands",
    "promote_cached_source",
    "prune_commands",
    "queue_command",
    "read_snapshot",
    "replace_cached_source",
    "retire_contributions_for_account",
    "revision",
    "revoke_device",
    "save_contribution",
    "snapshot",
    "withdraw",
]


def apply_report(
    session: Session, device_id: str, definition: dict[str, Any]
) -> SidecarSourceState:
    reserve_source_writes(session)
    report = ScraperReport.model_validate(definition)
    descriptor = catalog().get(report.source_id)
    if descriptor is None or descriptor.provider != report.provider_id:
        raise ValueError("Unsupported scraper")
    if session.get(SidecarDevice, device_id) is None:
        raise ValueError("Unknown device")
    row = state(session, device_id, report.source_id)
    if row is None:
        row = SidecarSourceState(
            device_id=device_id,
            source_id=report.source_id,
            provider_id=report.provider_id,
            label=descriptor.label,
            revision=report.revision,
        )
        session.add(row)
    elif report.generation < row.generation:
        row.last_report_at = datetime.now(UTC)
        session.add(row)
        return row
    previous_tombstone = row.revoked_through
    changed = (row.local_read, row.generation, row.revision) != (
        report.read,
        report.generation,
        report.revision,
    )
    row.generation, row.revision = report.generation, report.revision
    row.local_read = report.read
    row.label = descriptor.label
    row.last_report_at = datetime.now(UTC)
    previous_report = json.loads(row.report_json)
    reported = report.model_dump()
    for field in ("last_read_at", "last_renewed_at"):
        reported[field] = reported[field] or previous_report.get(field)
    row.report_json = json.dumps({**reported, "label": descriptor.label})
    if not report.read:
        row.revoked_through = max(row.revoked_through, report.generation)
        if changed or row.revoked_through != previous_tombstone:
            withdraw(session, device_id, report.source_id)
    elif changed:
        bump(session)
    session.add(row)
    session.flush()
    return row


def allowed(session: Session, device_id: str, source_id: str, generation: int) -> bool:
    device = session.get(SidecarDevice, device_id, populate_existing=True)
    row = state(session, device_id, source_id)
    descriptor = catalog().get(source_id)
    return bool(
        descriptor is not None
        and row is not None
        and row.revision == descriptor.revision
        and device is not None
        and not device.revoked
        and row is not None
        and row.local_read
        and not row.remote_paused
        and generation == row.generation
        and generation > row.revoked_through
    )


def _device_platform(session: Session, device_id: str) -> str | None:
    platforms = session.info.setdefault("source_device_platforms", {})
    if device_id not in platforms:
        device = session.get(SidecarDevice, device_id)
        platforms[device_id] = device.platform if device else None
    return platforms[device_id]


def _source_for_device(session: Session, device_id: str, provider: str, origin: str) -> str | None:
    windows_source = windows_source_for_origin(provider, origin)
    if windows_source is not None and _device_platform(session, device_id) == "Windows":
        return windows_source
    return source_for_origin(provider, origin)


def save_contribution(
    session: Session,
    device_id: str,
    definition: dict[str, Any] | None,
    *,
    provider_id: str,
    origin: str,
    account_id: str,
    tokens: dict[str, str],
    metadata: dict[str, Any],
) -> SidecarSourceContribution:
    global _ENABLED
    reserve_source_writes(session)
    if not encryption_service.is_enabled:
        raise ValueError("Server encryption required")
    if definition is not None and not isinstance(definition, dict):
        raise ValueError("Source contribution not authorized")
    device = session.get(SidecarDevice, device_id)
    proof = definition or {}
    scraper_id = proof.get("source_id")
    generation = proof.get("generation", 0)
    if type(generation) is not int:
        raise ValueError("Source contribution not authorized")
    expected_scraper = _source_for_device(session, device_id, provider_id, origin)
    source = state(session, device_id, scraper_id) if isinstance(scraper_id, str) else None
    if (
        device is None
        or device.revoked
        or expected_scraper != scraper_id
        or (
            scraper_id is not None
            and (
                source is None
                or source.provider_id != provider_id
                or source.revision != proof.get("revision")
                or type(generation) is not int
                or not allowed(session, device_id, scraper_id, generation)
            )
        )
    ):
        raise ValueError("Source contribution not authorized")
    credential_source_id = sidecar_source_id(sidecar_devices.registry_id(device_id), origin)
    row = session.exec(
        select(SidecarSourceContribution).where(
            SidecarSourceContribution.device_id == device_id,
            SidecarSourceContribution.provider_id == provider_id,
            SidecarSourceContribution.credential_source_id == credential_source_id,
        )
    ).first()
    if row is None:
        row = SidecarSourceContribution(
            device_id=device_id,
            scraper_id=scraper_id,
            provider_id=provider_id,
            credential_source_id=credential_source_id,
            origin=origin,
            account_id=account_id,
            generation=generation,
        )
    if row.payload_encrypted and row.account_id == account_id and row.generation == generation:
        previous = encryption_service.decrypt_json(row.payload_encrypted)
        if (
            isinstance(previous, dict)
            and isinstance(previous.get("tokens"), dict)
            and is_staler(tokens, previous["tokens"])
        ):
            return row
    row.scraper_id, row.generation, row.account_id = scraper_id, generation, account_id
    safe_metadata = {
        **metadata,
        "durable_source": True,
        "device_id": device_id,
        "scraper_id": scraper_id,
        "consent_generation": generation,
        "source_id": credential_source_id,
        "sidecar_id": sidecar_devices.registry_id(device_id),
        "source": sidecar_devices.registry_id(device_id),
    }
    row.payload_encrypted = encryption_service.encrypt_json(
        {"tokens": tokens, "metadata": safe_metadata}
    )
    session.add(row)
    session.flush()
    bump(session)
    _ENABLED = True
    return row


def move_contributions_for_account(
    session: Session, provider_id: str, from_account_id: str, to_account_id: str
) -> list[int]:
    """Re-file the durable contributions of one account under another.

    The merge moves an account to another one: the credential that belonged
    to it follows, secret included. The contribution is the secret at rest,
    and the cache reloads every durable bundle from the snapshot on the next
    revision change — so re-filing the row is what moves the bundle.

    The account id is compared canonically: a contribution stores the id the
    ingest gave it, and the cache canonicalises it on the way in.

    Returns the ids of the contributions that moved — the merge journals them
    so the move can be reversed.
    """
    reserve_source_writes(session)
    source = canonical_account_id(from_account_id)
    destination = canonical_account_id(to_account_id)
    if source == destination:
        return []
    rows = session.exec(
        select(SidecarSourceContribution).where(
            SidecarSourceContribution.provider_id == provider_id
        )
    ).all()
    moved = [row for row in rows if canonical_account_id(row.account_id or "") == source]
    for row in moved:
        row.account_id = destination
    if moved:
        # The cache reloads on the next revision change: without this the
        # bundle would stay under the old account until some unrelated write
        # happened to bump the revision.
        bump(session)
    return [row.id for row in moved if row.id is not None]


def retire_contributions_for_account(session: Session, provider_id: str, account_id: str) -> int:
    """Drop the durable contributions filed under a retired account.

    A contribution holds the credential's secret at rest, and the cache
    reloads every durable bundle from the snapshot on the next revision bump —
    so a contribution filed under a retired account puts the secret back into
    that account's slot. Retiring the account retires them.

    The account id is compared canonically: a contribution stores the id the
    ingest gave it, and the cache canonicalises it on the way in.

    Returns the number of contributions retired.
    """
    reserve_source_writes(session)
    wanted = canonical_account_id(account_id)
    rows = session.exec(
        select(SidecarSourceContribution).where(
            SidecarSourceContribution.provider_id == provider_id
        )
    ).all()
    retired = [row for row in rows if canonical_account_id(row.account_id or "") == wanted]
    for row in retired:
        session.delete(row)
    if retired:
        # The cache reloads on the next revision change: without this the
        # retired account's bundle would stay until some unrelated write
        # happened to bump the revision.
        bump(session)
    return len(retired)


def snapshot(
    session: Session, cache: SnapshotCache | None = None
) -> tuple[int, list[dict[str, Any]]]:
    current_revision = revision(session)
    result = []
    retained: SnapshotCache = {}
    if encryption_service.is_enabled:
        for row in session.exec(
            select(SidecarSourceContribution).where(
                col(SidecarSourceContribution.payload_encrypted).is_not(None)
            )
        ).all():  # noqa: E711
            device = session.get(SidecarDevice, row.device_id)
            if (
                device is None
                or device.revoked
                or (
                    row.scraper_id is not None
                    and not allowed(session, row.device_id, row.scraper_id, row.generation)
                )
            ):
                continue
            try:
                if not row.payload_encrypted or not row.payload_encrypted.startswith("gAAAAA"):
                    continue
                cache_key = row.provider_id + ":" + row.credential_source_id
                previous = cache.get(cache_key) if cache is not None else None
                value = (
                    previous[1]
                    if previous and previous[0] == row.payload_encrypted
                    else encryption_service.decrypt_json(row.payload_encrypted)
                )
                if (
                    not isinstance(value, dict)
                    or not isinstance(value.get("tokens"), dict)
                    or not all(
                        isinstance(k, str) and isinstance(v, str)
                        for k, v in value["tokens"].items()
                    )
                    or not isinstance(value.get("metadata"), dict)
                ):
                    continue
                retained[cache_key] = (row.payload_encrypted, value)
                result.append(
                    {
                        "provider_id": row.provider_id,
                        "account_id": row.account_id,
                        "source_id": row.credential_source_id,
                        **copy.deepcopy(value),
                    }
                )
            except (DecryptionError, ValueError, TypeError):
                continue
    if cache is not None:
        cache.clear()
        cache.update(retained)
    return current_revision, result


def initialize() -> None:
    global _ENABLED

    # Every worker must observe contributions first enrolled by another worker.
    _ENABLED = True


def revision(session: Session) -> int:
    return (
        session.exec(
            select(SidecarSourceRevision.revision).where(SidecarSourceRevision.id == 1)
        ).first()
        or 0
    )


def read_snapshot(
    previous_revision: int, cache: SnapshotCache | None = None
) -> tuple[int, list[dict[str, Any]]] | None:
    """Read committed lifecycle changes; silence never expires an enrolled source."""
    if not _ENABLED:
        return None
    from app.core.db import engine

    with Session(engine) as session:
        if revision(session) == previous_revision:
            return None
        return snapshot(session, cache)


def contribution_proof(
    session: Session, device_id: str, provider_id: str, origin: str, proof: Any
) -> dict[str, Any] | None:
    """Validate source binding before any credential metadata mutation."""
    if not isinstance(provider_id, str) or not isinstance(origin, str) or len(origin) > 4096:
        raise ValueError("Source contribution not authorized")
    reserve_source_writes(session)
    expected = _source_for_device(session, device_id, provider_id, origin)
    if expected is None:
        if proof is not None:
            raise ValueError("Source contribution not authorized")
        return None
    descriptor = catalog().get(expected)
    if descriptor is None or descriptor.provider != provider_id:
        raise ValueError("Source contribution not authorized")
    row = state(session, device_id, expected)
    platform = _device_platform(session, device_id)
    ordinary_source = (platform in {"Linux", "Windows"} and origin.startswith("cookie:")) or (
        platform == "Windows" and windows_source_for_origin(provider_id, origin) is not None
    )
    if proof is None and ordinary_source:
        if row is None:
            # No Keychain permission is granted here. Ordinary credential
            # collection keeps its existing behavior, with a server-owned
            # generation and the same revocation/paused-source bookkeeping.
            row = apply_report(
                session,
                device_id,
                {
                    "source_id": expected,
                    "provider_id": provider_id,
                    "label": descriptor.label,
                    "revision": descriptor.revision,
                    "generation": 0,
                    "read": True,
                    "state": "Limited",
                },
            )
        proof = {"source_id": expected, "revision": row.revision, "generation": row.generation}
    if not isinstance(proof, dict) or set(proof) != {"source_id", "revision", "generation"}:
        raise ValueError("Source contribution not authorized")
    if (
        proof.get("source_id") != expected
        or type(proof.get("generation")) is not int
        or row is None
        or row.provider_id != provider_id
        or row.revision != proof.get("revision")
        or not allowed(session, device_id, expected, proof["generation"])
    ):
        raise ValueError("Source contribution not authorized")
    if ordinary_source:
        # These sources have no macOS consent report; successful ingest is contact.
        row.last_report_at = datetime.now(UTC)
        session.add(row)
    return proof


def promote_cached_source(
    provider_id: str, source_id: str, from_id: str, to_id: str, expected_tokens: dict[str, str]
) -> bool:
    """Persist a verified identity without moving credentials into a merged cache."""
    from app.core.db import engine

    with Session(engine) as session:
        reserve_source_writes(session)
        row = session.exec(
            select(SidecarSourceContribution).where(
                SidecarSourceContribution.provider_id == provider_id,
                SidecarSourceContribution.credential_source_id == source_id,
                SidecarSourceContribution.account_id == from_id,
            )
        ).first()
        if (
            row is None
            or row.payload_encrypted is None
            or (
                row.scraper_id is not None
                and not allowed(session, row.device_id, row.scraper_id, row.generation)
            )
        ):
            return False
        value = encryption_service.decrypt_json(row.payload_encrypted)
        if not isinstance(value, dict) or value.get("tokens") != expected_tokens:
            return False
        row.account_id = to_id
        value["metadata"]["identity_pending"] = False
        row.payload_encrypted = encryption_service.encrypt_json(value)
        session.add(row)
        bump(session)
        session.commit()
        return True


def replace_cached_source(
    provider_id: str,
    source_id: str,
    account_id: str,
    expected_tokens: dict[str, str],
    tokens: dict[str, str],
) -> bool:
    """Save an already-selected replacement only while its original grant is eligible."""
    from app.core.db import engine

    with Session(engine) as session:
        reserve_source_writes(session)
        row = session.exec(
            select(SidecarSourceContribution).where(
                SidecarSourceContribution.provider_id == provider_id,
                SidecarSourceContribution.credential_source_id == source_id,
                SidecarSourceContribution.account_id == account_id,
            )
        ).first()
        if row is None or row.payload_encrypted is None:
            return False
        device = session.get(SidecarDevice, row.device_id)
        if (
            device is None
            or device.revoked
            or (
                row.scraper_id is not None
                and not allowed(session, row.device_id, row.scraper_id, row.generation)
            )
        ):
            return False
        value = encryption_service.decrypt_json(row.payload_encrypted)
        if not isinstance(value, dict) or value.get("tokens") != expected_tokens:
            return False
        if provider_id == "anthropic" and expected_tokens.get("oauth_read_only") == "1":
            return False
        value["tokens"] = tokens
        row.payload_encrypted = encryption_service.encrypt_json(value)
        session.add(row)
        bump(session)
        session.commit()
        return True


def revoke_device(session: Session, device_id: str) -> None:
    """Removing an enrolled device also ends its authorization and contributions."""
    reserve_source_writes(session)
    device = session.get(SidecarDevice, device_id)
    if device is None:
        return
    device.revoked = True
    session.add(device)
    for row in session.exec(
        select(SidecarSourceContribution).where(SidecarSourceContribution.device_id == device_id)
    ).all():
        row.payload_encrypted = None
        session.add(row)
    bump(session)


def current_controls(session: Session, device_id: str) -> list[dict[str, Any]]:
    rows = session.exec(
        select(SidecarSourceState).where(SidecarSourceState.device_id == device_id)
    ).all()
    return [
        {
            "source_id": row.source_id,
            "paused": row.remote_paused,
            "revoked_through": row.revoked_through,
        }
        for row in rows
    ]


@event.listens_for(Session, "before_flush")
def _remember_removed_origins(session: Session, _context: Any, _instances: Any) -> None:
    if not _ENABLED:
        return
    removed = session.info.setdefault("runway_removed_origins", set())
    removed.update(
        (row.provider_id, row.source_id)
        for row in session.deleted
        if isinstance(row, CredentialSource)
    )


@event.listens_for(Session, "after_flush_postexec")
def _retire_removed_origins(session: Session, _context: Any) -> None:
    changed = False
    for provider_id, source_id in session.info.pop("runway_removed_origins", set()):
        # Reassigning a verified source may delete a duplicate account row.
        # It still belongs to the surviving row and must keep its bundle.
        surviving = session.exec(
            select(CredentialSource.id).where(
                CredentialSource.provider_id == provider_id, CredentialSource.source_id == source_id
            )
        ).first()
        if surviving is not None:
            continue
        for row in session.exec(
            select(SidecarSourceContribution).where(
                SidecarSourceContribution.provider_id == provider_id,
                SidecarSourceContribution.credential_source_id == source_id,
            )
        ).all():
            if row.payload_encrypted is not None:
                row.payload_encrypted = None
                session.add(row)
                changed = True
    if changed:
        bump(session)
