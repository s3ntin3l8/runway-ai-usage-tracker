"""Decide whether main has moved past the published ``:edge`` image.

The base of the comparison is the commit ``:edge`` was built from (its
``org.opencontainers.image.revision`` label), not the previous push: a cancelled
or failed run would otherwise leave its image changes unbuilt. Whatever cannot
be read counts as changed. Prints ``true`` or ``false``.

Stdlib only: CI runs this before any dependency is installed.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

EDGE_IMAGE = "ghcr.io/s3ntin3l8/runway:edge"
REVISION_LABEL = "org.opencontainers.image.revision"

# What decides the image's contents: the COPY sources in the Dockerfile.
# tests/unit/test_image_input_filters.py keeps this in step with it.
IMAGE_FILES = frozenset(
    {
        "Dockerfile",
        ".dockerignore",
        "requirements.txt",
        "scripts/audit_claude_usage.py",
        "scripts/verify_claude_cloud.py",
        "scripts/claude_cloud_structure.py",
        "scripts/claude_chat_evidence.py",
        "scripts/verify_claude_chat_fixture.py",
        "scripts/claude_cloud_list_boundary.py",
        "scripts/sidecar_pkg/source_catalog.py",
        "scripts/sidecar_pkg/source_catalog_data.py",
    }
)
IMAGE_DIRS = ("app/", "webapp/")


def is_image_input(path: str) -> bool:
    return path in IMAGE_FILES or path.startswith(IMAGE_DIRS)


def _labels(node: object) -> list[object]:
    """Every revision label in the inspect output (one per platform)."""
    if isinstance(node, dict):
        found = [node[REVISION_LABEL]] if REVISION_LABEL in node else []
        return found + [label for value in node.values() for label in _labels(value)]
    if isinstance(node, list):
        return [label for value in node for label in _labels(value)]
    return []


def published_revision(image: str = EDGE_IMAGE) -> str | None:
    """The commit ``image`` was built from, or None if that cannot be told."""
    try:
        raw = subprocess.check_output(
            ["docker", "buildx", "imagetools", "inspect", image, "--format", "{{json .Image}}"],
            text=True,
            timeout=120,
        )
        labels = set(_labels(json.loads(raw)))
    except (OSError, subprocess.SubprocessError, ValueError, TypeError) as exc:
        print(f"Cannot read {image}: {exc}", file=sys.stderr)
        return None
    revision = labels.pop() if len(labels) == 1 else None
    # The value comes from the registry and goes to git: a full commit id only.
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision):
        print(f"{image} has no single usable revision label", file=sys.stderr)
        return None
    return revision


def image_changed(base: str | None, repo: Path | None = None) -> bool:
    """Whether any image input differs between ``base`` and HEAD."""
    if base is None:
        return True
    try:
        # --no-renames: a file moved out of app/ has to list its old path too.
        # -z: without it git quotes non-ASCII paths, which then match nothing.
        diff = subprocess.check_output(
            ["git", "diff", "--no-renames", "--name-only", "-z", base, "HEAD", "--"],
            cwd=repo,
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"Cannot compare {base} with HEAD: {exc}", file=sys.stderr)
        return True
    paths = diff.decode("utf-8", "surrogateescape").split("\0")
    changed = [path for path in paths if is_image_input(path)]
    print(f"Image inputs changed since {base}: {len(changed)}", file=sys.stderr)
    return bool(changed)


def main() -> None:
    print("true" if image_changed(published_revision()) else "false")


if __name__ == "__main__":
    main()
