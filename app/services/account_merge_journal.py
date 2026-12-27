"""The merge journal and the merged-away lookups.

The part of the account merge that both the merge
(:mod:`app.services.account_merges`) and its reversal
(:mod:`app.services.account_unmerge`) work from, so that neither has to import
the other to get it. ``account_merges`` re-exports these names.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete, update
from sqlalchemy import select as sa_select
from sqlmodel import Session, select

from app.models.db import (
    LatestUsage,
    LatestUsageContribution,
    ProviderAccountMerge,
    QuotaSnapshot,
    UsageEvent,
    UsageWindow,
)
from app.services.account_identity import canonical_account_id

logger = logging.getLogger(__name__)


@dataclass
class MergeJournal:
    """What one merge moved, so that the move can be reversed.

    The rows are recorded by **id**: once a row sits under the destination it
    is indistinguishable from the destination's own row, so an account id
    alone cannot say which rows the merge carried over.

    What the merge destroyed is not journalled: the duplicates it deleted are
    gone, and so is the provider credential it wiped.
    """

    rows: dict[str, list[int]] = field(default_factory=dict)
    credential_sources: list[str] = field(default_factory=list)
    credential_tags: list[int] = field(default_factory=list)
    contributions: list[int] = field(default_factory=list)
    config_row_id: int | None = None
    config_outcome: str = "absent"  # "renamed" | "archived" | "absent"
    config_enabled: bool | None = None
    config_archived: bool | None = None
    #: Whether the account held a stored secret when the merge archived its
    #: row. The merge wiped the secret either way, but "wiped a secret there
    #: was" and "wiped nothing" are not the same loss — and the preview must
    #: only claim what is true. ``None`` is a journal from before this was
    #: recorded: the wipe is known, the secret is not.
    had_credential: bool | None = None
    collisions_removed: int = 0

    def to_json(self) -> str:
        return json.dumps(
            {
                "rows": self.rows,
                "credential_sources": self.credential_sources,
                "credential_tags": self.credential_tags,
                "contributions": self.contributions,
                "config_row_id": self.config_row_id,
                "config_outcome": self.config_outcome,
                "config_enabled": self.config_enabled,
                "config_archived": self.config_archived,
                "had_credential": self.had_credential,
                "collisions_removed": self.collisions_removed,
            }
        )

    @classmethod
    def from_json(cls, raw: str | None) -> MergeJournal | None:
        """The journal of a stored merge, or None when it has none.

        A merge performed before the journal existed has no journal: it cannot
        be reversed, and saying so beats pretending.
        """
        if not raw:
            return None
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            logger.warning("A merge journal is not readable JSON; treating it as absent.")
            return None
        if not isinstance(data, dict):
            logger.warning("A merge journal is not an object; treating it as absent.")
            return None
        try:
            return cls(
                rows={str(k): [int(i) for i in v] for k, v in (data.get("rows") or {}).items()},
                credential_sources=[str(s) for s in (data.get("credential_sources") or [])],
                credential_tags=[int(i) for i in (data.get("credential_tags") or [])],
                contributions=[int(i) for i in (data.get("contributions") or [])],
                config_row_id=data.get("config_row_id"),
                config_outcome=str(data.get("config_outcome") or "absent"),
                config_enabled=data.get("config_enabled"),
                config_archived=data.get("config_archived"),
                had_credential=data.get("had_credential"),
                collisions_removed=int(data.get("collisions_removed") or 0),
            )
        except (TypeError, ValueError):
            logger.warning("A merge journal holds values that are not what it should; absent.")
            return None


#: The account-scoped tables a merge moves — and the un-merge puts back.
#: One list for both: a table that one of them knows and the other does not
#: would lose its rows without a word.
MERGE_MODELS: tuple[Any, ...] = (
    UsageEvent,
    LatestUsage,
    LatestUsageContribution,
    QuotaSnapshot,
    UsageWindow,
)

MERGE_MODELS_BY_TABLE: dict[str, Any] = {model.__tablename__: model for model in MERGE_MODELS}


def row_identity_keys(model: Any) -> list[tuple[str, ...]]:
    """The logical identity of a row: its unique constraint without the
    provider, the account and the row id.

    Two rows collide when their identity matches — the merge's own rule, so
    the un-merge spots a collision exactly where the merge would have made
    one. The merge reads this too, so the two cannot drift apart.
    """
    unique_sets = [
        tuple(column.name for column in constraint.columns)
        for constraint in model.__table__.constraints
        if constraint.__class__.__name__ == "UniqueConstraint"
    ]
    unique_sets.extend(
        tuple(column.name for column in index.columns)
        for index in model.__table__.indexes
        if index.unique
    )
    keys = [
        tuple(name for name in names if name not in ("provider_id", "account_id", "id"))
        for names in unique_sets
    ]
    return [key for key in keys if key]


def collision_keys(model: Any) -> list[tuple[str, ...]]:
    """The identities that can collide when rows change account.

    None for usage events: ``(provider_id, event_id)`` is unique whatever the
    account, so two accounts cannot hold the same event.
    """
    return [] if model is UsageEvent else row_identity_keys(model)


def identity_rows(session: Session, model: Any, *where: Any) -> list[Any]:
    """The id and identity columns of the matching rows — never the payload.

    A merge reads the whole history of two accounts while it holds SQLite's
    writer; hydrating the rows, ``raw_json`` included, would multiply that.
    """
    names = dict.fromkeys(name for key in collision_keys(model) for name in key)
    columns = [model.id, *(getattr(model, name) for name in names)]
    return list(session.execute(sa_select(*columns).where(*where)).all())


def identity_rows_by_id(session: Session, model: Any, ids: list[int]) -> list[Any]:
    """:func:`identity_rows` for rows named by id."""
    rows: list[Any] = []
    for start in range(0, len(ids), _ID_CHUNK):
        rows += identity_rows(session, model, model.id.in_(ids[start : start + _ID_CHUNK]))
    return rows


def row_identity(row: Any, key: tuple[str, ...]) -> tuple[Any, ...]:
    return tuple(getattr(row, name) for name in key)


def colliding_ids(model: Any, rows: list[Any], others: list[Any]) -> list[int]:
    """The ids of the ``rows`` that share an identity with any of ``others``.

    One set per identity, so the work grows with the number of rows and not
    with the product of the two accounts.
    """
    taken = [(key, {row_identity(row, key) for row in others}) for key in collision_keys(model)]
    return [row.id for row in rows if any(row_identity(row, key) in seen for key, seen in taken)]


#: Ids per statement: well inside SQLite's limit on bound parameters.
_ID_CHUNK = 500


def set_account_by_id(session: Session, model: Any, ids: list[int], account_id: str) -> None:
    """Re-file rows under ``account_id``. Caller owns the transaction."""
    for start in range(0, len(ids), _ID_CHUNK):
        chunk = ids[start : start + _ID_CHUNK]
        session.execute(update(model).where(model.id.in_(chunk)).values(account_id=account_id))


def delete_by_id(session: Session, model: Any, ids: list[int]) -> None:
    """Delete rows by id. Caller owns the transaction."""
    for start in range(0, len(ids), _ID_CHUNK):
        session.execute(delete(model).where(model.id.in_(ids[start : start + _ID_CHUNK])))


def resolve_merged_account(session: Session, provider_id: str, account_id: str) -> str:
    """The account a merged-away id now belongs to, or the id itself.

    Follows the chain (alice → bob → carol) and stops on a cycle, so a
    malformed record cannot hang the ingest.
    """
    current = canonical_account_id(account_id)
    seen = {current}
    while True:
        row = session.exec(
            select(ProviderAccountMerge).where(
                ProviderAccountMerge.provider_id == provider_id,
                ProviderAccountMerge.source_account_id == current,
            )
        ).first()
        if row is None:
            return current
        destination = canonical_account_id(row.destination_account_id)
        if destination in seen:
            # A cycle (alice → bob → alice): stop rather than chase it.
            return current
        current = destination
        seen.add(current)


def is_merged_away(session: Session, provider_id: str, account_id: str) -> str | None:
    """The account a merged-away id ended up as, or None when it never was.

    The account that was merged *into* is not merged away: it stays a normal
    account, and only the id that was merged away is gone.
    """
    current = canonical_account_id(account_id)
    destination = resolve_merged_account(session, provider_id, current)
    return destination if destination != current else None
