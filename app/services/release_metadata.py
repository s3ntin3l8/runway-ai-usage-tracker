"""Pure helpers for interpreting Runway GitHub release metadata.

The server image intentionally ships only ``app/``. Keep these helpers in the
server package rather than importing the sidecar source tree.
"""

from __future__ import annotations

import re

BETA_TAG_RE = re.compile(r"^v\d+\.\d+\.\d+-beta\.\d+$")
STABLE_TAG_RE = re.compile(r"^v\d+\.\d+\.\d+$")


def normalize_version(version: str) -> str:
    """Remove whitespace, an optional BOM, and all leading v prefixes."""
    return version.strip().lstrip("\ufeff").strip().lstrip("vV")


def latest_beta_release(releases: object) -> dict | None:
    """Return the beta channel's head from GitHub's releases list.

    That is the highest version among numbered betas and stable releases, so a
    beta install is offered the stable release that supersedes it.
    """
    if not isinstance(releases, list):
        return None
    candidates = []
    for release in releases:
        if not isinstance(release, dict) or release.get("draft"):
            continue
        tag_re = BETA_TAG_RE if release.get("prerelease") is True else STABLE_TAG_RE
        if tag_re.fullmatch(str(release.get("tag_name") or "")):
            candidates.append(release)
    if not candidates:
        return None
    try:
        from packaging.version import Version

        return max(candidates, key=lambda release: Version(str(release["tag_name"]).lstrip("vV")))
    except Exception:
        return None
