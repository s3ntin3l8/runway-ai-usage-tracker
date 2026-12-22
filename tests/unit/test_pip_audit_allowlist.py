"""The dependency-audit job excuses an unpatched advisory only until a date."""

from datetime import UTC, datetime
from pathlib import Path

from scripts.pip_audit_allowlist import ALLOWLIST_PATH, evaluate, load_allowlist

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 22, 8, tzinfo=UTC)
AFTER = datetime(2027, 1, 17, tzinfo=UTC)


def _pillow():
    return {
        "id": "CVE-2026-137940",
        "aliases": ["GHSA-rr9w-vmjp-9cg9"],
        "fix_versions": [],
    }


def _report(*vulns: dict) -> dict:
    return {
        "dependencies": [
            {"name": "pillow", "version": "13.0.0", "vulns": list(vulns)},
        ]
    }


def _entry(**overrides: str) -> dict:
    base = {
        "id": "CVE-2026-137940",
        "aliases": ["GHSA-rr9w-vmjp-9cg9"],
        "package": "Pillow",
        "reason": "no patched release",
        "issue": "#1627",
        "expires": "2027-01-16",
    }
    base.update(overrides)
    return base


def test_an_unpatched_advisory_is_excused_until_its_date():
    result = evaluate(_report(_pillow()), [_entry()], NOW)

    assert result["errors"] == []
    assert any("excused until 2027-01-16" in notice for notice in result["notices"])


def test_the_ghsa_alias_counts_when_pip_audit_leads_with_it():
    swapped = {"id": "GHSA-rr9w-vmjp-9cg9", "aliases": ["CVE-2026-137940"], "fix_versions": []}

    result = evaluate(_report(swapped), [_entry()], NOW)

    assert result["errors"] == []


def test_an_expired_exception_fails():
    result = evaluate(_report(_pillow()), [_entry()], AFTER)

    assert any("expired on 2027-01-16" in error for error in result["errors"])


def test_a_different_advisory_is_not_covered():
    other = {"id": "CVE-2099-1", "aliases": [], "fix_versions": ["99"]}

    result = evaluate(_report(_pillow(), other), [_entry()], NOW)

    assert any("CVE-2099-1" in error for error in result["errors"])
    assert not any("CVE-2026-137940" in error for error in result["errors"])


def test_an_exception_that_matches_nothing_is_only_a_notice():
    result = evaluate({"dependencies": []}, [_entry()], NOW)

    assert result["errors"] == []
    assert any("matches nothing" in notice for notice in result["notices"])


def test_a_missing_reason_fails_closed():
    broken = _entry()
    del broken["reason"]

    result = evaluate(_report(_pillow()), [broken], NOW)

    assert any("has no 'reason'" in error for error in result["errors"])


def test_the_shipped_exception_covers_the_current_pillow_finding():
    result = evaluate(_report(_pillow()), load_allowlist(ALLOWLIST_PATH), NOW)

    assert result["errors"] == []
    assert any("#1627" in notice for notice in result["notices"])


def test_dependency_audit_uses_the_allowlist_and_skips_the_local_project():
    workflow = (ROOT / ".github/workflows/ci-cd.yml").read_text(encoding="utf-8")

    assert "python -m scripts.pip_audit_allowlist" in workflow
    assert "-e '.[desktop,sidecar]'" in workflow
    # The bare audit both fails on the unpatched advisory and tries to look the
    # unpublished local distribution up on PyPI.
    assert "pip-audit --skip-editable" not in workflow
