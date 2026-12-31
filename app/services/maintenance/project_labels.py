"""Relabel usage events whose `project` label is a path instead of a name.

The label is derived server-side from the client's working directory
(`app/services/project_label.py`). A Windows client reports
`D:\\Projects\\repo`, and a derivation that split on the *server's* separator
(`os.path`, i.e. `posixpath` on the Linux server) had nothing to split on — so
the whole path became the label. Such a label is not a name: it splits one
project across as many buckets as it has checkouts, and it leaks the operator's
directory layout into the Sessions view and the Top Projects ranking.

This module is the single implementation of the relabel. The Data Health check
(`app/services/data_health/checks/path_shaped_projects.py`) and the CLI wrapper
(`scripts/consolidate_session_projects.py`) both call it, so the in-app fixer
and the script cannot drift apart.

Four scopes, one implementation:

- `plan_path_shaped_projects` — the sessions whose stored label is *path-shaped*
  (it contains a separator, which a real basename never does). This is the
  repair the Data Health check offers.
- `plan_session_relabels` — every session, whether or not its label is
  path-shaped. This is the consolidation pass the CLI has always run: a session
  whose cwd drifts into a subfolder ends up with one label per folder.
- `plan_worktree_relabels` — only the sessions that ran in a worktree directory
  (`WORKTREE_CONTAINERS`); the repair the `worktree_project_labels` check offers.
- `plan_repo_relabels` — the rows whose label should follow the *git
  repository* the client reported. The client resolves the repository on its own
  host and sends its name; the rows collected before it did keep the folder's
  name, and this pass moves them onto the repository. Rows in a subfolder that
  carry that folder's name follow it.

A fifth pass stands apart from them: `plan_case_split_labels` merges labels
that differ only in case (`Repo` and `repo`), and only where every row of them
was logged from a Windows path — a case-insensitive file system, where the two
spellings name the same folder. On POSIX they can be two repositories, so the
server never case-folds a label in general.

The first three relabel a session as a whole: the canonical label is the
repository name the session's newest row reported (`project_ref`, the same
precedence the ingestor applies); for a session that reported none, the
repository its root directory reported elsewhere (`reported_repositories`), and
only then `derive_project(pick_canonical_cwd(<the session's cwds>))` — rule 1
plus rule 2. Every row of the session takes it, including rows whose `cwd` is
NULL, except where the row itself shows another repository (`_session_targets`).

**The scopes must converge.** `plan_repo_relabels` and the session relabels read
the same directory-to-repository mapping, so for any row both can reach they
name the same label and applying one never creates findings for the other.

Rule 2 has one refinement: when a session ran inside a worktree, the
canonical cwd is picked from that worktree's cwds — but only when the
repository the worktree holds lies *inside* the session's shallowest working
directory. A session that started in a parent folder and then moved into a
worktree would otherwise be labelled with the parent folder's name, because
the parent is shallower than the repository the worktree belongs to. The
refinement keeps a session that worked in one repository and merely changed
into another repository's worktree on the repository it worked in, and
narrowing the candidates can only make the shallowest of them deeper or
equal, so a session without such a worktree keeps exactly the label it had.

The relabel is an **update**: no row is inserted, no token count changes and no
rollup moves — the rollups are keyed by provider, account and period, never by
project — so only the attribution changes.

Idempotency is by determinism, not by a NULL guard: the canonical label is a
pure function of the session's cwd set, so a second run changes nothing.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import ColumnElement, and_, false, func, not_, or_
from sqlalchemy import select as sa_select
from sqlmodel import Session, col, select

from app.models.db import UsageEvent
from app.services.maintenance.chunked_sql import chunked_update
from app.services.maintenance.side_call_labels import side_call_filter
from app.services.project_label import (
    WORKTREE_CONTAINERS,
    derive_project,
    folder_name,
    is_drive_path,
    is_inside_path,
    is_worktree_container_cwd,
    normalize_cwd,
    parent_directories,
    pick_canonical_cwd,
)
from app.services.worktree_patterns import get_worktree_patterns

#: How many rows one UPDATE statement carries. SQLite's parameter limit is
#: 32766 on the versions Runway ships, but a few hundred keeps the statement
#: small enough to stay inside the apply gate's write window.
_BATCH = 500


#: The separators a path may use. A client's OS decides which one it writes,
#: not the server's — so both are checked, everywhere.
_SEPARATORS = ("/", "\\")


def _is_path_shaped(project: str | None) -> bool:
    """True when a stored label is a path rather than a name.

    A basename never contains a separator — on POSIX a `/` cannot be part of a
    filename, and on Windows neither `/` nor `\\` can. So the test is exact:
    there are no heuristic labels to misjudge.

    This and `_path_shaped_filter` are the same rule, one in Python and one in
    SQL; both are built from `_SEPARATORS`, and a test pins them together.
    """
    if not project:
        return False
    return any(separator in project for separator in _SEPARATORS)


def _path_shaped_filter() -> ColumnElement[bool]:
    """The SQL predicate for a path-shaped label — `_is_path_shaped` in SQL.

    `instr` rather than `LIKE`: SQLite's `LIKE` has no default escape
    character, and the pattern for a backslash is exactly the kind of thing
    that is easy to get subtly wrong.
    """
    return or_(*(func.instr(col(UsageEvent.project), sep) > 0 for sep in _SEPARATORS))


def _like_escape(text: str) -> str:
    """Escape LIKE metacharacters in a literal (escape character `!`)."""
    return text.replace("!", "!!").replace("%", "!%").replace("_", "!_")


def _worktree_filter(patterns: Sequence[str] = ()) -> ColumnElement[bool]:
    """The SQL predicate for a cwd that holds a worktree-container segment.

    `patterns` are the operator's extra patterns; `*` becomes a LIKE `%`, which
    also crosses separators — a superset of the segment match, which is fine
    for a prefilter.

    The SQL twin of `project_label`'s segment regex: a whole segment, preceded
    by either separator, followed by either separator or the end of the path,
    case-insensitive. It only narrows the rows that are loaded; the exact label
    is still derived in Python, so a false positive here costs a row read, never
    a wrong write.
    """
    cwd = func.lower(col(UsageEvent.cwd))
    clauses: list[ColumnElement[bool]] = []
    for name in WORKTREE_CONTAINERS:
        for lead in _SEPARATORS:
            segment = f"{lead}{name.lower()}"
            for trail in _SEPARATORS:
                clauses.append(func.instr(cwd, segment + trail) > 0)
            clauses.append(func.substr(cwd, -len(segment)) == segment)
    for pattern in patterns:
        like = "%".join(_like_escape(part) for part in pattern.lower().split("*"))
        for lead in _SEPARATORS:
            for trail in _SEPARATORS:
                clauses.append(cwd.like(f"%{lead}{like}{trail}%", escape="!"))
            clauses.append(cwd.like(f"%{lead}{like}", escape="!"))
    return or_(*clauses)


@dataclass
class SessionRelabel:
    """One session's relabel: the label it carries now and the one it should carry."""

    session_id: str
    canonical: str
    #: How many rows the session holds.
    rows: int = 0
    #: How many of those rows carry a path-shaped label.
    path_shaped_rows: int = 0
    #: The distinct labels the session carries now.
    labels: list[str] = field(default_factory=list)
    #: The rows the apply would change, by the label they take. Usually just the
    #: canonical one; a row whose directory reported another repository takes that.
    row_ids_by_label: dict[str, list[int]] = field(default_factory=dict)


@dataclass
class PathShapedProjectPlan:
    """What the repair would change, and what it would leave alone.

    `path_shaped_rows` counts the rows that carry a path-shaped label — the
    findings. `rows_to_relabel` counts the rows that would actually change,
    which is more: a session that also drifted into a subfolder carries a
    second, wrongly-scattered label that the same fix corrects.
    """

    sessions: int = 0
    path_shaped_rows: int = 0
    rows_to_relabel: int = 0
    relabels: list[SessionRelabel] = field(default_factory=list)
    #: `(old label, new label, rows)` — what each label becomes.
    label_map: list[tuple[str, str, int]] = field(default_factory=list)
    #: Sessions whose rows carry a path-shaped label but hold no usable cwd, so
    #: no label can be derived for them.
    unfixable_sessions: int = 0
    unfixable_rows: int = 0
    samples: list[str] = field(default_factory=list)


@dataclass
class PathShapedProjectResult:
    """What the repair changed."""

    relabeled: int = 0
    sessions: int = 0
    path_shaped_rows: int = 0


@dataclass
class RepoRelabel:
    """One working directory and the repository name its rows should carry."""

    cwd: str
    project_ref: str
    #: The host the directory lives on. A working directory is a path on one
    #: machine, and two machines can hold the same path string.
    sidecar_id: str = ""
    #: The rows this working directory holds.
    rows: int = 0
    #: The rows whose label does not follow the repository name yet.
    stale_rows: int = 0
    #: The rows the apply would change.
    row_ids: list[int] = field(default_factory=list)


@dataclass
class RepoRelabelPlan:
    """The rows whose label should follow the repository the client reported."""

    total: int = 0
    relabels: list[RepoRelabel] = field(default_factory=list)
    samples: list[str] = field(default_factory=list)


@dataclass
class RepoRelabelResult:
    """What the repair changed."""

    relabeled: int = 0
    directories: int = 0


def text_values(values: Iterable[str]) -> Any:
    """`values` as a subquery for `IN`: one bound parameter, however many there are."""
    listed = func.json_each(json.dumps(sorted(values))).table_valued("value")
    return sa_select(listed.c.value)


def _in_directories(keys: Iterable[tuple[str, str]]) -> ColumnElement[bool]:
    """The rows of these (host, directory) pairs."""
    by_host: dict[str, set[str]] = defaultdict(set)
    for sidecar_id, cwd in keys:
        by_host[sidecar_id].add(cwd)
    return or_(
        false(),
        *(
            and_(col(UsageEvent.sidecar_id) == host, col(UsageEvent.cwd).in_(text_values(cwds)))
            for host, cwds in sorted(by_host.items())
        ),
    )


def _in_sessions(session: Session, session_ids: Collection[str]) -> ColumnElement[bool]:
    """The rows of these sessions, under whichever account they were stored.

    No index leads with `session_id`, so each stored account is named: the
    (provider, account, session) index then answers it without a table scan.
    """
    accounts = session.execute(
        sa_select(col(UsageEvent.provider_id), col(UsageEvent.account_id)).distinct()
    ).all()
    wanted = text_values(session_ids)
    return or_(
        false(),
        *(
            and_(
                col(UsageEvent.provider_id) == provider_id,
                col(UsageEvent.account_id) == account_id,
                col(UsageEvent.session_id).in_(wanted),
            )
            for provider_id, account_id in accounts
        ),
    )


def reported_repositories(
    session: Session, keys: Collection[tuple[str, str]] | None = None
) -> dict[tuple[str, str], str]:
    """The repository each (host, working directory) reported most recently.

    `keys` limits the answer to those directories; None reads the whole table.

    The one mapping every relabel follows for a row that reported no repository
    of its own. The session relabels and `plan_repo_relabels` must read the same
    one: a session relabel that derived the label from the path instead would
    write the folder's name back over the repository's, and the two repairs
    would undo each other forever.
    """
    if keys is not None and not keys:
        return {}
    stmt = (
        sa_select(
            col(UsageEvent.sidecar_id),
            col(UsageEvent.cwd),
            col(UsageEvent.project_ref),
            func.max(col(UsageEvent.ts)).label("max_ts"),
            func.count().label("rows"),
        )
        .where(col(UsageEvent.project_ref).is_not(None))
        .group_by(col(UsageEvent.sidecar_id), col(UsageEvent.cwd), col(UsageEvent.project_ref))
    )
    if keys is not None:
        stmt = stmt.where(_in_directories(keys))
    reported = session.execute(stmt).all()
    # One repository per (host, directory): the one the client reported *most
    # recently*, so a repository that was renamed is not pinned to the older
    # name. Counting the rows instead would let the name with the longest
    # history win forever — the relabel never rewrites `project_ref`, so the
    # fresh rows could never outnumber the old ones, and every scan would
    # rewrite them back. The count is only a tie-break.
    #
    # "Most recently" is the newest *timestamp*, not the newest row: an offline
    # sidecar replaying its backlog inserts pre-rename events with fresh ids,
    # and the insert order would flip the ranking back to the old name.
    newest: dict[tuple[str, str], dict[str, tuple[float, int]]] = defaultdict(dict)
    for sidecar_id, cwd, project_ref, max_ts, count in reported:
        if not cwd or not project_ref:
            continue
        # `max(ts)` is never NULL for a group that has rows. The stored value
        # comes back naive — it is UTC (see `iso_utc`) — so it is stamped as
        # UTC before the conversion: the ordering survives either way, but the
        # comparison must not depend on the deploying host's timezone.
        stamp = max_ts.replace(tzinfo=UTC).timestamp() if isinstance(max_ts, datetime) else 0.0
        newest[(sidecar_id, cwd)][project_ref] = (stamp, count)
    return {
        key: min(
            by_ref,
            # Newest report first, then the most-reported name, then the
            # lexicographic order — so the choice is the same on every run.
            key=lambda ref: (-by_ref[ref][0], -by_ref[ref][1], ref),
        )
        for key, by_ref in newest.items()
    }


def _outer_repository(
    sidecar_id: str, cwd: str, label: str | None, repositories: dict[tuple[str, str], str]
) -> str | None:
    """The repository of the parent directory that `label` is the folder name of.

    For a row in a subfolder that reported nothing: a session relabel gave it the
    name of its session's root folder, and that folder reported a repository since.
    The label itself says which parent the row belongs to, so nothing is guessed: a
    row labelled with its own folder's name answers None, whatever its parents are.

    Only the nearest folder of that name counts. A label one of the parents reports
    as its repository is already right, which also makes a second run a no-op.
    """
    if not label or folder_name(cwd) == label:
        return None
    parents = parent_directories(cwd)
    if any(repositories.get((sidecar_id, parent)) == label for parent in parents):
        return None
    named = next((parent for parent in parents if folder_name(parent) == label), None)
    return repositories.get((sidecar_id, named)) if named else None


def _inside_directories(keys: Iterable[tuple[str, str]]) -> ColumnElement[bool]:
    """The rows below these (host, directory) pairs, as ranges the index answers.

    A range also holds neighbours such as `repo-two`; `_outer_repository` compares
    whole segments, so they never match.
    """
    return or_(
        false(),
        *(
            and_(
                col(UsageEvent.sidecar_id) == host,
                col(UsageEvent.cwd) > cwd,
                col(UsageEvent.cwd) < cwd + "\U0010ffff",
            )
            for host, cwd in sorted(keys)
        ),
    )


@dataclass(frozen=True)
class _LabelRow:
    """What the session relabels read of one usage event."""

    id: int
    session_id: str
    sidecar_id: str
    cwd: str | None
    project: str | None
    project_ref: str | None
    ts: Any
    #: A telemetry side call (`side_call_labels`): it can never show where it ran.
    side_call: bool = False


#: The columns of a `_LabelRow`, in its field order.
def _label_row_columns() -> tuple[Any, ...]:
    return (
        col(UsageEvent.id),
        col(UsageEvent.session_id),
        col(UsageEvent.sidecar_id),
        col(UsageEvent.cwd),
        col(UsageEvent.project),
        col(UsageEvent.project_ref),
        col(UsageEvent.ts),
        side_call_filter(),
    )


def _canonical_cwd(cwds: list[str], patterns: Sequence[str]) -> str | None:
    """The (normalized) root directory of a session that reported no repository.

    A session that ran inside a worktree belongs to the repository that
    worktree holds — not to the parent folder it may also have started in,
    which is shallower and would win the shallowest-cwd rule.

    The worktree only decides the session when the repository it holds lies
    **inside** the session's shallowest working directory. That is what makes
    the shallower directory a parent folder rather than a different repository
    the session merely touched: a session that worked in `repoA` and once
    changed into `repoB/.wt/feat-x` keeps `repoA`, because `repoB` does not
    live inside it.

    Narrowing the candidates can only make the shallowest of them deeper or
    equal, so a session without such a worktree keeps exactly today's label.
    """
    shallowest = pick_canonical_cwd(cwds, patterns)
    if shallowest is None:
        return None
    # The worktrees whose repository lives inside the shallowest directory.
    inside = [
        cwd
        for cwd in cwds
        if is_worktree_container_cwd(cwd, patterns)
        and is_inside_path(normalize_cwd(cwd, patterns), shallowest)
    ]
    narrowed = pick_canonical_cwd(inside, patterns)
    if narrowed is not None and derive_project(narrowed, patterns) is not None:
        return narrowed
    return shallowest


def _canonical_label(
    rows: Sequence[_LabelRow],
    repositories: dict[tuple[str, str], str],
    patterns: Sequence[str],
) -> str | None:
    """The label of a session as a whole.

    The repository its newest reporting row carried (`project_ref`); else the
    repository its root directory — or a worktree of it — reported in any other
    session (`reported_repositories`); else the root directory's own name.
    """
    reporting = [row for row in rows if row.project_ref]
    if reporting:
        return max(reporting, key=lambda row: (row.ts, row.id)).project_ref
    located = sorted({(row.sidecar_id, row.cwd) for row in rows if row.cwd})
    root = _canonical_cwd([cwd for _, cwd in located], patterns)
    if root is None:
        return None
    at_root = [place for place in located if normalize_cwd(place[1], patterns) == root]
    for place in [*((sidecar_id, root) for sidecar_id, _ in at_root), *at_root]:
        if place in repositories:
            return repositories[place]
    return derive_project(root, patterns)


def _session_targets(
    rows: Sequence[_LabelRow],
    repositories: dict[tuple[str, str], str],
    patterns: Sequence[str],
) -> tuple[str | None, dict[int, str]]:
    """A session's canonical label, and the label each of its rows should carry.

    A row missing from the mapping keeps what it has. Per row:

    - it reported a repository of its own: that name is what the ingestor
      labelled it with, so it is only touched when the session's label is the
      same one;
    - its directory reported a repository in another event: that name, exactly
      as `plan_repo_relabels` decides it, so the two repairs cannot disagree;
    - any other row with a directory: the session's label, or the repository of
      the parent directory that label names (`_outer_repository`);
    - a row that shows no place of its own keeps a label the session's located
      rows carry (a session can move between repositories, and the row was
      labelled from its neighbours), and takes the session's label otherwise.

    `_plan` and the case-split guard both call it, so the guard sees exactly the
    labels the session relabels would write.
    """
    canonical = _canonical_label(rows, repositories, patterns)
    if canonical is None:
        return None, {}
    targets: dict[int, str] = {}
    located: set[str] = set()
    for row in rows:
        if row.project_ref:
            located.add(row.project_ref)
            if row.project_ref == canonical:
                targets[row.id] = canonical
        elif row.cwd:
            target = (
                repositories.get((row.sidecar_id, row.cwd))
                or _outer_repository(row.sidecar_id, row.cwd, canonical, repositories)
                or canonical
            )
            located.add(target)
            targets[row.id] = target
    for row in rows:
        if not row.project_ref and not row.cwd and row.project not in located:
            targets[row.id] = canonical
    return canonical, targets


def _plan(
    session: Session,
    *,
    providers: list[str] | None,
    scope: Literal["all", "path_shaped", "worktree"],
    sample_size: int,
    session_ids: Collection[str] | None = None,
) -> PathShapedProjectPlan:
    """The sessions to relabel, with the label each should carry.

    The labels follow the worktree patterns saved in Settings, so changing the
    setting and applying the repair relabels history.
    """
    patterns = get_worktree_patterns(session)
    stmt = sa_select(*_label_row_columns()).where(col(UsageEvent.session_id).is_not(None))
    if providers is not None:
        stmt = stmt.where(col(UsageEvent.provider_id).in_(providers))
    narrowed = None if session_ids is None else _in_sessions(session, session_ids)
    if narrowed is not None:
        stmt = stmt.where(narrowed)

    if scope != "all":
        # A subquery, not a list of session ids: the list grows with the number
        # of affected sessions, and SQLite caps a statement at 32766 parameters —
        # on a large install the list form would raise "too many SQL
        # variables" in `detect` itself, leaving the repair unreachable exactly
        # where it is needed. The same subquery keeps the scan bounded: only the
        # sessions in scope are loaded, not the whole table.
        predicate = _path_shaped_filter() if scope == "path_shaped" else _worktree_filter(patterns)
        scoped_sessions = select(col(UsageEvent.session_id)).where(predicate).distinct()
        if providers is not None:
            scoped_sessions = scoped_sessions.where(col(UsageEvent.provider_id).in_(providers))
        if narrowed is not None:
            scoped_sessions = scoped_sessions.where(narrowed)
        rows = session.execute(stmt.where(col(UsageEvent.session_id).in_(scoped_sessions))).all()
    else:
        rows = session.execute(stmt).all()

    by_session: dict[str, list[_LabelRow]] = defaultdict(list)
    for row in (_LabelRow(*raw) for raw in rows):
        by_session[row.session_id].append(row)
    keys: set[tuple[str, str]] | None = None
    if narrowed is not None:
        # Every directory `_session_targets` can ask for: the rows' own, their roots
        # and their parents.
        places = {(r.sidecar_id, r.cwd) for rs in by_session.values() for r in rs if r.cwd}
        roots = {(host, normalize_cwd(cwd, patterns)) for host, cwd in places}
        parents = {(host, parent) for host, cwd in places for parent in parent_directories(cwd)}
        keys = places | parents | {(host, root) for host, root in roots if root}
    repositories = reported_repositories(session, keys) if by_session else {}

    plan = PathShapedProjectPlan()
    label_counts: dict[tuple[str, str], int] = defaultdict(int)
    for session_id, entries in sorted(by_session.items()):
        canonical, targets = _session_targets(entries, repositories, patterns)
        path_shaped_rows = sum(1 for row in entries if _is_path_shaped(row.project))
        if canonical is None:
            # No usable cwd anywhere in the session: no label can be derived, so
            # the rows are reported as unfixable rather than relabelled wrongly.
            if path_shaped_rows:
                plan.unfixable_sessions += 1
                plan.unfixable_rows += path_shaped_rows
            continue
        changed: dict[str, list[int]] = defaultdict(list)
        for row in entries:
            target = targets.get(row.id)
            if target is None or target == row.project:
                continue
            if scope == "worktree" and row.side_call and row.project is None:
                # Not named after a worktree, just not labelled: that is what
                # `side_call_project_labels` reports.
                continue
            changed[target].append(row.id)
            label_counts[(row.project or "(none)", target)] += 1
        if not changed:
            continue
        plan.relabels.append(
            SessionRelabel(
                session_id=session_id,
                canonical=canonical,
                rows=len(entries),
                path_shaped_rows=path_shaped_rows,
                labels=sorted({row.project for row in entries if row.project}),
                row_ids_by_label=dict(changed),
            )
        )
        plan.path_shaped_rows += path_shaped_rows
        plan.rows_to_relabel += sum(len(ids) for ids in changed.values())

    plan.sessions = len(plan.relabels)
    plan.label_map = [
        (old, new, count)
        for (old, new), count in sorted(label_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    plan.samples = [
        f"{old} → {new} ({count} row(s))" for old, new, count in plan.label_map[:sample_size]
    ]
    return plan


def plan_path_shaped_projects(
    session: Session,
    *,
    providers: list[str] | None = None,
    sample_size: int = 20,
) -> PathShapedProjectPlan:
    """The sessions whose stored label is a path, and the label they should carry.

    Only sessions that hold at least one path-shaped label are in scope: the
    repair targets exactly what is broken and leaves every other session alone.
    """
    return _plan(
        session,
        providers=providers,
        scope="path_shaped",
        sample_size=sample_size,
    )


def plan_session_relabels(
    session: Session,
    *,
    providers: list[str] | None = None,
    sample_size: int = 20,
) -> PathShapedProjectPlan:
    """Every session's canonical label — the consolidation scope.

    A session whose cwd drifts into a subfolder ends up with one label per
    folder even when none of them is path-shaped. This pass gives each session
    the label of its root directory.
    """
    return _plan(
        session,
        providers=providers,
        scope="all",
        sample_size=sample_size,
    )


def plan_worktree_relabels(
    session: Session,
    *,
    providers: list[str] | None = None,
    sample_size: int = 20,
    session_ids: Collection[str] | None = None,
) -> PathShapedProjectPlan:
    """The sessions that ran in a worktree directory, and the label they should carry.

    Only sessions with at least one cwd inside a worktree container
    (`WORKTREE_CONTAINERS`) are in scope. A session that merely drifted into a
    subfolder is the consolidation script's business, not this repair's.
    `session_ids` narrows the plan to those sessions (the ingestor's relabel).
    """
    return _plan(
        session,
        providers=providers,
        scope="worktree",
        sample_size=sample_size,
        session_ids=session_ids,
    )


def apply_path_shaped_projects(
    session: Session, plan: PathShapedProjectPlan
) -> PathShapedProjectResult:
    """Write the labels the plan resolved.

    Only `usage_events.project` is written. The row's tokens, costs, timestamp
    and cwd stay as they are, so no total can move.
    """
    by_label: dict[str, list[int]] = defaultdict(list)
    for relabel in plan.relabels:
        for label, ids in relabel.row_ids_by_label.items():
            by_label[label].extend(ids)

    relabeled = 0
    for label, row_ids in by_label.items():
        for start in range(0, len(row_ids), _BATCH):
            batch = row_ids[start : start + _BATCH]
            relabeled += chunked_update(
                session,
                UsageEvent,
                [col(UsageEvent.id).in_(batch)],
                {"project": label},
                batch_size=len(batch),
            )
    return PathShapedProjectResult(
        relabeled=relabeled,
        sessions=len(plan.relabels),
        path_shaped_rows=plan.path_shaped_rows,
    )


def apply_session_relabels(
    session: Session, plan: PathShapedProjectPlan
) -> PathShapedProjectResult:
    """Write the labels the plan resolved (the consolidation scope)."""
    return apply_path_shaped_projects(session, plan)


def label_map_detail(plan: PathShapedProjectPlan) -> dict[str, Any]:
    """The plan's label mapping as primitive detail fields.

    A Data Health `Finding.detail` carries JSON primitives only, so the mapping
    is flattened into one string per label rather than nested structures.
    """
    return {
        "labels": len(plan.label_map),
        "sessions": plan.sessions,
        "path_shaped_rows": plan.path_shaped_rows,
        "rows_to_relabel": plan.rows_to_relabel,
    }


def _subfolder_targets(
    session: Session,
    refs: dict[tuple[str, str], str],
    keys: Collection[tuple[str, str]] | None,
) -> dict[tuple[str, str, str], str]:
    """(host, subfolder, label) -> the repository its rows should be labelled with.

    The one the subfolder reported, else the one of the parent the label names.

    `refs` and `keys` are `plan_repo_relabels`'s own.
    """
    labelled = (
        sa_select(col(UsageEvent.sidecar_id), col(UsageEvent.cwd), col(UsageEvent.project))
        .where(
            col(UsageEvent.project_ref).is_(None),
            col(UsageEvent.cwd).is_not(None),
            col(UsageEvent.project).is_not(None),
        )
        .distinct()
    )
    if keys is not None:
        labelled = labelled.where(_inside_directories(refs))
    found = [(row[0], row[1], row[2]) for row in session.execute(labelled).all()]
    if keys is not None:
        # The parents in between can report a repository of their own.
        refs = reported_repositories(
            session,
            {(host, place) for host, cwd, _ in found for place in [cwd, *parent_directories(cwd)]},
        )
    targets: dict[tuple[str, str, str], str] = {}
    for host, cwd, label in found:
        # A subfolder that reported a repository itself follows that one. A narrowed
        # plan has to say so here: its own directories do not include the subfolder.
        target = refs.get((host, cwd)) or _outer_repository(host, cwd, label, refs)
        if target and target != label:
            targets[(host, cwd, label)] = target
    return targets


def plan_repo_relabels(
    session: Session,
    *,
    sample_size: int = 20,
    keys: Collection[tuple[str, str]] | None = None,
) -> RepoRelabelPlan:
    """The rows whose label should follow the repository the client reported.

    The client resolves the git repository of a working directory on its own
    host and reports the repository's *name*. Every event carries that name in
    `project_ref`, so the mapping from a working directory to a repository is
    learned from live traffic rather than guessed.

    The rows collected before the client reported one keep the label they were
    given — the folder's name. This plan finds the rows that share a working
    directory with a row that does carry a repository name, and would move them
    onto that name.

    It also finds the rows in a subfolder of such a directory that carry the
    directory's folder name (`_outer_repository`): a session relabel put them there,
    and they follow the directory. A row labelled with its own subfolder's name is
    left alone, since the parent may be another repository.

    A working directory that never appears again with a repository name keeps
    its label: the server cannot know what repository it belonged to.

    **The key is the (host, directory) pair, not the directory alone.** A
    working directory is a path on *one* machine, and two machines can hold the
    same path string — the same developer, the same folder name, two hosts. The
    rows of one host would then be relabelled onto the other host's repository,
    and each apply would undo the other.

    `keys` narrows the plan to those directories and what lies below them (the
    ingestor's relabel).

    A fixed number of queries, not one per directory.
    """
    refs = reported_repositories(session, keys)
    if not refs:
        return RepoRelabelPlan()
    outer = _subfolder_targets(session, refs, keys)

    rows = session.execute(
        sa_select(
            col(UsageEvent.id),
            col(UsageEvent.sidecar_id),
            col(UsageEvent.cwd),
            col(UsageEvent.project),
            col(UsageEvent.project_ref),
        ).where(_in_directories(refs.keys() | {(host, cwd) for host, cwd, _ in outer}))
    ).all()

    totals: dict[tuple[str, str], int] = defaultdict(int)
    #: By (host, directory, repository name): a subfolder's labels can name two parents.
    stale: dict[tuple[str, str, str], list[int]] = defaultdict(list)
    for row in rows:
        row_id, sidecar_id, cwd, project, project_ref = row[0], row[1], row[2], row[3], row[4]
        if row_id is None or not cwd:
            continue
        key = (sidecar_id, cwd)
        totals[key] += 1
        # A row that carries a repository name of its own is not a target: it
        # reported a repository, and the repair is for the rows that were
        # labelled with the *folder's* name before the client reported one.
        if project_ref is not None:
            continue
        target = refs.get(key) or outer.get((sidecar_id, cwd, project))
        if target and project != target:
            stale[(sidecar_id, cwd, target)].append(row_id)

    plan = RepoRelabelPlan()
    for (sidecar_id, cwd, project_ref), row_ids in sorted(stale.items()):
        plan.relabels.append(
            RepoRelabel(
                cwd=cwd,
                sidecar_id=sidecar_id,
                project_ref=project_ref,
                rows=totals[(sidecar_id, cwd)],
                stale_rows=len(row_ids),
                row_ids=row_ids,
            )
        )
        plan.total += len(row_ids)
        if len(plan.samples) < sample_size:
            plan.samples.append(f"{sidecar_id}:{cwd} → {project_ref} ({len(row_ids)} row(s))")
    return plan


def apply_repo_relabels(session: Session, plan: RepoRelabelPlan) -> RepoRelabelResult:
    """Move the rows the plan found onto the repository name.

    Only `usage_events.project` is written: the raw working directory and the
    repository the client reported stay as they are, so the move is reversible
    and no total can move.

    The rows are written by id, in batches, so no write transaction grows with
    the history of a directory.
    """
    by_ref: dict[str, list[int]] = defaultdict(list)
    for relabel in plan.relabels:
        by_ref[relabel.project_ref].extend(relabel.row_ids)

    relabeled = 0
    for project_ref, row_ids in by_ref.items():
        for start in range(0, len(row_ids), _BATCH):
            batch = row_ids[start : start + _BATCH]
            relabeled += chunked_update(
                session,
                UsageEvent,
                [col(UsageEvent.id).in_(batch)],
                {"project": project_ref},
                batch_size=len(batch),
            )
    return RepoRelabelResult(relabeled=relabeled, directories=len(plan.relabels))


@dataclass
class CaseSplitLabel:
    """One project stored under spellings that differ only in case.

    On a Windows host the file system ignores case, so `D:\\x\\Repo` and
    `D:\\x\\repo` are the same folder — but a client that logged its working
    directory with different casing produced two labels for it.
    """

    #: The lowercased label, the key every spelling shares.
    key: str
    #: The spelling the newest event carries; the others move onto it.
    canonical: str
    #: `(spelling, rows)` for every spelling, the canonical one first.
    spellings: list[tuple[str, int]] = field(default_factory=list)
    #: The rows the apply would change: every row of a non-canonical spelling.
    row_ids: list[int] = field(default_factory=list)


@dataclass
class CaseSplitLabelPlan:
    """The projects split by case, and the spelling each should merge into."""

    total: int = 0
    candidates: list[CaseSplitLabel] = field(default_factory=list)


@dataclass
class CaseSplitLabelResult:
    """What the repair changed."""

    relabeled: int = 0
    projects: int = 0


#: ASCII-only case folding, the same `lower()` SQLite applies to the grouping
#: key — a Python `.lower()` would fold more and could disagree with it.
_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def _ascii_lower(text: str) -> str:
    return text.translate(_ASCII_LOWER)


def _case_folder(cwd: str, key: str) -> str | None:
    """The folder a row's label names: its cwd cut after the last segment `key`.

    Lowercased (ASCII, like the key) and joined with one separator, so
    `D:\\x\\Repo\\deep`, `d:/x/repo` and `d:\\x\\repo\\.wt\\feat` all name
    `d:\\x\\repo`. None when no segment of the cwd spells the label — the row
    cannot show which folder it belongs to.
    """
    segments = [_ascii_lower(segment) for segment in re.split(r"[\\/]+", cwd) if segment]
    for index in range(len(segments) - 1, -1, -1):
        if segments[index] == key:
            return "\\".join(segments[: index + 1])
    return None


def _session_relabel_conflicts(session: Session, canonical_by_key: dict[str, str]) -> set[str]:
    """The candidates whose merge a session relabel would write back.

    `path_shaped_projects` and `worktree_project_labels` relabel a whole session
    in their scope to `_session_targets` — for a session that reported no
    repository, the basename of its shallowest cwd. When a client logged the
    repository root in the old casing, that target is the old spelling, and a
    merge onto the newer one would be undone by the next of those repairs (and
    redone by this one). Only the sessions those two checks can touch are
    looked at. The consolidation pass (`plan_session_relabels`, scope `all`, run
    by `scripts/consolidate_session_projects.py`) relabels every session and is
    deliberately not guarded here: every session that logged only the old
    casing derives the old spelling, so guarding against it would refuse nearly
    every real merge. That script runs before this repair, never after (see
    docs/data-health.md).
    """
    if not canonical_by_key:
        return set()
    patterns = get_worktree_patterns(session)
    lowered = func.lower(col(UsageEvent.project))
    # Subqueries, not id lists: SQLite caps a statement's parameters.
    candidate_sessions = (
        select(col(UsageEvent.session_id))
        .where(col(UsageEvent.session_id).is_not(None))
        .where(lowered.in_(sorted(canonical_by_key)))
        .distinct()
    )
    scoped_sessions = (
        select(col(UsageEvent.session_id))
        .where(or_(_path_shaped_filter(), _worktree_filter(patterns)))
        .distinct()
    )
    rows = session.execute(
        sa_select(*_label_row_columns())
        .where(col(UsageEvent.session_id).in_(candidate_sessions))
        .where(col(UsageEvent.session_id).in_(scoped_sessions))
    ).all()

    by_session: dict[str, list[_LabelRow]] = defaultdict(list)
    for row in (_LabelRow(*raw) for raw in rows):
        by_session[row.session_id].append(row)
    repositories = reported_repositories(session) if by_session else {}

    conflicts: set[str] = set()
    for entries in by_session.values():
        canonical, targets = _session_targets(entries, repositories, patterns)
        if canonical is None:
            continue
        for target in {canonical, *targets.values()}:
            key = _ascii_lower(target)
            if key in canonical_by_key and target != canonical_by_key[key]:
                conflicts.add(key)
    return conflicts


def plan_case_split_labels(session: Session) -> CaseSplitLabelPlan:
    """The labels that differ only in case, where every row is a Windows path.

    A candidate is a lowercased label with two or more distinct spellings. It is
    merged **only** when every row of every spelling carries a working directory
    that opens with a drive spec (`is_drive_path`): on POSIX, `/home/u/Repo` and
    `/home/u/repo` can be two repositories, and a candidate with even one POSIX,
    UNC or missing `cwd` is left alone. The gate looks at every row of the
    candidate — nothing is prefiltered by `cwd` in SQL first, which would hide
    exactly the rows it exists to see.

    A drive path proves the file system ignores case, not that the spellings
    name one folder: `D:\\a\\Repo` and `D:\\b\\repo` are two repositories, and
    so are two folders on two hosts. So every row must also show its folder —
    its cwd cut after the segment that spells the label, per host — and every
    other spelling's folders must be among the canonical spelling's.

    The canonical spelling is the one on the newest event (by timestamp, then the
    row count, then the lexicographic order, so every run picks the same one):
    since the sidecar sends the on-disk casing, that is the folder's real name.

    A candidate is skipped when another repair would move its rows back:

    - one of its rows reported a repository name (`project_ref`) other than the
      canonical spelling — the session relabels follow that name;
    - a session that `path_shaped_projects` or `worktree_project_labels` can
      relabel derives another spelling from its cwds
      (`_session_relabel_conflicts`). Such a candidate stays split: those
      repairs derive the label from the session's shallowest cwd, so they keep
      the old spelling as long as that row's cwd carries the old casing.

    The grouping key is SQLite's `lower()`, selected rather than recomputed in
    Python: SQLite folds ASCII only, so a split in a non-ASCII letter (`Ärepo`,
    `ärepo`) is not detected, and the folder comparison folds the same way.
    """
    lowered = func.lower(col(UsageEvent.project))
    candidate_keys = (
        sa_select(lowered)
        .where(col(UsageEvent.project).is_not(None))
        .group_by(lowered)
        .having(func.count(func.distinct(col(UsageEvent.project))) > 1)
    )
    rows = session.execute(
        sa_select(
            lowered.label("key"),
            col(UsageEvent.project),
            col(UsageEvent.cwd),
            col(UsageEvent.project_ref),
            col(UsageEvent.sidecar_id),
            func.count().label("rows"),
            func.max(col(UsageEvent.ts)).label("max_ts"),
        )
        # A side call has no cwd to show, ever: its label came from its session's
        # own rows, which are gated here. It moves along with its spelling.
        .where(not_(side_call_filter()))
        .where(col(UsageEvent.project).is_not(None))
        .where(lowered.in_(candidate_keys))
        .group_by(
            lowered,
            col(UsageEvent.project),
            col(UsageEvent.cwd),
            col(UsageEvent.project_ref),
            col(UsageEvent.sidecar_id),
        )
    ).all()

    # key -> spelling -> (newest timestamp, rows)
    spellings: dict[str, dict[str, tuple[float, int]]] = defaultdict(dict)
    # key -> spelling -> the (host, folder) pairs its rows were logged in.
    folders: dict[str, dict[str, set[tuple[str, str]]]] = defaultdict(lambda: defaultdict(set))
    # The candidates a row rules out: not a Windows path, or no folder to show.
    ruled_out: set[str] = set()
    # key -> the repository names the candidate's rows reported.
    reported: dict[str, set[str]] = defaultdict(set)
    for key, project, cwd, project_ref, sidecar_id, count, max_ts in rows:
        if project_ref:
            reported[key].add(project_ref)
        if not is_drive_path(cwd):
            # One row that is not a Windows path rules the whole candidate out.
            ruled_out.add(key)
            continue
        folder = _case_folder(cwd, key)
        if folder is None:
            ruled_out.add(key)
            continue
        folders[key][project].add((sidecar_id, folder))
        stamp = max_ts.replace(tzinfo=UTC).timestamp() if isinstance(max_ts, datetime) else 0.0
        known_stamp, known_rows = spellings[key].get(project, (0.0, 0))
        spellings[key][project] = (max(known_stamp, stamp), known_rows + count)

    # key -> the spellings, canonical first, of the candidates that pass the
    # row gates.
    passing: dict[str, list[str]] = {}
    for key in sorted(spellings):
        by_spelling = spellings[key]
        if key in ruled_out or len(by_spelling) < 2:
            continue
        ordered = sorted(
            by_spelling,
            key=lambda spelling: (-by_spelling[spelling][0], -by_spelling[spelling][1], spelling),
        )
        canonical = ordered[0]
        if any(ref != canonical for ref in reported[key]):
            # A row that reported any repository name other than the canonical
            # spelling keeps it: the session relabels follow `project_ref` and would move the
            # row straight back, so the two repairs would undo each other.
            continue
        if any(not folders[key][spelling] <= folders[key][canonical] for spelling in ordered[1:]):
            # A spelling logged in a folder (or on a host) the canonical one
            # never was: the two may be different repositories.
            continue
        passing[key] = ordered

    conflicts = _session_relabel_conflicts(
        session, {key: ordered[0] for key, ordered in passing.items()}
    )

    plan = CaseSplitLabelPlan()
    for key, ordered in passing.items():
        if key in conflicts:
            continue
        by_spelling = spellings[key]
        # Exact matches on the stored label (never `LIKE`, which ignores case):
        # the filter carries the few spellings, not an id list, so the
        # statement stays small however many rows the candidate holds.
        row_ids = [
            row_id
            for (row_id,) in session.execute(
                sa_select(col(UsageEvent.id)).where(col(UsageEvent.project).in_(ordered[1:]))
            ).all()
            if row_id is not None
        ]
        plan.candidates.append(
            CaseSplitLabel(
                key=key,
                canonical=ordered[0],
                spellings=[(spelling, by_spelling[spelling][1]) for spelling in ordered],
                row_ids=row_ids,
            )
        )
        plan.total += len(row_ids)
    return plan


def apply_case_split_labels(session: Session, plan: CaseSplitLabelPlan) -> CaseSplitLabelResult:
    """Move the planned rows onto their candidate's canonical spelling.

    Exactly like `apply_repo_relabels`: only `usage_events.project` is written,
    by id and in batches. The raw working directory stays as it is and no rollup
    is keyed by project, so no total moves and nothing derived needs a rebuild.
    A second run finds a single spelling per candidate and changes nothing.
    """
    relabeled = 0
    for candidate in plan.candidates:
        for start in range(0, len(candidate.row_ids), _BATCH):
            batch = candidate.row_ids[start : start + _BATCH]
            relabeled += chunked_update(
                session,
                UsageEvent,
                [col(UsageEvent.id).in_(batch)],
                {"project": candidate.canonical},
                batch_size=len(batch),
            )
    return CaseSplitLabelResult(relabeled=relabeled, projects=len(plan.candidates))
