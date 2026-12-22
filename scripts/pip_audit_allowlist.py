"""Excuse pip-audit findings that have no patched release, until a date.

The dependency-audit job installs the desktop extra, so it sees Pillow.
``pip-audit -r requirements.txt`` (the shipped set, and the hard gate) does not.
An entry in ``pip-audit-allowlist.json`` may excuse one advisory only until
``expires`` (the end of that UTC day). An expired entry fails the job. An entry
that matches nothing is reported, not failed: once a bump clears the advisory,
delete the entry in a follow-up instead of going red the moment it disappears.

Usage: python -m scripts.pip_audit_allowlist
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ALLOWLIST_PATH = ROOT / "pip-audit-allowlist.json"


def load_allowlist(path: Path = ALLOWLIST_PATH) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{path.name} must be a list of entries")
    return data


def _ids(record: dict[str, Any]) -> set[str]:
    found: set[str] = set()
    ident = record.get("id")
    if isinstance(ident, str) and ident.strip():
        found.add(ident.strip())
    aliases = record.get("aliases") or []
    if isinstance(aliases, list):
        for alias in aliases:
            if isinstance(alias, str) and alias.strip():
                found.add(alias.strip())
    return found


def _expiry(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        day = date.fromisoformat(value)
    except ValueError:
        return None
    return datetime(day.year, day.month, day.day, 23, 59, 59, tzinfo=UTC)


def evaluate(
    report: dict[str, Any],
    allowlist: list[dict[str, Any]],
    now: datetime,
) -> dict[str, list[str]]:
    """Classify a pip-audit JSON report against the allowlist.

    ``now`` is injected so a test can move the clock. An entry is a hit when
    the package name matches and the advisory id sets intersect (pip-audit's
    primary id is sometimes the CVE and sometimes the GHSA).
    """
    errors: list[str] = []
    notices: list[str] = []
    used: set[int] = set()

    for index, entry in enumerate(allowlist):
        label = entry.get("id") if isinstance(entry.get("id"), str) else f"entry {index}"
        for field in ("id", "package", "reason", "issue"):
            value = entry.get(field)
            if not isinstance(value, str) or not value.strip():
                errors.append(f"pip-audit-allowlist.json: {label} has no {field!r}.")
        expires = _expiry(entry.get("expires"))
        if expires is None:
            errors.append(
                f"pip-audit-allowlist.json: {label} has no valid expires date (YYYY-MM-DD)."
            )
        elif expires < now:
            errors.append(
                f"pip-audit-allowlist.json: the exception for {label} "
                f"({entry.get('package')}) expired on {entry.get('expires')}. "
                "Re-check upstream for a patched release; if there is still none, "
                f"extend the date with a fresh reason ({entry.get('issue')})."
            )

    dependencies = report.get("dependencies")
    if not isinstance(dependencies, list):
        errors.append("pip-audit JSON has no dependencies list.")
        return {"errors": errors, "notices": notices}

    for dep in dependencies:
        if not isinstance(dep, dict):
            continue
        name = dep.get("name")
        if not isinstance(name, str):
            continue
        version = dep.get("version")
        for vuln in dep.get("vulns") or []:
            if not isinstance(vuln, dict):
                continue
            vids = _ids(vuln)
            label = f"{vuln.get('id')} in {name} {version}"
            match: tuple[int, dict[str, Any]] | None = None
            for index, entry in enumerate(allowlist):
                package = entry.get("package")
                if not isinstance(package, str) or package.casefold() != name.casefold():
                    continue
                if vids & _ids(entry):
                    match = (index, entry)
                    break
            if match is None:
                errors.append(
                    f"{label} is not excused. Fix it, or add an expiring entry to "
                    "pip-audit-allowlist.json."
                )
                continue
            index, entry = match
            used.add(index)
            expires = _expiry(entry.get("expires"))
            if expires is not None and expires < now:
                continue
            notices.append(
                f"{label} excused until {entry.get('expires')} ({entry.get('issue')}): "
                f"{entry.get('reason')}"
            )

    for index, entry in enumerate(allowlist):
        if index not in used:
            notices.append(
                "pip-audit-allowlist.json: "
                f"{entry.get('id')} ({entry.get('package')}) matches nothing in this "
                "audit any more -- remove the entry."
            )
    return {"errors": errors, "notices": notices}


def audit_environment() -> dict[str, Any]:
    """Run pip-audit against the active environment, skipping the local project."""
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pip_audit",
            "--skip-editable",
            "--format",
            "json",
            "--progress-spinner",
            "off",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    stdout = completed.stdout.strip()
    if not stdout:
        detail = completed.stderr.strip() or f"exit {completed.returncode}"
        raise RuntimeError(f"pip-audit produced no JSON: {detail}")
    try:
        report = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"pip-audit JSON did not parse: {exc}") from exc
    if not isinstance(report, dict):
        raise RuntimeError("pip-audit JSON was not an object.")
    return report


def main() -> int:
    now = datetime.now(UTC)
    try:
        result = evaluate(audit_environment(), load_allowlist(), now)
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"pip-audit allowlist: {exc}")
        return 1
    for notice in result["notices"]:
        print(f"::notice::{notice}")
    for error in result["errors"]:
        print(f"::error::{error}")
    print(
        f"pip-audit allowlist: {len(result['errors'])} blocking, {len(result['notices'])} notice(s)"
    )
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
