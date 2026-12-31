"""Use what a host already reported about a directory when labelling its events.

The sidecar resolves the git repository of each working directory and reports its
name (`project_ref`). Two things leave events labelled with the folder's name
although the server knows better:

- **A lookup fails** (git timed out, the worktree is already gone), so the event
  arrives without a name. The directory, or the main checkout its worktree
  belongs to, usually reported one before: the ingestor uses that.
- **A directory reports a name for the first time, or a new one** (an old project
  is opened again, a repository was renamed). Its older rows still carry the
  folder's name, so they are moved right after the batch.

Both follow `reported_repositories`, the mapping the Data Health repairs use, and
the second one runs those repairs' own plans, narrowed to the directories that
changed. `inconsistent_project_labels` and `worktree_project_labels` stay as the
safety net for whatever a failed run leaves behind.

Only `usage_events.project` is written: `cwd` and `project_ref` stay, and no
rollup is keyed by project, so no total moves.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence

from sqlmodel import Session, col, select

from app.models.db import UsageEvent
from app.models.schemas import UsageEventPush
from app.services.maintenance.project_labels import (
    apply_repo_relabels,
    apply_session_relabels,
    plan_repo_relabels,
    plan_worktree_relabels,
    reported_repositories,
    text_values,
)
from app.services.project_label import (
    derive_project,
    folder_name,
    normalize_cwd,
    parent_directories,
)

logger = logging.getLogger(__name__)


class KnownRepositories:
    """The repositories one host reported, as one ingest batch sees them.

    Built before the batch writes, so `relabel_history` can tell which
    directories the batch taught the server something new about.
    """

    def __init__(
        self,
        session: Session,
        sidecar_id: str,
        pushes: Iterable[UsageEventPush],
        patterns: Sequence[str],
    ) -> None:
        self._session = session
        self._sidecar_id = sidecar_id
        self._patterns = patterns
        cwds: set[str] = set()
        self._reporting: set[str] = set()
        for push in pushes:
            if not push.cwd:
                continue
            cwds.add(push.cwd)
            if push.project_ref:
                self._reporting.add(push.cwd)
            elif root := normalize_cwd(push.cwd, patterns):
                cwds.add(root)
        self._before = self._reported(cwds)

    def _reported(self, cwds: Iterable[str]) -> dict[str, str]:
        known = reported_repositories(self._session, {(self._sidecar_id, cwd) for cwd in cwds})
        return {cwd: name for (_, cwd), name in known.items()}

    def label(self, push: UsageEventPush) -> str | None:
        """The project label of one event.

        The name it reports; else the one its directory reported before; else the
        one the main checkout of its worktree did; else the folder's own name.
        """
        if push.project_ref or not push.cwd:
            return push.project_ref
        root = normalize_cwd(push.cwd, self._patterns)
        return (
            self._before.get(push.cwd)
            or (self._before.get(root) if root else None)
            or derive_project(push.cwd, self._patterns)
        )

    def relabel_history(self) -> int:
        """Move older rows onto the names this batch reported for the first time.

        Call it after the batch is committed: it commits in small batches of its
        own, so a long history never holds SQLite's writer. Best-effort: the events
        are stored, and a failure leaves findings Data Health can still repair.
        It never leaves a read snapshot open.
        """
        if not self._reporting:
            return 0
        try:
            moved = sum(
                self._relabel(cwd, name)
                for cwd, name in sorted(self._reported(self._reporting).items())
                if self._before.get(cwd) != name
            )
            self._session.commit()
        except Exception as exc:
            self._session.rollback()
            # Paths and names stay out of the log.
            logger.warning("Relabelling older events failed: %s", type(exc).__name__)
            return 0
        if moved:
            logger.info("Moved %d older event(s) onto a newly reported repository name", moved)
        return moved

    def _relabel(self, cwd: str, name: str) -> int:
        stale = self._stale_directories(cwd, name)
        if not stale:
            return 0  # the usual case: a new directory without a history
        moved = apply_repo_relabels(
            self._session, plan_repo_relabels(self._session, keys={(self._sidecar_id, cwd)})
        ).relabeled
        sessions = self._session.exec(
            select(UsageEvent.session_id)
            .where(
                col(UsageEvent.sidecar_id) == self._sidecar_id,
                col(UsageEvent.cwd).in_(text_values(stale)),
                col(UsageEvent.session_id).is_not(None),
            )
            .distinct()
        ).all()
        plan = plan_worktree_relabels(self._session, session_ids={s for s in sessions if s})
        return moved + apply_session_relabels(self._session, plan).relabeled

    def _stale_directories(self, cwd: str, name: str) -> set[str]:
        """`cwd`, its worktrees and its subfolders that hold rows to move.

        The candidates are every path that starts with `cwd`, a range the
        (host, directory) index answers; that also covers worktrees kept beside the
        repository (`repo-wt/...`). `normalize_cwd` then decides which belong to it.
        A plain subfolder counts only where rows carry `cwd`'s folder name.
        """
        rows = self._session.exec(
            select(UsageEvent.cwd, UsageEvent.project)
            .where(
                col(UsageEvent.sidecar_id) == self._sidecar_id,
                col(UsageEvent.cwd) >= cwd,
                col(UsageEvent.cwd) < cwd + "\U0010ffff",
                col(UsageEvent.project_ref).is_(None),
                col(UsageEvent.project).is_distinct_from(name),
            )
            .distinct()
        ).all()
        return {
            path
            for path, label in rows
            if path
            and (
                cwd in (path, normalize_cwd(path, self._patterns))
                or (label == folder_name(cwd) and cwd in parent_directories(path))
            )
        }
