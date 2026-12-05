"""Keep detect-secrets baselines portable while preserving its failure/update semantics.

Pre-commit filters filenames using its hook exclusions before invoking this wrapper,
and the hook passes ``--skip-unbaselined-docs``: the wrapper then drops every
``docs/`` file that ``.secrets.baseline`` does not list. Prose cannot trip the gate
on a false positive, but a baselined doc is still rescanned, so a known secret that
moved to another line updates the baseline locally, as CI's changed-files scan
(which also rescans every baselined file) would demand.

This is not full parity: an unbaselined doc is still skipped locally, while CI's
changed-files scan covers it, so a new detection in such a doc surfaces only in CI.

Manual invocations (``make secrets``, ``dev_checks.py``) omit the flag and scan
every supplied filename, matching CI's full scan.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from detect_secrets.pre_commit_hook import raise_exception_if_baseline_file_is_unstaged


def baseline_paths(data: dict[str, Any], separator: str) -> dict[str, Any]:
    result = copy.deepcopy(data)
    entries = {}
    for name, values in result["results"].items():
        normalized = name.replace("\\", "/").replace("/", separator)
        for item in values:
            item["filename"] = item["filename"].replace("\\", "/").replace("/", separator)
        entries[normalized] = values
    result["results"] = entries
    return result


DOCS_PREFIX = "docs/"


def _posix(name: str) -> str:
    return name.replace("\\", "/")


def drop_unbaselined_docs(filenames: list[str], baseline_data: dict[str, Any]) -> list[str]:
    """Drop ``docs/`` files the baseline does not list; keep everything else."""
    known = {_posix(name) for name in baseline_data.get("results", {})}
    return [
        name
        for name in filenames
        if not _posix(name).startswith(DOCS_PREFIX) or _posix(name) in known
    ]


def run_hook(baseline: Path, filenames: list[str], skip_unbaselined_docs: bool = False) -> int:
    # The temporary native copy must not bypass the original staged-baseline check.
    try:
        raise_exception_if_baseline_file_is_unstaged(str(baseline))
    except ValueError:
        return 1
    original = json.loads(baseline.read_text(encoding="utf-8"))
    # detect-secrets normally excludes its own baseline; the native copy changes
    # that filename, so retain the exclusion for the canonical baseline too.
    filenames = [name for name in filenames if Path(name).resolve() != baseline.resolve()]
    if skip_unbaselined_docs:
        filenames = drop_unbaselined_docs(filenames, original)
    if not filenames:
        return 0
    with tempfile.TemporaryDirectory(prefix="runway-secrets-") as tmp:
        native = Path(tmp) / "baseline.json"
        native.write_text(json.dumps(baseline_paths(original, os.sep), indent=2), encoding="utf-8")
        result = subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                "-m",
                "detect_secrets.pre_commit_hook",
                "--baseline",
                str(native),
                *[os.path.normpath(name) for name in filenames],
            ],
            check=False,
            env={**os.environ, "PYTHONUTF8": "1"},
        )
        if result.returncode == 3:
            updated = baseline_paths(json.loads(native.read_text(encoding="utf-8")), "/")
            for rule in updated.get("filters_used", []):
                if rule.get("path") == "detect_secrets.filters.common.is_baseline_file":
                    rule["filename"] = baseline.as_posix()
            baseline.write_text(json.dumps(updated, indent=2) + "\n", encoding="utf-8")
            print(f"Updated {baseline}; stage it before committing.")
        return result.returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument(
        "--skip-unbaselined-docs",
        action="store_true",
        help="drop docs/ files the baseline does not list (the pre-commit hook passes this)",
    )
    parser.add_argument("filenames", nargs="*")
    args = parser.parse_args()
    return run_hook(args.baseline, args.filenames, args.skip_unbaselined_docs)


if __name__ == "__main__":
    raise SystemExit(main())
