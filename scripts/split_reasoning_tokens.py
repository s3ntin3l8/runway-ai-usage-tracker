#!/usr/bin/env python3
"""Take reasoning tokens out of the output tokens of events that count them twice.

The repair lives in `app/services/maintenance/reasoning_double_count.py`, which the
`reasoning_double_count` Data Health check uses as well. Run with the server stopped
(SQLite is single-writer), or use the Data Health page instead:

  APP_HOST=127.0.0.1 python scripts/split_reasoning_tokens.py            # report only
  APP_HOST=127.0.0.1 python scripts/split_reasoning_tokens.py --apply

Safe to run again: corrected events are never lowered twice, and an interrupted run is
finished by the next one.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from sqlmodel import Session  # noqa: E402

from app.core.console import force_utf8_console  # noqa: E402
from app.core.db import engine, init_db  # noqa: E402
from app.services.maintenance.reasoning_double_count import (  # noqa: E402
    apply_reasoning_double_count,
    plan_reasoning_double_count,
)
from scripts._db_snapshot import add_snapshot_args, prune_snapshots, take_snapshot  # noqa: E402


def main(argv: list[str] | None = None) -> None:
    force_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply", action="store_true", help="correct the rows (default: report only)"
    )
    add_snapshot_args(parser)
    args = parser.parse_args(argv)

    snap = take_snapshot(
        "split_reasoning_tokens",
        enabled=args.apply and not args.no_snapshot,
        engine=engine,
    )
    init_db()
    with Session(engine) as session:
        plan = plan_reasoning_double_count(session)
        print(
            f"{plan.events:,} event(s) to correct ({plan.tokens:,} output token(s)), "
            f"{plan.pending_rebuild:,} awaiting a rebuild, "
            f"{plan.unproven:,} left as they are (may be corrected already)",
            flush=True,
        )
        if not args.apply:
            print("\nReport only; pass --apply to correct them.", flush=True)
            return
        result = apply_reasoning_double_count(session)
    if snap is not None:
        prune_snapshots(
            snap.parent, "split_reasoning_tokens", keep=args.keep_snapshots, protect=snap
        )
    print(
        f"\nDone: corrected {result.events_updated:,} event(s); rebuilt "
        f"{result.rollup_pairs_rebuilt:,} rollup pair(s) and {result.windows_rebuilt:,} window(s).",
        flush=True,
    )


if __name__ == "__main__":
    main()
