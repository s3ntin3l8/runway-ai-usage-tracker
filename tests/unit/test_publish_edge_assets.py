"""The edge publish repeats until the release matches the build."""

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from scripts import publish_edge_assets as edge

PAYLOAD = "Runway-Sidecar-Linux-edge.tar.gz"
NAMES = (PAYLOAD, f"{PAYLOAD}.sigstore.json", f"{PAYLOAD}.build.json", "SHA256SUMS.txt")


def _digest(data: bytes) -> str:
    return f"sha256:{hashlib.sha256(data).hexdigest()}"


class FakeGitHub:
    """A release whose uploads replace assets, minus the failures a test sets up."""

    def __init__(self) -> None:
        self.assets: dict[str, dict] = {}
        self.uploads: list[list[str]] = []
        self.edits: list[list[str]] = []
        #: One entry per upload call: names whose old asset is deleted, then the call fails.
        self.lose: list[set[str]] = []
        self.failing_reads = 0
        self.failing_edits = 0
        self.timeouts = 0
        self.exists = True
        self.created: list[list[str]] = []

    def put(self, name: str, data: bytes, state: str = "uploaded") -> None:
        self.assets[name] = {"name": name, "state": state, "digest": _digest(data)}

    def run(self, command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        args = command[1:]
        if args[0] == "api":
            if self.failing_reads:
                self.failing_reads -= 1
                return subprocess.CompletedProcess(command, 1, "", "HTTP 502")
            if args[1].endswith("/releases/tags/edge"):
                if not self.exists:
                    return subprocess.CompletedProcess(command, 1, "", "gh: Not Found (HTTP 404)")
                return subprocess.CompletedProcess(command, 0, '{"id": 7}', "")
            out = "\n".join(json.dumps(a) for a in self.assets.values())
            return subprocess.CompletedProcess(command, 0, out, "")
        if args[1] == "create":
            self.exists = True
            self.created.append(args)
            return subprocess.CompletedProcess(command, 0, "", "")
        if args[1] == "edit":
            if self.failing_edits:
                self.failing_edits -= 1
                return subprocess.CompletedProcess(command, 1, "", "HTTP 502")
            self.edits.append(args)
            return subprocess.CompletedProcess(command, 0, "", "")
        if self.timeouts:
            self.timeouts -= 1
            raise subprocess.TimeoutExpired(command, 600)
        paths = [Path(a) for a in args[args.index("-R") + 2 :]]
        self.uploads.append([p.name for p in paths])
        lost = self.lose.pop(0) if self.lose else set()
        for path in paths:
            if path.name in lost:
                self.assets.pop(path.name, None)
            else:
                self.put(path.name, path.read_bytes())
        return subprocess.CompletedProcess(command, int(bool(lost)), "", "HTTP 502")


@pytest.fixture
def github(monkeypatch):
    fake = FakeGitHub()
    monkeypatch.setattr(edge.subprocess, "run", fake.run)
    monkeypatch.setattr(edge.time, "sleep", lambda _: None)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    return fake


@pytest.fixture
def dist(tmp_path):
    for name in NAMES:
        (tmp_path / name).write_bytes(f"new {name}".encode())
    return tmp_path


def _matches(github: FakeGitHub, dist: Path) -> bool:
    return all(
        github.assets.get(p.name, {}).get("digest") == _digest(p.read_bytes())
        for p in dist.iterdir()
    )


def test_replaces_old_files_and_announces_the_build_last(github, dist):
    for name in NAMES:
        github.put(name, b"old")
    assert edge.main([str(dist), "abc"]) == 0
    assert _matches(github, dist)
    assert github.uploads[-1] == [f"{PAYLOAD}.build.json"]
    assert len(github.uploads) == 2
    assert "Rolling sidecar build from abc. Not a stable release." in github.edits[0]
    assert "--prerelease" in github.edits[0]


def test_a_lost_replacement_is_uploaded_again(github, dist):
    """What broke 3.5.0's edge build: one asset deleted, its upload never made."""
    for name in NAMES:
        github.put(name, b"old")
    github.lose = [{f"{PAYLOAD}.sigstore.json"}]
    assert edge.main([str(dist), "abc"]) == 0
    assert _matches(github, dist)
    # The files that did arrive are not replaced a second time.
    assert github.uploads[1] == [f"{PAYLOAD}.sigstore.json"]


def test_a_failed_read_is_retried(github, dist):
    github.failing_reads = 2
    assert edge.main([str(dist), "abc"]) == 0
    assert _matches(github, dist)


def test_an_upload_that_hangs_is_retried(github, dist):
    github.timeouts = 1
    assert edge.main([str(dist), "abc"]) == 0
    assert _matches(github, dist)


def test_recreates_a_deleted_release(github, dist):
    github.exists = False
    assert edge.main([str(dist), "abc"]) == 0
    assert _matches(github, dist)
    assert len(github.created) == 1
    assert "--prerelease" in github.created[0]


@pytest.mark.parametrize(("failures", "edits"), [(1, 1), (3, 0)])
def test_a_failed_description_does_not_fail_the_publish(github, dist, capsys, failures, edits):
    github.failing_edits = failures
    assert edge.main([str(dist), "abc"]) == 0
    assert len(github.edits) == edits
    assert ("description is outdated" in capsys.readouterr().out) == (edits == 0)


def test_a_half_stored_asset_counts_as_missing(github, dist):
    for path in dist.iterdir():
        github.put(path.name, path.read_bytes())
    github.put("SHA256SUMS.txt", b"new SHA256SUMS.txt", state="starter")
    assert edge.main([str(dist), "abc"]) == 0
    assert github.uploads == [["SHA256SUMS.txt"]]


def test_fails_and_names_the_file_when_it_never_arrives(github, dist, capsys):
    github.lose = [{"SHA256SUMS.txt"}] * edge.ROUNDS
    assert edge.main([str(dist), "abc"]) == 1
    error = next(x for x in capsys.readouterr().out.splitlines() if x.startswith("::error::"))
    assert "SHA256SUMS.txt" in error
    assert not github.edits


def test_leaves_the_assets_of_a_platform_that_did_not_build(github, dist):
    github.put("Runway-Sidecar-macOS-edge.zip", b"old")
    assert edge.main([str(dist), "abc"]) == 0
    assert github.assets["Runway-Sidecar-macOS-edge.zip"]["digest"] == _digest(b"old")


def test_refuses_an_empty_directory(github, tmp_path):
    assert edge.main([str(tmp_path), "abc"]) == 1
    assert not github.uploads


def test_usage(github):
    assert edge.main([]) == 2
