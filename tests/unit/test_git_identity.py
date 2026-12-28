"""Tests for scripts/sidecar_pkg/git_identity.py — the repository name a working
directory belongs to.

The git binary is stubbed: these tests never touch a real repository, a network
or the user's own checkout.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Any

import pytest

from scripts.sidecar_pkg import git_identity


@pytest.fixture(autouse=True)
def _clear_cache():
    git_identity.clear_cache()
    yield
    git_identity.clear_cache()


class TestRepoNameFromUrl:
    def test_https_url(self):
        assert (
            git_identity.repo_name_from_url("https://github.com/owner/runway-ai-usage-tracker.git")
            == "runway-ai-usage-tracker"
        )

    def test_https_url_without_the_git_suffix(self):
        assert (
            git_identity.repo_name_from_url("https://github.com/owner/runway-ai-usage-tracker")
            == "runway-ai-usage-tracker"
        )

    def test_scp_like_url(self):
        assert (
            git_identity.repo_name_from_url("git@github.com:owner/runway-ai-usage-tracker.git")
            == "runway-ai-usage-tracker"
        )

    def test_ssh_url(self):
        assert (
            git_identity.repo_name_from_url("ssh://git@host/owner/runway-ai-usage-tracker.git")
            == "runway-ai-usage-tracker"
        )

    def test_url_with_credentials_keeps_only_the_name(self):
        name = git_identity.repo_name_from_url(
            "https://user:token@github.com/owner/repo.git"  # pragma: allowlist secret
        )
        assert name == "repo"
        assert "token" not in (name or "")
        assert "user" not in (name or "")

    def test_local_path_falls_back_to_its_folder(self):
        assert git_identity.repo_name_from_url("/home/u/runway-ai-usage-tracker") == (
            "runway-ai-usage-tracker"
        )

    def test_windows_path_falls_back_to_its_folder(self):
        assert git_identity.repo_name_from_url(r"D:\Projects\runway-ai-usage-tracker") == (
            "runway-ai-usage-tracker"
        )

    def test_trailing_slash(self):
        assert git_identity.repo_name_from_url("https://github.com/owner/repo/") == "repo"

    def test_empty_and_none(self):
        assert git_identity.repo_name_from_url(None) is None
        assert git_identity.repo_name_from_url("") is None
        assert git_identity.repo_name_from_url("   ") is None

    def test_a_name_that_is_only_dots_is_rejected(self):
        assert git_identity.repo_name_from_url("https://github.com/owner/..") is None

    def test_control_characters_are_stripped(self):
        assert git_identity.repo_name_from_url("https://github.com/owner/re\npo") == "repo"

    def test_an_overlong_name_is_capped(self):
        name = git_identity.repo_name_from_url(f"https://github.com/owner/{'x' * 500}")
        assert name is not None
        assert len(name) == 128

    @pytest.mark.parametrize(
        "url",
        [
            "https://user:s3cr3t@host/",  # pragma: allowlist secret
            "https://user:s3cr3t@host",  # pragma: allowlist secret
            "https://user:s3/cr3t@host/",  # pragma: allowlist secret
            "https://user:s3#cr3t@host/repo",  # pragma: allowlist secret
            "hg::https://user:s3cr3t@host",  # pragma: allowlist secret
            "https://host:8080",
            "https://host/?private_token=s3cr3t",
            "my_scheme://user:s3cr3t@host/",  # pragma: allowlist secret
            "git@host:?private_token=s3cr3t",
        ],
    )
    def test_a_url_without_a_usable_path_names_nothing(self, url):
        assert git_identity.repo_name_from_url(url) is None

    @pytest.mark.parametrize("url", ["https://[host/owner/repo", "https://host]/owner/repo"])
    def test_a_malformed_url_names_nothing(self, url):
        assert git_identity.repo_name_from_url(url) is None

    @pytest.mark.parametrize(
        "url",
        [
            "https://host/owner/repo.git?private_token=s3cr3t",
            "https://host/owner/repo?private_token=s3/cr3t",
            "https://host/owner/repo.git#s3cr3t",
            "hg::https://host/owner/repo?private_token=s3cr3t",
            "file:///srv/git/repo.git",
            r"file://C:\Projects\repo",
            "my_scheme://user:s3cr3t@host/owner/repo",  # pragma: allowlist secret
            "git@host:owner/repo.git?private_token=s3cr3t",
            "git@host:repo.git#s3/cr3t",
            "host:owner/repo?private_token=s3cr3t",
        ],
    )
    def test_only_the_path_of_a_url_names_the_repository(self, url):
        assert git_identity.repo_name_from_url(url) == "repo"

    @pytest.mark.parametrize("path", ["/home/u/C#", "D:/Projects/C#"])
    def test_a_folder_name_keeps_its_hash(self, path):
        assert git_identity.repo_name_from_url(path) == "C#"


class TestResolveRepoName:
    def _stub(self, monkeypatch, *, top="/home/u/repo", remote="https://github.com/o/repo.git"):
        calls: list[list[str]] = []

        def fake_run(cmd, **kwargs):  # noqa: ANN001
            calls.append(list(cmd))
            if "rev-parse" in cmd:
                return subprocess.CompletedProcess(cmd, 0, stdout=top + "\n", stderr="")
            if "config" in cmd:
                if remote is None:
                    return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")
                return subprocess.CompletedProcess(cmd, 0, stdout=remote + "\n", stderr="")
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")

        monkeypatch.setattr(git_identity.shutil, "which", lambda name: "/usr/bin/git")
        monkeypatch.setattr(git_identity.subprocess, "run", fake_run)
        monkeypatch.setattr(git_identity.os.path, "isdir", lambda path: True)
        return calls

    def test_the_remote_names_the_repository(self, monkeypatch):
        self._stub(monkeypatch)
        assert git_identity.resolve_repo_name("/home/u/repo") == "repo"

    def test_a_repository_without_a_remote_uses_the_root_name(self, monkeypatch):
        self._stub(monkeypatch, remote=None)
        assert git_identity.resolve_repo_name("/home/u/repo") == "repo"

    def test_a_directory_outside_a_repository_resolves_to_nothing(self, monkeypatch):
        def fake_run(cmd, **kwargs):  # noqa: ANN001
            return subprocess.CompletedProcess(cmd, 128, stdout="", stderr="not a repository")

        monkeypatch.setattr(git_identity.shutil, "which", lambda name: "/usr/bin/git")
        monkeypatch.setattr(git_identity.subprocess, "run", fake_run)
        assert git_identity.resolve_repo_name("/tmp") is None

    def test_a_missing_git_resolves_to_nothing(self, monkeypatch):
        monkeypatch.setattr(git_identity.shutil, "which", lambda name: None)
        assert git_identity.resolve_repo_name("/home/u/repo") is None

    def test_a_missing_directory_resolves_to_nothing(self, monkeypatch):
        self._stub(monkeypatch)
        monkeypatch.setattr(git_identity.os.path, "isdir", lambda path: False)
        assert git_identity.resolve_repo_name("/home/u/repo") is None

    def test_the_result_is_cached(self, monkeypatch):
        calls = self._stub(monkeypatch)
        git_identity.resolve_repo_name("/home/u/repo")
        git_identity.resolve_repo_name("/home/u/repo")
        assert len([c for c in calls if "rev-parse" in c]) == 1

    def test_none_and_empty_resolve_to_nothing(self):
        assert git_identity.resolve_repo_name(None) is None
        assert git_identity.resolve_repo_name("") is None


class TestAnnotateProjectRefs:
    def test_events_get_the_repository_name(self, monkeypatch):
        monkeypatch.setattr(git_identity, "resolve_repo_name", lambda cwd: "repo")
        events: list[dict[str, Any]] = [
            {"cwd": "/home/u/repo"},
            {"cwd": "/home/u/other"},
        ]

        resolved = git_identity.annotate_project_refs(events)

        assert resolved == 2
        assert all(event["project_ref"] == "repo" for event in events)

    def test_an_event_without_a_working_directory_is_left_alone(self, monkeypatch):
        monkeypatch.setattr(git_identity, "resolve_repo_name", lambda cwd: "repo")
        events: list[dict[str, Any]] = [{"cwd": None}, {}]

        assert git_identity.annotate_project_refs(events) == 0
        assert all("project_ref" not in event for event in events)

    def test_an_event_outside_a_repository_keeps_its_own_label(self, monkeypatch):
        monkeypatch.setattr(git_identity, "resolve_repo_name", lambda cwd: None)
        events: list[dict[str, Any]] = [{"cwd": "/tmp"}]

        assert git_identity.annotate_project_refs(events) == 0
        assert "project_ref" not in events[0]

    @pytest.mark.parametrize(
        ("remote", "expected"),
        [
            # No path: the folder's name stands in.
            ("https://user:s3cr3t@host/", "checkout"),  # pragma: allowlist secret
            ("https://host/owner/repo.git?private_token=s3cr3t", "repo"),
        ],
    )
    def test_credentials_and_query_never_reach_the_event(self, monkeypatch, remote, expected):
        monkeypatch.setattr(git_identity.shutil, "which", lambda name: "/usr/bin/git")
        monkeypatch.setattr(git_identity.os.path, "isdir", lambda path: True)
        monkeypatch.setattr(
            git_identity,
            "_git",
            lambda args, cwd: "/home/u/checkout" if "rev-parse" in args else remote,
        )
        events = [{"cwd": "/home/u/checkout"}]

        assert git_identity.annotate_project_refs(events) == 1
        assert events[0]["project_ref"] == expected


def _git_available() -> bool:
    return git_identity.shutil.which("git") is not None


def _make_repo(path, remote="https://example.invalid/owner/fake-repo.git"):
    path.mkdir(parents=True)
    env = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
    import os

    full_env = {**os.environ, **env}
    subprocess.run(["git", "init", "-q", str(path)], check=True, env=full_env)
    subprocess.run(
        ["git", "-C", str(path), "remote", "add", "origin", remote], check=True, env=full_env
    )


class TestPersistentCache:
    """The directory -> repository cache survives restarts and deleted directories."""

    def _fake_resolve(self, monkeypatch, answers: dict[str, str | None]):
        calls: list[str] = []

        def fake(cwd: str) -> str | None:
            calls.append(cwd)
            return answers.get(cwd)

        monkeypatch.setattr(git_identity, "_resolve", fake)
        return calls

    def _restart(self, path):
        git_identity.clear_cache()  # what a new process starts from
        git_identity.configure(path)

    def test_a_resolution_survives_a_restart(self, monkeypatch, tmp_path):
        state = tmp_path / "git-identity.json"
        git_identity.configure(state)
        self._fake_resolve(monkeypatch, {"/fake/a": "repo-a"})
        events: list[dict[str, Any]] = [{"cwd": "/fake/a"}]
        git_identity.annotate_project_refs(events)
        assert state.exists()

        self._restart(state)
        self._fake_resolve(monkeypatch, {})  # the directory is gone now
        later: list[dict[str, Any]] = [{"cwd": "/fake/a"}]
        git_identity.annotate_project_refs(later)

        assert later[0]["project_ref"] == "repo-a"

    def test_a_live_answer_replaces_the_persisted_one(self, monkeypatch, tmp_path):
        state = tmp_path / "git-identity.json"
        git_identity.configure(state)
        self._fake_resolve(monkeypatch, {"/fake/a": "old-name"})
        git_identity.resolve_repo_name("/fake/a")
        git_identity.save()

        self._restart(state)
        self._fake_resolve(monkeypatch, {"/fake/a": "new-name"})
        assert git_identity.resolve_repo_name("/fake/a") == "new-name"

    def test_none_results_are_not_persisted(self, monkeypatch, tmp_path):
        state = tmp_path / "git-identity.json"
        git_identity.configure(state)
        self._fake_resolve(monkeypatch, {"/fake/a": "repo-a", "/fake/none": None})
        git_identity.annotate_project_refs([{"cwd": "/fake/a"}, {"cwd": "/fake/none"}])

        import json

        entries = json.loads(state.read_text())["entries"]
        assert entries == {"/fake/a": "repo-a"}

    def test_a_none_stays_cached_in_memory_only(self, monkeypatch, tmp_path):
        git_identity.configure(tmp_path / "git-identity.json")
        calls = self._fake_resolve(monkeypatch, {})
        git_identity.resolve_repo_name("/fake/none")
        git_identity.resolve_repo_name("/fake/none")
        assert calls == ["/fake/none"]

    def test_a_missing_file_is_an_empty_cache(self, tmp_path):
        git_identity.configure(tmp_path / "absent" / "git-identity.json")
        assert git_identity._persisted == {}

    @pytest.mark.parametrize(
        "content",
        ["not json", "[]", '{"entries": []}', '{"entries": {"/x": 5, "": "y", "/ok": "fine"}}'],
    )
    def test_a_corrupt_file_is_tolerated(self, tmp_path, content):
        state = tmp_path / "git-identity.json"
        state.write_text(content)
        state.chmod(0o600)
        git_identity.configure(state)
        expected = {"/ok"} if "/ok" in content else set()
        assert set(git_identity._persisted) == expected

    def test_the_file_stays_bounded(self, monkeypatch, tmp_path):
        monkeypatch.setattr(git_identity, "_PERSIST_LIMIT", 3)
        state = tmp_path / "git-identity.json"
        git_identity.configure(state)
        self._fake_resolve(monkeypatch, {f"/fake/{i}": f"repo-{i}" for i in range(10)})
        git_identity.annotate_project_refs([{"cwd": f"/fake/{i}"} for i in range(10)])

        import json

        entries = json.loads(state.read_text())["entries"]
        assert list(entries) == ["/fake/7", "/fake/8", "/fake/9"]

    def test_a_recently_seen_directory_is_evicted_last(self, monkeypatch, tmp_path):
        monkeypatch.setattr(git_identity, "_PERSIST_LIMIT", 3)
        state = tmp_path / "git-identity.json"
        git_identity.configure(state)
        answers = {f"/fake/{c}": f"repo-{c}" for c in "abcd"}
        self._fake_resolve(monkeypatch, answers)
        for c in "abc":
            git_identity.resolve_repo_name(f"/fake/{c}")
        git_identity.save()

        self._restart(state)  # a new process sees /a again, with an unchanged name
        self._fake_resolve(monkeypatch, answers)
        git_identity.resolve_repo_name("/fake/a")
        git_identity.resolve_repo_name("/fake/d")

        assert list(git_identity._persisted) == ["/fake/c", "/fake/a", "/fake/d"]

    @pytest.mark.skipif(git_identity.os.name == "nt", reason="POSIX permissions")
    def test_a_file_others_can_write_is_not_trusted(self, tmp_path):
        import json

        state = tmp_path / "git-identity.json"
        state.write_text(json.dumps({"entries": {"/fake/a": "repo-a"}}))
        state.chmod(0o666)
        git_identity.configure(state)
        assert git_identity._persisted == {}
        # ...and the next save replaces it with a private file.
        git_identity.save()
        assert state.stat().st_mode & 0o077 == 0

    @pytest.mark.skipif(git_identity.os.name == "nt", reason="symlinks")
    def test_a_symlinked_file_is_not_trusted(self, tmp_path):
        import json

        target = tmp_path / "elsewhere.json"
        target.write_text(json.dumps({"entries": {"/fake/a": "repo-a"}}))
        target.chmod(0o600)
        state = tmp_path / "git-identity.json"
        state.symlink_to(target)
        git_identity.configure(state)
        assert git_identity._persisted == {}

    def test_an_oversized_file_is_trimmed_on_load(self, monkeypatch, tmp_path):
        monkeypatch.setattr(git_identity, "_PERSIST_LIMIT", 2)
        import json

        state = tmp_path / "git-identity.json"
        state.write_text(json.dumps({"entries": {f"/fake/{i}": "r" for i in range(5)}}))
        state.chmod(0o600)
        git_identity.configure(state)
        assert list(git_identity._persisted) == ["/fake/3", "/fake/4"]

    def test_an_unwritable_state_path_does_not_raise(self, monkeypatch, tmp_path):
        blocker = tmp_path / "blocker"
        blocker.write_text("a file, not a directory")
        git_identity.configure(blocker / "git-identity.json")
        self._fake_resolve(monkeypatch, {"/fake/a": "repo-a"})
        events: list[dict[str, Any]] = [{"cwd": "/fake/a"}]
        assert git_identity.annotate_project_refs(events) == 1

    def test_no_temporary_file_is_left_behind(self, monkeypatch, tmp_path):
        git_identity.configure(tmp_path / "git-identity.json")
        self._fake_resolve(monkeypatch, {"/fake/a": "repo-a"})
        git_identity.annotate_project_refs([{"cwd": "/fake/a"}])
        assert [p.name for p in tmp_path.iterdir()] == ["git-identity.json"]

    def test_an_unchanged_cache_is_not_rewritten(self, monkeypatch, tmp_path):
        state = tmp_path / "git-identity.json"
        git_identity.configure(state)
        self._fake_resolve(monkeypatch, {"/fake/a": "repo-a"})
        git_identity.annotate_project_refs([{"cwd": "/fake/a"}])
        state.unlink()
        git_identity.annotate_project_refs([{"cwd": "/fake/a"}])
        assert not state.exists()

    @pytest.mark.skipif(not _git_available(), reason="git is not installed")
    def test_a_real_checkout_keeps_its_name_after_it_is_removed(self, tmp_path):
        import shutil

        repo = tmp_path / "some-folder"
        _make_repo(repo)
        state = tmp_path / "state" / "git-identity.json"
        git_identity.configure(state)
        events: list[dict[str, Any]] = [{"cwd": str(repo)}]
        git_identity.annotate_project_refs(events)
        assert events[0]["project_ref"] == "fake-repo"

        shutil.rmtree(repo)
        self._restart(state)
        later: list[dict[str, Any]] = [{"cwd": str(repo)}]
        git_identity.annotate_project_refs(later)
        assert later[0]["project_ref"] == "fake-repo"

    @pytest.mark.skipif(not _git_available(), reason="git is not installed")
    def test_a_directory_never_resolved_stays_unresolved_once_removed(self, tmp_path):
        git_identity.configure(tmp_path / "git-identity.json")
        events: list[dict[str, Any]] = [{"cwd": str(tmp_path / "never-existed")}]
        assert git_identity.annotate_project_refs(events) == 0


@pytest.mark.skipif(not _git_available(), reason="git is not installed")
def test_a_directory_that_becomes_a_repository_is_named_on_the_next_cycle(tmp_path, monkeypatch):
    # Keep git from finding a repository above the temporary directory.
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    repo = tmp_path / "some-folder"
    repo.mkdir()
    first: list[dict[str, Any]] = [{"cwd": str(repo)}]
    assert git_identity.annotate_project_refs(first) == 0

    repo.rmdir()
    _make_repo(repo)
    second: list[dict[str, Any]] = [{"cwd": str(repo)}]
    git_identity.annotate_project_refs(second)

    assert second[0]["project_ref"] == "fake-repo"


def test_a_failed_lookup_runs_once_per_cycle(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(git_identity, "_resolve", calls.append)
    events: list[dict[str, Any]] = [{"cwd": "/fake/slow"}, {"cwd": "/fake/slow"}]

    git_identity.annotate_project_refs(events)
    assert calls == ["/fake/slow"]

    git_identity.annotate_project_refs(events)
    assert calls == ["/fake/slow", "/fake/slow"]


@pytest.mark.skipif(not _git_available(), reason="git is not installed")
def test_a_collection_cycle_annotates_events_and_persists_the_cache(tmp_path, monkeypatch):
    """The cycle wires the state file: an event from a git directory leaves the sidecar
    with its repository name, and the directory is remembered under the sidecar dir."""
    from scripts import sidecar

    repo = tmp_path / "checkout"
    _make_repo(repo)
    monkeypatch.setenv("RUNWAY_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(sidecar.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(sidecar.GenericCollector, "collect_provider", lambda *a, **kw: ([], []))
    monkeypatch.setattr(sidecar, "_post_credential_manifest", lambda **kw: None)
    monkeypatch.setattr(sidecar, "custom_login_dirs", lambda *a: [])

    def fake_extract(**kw):  # noqa: ANN003
        kw["out_events"].append(
            {"event_id": "e1", "provider_id": "anthropic", "cwd": str(repo), "account_source": "x"}
        )
        return 0

    monkeypatch.setattr(sidecar, "_extract_events_for_provider", fake_extract)

    result = sidecar.run_collection({"providers": ["anthropic"]}, ["anthropic"])

    assert [e.get("project_ref") for e in result.events] == ["fake-repo"]
    assert (tmp_path / "config" / "sidecar" / "git-identity.json").exists()


class TestCanonicalPathCase:
    """Windows working directories are sent in their on-disk casing.

    CI runs on Linux, so the platform and the filesystem resolver are mocked.
    """

    @staticmethod
    def _windows(monkeypatch, resolver):
        calls: list[str] = []

        def fake(path: str) -> str | None:
            calls.append(path)
            return resolver(path)

        monkeypatch.setattr(git_identity.sys, "platform", "win32")
        monkeypatch.setattr(git_identity, "_on_disk_path", fake)
        monkeypatch.setattr(git_identity, "resolve_repo_name", lambda cwd: None)
        return calls

    def test_a_differently_cased_directory_takes_its_on_disk_casing(self, monkeypatch):
        self._windows(monkeypatch, lambda path: "\\\\?\\D:\\Projects\\Repo")
        events: list[dict[str, Any]] = [{"cwd": "d:\\projects\\repo"}]

        git_identity.annotate_project_refs(events)

        assert events[0]["cwd"] == "D:\\Projects\\Repo"

    def test_the_repository_lookup_sees_the_canonical_path(self, monkeypatch):
        self._windows(monkeypatch, lambda path: "D:\\Projects\\Repo")
        seen: list[str] = []
        monkeypatch.setattr(
            git_identity, "resolve_repo_name", lambda cwd: seen.append(cwd) or "Repo"
        )
        events: list[dict[str, Any]] = [{"cwd": "D:\\projects\\repo"}]

        git_identity.annotate_project_refs(events)

        assert seen == ["D:\\Projects\\Repo"]
        assert events[0]["project_ref"] == "Repo"

    def test_a_junction_to_another_location_keeps_the_original(self, monkeypatch):
        self._windows(monkeypatch, lambda path: "E:\\Elsewhere\\Repo")
        events: list[dict[str, Any]] = [{"cwd": "D:\\projects\\repo"}]

        git_identity.annotate_project_refs(events)

        assert events[0]["cwd"] == "D:\\projects\\repo"

    def test_a_missing_directory_keeps_the_original(self, monkeypatch):
        self._windows(monkeypatch, lambda path: None)
        events: list[dict[str, Any]] = [{"cwd": "D:\\projects\\gone"}]

        git_identity.annotate_project_refs(events)

        assert events[0]["cwd"] == "D:\\projects\\gone"

    def test_a_failing_resolver_keeps_the_original(self, monkeypatch):
        def boom(path: str) -> str:
            raise OSError("access denied")

        self._windows(monkeypatch, boom)
        events: list[dict[str, Any]] = [{"cwd": "D:\\projects\\repo"}]

        git_identity.annotate_project_refs(events)

        assert events[0]["cwd"] == "D:\\projects\\repo"

    def test_a_relative_path_is_not_resolved(self, monkeypatch):
        calls = self._windows(monkeypatch, lambda path: "C:\\Work\\Repo")
        events: list[dict[str, Any]] = [{"cwd": "repo"}]

        git_identity.annotate_project_refs(events)

        assert events[0]["cwd"] == "repo"
        assert calls == []

    def test_a_unc_path_loses_only_the_extended_prefix(self, monkeypatch):
        self._windows(monkeypatch, lambda path: "\\\\?\\UNC\\server\\Share\\Repo")
        events: list[dict[str, Any]] = [{"cwd": "\\\\server\\share\\repo"}]

        git_identity.annotate_project_refs(events)

        assert events[0]["cwd"] == "\\\\server\\Share\\Repo"

    def test_posix_hosts_are_never_touched(self, monkeypatch):
        calls: list[str] = []
        monkeypatch.setattr(git_identity.sys, "platform", "linux")
        monkeypatch.setattr(
            git_identity, "_on_disk_path", lambda path: calls.append(path) or "/home/u/Repo"
        )
        monkeypatch.setattr(git_identity, "resolve_repo_name", lambda cwd: None)
        events: list[dict[str, Any]] = [{"cwd": "/home/u/repo"}]

        git_identity.annotate_project_refs(events)

        assert events[0]["cwd"] == "/home/u/repo"
        assert calls == []

    def test_each_input_is_resolved_once(self, monkeypatch):
        calls = self._windows(monkeypatch, lambda path: "D:\\Projects\\Repo")
        events: list[dict[str, Any]] = [{"cwd": "D:\\projects\\repo"} for _ in range(3)]

        git_identity.annotate_project_refs(events)
        git_identity.annotate_project_refs([{"cwd": "D:\\projects\\repo"}])

        assert calls == ["D:\\projects\\repo"]
        assert all(event["cwd"] == "D:\\Projects\\Repo" for event in events)

    def test_an_unresolved_directory_is_retried_next_cycle(self, monkeypatch):
        answers = iter([None, "D:\\Projects\\Repo"])
        calls = self._windows(monkeypatch, lambda path: next(answers))

        first: list[dict[str, Any]] = [{"cwd": "D:\\projects\\repo"}]
        git_identity.annotate_project_refs(first)
        second: list[dict[str, Any]] = [{"cwd": "D:\\projects\\repo"}]
        git_identity.annotate_project_refs(second)

        assert first[0]["cwd"] == "D:\\projects\\repo"
        assert second[0]["cwd"] == "D:\\Projects\\Repo"
        assert len(calls) == 2

    def test_a_trailing_separator_still_takes_the_on_disk_casing(self, monkeypatch):
        self._windows(monkeypatch, lambda path: "D:\\Projects\\Repo")
        events: list[dict[str, Any]] = [{"cwd": "d:\\projects\\repo\\"}]

        git_identity.annotate_project_refs(events)

        assert events[0]["cwd"] == "D:\\Projects\\Repo"

    def test_a_drive_root_keeps_its_separator(self, monkeypatch):
        self._windows(monkeypatch, lambda path: "\\\\?\\D:\\")
        events: list[dict[str, Any]] = [{"cwd": "d:\\"}]

        git_identity.annotate_project_refs(events)

        assert events[0]["cwd"] == "D:\\"

    def test_the_real_resolver_skips_a_missing_directory(self, tmp_path):
        assert git_identity._on_disk_path(str(tmp_path / "missing")) is None
        assert git_identity._on_disk_path(str(tmp_path)) == str(tmp_path.resolve())


@pytest.mark.windows
@pytest.mark.skipif(sys.platform != "win32", reason="needs a real Windows filesystem")
class TestCanonicalPathCaseOnWindows:
    """The real resolver, on a real NTFS directory."""

    def test_a_lower_cased_spelling_takes_the_on_disk_casing(self, tmp_path):
        # realpath first: the temp directory itself may be an 8.3 short path.
        base = os.path.realpath(tmp_path)
        on_disk = os.path.join(base, "Mixed", "CaseRepo")
        os.makedirs(on_disk)

        assert git_identity.canonical_path_case(on_disk.lower()) == on_disk

    def test_a_junction_keeps_its_own_spelling(self, tmp_path):
        import _winapi  # type: ignore[import-not-found]  # Windows only

        base = os.path.realpath(tmp_path)
        target = os.path.join(base, "Target")
        os.makedirs(target)
        junction = os.path.join(base, "Junction")
        _winapi.CreateJunction(target, junction)

        assert git_identity.canonical_path_case(junction.lower()) == junction.lower()
