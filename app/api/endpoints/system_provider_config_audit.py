"""Audit entry for a provider-config write: which fields changed, never their values."""

import logging
from typing import Any

from fastapi import Request
from sqlmodel import Session, select

from app.models.db import ProviderConfig
from app.services import audit_log

logger = logging.getLogger(__name__)

_PLAIN_FIELDS = (
    "enabled",
    "archived",
    "account_label",
    "poll_interval_seconds",
    "opencode_workspace_id",
    "claude_organization_id",
    "billing_type",
    "billing_type_source",
)
_SECRET_FIELDS = ("api_key", "session_cookie", "oai_sc_cookie")


def _values(row: ProviderConfig) -> dict[str, Any]:
    values: dict[str, Any] = {name: getattr(row, name) for name in _PLAIN_FIELDS}
    values["collection_strategies"] = row.collection_strategies_json
    for name in _SECRET_FIELDS:
        # Compared decrypted: re-encrypting an unchanged secret yields new ciphertext.
        try:
            values[name] = getattr(row, name)
        except Exception:
            # Unreadable under the current key: replacing it is how that is repaired,
            # so compare the ciphertext rather than failing the save.
            logger.debug("audit: a stored credential is unreadable", exc_info=True)
            values[name] = getattr(row, f"{name}_encrypted")
    return values


def _find(session: Session, provider_id: str, account_id: str) -> ProviderConfig | None:
    return session.exec(
        select(ProviderConfig).where(
            ProviderConfig.provider_id == provider_id,
            ProviderConfig.account_id == account_id,
        )
    ).first()


def audit_snapshot(session: Session, provider_id: str, account_id: str) -> dict[str, Any] | None:
    """The account's stored values before a write; None when it does not exist yet."""
    row = _find(session, provider_id, account_id)
    before = None if row is None else _values(row)
    session.commit()  # end the read: the write that follows takes SQLite's writer first
    return before


def record_provider_config_write(
    session: Session,
    request: Request,
    provider_id: str,
    account_id: str,
    before: dict[str, Any] | None,
) -> None:
    """Append the row for a saved provider config."""
    row = _find(session, provider_id, account_id)
    if row is None:
        return
    baseline = before
    if baseline is None:
        baseline = _values(ProviderConfig(provider_id=provider_id, account_id=account_id))
    audit_log.record(
        session,
        request,
        action="provider_config.create" if before is None else "provider_config.update",
        target_id=f"{provider_id}/{account_id}",
        payload={"fields": audit_log.changed_fields(baseline, _values(row))},
    )
