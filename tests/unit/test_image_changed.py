"""The ``:edge`` rebuild decision compares HEAD with the published image's commit."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from scripts import image_changed as detector

SHA = "0123456789abcdef0123456789abcdef01234567"  # pragma: allowlist secret


@pytest.fixture
def repo(tmp_path, monkeypatch):
    # A git hook exports GIT_DIR and friends, which would aim these commands at
    # the real repository.
    for name in [n for n in os.environ if n.startswith("GIT_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    _git(tmp_path, "init", "-q")
    return tmp_path


def _git(repo: Path, *args: str) -> str:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    return subprocess.check_output(["git", *identity, *args], cwd=repo, text=True).strip()


def _commit(repo: Path, path: str, text: str = "x") -> str:
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", path)
    return _git(repo, "rev-parse", "HEAD")


def test_earlier_image_change_still_counts_after_a_docs_commit(repo):
    published = _commit(repo, "README.md")
    _commit(repo, "app/main.py")
    _commit(repo, "docs/guide.md")
    assert detector.image_changed(published, repo)


def test_only_docs_since_the_published_commit(repo):
    published = _commit(repo, "app/main.py")
    _commit(repo, "docs/guide.md")
    assert not detector.image_changed(published, repo)


@pytest.mark.parametrize("base", [None, SHA])
def test_unknown_base_counts_as_changed(repo, base):
    _commit(repo, "docs/guide.md")
    assert detector.image_changed(base, repo)


def test_file_moved_out_of_the_image_counts(repo):
    published = _commit(repo, "app/helper.py", "print('a long enough body')\n" * 5)
    (repo / "docs").mkdir()
    _git(repo, "mv", "app/helper.py", "docs/helper.py")
    _git(repo, "commit", "-q", "-m", "move")
    assert detector.image_changed(published, repo)


def test_non_ascii_image_path_counts(repo):
    published = _commit(repo, "README.md")
    _commit(repo, "webapp/src/über.ts")
    assert detector.image_changed(published, repo)


def _inspect_returns(monkeypatch, output):
    monkeypatch.setattr(detector.subprocess, "check_output", lambda *a, **k: output)


def _image(*revisions: str) -> str:
    return json.dumps(
        {
            f"linux/{i}": {"config": {"Labels": {detector.REVISION_LABEL: revision}}}
            for i, revision in enumerate(revisions)
        }
    )


def test_revision_read_from_a_multi_arch_image(monkeypatch):
    _inspect_returns(monkeypatch, _image(SHA, SHA))
    assert detector.published_revision() == SHA


@pytest.mark.parametrize(
    "output",
    [
        "not json",
        "{}",
        _image(SHA, "f" * 40),
        _image("--output=/tmp/x"),
        _image("$(id)"),
        _image(SHA + "\n"),
        _image(SHA[:12]),
    ],
    ids=["not-json", "no-label", "differing", "option", "shell", "newline", "short"],
)
def test_unusable_label_is_unknown(monkeypatch, output):
    _inspect_returns(monkeypatch, output)
    assert detector.published_revision() is None


def test_unreadable_registry_is_unknown(monkeypatch):
    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, args[0])

    monkeypatch.setattr(detector.subprocess, "check_output", fail)
    assert detector.published_revision() is None
