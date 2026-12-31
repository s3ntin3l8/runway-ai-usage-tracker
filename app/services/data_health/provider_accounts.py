"""Shared provider-account helpers used by Data Health checks.

`make_provider_account_key` / `parse_provider_account_key` encode a
`(provider_id, account_id)` pair as the FindingGroup key used by checks
that operate on one gauge/rollup series.

`candidate_targets` backs the "reassign to a real account" fix offered by
checks that need the provider's other configured, non-archived,
non-`default` accounts. Server-revalidated on every `plan`/`apply` call —
never trust a `target` param without checking it against this list again,
since it may be stale by the time the request lands.
"""

from __future__ import annotations

from sqlmodel import Session, col, select

from app.models.db import LatestUsage, ProviderConfig

_KEY_SEP = "::"


def make_provider_account_key(provider_id: str, account_id: str) -> str:
    return f"{provider_id}{_KEY_SEP}{account_id}"


def parse_provider_account_key(group_key: str) -> tuple[str, str]:
    provider_id, _, account_id = group_key.partition(_KEY_SEP)
    return provider_id, account_id


def candidate_targets(session: Session, provider_id: str) -> list[str]:
    rows = session.exec(
        select(ProviderConfig.account_id).where(
            col(ProviderConfig.provider_id) == provider_id,
            col(ProviderConfig.account_id) != "default",
            col(ProviderConfig.archived).is_(False),
        )
    ).all()
    discovered = session.exec(
        select(LatestUsage.account_id).where(
            LatestUsage.provider_id == provider_id,
            col(LatestUsage.account_id) != "default",
        )
    ).all()
    archived = set(
        session.exec(
            select(ProviderConfig.account_id).where(
                ProviderConfig.provider_id == provider_id,
                col(ProviderConfig.archived).is_(True),
            )
        ).all()
    )
    return sorted((set(rows) | set(discovered)) - archived)
