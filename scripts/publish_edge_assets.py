"""Make the rolling ``edge`` prerelease carry exactly the files a run built.

Replacing a release asset is a delete followed by an upload, and GitHub sometimes
fails or never answers one of them. Giving up there leaves the release mixed: a
file missing, or a signature from an older build beside a new file. So each round
compares the release with the local files by SHA-256 and uploads only what
differs, until nothing does. The comparison, not the upload's exit code, decides
whether the publish succeeded.

Files on the release that this run did not build are left alone: a platform whose
build failed keeps its previous assets.

Usage: python -m scripts.publish_edge_assets <dist-dir> <commit-sha>
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

TAG = "edge"
TITLE = "Edge (rolling)"
ROUNDS = 5
UPLOAD_TIMEOUT = 600
#: Sidecars poll this file to learn of a new build, so it goes up after the
#: payloads and signatures it announces.
ANNOUNCEMENT = ".build.json"


def _gh(*args: str) -> str:
    result = subprocess.run(
        ["gh", *args],
        capture_output=True,
        text=True,
        timeout=UPLOAD_TIMEOUT,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:3])}: {result.stderr.strip()}")
    return result.stdout


def published(repo: str) -> dict[str, str | None]:
    """Name to digest of every asset GitHub finished storing."""
    try:
        release = json.loads(_gh("api", f"repos/{repo}/releases/tags/{TAG}"))["id"]
    except RuntimeError as exc:
        if "HTTP 404" not in str(exc):
            raise
        # Deleted by hand, or a fork's first build. The workflow pushed the tag already.
        _gh(
            "release",
            "create",
            TAG,
            "-R",
            repo,
            "--verify-tag",
            "--prerelease",
            "--title",
            TITLE,
            "--notes",
            "",
        )
        return {}
    lines = _gh(
        "api",
        "--paginate",
        f"repos/{repo}/releases/{release}/assets?per_page=100",
        "--jq",
        ".[] | {name, state, digest}",
    ).splitlines()
    assets = [json.loads(line) for line in lines if line.strip()]
    return {a["name"]: a["digest"] for a in assets if a["state"] == "uploaded"}


def differing(files: dict[Path, str], remote: dict[str, str | None]) -> list[Path]:
    """The local files the release lacks or carries with other content."""
    return [path for path, digest in files.items() if remote.get(path.name) != digest]


def publish(files: dict[Path, str], repo: str) -> list[Path]:
    """Upload until the release matches *files*; return what still differs."""
    pending = list(files)
    for attempt in range(ROUNDS):
        if attempt:
            time.sleep(5 * 2 ** (attempt - 1))
        try:
            pending = differing(files, published(repo))
            if not pending:
                return []
            announcements = [p for p in pending if p.name.endswith(ANNOUNCEMENT)]
            content = [p for p in pending if p not in announcements]
            for batch in (content, announcements):
                if batch:
                    print(f"Uploading {', '.join(p.name for p in batch)}", flush=True)
                    _gh("release", "upload", TAG, "--clobber", "-R", repo, *map(str, batch))
            pending = differing(files, published(repo))
            if not pending:
                return []
            reason = f"{len(pending)} file(s) still differ"
        except (RuntimeError, subprocess.TimeoutExpired) as exc:
            reason = str(exc)
        print(f"::warning::Edge publish round {attempt + 1} of {ROUNDS}: {reason}", flush=True)
    return pending


def describe(repo: str, sha: str) -> None:
    """Name the built commit on the release page. Cosmetic, so it never fails the publish."""
    notes = f"Rolling sidecar build from {sha}. Not a stable release."
    reason = ""
    for attempt in range(3):
        if attempt:
            time.sleep(5)
        try:
            _gh(
                "release",
                "edit",
                TAG,
                "-R",
                repo,
                "--prerelease",
                "--title",
                TITLE,
                "--notes",
                notes,
            )
            return
        except (RuntimeError, subprocess.TimeoutExpired) as exc:
            reason = str(exc)
    print(f"::warning::All files are published, but the description is outdated: {reason}")


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: publish_edge_assets <dist-dir> <commit-sha>", file=sys.stderr)
        return 2
    dist, sha = Path(argv[0]), argv[1]
    files = {
        path: f"sha256:{hashlib.sha256(path.read_bytes()).hexdigest()}"
        for path in sorted(dist.iterdir())
        if path.is_file()
    }
    if not files:
        print(f"::error::No files to publish in {dist}.")
        return 1
    repo = os.environ["GITHUB_REPOSITORY"]
    pending = publish(files, repo)
    if pending:
        names = ", ".join(p.name for p in pending)
        print(f"::error::The edge release does not match this build: {names}")
        return 1
    describe(repo, sha)
    print(f"The edge release carries all {len(files)} files of this build.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
