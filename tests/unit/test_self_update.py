"""Unit tests for the sidecar self-update apply layer (scripts/sidecar_pkg/self_update.py).

Mostly the *pure* parts are tested here: asset-name resolution, checksum
verify, release-asset URL lookup, target detection, and the frozen/single-flight
guards. The OS-mutating ``apply_update`` swaps the running binary and is
otherwise verified manually per platform during release QA — except for the
macOS .app exec-bit swap below, which gets a targeted test because a
regression there bricks the launch entirely (see the "can't be opened"
incident this guards against) rather than merely failing an update.
"""

import errno
import hashlib
import io
import json
import os
import pathlib
import shutil
import stat
import sys
import tarfile
import time
import zipfile
from types import SimpleNamespace

import pytest

from scripts.sidecar_pkg import self_update, update_check
from scripts.sidecar_pkg.self_update import (
    SelfUpdateError,
    SelfUpdateUnsupportedError,
    _extract,
    apply_update,
    find_asset_urls,
    resolve_asset_name,
    verify_sha256,
)


@pytest.fixture(autouse=True)
def _no_real_systemd_probe(monkeypatch):
    """The dev box running the tests is itself under systemd: never let a relaunch test probe it."""
    monkeypatch.delenv("INVOCATION_ID", raising=False)


# ---------------------------------------------------------------------------
# resolve_asset_name
# ---------------------------------------------------------------------------


class TestResolveAssetName:
    def test_macos_stable(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "darwin")
        assert resolve_asset_name("tray", "stable", "1.2.0") == "Runway-Sidecar-macOS-v1.2.0.zip"

    def test_windows_stable(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "win32")
        assert resolve_asset_name("tray", "stable", "v1.2.0") == "Runway-Sidecar-Windows-v1.2.0.zip"

    def test_linux_tray_stable(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "linux")
        assert resolve_asset_name("tray", "stable", "1.2.0") == "Runway-Sidecar-Linux-v1.2.0.tar.gz"

    def test_linux_cli_stable(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "linux")
        assert (
            resolve_asset_name("cli", "stable", "1.2.0") == "Runway-Sidecar-Linux-CLI-v1.2.0.tar.gz"
        )

    def test_linux_tray_edge(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "linux")
        assert resolve_asset_name("tray", "edge", None) == "Runway-Sidecar-Linux-edge.tar.gz"

    def test_linux_cli_edge(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "linux")
        assert resolve_asset_name("cli", "edge", None) == "Runway-Sidecar-Linux-CLI-edge.tar.gz"

    def test_macos_edge(self, monkeypatch):
        # Edge now publishes a macOS asset (full platform parity).
        monkeypatch.setattr(sys, "platform", "darwin")
        assert resolve_asset_name("tray", "edge", None) == "Runway-Sidecar-macOS-edge.zip"

    def test_windows_edge(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "win32")
        assert resolve_asset_name("tray", "edge", None) == "Runway-Sidecar-Windows-edge.zip"

    def test_beta_uses_its_versioned_release_asset_name(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "darwin")
        assert resolve_asset_name("tray", "beta", "v3.0.0-beta.1") == (
            "Runway-Sidecar-macOS-v3.0.0-beta.1.zip"
        )

    def test_unknown_platform_edge_unsupported(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "freebsd")
        with pytest.raises(SelfUpdateUnsupportedError):
            resolve_asset_name("tray", "edge", None)

    def test_stable_missing_version(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "linux")
        with pytest.raises(SelfUpdateError):
            resolve_asset_name("cli", "stable", "")

    def test_stable_name_matches_published_tag_form(self, monkeypatch):
        # Regression: CI publishes names built from the raw tag (``v2.12.0``);
        # the updater used to strip the ``v`` and 404 on every stable update.
        monkeypatch.setattr(sys, "platform", "darwin")
        assert resolve_asset_name("tray", "stable", "v2.12.0") == resolve_asset_name(
            "tray", "stable", "2.12.0"
        )
        assert resolve_asset_name("tray", "stable", "v2.12.0") == "Runway-Sidecar-macOS-v2.12.0.zip"

    @pytest.mark.parametrize("plat", ["darwin", "win32", "linux"])
    @pytest.mark.parametrize("channel", ["stable", "edge"])
    def test_never_resolves_an_installer(self, monkeypatch, plat, channel):
        # The .dmg / -setup.exe are for humans; self-update swaps the payload.
        monkeypatch.setattr(sys, "platform", plat)
        name = resolve_asset_name("tray", channel, "v1.2.0")
        assert name.endswith((".zip", ".tar.gz"))

    def test_candidates_include_legacy_spelling(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "win32")
        assert self_update._asset_name_candidates("tray", "stable", "v1.2.0") == [
            "Runway-Sidecar-Windows-v1.2.0.zip",
            "Runway-Sidecar-Windows-1.2.0.zip",
        ]

    def test_edge_candidates_have_no_legacy(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "win32")
        assert self_update._asset_name_candidates("tray", "edge", None) == [
            "Runway-Sidecar-Windows-edge.zip"
        ]


# ---------------------------------------------------------------------------
# find_asset_urls
# ---------------------------------------------------------------------------


class TestFindAssetUrls:
    def _release(self):
        return {
            "assets": [
                {"name": "Runway-Sidecar-Linux-CLI-1.2.0.tar.gz", "browser_download_url": "u/bin"},
                {
                    "name": "Runway-Sidecar-Linux-CLI-1.2.0.tar.gz.sha256",
                    "browser_download_url": "u/sha",
                },
            ]
        }

    def test_beta_release_lookup_selects_newest_numbered_release(self, monkeypatch):
        releases = [
            {"tag_name": "v3.0.0-beta.2", "prerelease": True, "assets": ["new"]},
            {"tag_name": "v3.0.0-beta.1", "prerelease": True, "assets": ["old"]},
        ]
        monkeypatch.setattr(self_update, "_get_json", lambda _url: releases)
        assert self_update._get_release_json("beta") is releases[0]

    def test_returns_both_urls(self):
        asset, sha = find_asset_urls(self._release(), "Runway-Sidecar-Linux-CLI-1.2.0.tar.gz")
        assert asset == "u/bin"
        assert sha == "u/sha"

    def test_raises_when_asset_missing(self):
        with pytest.raises(SelfUpdateError):
            find_asset_urls(self._release(), "Runway-Sidecar-macOS-9.9.9.zip")

    def test_candidate_list_falls_back_to_legacy_name(self):
        asset, sha = find_asset_urls(
            self._release(),
            ["Runway-Sidecar-Linux-CLI-v1.2.0.tar.gz", "Runway-Sidecar-Linux-CLI-1.2.0.tar.gz"],
        )
        assert (asset, sha) == ("u/bin", "u/sha")

    def test_candidate_list_prefers_primary_name(self):
        release = {
            "assets": [
                {"name": "Runway-Sidecar-macOS-v1.2.0.zip", "browser_download_url": "new"},
                {
                    "name": "Runway-Sidecar-macOS-v1.2.0.zip.sha256",
                    "browser_download_url": "new.sha",
                },
                {"name": "Runway-Sidecar-macOS-v1.2.0.dmg", "browser_download_url": "dmg"},
                {"name": "Runway-Sidecar-macOS-1.2.0.zip", "browser_download_url": "old"},
                {
                    "name": "Runway-Sidecar-macOS-1.2.0.zip.sha256",
                    "browser_download_url": "old.sha",
                },
            ]
        }
        assert find_asset_urls(
            release, ["Runway-Sidecar-macOS-v1.2.0.zip", "Runway-Sidecar-macOS-1.2.0.zip"]
        ) == ("new", "new.sha")

    def test_raises_when_checksum_missing(self):
        release = {
            "assets": [
                {"name": "Runway-Sidecar-Linux-CLI-1.2.0.tar.gz", "browser_download_url": "u/bin"},
            ]
        }
        with pytest.raises(SelfUpdateError):
            find_asset_urls(release, "Runway-Sidecar-Linux-CLI-1.2.0.tar.gz")


# ---------------------------------------------------------------------------
# verify_sha256
# ---------------------------------------------------------------------------


class TestVerifySha256:
    def test_matching_hash(self, tmp_path):
        f = tmp_path / "blob"
        f.write_bytes(b"hello runway")
        digest = hashlib.sha256(b"hello runway").hexdigest()
        assert verify_sha256(f, digest) is True
        assert verify_sha256(f, digest.upper()) is True  # case-insensitive

    def test_mismatched_hash(self, tmp_path):
        f = tmp_path / "blob"
        f.write_bytes(b"hello runway")
        wrong = hashlib.sha256(b"tampered").hexdigest()
        assert verify_sha256(f, wrong) is False

    def test_empty_expected_is_false(self, tmp_path):
        f = tmp_path / "blob"
        f.write_bytes(b"x")
        assert verify_sha256(f, "") is False


# ---------------------------------------------------------------------------
# _detect_target
# ---------------------------------------------------------------------------


class TestDetectTarget:
    def test_cli_binary(self, monkeypatch):
        monkeypatch.setattr(sys, "executable", "/opt/runway/runway-sidecar-cli")
        assert self_update._detect_target() == "cli"

    def test_tray_binary(self, monkeypatch):
        monkeypatch.setattr(sys, "executable", "/Applications/RunwaySidecar")
        assert self_update._detect_target() == "tray"


class TestSelfUpdateSupported:
    def test_false_when_not_frozen(self, monkeypatch):
        # From-source checkout (the common dev case): not frozen → not capable.
        monkeypatch.setattr(self_update, "_is_frozen", lambda: False)
        assert self_update.self_update_supported() is False

    def test_false_in_docker(self, monkeypatch):
        monkeypatch.setattr(self_update, "_is_frozen", lambda: True)
        monkeypatch.setattr(self_update, "_is_docker", lambda: True)
        assert self_update.self_update_supported() is False

    def test_true_for_frozen_non_docker(self, monkeypatch):
        monkeypatch.setattr(self_update, "_is_frozen", lambda: True)
        monkeypatch.setattr(self_update, "_is_docker", lambda: False)
        assert self_update.self_update_supported() is True


# ---------------------------------------------------------------------------
# self_update guards
# ---------------------------------------------------------------------------


class TestSelfUpdateGuards:
    def test_noop_when_not_frozen(self, monkeypatch):
        # sys.frozen is unset under pytest; assert the network is never touched.
        monkeypatch.setattr(self_update, "_is_frozen", lambda: False)
        called = {"n": 0}

        def _boom(*a, **k):
            called["n"] += 1
            raise AssertionError("network must not be hit when not frozen")

        monkeypatch.setattr(self_update.request, "urlopen", _boom)
        assert self_update.self_update("1.1.0", None) is False
        assert called["n"] == 0

    def test_noop_in_docker(self, monkeypatch):
        monkeypatch.setattr(self_update, "_is_frozen", lambda: True)
        monkeypatch.setattr(self_update, "_is_docker", lambda: True)
        monkeypatch.setattr(
            self_update.request,
            "urlopen",
            lambda *a, **k: (_ for _ in ()).throw(AssertionError("no network in docker")),
        )
        assert self_update.self_update("1.1.0", None) is False

    def test_noop_when_already_current(self, monkeypatch):
        monkeypatch.setattr(self_update, "_is_frozen", lambda: True)
        monkeypatch.setattr(self_update, "_is_docker", lambda: False)
        # check_once returning None => up to date; nothing downloaded.
        monkeypatch.setattr(self_update, "check_once", lambda *a, **k: None)
        assert self_update.self_update("1.1.0", "stable") is False

    def test_single_flight_blocks_second_run(self, monkeypatch, tmp_path):
        monkeypatch.setattr(self_update, "_sidecar_dir", lambda: tmp_path)
        # Pre-create the lock file so _single_flight cannot acquire it.
        (tmp_path / self_update._LOCK_NAME).write_text("")
        monkeypatch.setattr(self_update, "_is_frozen", lambda: True)
        monkeypatch.setattr(self_update, "_is_docker", lambda: False)
        monkeypatch.setattr(
            self_update.request,
            "urlopen",
            lambda *a, **k: (_ for _ in ()).throw(AssertionError("lock held; no work")),
        )
        assert self_update.self_update("1.1.0", "stable") is False


class TestSingleFlightLockHygiene:
    """The lock must not leak across re-exec, and a leaked lock must self-heal."""

    def test_release_lock_removes_file_and_is_idempotent(self, monkeypatch, tmp_path):
        # A successful update re-execs via os.execve/os._exit, bypassing the
        # context-manager finally — _release_lock is the explicit cleanup.
        monkeypatch.setattr(self_update, "_sidecar_dir", lambda: tmp_path)
        lock = tmp_path / self_update._LOCK_NAME
        with self_update._single_flight() as acquired:
            assert acquired
            self_update._release_lock()
            assert not lock.exists()
            self_update._release_lock()  # idempotent — no raise when already gone

    def test_blocks_on_a_fresh_lock(self, monkeypatch, tmp_path):
        monkeypatch.setattr(self_update, "_sidecar_dir", lambda: tmp_path)
        lock = tmp_path / self_update._LOCK_NAME
        lock.write_text("")  # mtime ≈ now → a live update, not stale
        with self_update._single_flight() as acquired:
            assert acquired is False
        assert lock.exists()  # the other run's lock is left intact

    def test_reclaims_a_stale_lock(self, monkeypatch, tmp_path):
        # A lock orphaned by a pre-fix build (re-exec'd without releasing) is
        # older than the threshold and must be reclaimed so updates resume.
        monkeypatch.setattr(self_update, "_sidecar_dir", lambda: tmp_path)
        lock = tmp_path / self_update._LOCK_NAME
        lock.write_text("")
        old = time.time() - (self_update._LOCK_STALE_SECONDS + 60)
        os.utime(lock, (old, old))
        with self_update._single_flight() as acquired:
            assert acquired is True
        assert not lock.exists()  # released cleanly after the block


# ---------------------------------------------------------------------------
# _with_retries — bounded backoff on transient GitHub failures
# ---------------------------------------------------------------------------


def _http_error(code: int):
    from urllib import error

    return error.HTTPError("https://api.github.com/x", code, "boom", {}, None)


class TestWithRetries:
    def test_succeeds_first_try(self, monkeypatch):
        slept = []
        monkeypatch.setattr(self_update.time, "sleep", lambda s: slept.append(s))
        assert self_update._with_retries(lambda: "ok", what="x") == "ok"
        assert slept == []

    def test_retries_then_succeeds_on_504(self, monkeypatch):
        slept = []
        monkeypatch.setattr(self_update.time, "sleep", lambda s: slept.append(s))
        calls = {"n": 0}

        def _fn():
            calls["n"] += 1
            if calls["n"] < 3:
                raise _http_error(504)
            return "recovered"

        assert self_update._with_retries(_fn, what="release fetch") == "recovered"
        assert calls["n"] == 3
        assert slept == [2, 4]  # exponential backoff: 2s, then 4s

    def test_exhausts_and_reraises(self, monkeypatch):
        slept = []
        monkeypatch.setattr(self_update.time, "sleep", lambda s: slept.append(s))
        calls = {"n": 0}

        def _fn():
            calls["n"] += 1
            raise _http_error(503)

        with pytest.raises(self_update.error.HTTPError):
            self_update._with_retries(_fn, what="x")
        assert calls["n"] == self_update._MAX_ATTEMPTS
        assert slept == [2, 4]  # one sleep between each of the 3 attempts but not after the last

    def test_no_retry_on_404(self, monkeypatch):
        slept = []
        monkeypatch.setattr(self_update.time, "sleep", lambda s: slept.append(s))
        calls = {"n": 0}

        def _fn():
            calls["n"] += 1
            raise _http_error(404)

        with pytest.raises(self_update.error.HTTPError):
            self_update._with_retries(_fn, what="x")
        assert calls["n"] == 1  # genuine "asset missing" fails fast
        assert slept == []

    def test_retries_on_urlerror(self, monkeypatch):
        monkeypatch.setattr(self_update.time, "sleep", lambda s: None)
        calls = {"n": 0}

        def _fn():
            calls["n"] += 1
            if calls["n"] < 2:
                raise self_update.error.URLError("connection reset")
            return "ok"

        assert self_update._with_retries(_fn, what="x") == "ok"
        assert calls["n"] == 2

    def test_no_retry_and_clear_message_on_rate_limit(self, monkeypatch):
        from scripts.sidecar_pkg.update_check import GitHubRateLimitError

        slept = []
        monkeypatch.setattr(self_update.time, "sleep", lambda s: slept.append(s))
        calls = {"n": 0}

        def _urlopen(*args, **kwargs):
            calls["n"] += 1
            raise self_update.error.HTTPError(
                "https://api.github.com/repos/s3ntin3l8/runway-ai-usage-tracker/releases/latest",
                403,
                "Rate Limit",
                {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1700000000"},  # type: ignore[arg-type]
                None,
            )

        monkeypatch.setattr(self_update.request, "urlopen", _urlopen)
        with pytest.raises(
            GitHubRateLimitError,
            match="GitHub API rate limit reached, resets at 2023-11-14 22:13:20 UTC",
        ):
            self_update._with_retries(
                lambda: self_update._get_json("https://api.github.com/test"),
                what="release fetch",
            )
        assert calls["n"] == 1
        assert slept == []


class TestSelfUpdateRetryWiring:
    def test_transient_504_on_release_fetch_exhausts_to_false(self, monkeypatch, tmp_path):
        # Past the guards, with an update available, a persistent 504 on the
        # release fetch should retry _MAX_ATTEMPTS times then degrade to False.
        monkeypatch.setattr(self_update, "_sidecar_dir", lambda: tmp_path)
        monkeypatch.setattr(self_update, "_is_frozen", lambda: True)
        monkeypatch.setattr(self_update, "_is_docker", lambda: False)
        monkeypatch.setattr(self_update, "check_once", lambda *a, **k: "edge build abc123")
        monkeypatch.setattr(self_update.time, "sleep", lambda s: None)
        calls = {"n": 0}

        def _boom(*a, **k):
            calls["n"] += 1
            raise _http_error(504)

        monkeypatch.setattr(self_update.request, "urlopen", _boom)
        assert self_update.self_update("1.0.0+edge.aaa", "edge") is False
        assert calls["n"] == self_update._MAX_ATTEMPTS


class TestBetaChannelInstallsStable:
    def test_downloads_the_stable_asset(self, monkeypatch, tmp_path):
        label = "v3.0.0"
        monkeypatch.setattr(self_update, "_sidecar_dir", lambda: tmp_path)
        monkeypatch.setattr(self_update, "_is_frozen", lambda: True)
        monkeypatch.setattr(self_update, "_is_docker", lambda: False)
        monkeypatch.setattr(self_update, "running_from_disk_image", lambda *a, **k: False)
        monkeypatch.setattr(self_update, "_detect_target", lambda: "cli")
        name = resolve_asset_name("cli", "beta", label)

        def release(tag, prerelease, asset):
            return {
                "tag_name": tag,
                "prerelease": prerelease,
                "assets": [
                    {"name": asset + suffix, "browser_download_url": f"u/{asset}{suffix}"}
                    for suffix in ("", ".sha256", ".sigstore.json")
                ],
            }

        releases = [
            release("v3.0.0-beta.20", True, resolve_asset_name("cli", "beta", "v3.0.0-beta.20")),
            release(label, False, name),
        ]
        monkeypatch.setattr(update_check, "_get_json", lambda _url: releases)
        monkeypatch.setattr(self_update, "_get_json", lambda _url: releases)
        fetched: list[str] = []

        def fake_download(url, dest, **_k):
            fetched.append(url)
            dest.write_bytes(b"z")

        monkeypatch.setattr(self_update, "_download", fake_download)
        monkeypatch.setattr(self_update, "_fetch_expected_sha", lambda url: "x")
        monkeypatch.setattr(self_update, "verify_sha256", lambda *a: True)
        monkeypatch.setattr(self_update, "verify_update", lambda *a: None)
        monkeypatch.setattr(self_update, "_extract", lambda *a: None)
        applied: list[str] = []
        monkeypatch.setattr(
            self_update,
            "apply_update",
            lambda *a, **k: applied.append(k["new_version"]) or True,
        )

        assert self_update.self_update("3.0.0-beta.20", "beta", restart=False) is True
        assert fetched == [f"u/{name}", f"u/{name}.sigstore.json"]
        assert applied == ["3.0.0"]


class TestEdgeSameBuildGuard:
    """The `edge` tag moves on every push even when a platform's asset was not rebuilt."""

    def _run(self, monkeypatch, tmp_path, *, staged_version, running="3.0.0+edge.c1e75b7"):
        monkeypatch.setattr(self_update, "_sidecar_dir", lambda: tmp_path)
        monkeypatch.setattr(self_update, "_is_frozen", lambda: True)
        monkeypatch.setattr(self_update, "_is_docker", lambda: False)
        monkeypatch.setattr(self_update, "running_from_disk_image", lambda *a, **k: False)
        monkeypatch.setattr(self_update, "_detect_target", lambda: "tray")
        monkeypatch.setattr(self_update, "check_once", lambda *a, **k: "edge build 799963c7")
        monkeypatch.setattr(
            self_update,
            "_get_release_json",
            lambda channel: {
                "tag_name": "edge",
                "assets": [
                    {
                        "name": "runway-sidecar-macos-edge.zip.sigstore.json",
                        "browser_download_url": "http://a/bundle",
                    }
                ],
            },
        )
        monkeypatch.setattr(
            self_update, "_asset_name_candidates", lambda *a: ["runway-sidecar-macos-edge.zip"]
        )
        monkeypatch.setattr(
            self_update, "find_asset_urls", lambda release, name: ("http://a/zip", "http://a/sha")
        )
        monkeypatch.setattr(self_update, "_download", lambda url, dest, **k: dest.write_bytes(b"z"))
        monkeypatch.setattr(self_update, "_fetch_expected_sha", lambda url: "x")
        monkeypatch.setattr(self_update, "verify_sha256", lambda *a: True)
        monkeypatch.setattr(self_update, "verify_update", lambda *a: None)
        app = tmp_path / "staged" / "Runway Sidecar.app"

        def fake_extract(archive, dest):
            res = app / "Contents" / "Resources"
            res.mkdir(parents=True, exist_ok=True)
            if staged_version is not None:
                (res / "package.json").write_text(json.dumps({"version": staged_version}))

        monkeypatch.setattr(self_update, "_extract", fake_extract)
        monkeypatch.setattr(self_update, "_find_staged", lambda *a: app)
        monkeypatch.setattr(self_update, "_install_path", lambda: tmp_path / "Runway Sidecar.app")
        applied = []
        monkeypatch.setattr(self_update, "apply_update", lambda *a, **k: applied.append(a) or True)
        # The guard is only consulted on the edge channel; the first (retry-free) fetch wins.
        result = self_update.self_update(running, "edge", restart=False)
        return result, applied

    def test_same_commit_is_not_reinstalled(self, monkeypatch, tmp_path):
        result, applied = self._run(monkeypatch, tmp_path, staged_version="3.0.0+edge.c1e75b7")
        assert result is False
        assert applied == []
        assert "not been published" in (self_update.last_skip_reason() or "")

    def test_a_different_commit_still_installs(self, monkeypatch, tmp_path):
        result, applied = self._run(monkeypatch, tmp_path, staged_version="3.0.0+edge.799963c")
        assert result is True
        assert len(applied) == 1
        assert self_update.last_skip_reason() is None

    def test_unreadable_staged_version_still_installs(self, monkeypatch, tmp_path):
        result, applied = self._run(monkeypatch, tmp_path, staged_version=None)
        assert result is True
        assert len(applied) == 1


# ---------------------------------------------------------------------------
# Full disk: no retry, one clear log line, a reason the tray can show
# ---------------------------------------------------------------------------


_DISK_FULL_CODES = [errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)]


class TestDiskFull:
    ASSET = "runway-sidecar-macos-edge.zip"

    def _setup(self, monkeypatch, tmp_path, *, size=None):
        monkeypatch.setattr(self_update, "_sidecar_dir", lambda: tmp_path / "cfg")
        monkeypatch.setattr(self_update.tempfile, "tempdir", str(tmp_path))
        monkeypatch.setattr(self_update, "_is_frozen", lambda: True)
        monkeypatch.setattr(self_update, "_is_docker", lambda: False)
        monkeypatch.setattr(self_update, "running_from_disk_image", lambda *a, **k: False)
        monkeypatch.setattr(self_update, "_detect_target", lambda: "tray")
        monkeypatch.setattr(self_update, "check_once", lambda *a, **k: "edge build 799963c7")
        asset = {"name": self.ASSET, "browser_download_url": "http://a/zip"}
        if size is not None:
            asset["size"] = size
        bundle = {"name": f"{self.ASSET}.sigstore.json", "browser_download_url": "http://a/b"}
        monkeypatch.setattr(
            self_update,
            "_get_release_json",
            lambda channel: {"tag_name": "edge", "assets": [asset, bundle]},
        )
        monkeypatch.setattr(self_update, "_asset_name_candidates", lambda *a: [self.ASSET])
        monkeypatch.setattr(
            self_update, "find_asset_urls", lambda release, name: ("http://a/zip", "http://a/sha")
        )
        monkeypatch.setattr(self_update, "_fetch_expected_sha", lambda url: "x")
        monkeypatch.setattr(self_update, "verify_sha256", lambda *a: True)
        monkeypatch.setattr(self_update, "verify_update", lambda *a: None)
        self.slept = []
        monkeypatch.setattr(self_update.time, "sleep", self.slept.append)
        self.downloads = []

        def _download(url, dest, **k):
            self.downloads.append(url)
            dest.write_bytes(b"z")

        monkeypatch.setattr(self_update, "_download", _download)

    def _run(self, caplog):
        with caplog.at_level("INFO", logger="scripts.sidecar_pkg.self_update"):
            return self_update.self_update("3.0.0+edge.c1e75b7", "edge", restart=False)

    def _assert_reported_once(self, caplog, tmp_path):
        lines = [r for r in caplog.records if "not enough free disk space" in r.getMessage()]
        assert len(lines) == 1
        assert lines[0].levelname == "ERROR"
        assert "\n" not in lines[0].getMessage()
        assert not any(r.exc_info for r in caplog.records)
        assert "download/extract failed" not in caplog.text
        assert "disk space" in (self_update.last_skip_reason() or "")
        assert list(tmp_path.glob("runway-update-*")) == []

    @pytest.mark.parametrize("code", _DISK_FULL_CODES)
    def test_download_is_not_retried(self, monkeypatch, tmp_path, caplog, code):
        self._setup(monkeypatch, tmp_path)
        calls = []

        def _full(url, dest, **k):
            calls.append(url)
            raise OSError(code, "No space left on device")

        monkeypatch.setattr(self_update, "_download", _full)
        assert self._run(caplog) is False
        assert len(calls) == 1
        assert self.slept == []
        self._assert_reported_once(caplog, tmp_path)

    def test_extract_reports_the_same_line(self, monkeypatch, tmp_path, caplog):
        self._setup(monkeypatch, tmp_path, size=1)

        def _full(archive, dest):
            raise OSError(errno.ENOSPC, "No space left on device")

        monkeypatch.setattr(self_update, "_extract", _full)
        assert self._run(caplog) is False
        self._assert_reported_once(caplog, tmp_path)
        assert "need ~1 MB" in caplog.text

    def test_too_little_space_skips_the_download(self, monkeypatch, tmp_path, caplog):
        self._setup(monkeypatch, tmp_path, size=100_000_000)
        monkeypatch.setattr(
            self_update.shutil, "disk_usage", lambda path: SimpleNamespace(free=250_000_000)
        )
        assert self._run(caplog) is False
        assert self.downloads == []
        assert f"need ~300 MB, have 250 MB on {tmp_path}" in caplog.text
        self._assert_reported_once(caplog, tmp_path)

    @pytest.mark.parametrize(
        ("size", "usage"),
        [
            (100, lambda path: SimpleNamespace(free=300)),  # exactly the bound
            (None, lambda path: SimpleNamespace(free=0)),  # size unknown
            (100, None),  # free space unreadable
        ],
    )
    def test_download_proceeds(self, monkeypatch, tmp_path, caplog, size, usage):
        self._setup(monkeypatch, tmp_path, size=size)

        def _unreadable(path):
            raise OSError("no statvfs")

        monkeypatch.setattr(self_update.shutil, "disk_usage", usage or _unreadable)
        monkeypatch.setattr(self_update, "_extract", lambda *a: None)
        monkeypatch.setattr(self_update, "apply_update", lambda *a, **k: True)
        monkeypatch.setattr(self_update, "_find_staged", lambda *a: tmp_path / "x")
        monkeypatch.setattr(self_update, "_install_path", lambda: tmp_path / "y")
        assert self._run(caplog) is True
        assert self.downloads

    @pytest.mark.parametrize("code", _DISK_FULL_CODES)
    def test_with_retries_reraises_at_once(self, monkeypatch, code):
        slept = []
        monkeypatch.setattr(self_update.time, "sleep", slept.append)
        calls = []

        def _fn():
            calls.append(1)
            raise OSError(code, "full")

        with pytest.raises(OSError, match="full"):
            self_update._with_retries(_fn, what="x")
        assert len(calls) == 1
        assert slept == []

    def test_with_retries_still_retries_other_oserrors(self, monkeypatch):
        monkeypatch.setattr(self_update.time, "sleep", lambda s: None)
        calls = []

        def _fn():
            calls.append(1)
            raise OSError(errno.ECONNRESET, "reset")

        with pytest.raises(OSError, match="reset"):
            self_update._with_retries(_fn, what="x")
        assert len(calls) == self_update._MAX_ATTEMPTS


# ---------------------------------------------------------------------------
# _extract — path-traversal hardening (CodeQL py/unsafe-unpacking)
# ---------------------------------------------------------------------------


class TestExtractSafety:
    def _make_tar(self, path, members):
        with tarfile.open(path, "w:gz") as tf:
            for name in members:
                data = b"x"
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))

    def _make_zip(self, path, members):
        with zipfile.ZipFile(path, "w") as zf:
            for name in members:
                zf.writestr(name, "x")

    def test_tar_extracts_safe_members(self, tmp_path):
        archive = tmp_path / "ok.tar.gz"
        self._make_tar(archive, ["runway-sidecar-cli"])
        dest = tmp_path / "out"
        dest.mkdir()
        _extract(archive, dest)
        assert (dest / "runway-sidecar-cli").is_file()

    def test_tar_rejects_traversal(self, tmp_path):
        archive = tmp_path / "evil.tar.gz"
        self._make_tar(archive, ["../evil"])
        dest = tmp_path / "out"
        dest.mkdir()
        with pytest.raises(tarfile.TarError):  # data filter raises a FilterError
            _extract(archive, dest)
        assert not (tmp_path / "evil").exists()  # nothing escaped dest

    def test_zip_extracts_safe_members(self, tmp_path):
        archive = tmp_path / "ok.zip"
        self._make_zip(archive, ["RunwaySidecar"])
        dest = tmp_path / "out"
        dest.mkdir()
        _extract(archive, dest)
        assert (dest / "RunwaySidecar").is_file()

    def test_zip_rejects_traversal(self, tmp_path):
        archive = tmp_path / "evil.zip"
        self._make_zip(archive, ["../evil"])
        dest = tmp_path / "out"
        dest.mkdir()
        with pytest.raises(SelfUpdateError):
            _extract(archive, dest)
        assert not (tmp_path / "evil").exists()  # nothing escaped dest

    def test_zip_restores_exec_bit(self, tmp_path):
        """Regression test for the "can't be opened" incident: zipfile.extractall
        writes file contents but drops Unix permission bits, so a member stored
        with mode 0o755 (as `zip -r` records for the real RunwaySidecar binary)
        must come out executable after _extract, not read-only."""
        archive = tmp_path / "ok.zip"
        zinfo = zipfile.ZipInfo("Contents/MacOS/RunwaySidecar")
        zinfo.external_attr = (0o755 & 0o777) << 16
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr(zinfo, "x")
        dest = tmp_path / "out"
        dest.mkdir()
        _extract(archive, dest)
        extracted = dest / "Contents" / "MacOS" / "RunwaySidecar"
        assert extracted.is_file()
        assert os.access(extracted, os.X_OK)

    def test_zip_without_unix_attrs_is_a_noop(self, tmp_path):
        """Archives written without Unix external_attr (e.g. Windows-built
        zips, or writestr's default) must not blow up — external_attr is 0
        there, and the `if mode:` guard should just skip the chmod."""
        archive = tmp_path / "ok.zip"
        self._make_zip(archive, ["runway-sidecar.exe"])
        dest = tmp_path / "out"
        dest.mkdir()
        _extract(archive, dest)
        assert (dest / "runway-sidecar.exe").is_file()


# ---------------------------------------------------------------------------
# apply_update — macOS .app exec-bit safety net
# ---------------------------------------------------------------------------


@pytest.mark.skipif(os.name == "nt", reason="Windows filesystems do not expose POSIX execute bits")
class TestApplyUpdateMacOSExecBit:
    def _make_app(self, root, name, *, executable):
        """Build a minimal `<name>.app/Contents/MacOS/<name>` bundle, plus a
        nested helper executable under Contents/MacOS/Helpers/ — some bundles
        ship those, and the safety net must reach them too, not just the
        top-level entry point."""
        app = root / f"{name}.app"
        macos_dir = app / "Contents" / "MacOS"
        macos_dir.mkdir(parents=True)
        mode = 0o755 if executable else 0o644
        binary = macos_dir / name
        binary.write_bytes(b"x")
        binary.chmod(mode)
        helpers_dir = macos_dir / "Helpers"
        helpers_dir.mkdir()
        helper = helpers_dir / f"{name} Helper"
        helper.write_bytes(b"x")
        helper.chmod(mode)
        return app

    def test_swap_restores_exec_bit_when_archive_lost_it(self, tmp_path, monkeypatch):
        """Simulates the exact bricking scenario: the staged (extracted)
        bundle's entry-point already lost its exec bit (as it would have
        before the _extract fix, or via any other archiver quirk), and
        apply_update's own chmod must still make it launchable post-swap."""
        monkeypatch.setattr(sys, "platform", "darwin")

        install_dir = tmp_path / "install"
        install_dir.mkdir()
        installed_app = self._make_app(install_dir, "Runway Sidecar", executable=True)
        monkeypatch.setattr(self_update, "_install_path", lambda: installed_app)

        staged_dir = tmp_path / "staged"
        staged_dir.mkdir()
        self._make_app(staged_dir, "Runway Sidecar", executable=False)

        relaunched = []
        monkeypatch.setattr(
            self_update, "_relaunch_posix", lambda target, install: relaunched.append(install)
        )

        result = apply_update("tray", staged_dir, restart=False)

        assert result is True
        assert not relaunched  # restart=False
        macos_dir = installed_app / "Contents" / "MacOS"
        entry_point = macos_dir / "Runway Sidecar"
        helper = macos_dir / "Helpers" / "Runway Sidecar Helper"
        for binary in (entry_point, helper):
            assert binary.is_file()
            assert os.access(binary, os.X_OK)
            # Owner-only rwx, matching the file branch's stated policy —
            # not a blanket +rx that would widen group/world permissions.
            assert stat.S_IMODE(binary.stat().st_mode) == 0o700


# ---------------------------------------------------------------------------
# running_from_disk_image (macOS DMG / App Translocation guard)
# ---------------------------------------------------------------------------


def _fail_move(monkeypatch, code, exc=None):
    """``shutil.move`` leaves a partial destination behind, then raises."""
    monkeypatch.setattr(self_update, "_last_skip_reason", None)

    def _move(src, dst):
        src, dst = pathlib.Path(src), pathlib.Path(dst)
        if src.is_dir():
            (dst / "Contents").mkdir(parents=True)
            (dst / "Contents" / "partial").write_bytes(b"par")
        else:
            dst.write_bytes(b"par")
        raise exc or OSError(code, os.strerror(code))

    monkeypatch.setattr(self_update.shutil, "move", _move)


def _assert_disk_full_reported_once(caplog, directory):
    lines = [r for r in caplog.records if "not enough free disk space" in r.getMessage()]
    assert len(lines) == 1
    assert str(directory) in lines[0].getMessage()
    assert not any(r.exc_info for r in caplog.records)
    assert "swap failed" not in caplog.text
    assert "disk space" in (self_update.last_skip_reason() or "")


class TestSwapFailureRestoresInstall:
    def _install(self, tmp_path, monkeypatch, *, app):
        monkeypatch.setattr(sys, "platform", "darwin" if app else "linux")
        root = tmp_path / "Applications"
        root.mkdir()
        staged = tmp_path / "staged"
        staged.mkdir()
        if app:
            install = root / "Runway Sidecar.app"
            binary = install / "Contents" / "MacOS" / "runway-sidecar"
            new = staged / install.name / "Contents" / "MacOS" / "runway-sidecar"
            binary.parent.mkdir(parents=True)
            new.parent.mkdir(parents=True)
        else:
            install = binary = root / "runway-sidecar-cli"
            new = staged / install.name
        binary.write_bytes(b"v1")
        new.write_bytes(b"v2")
        monkeypatch.setattr(self_update, "_install_path", lambda: install)
        return install, binary, staged

    def _assert_restored(self, install, binary):
        assert binary.read_bytes() == b"v1"
        assert not (install / "Contents" / "partial").exists()
        assert not install.with_name(install.name + ".previous").exists()

    @pytest.mark.parametrize("app", [False, True])
    @pytest.mark.parametrize("code", [errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)])
    def test_full_disk(self, tmp_path, monkeypatch, caplog, app, code):
        install, binary, staged = self._install(tmp_path, monkeypatch, app=app)
        _fail_move(monkeypatch, code)

        assert apply_update("tray", staged, restart=False) is False

        self._assert_restored(install, binary)
        _assert_disk_full_reported_once(caplog, install.parent)

    def test_full_disk_during_a_bundle_copy(self, tmp_path, monkeypatch, caplog):
        # What copytree really raises: no errno, only each file's error text.
        install, binary, staged = self._install(tmp_path, monkeypatch, app=True)
        why = str(OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), "x"))
        _fail_move(monkeypatch, errno.ENOSPC, shutil.Error([("src", "dst", why)]))

        assert apply_update("tray", staged, restart=False) is False

        self._assert_restored(install, binary)
        _assert_disk_full_reported_once(caplog, install.parent)

    @pytest.mark.parametrize("code", [errno.EIO, errno.EACCES])
    def test_other_errors_restore_without_a_disk_report(self, tmp_path, monkeypatch, caplog, code):
        install, binary, staged = self._install(tmp_path, monkeypatch, app=False)
        _fail_move(monkeypatch, code)

        assert apply_update("tray", staged, restart=False) is False

        self._assert_restored(install, binary)
        assert "disk space" not in caplog.text
        assert self_update.last_skip_reason() is None

    def test_failure_after_a_cross_device_move_restores(self, tmp_path, monkeypatch):
        install, binary, staged = self._install(tmp_path, monkeypatch, app=False)
        real_rename = os.rename

        def _move(src, dst):
            pathlib.Path(dst).write_bytes(pathlib.Path(src).read_bytes())
            os.unlink(src)

        def _rename(src, dst):
            if pathlib.Path(src).parent != pathlib.Path(dst).parent:
                raise OSError(errno.EXDEV, "cross-device link")
            real_rename(src, dst)

        def _chmod(*a, **k):
            raise OSError(errno.EIO, "chmod failed")

        monkeypatch.setattr(self_update.shutil, "move", _move)
        monkeypatch.setattr(self_update.os, "rename", _rename)
        monkeypatch.setattr(self_update.os, "chmod", _chmod)

        assert apply_update("tray", staged, restart=False) is False

        self._assert_restored(install, binary)

    def test_failing_to_move_the_original_aside_leaves_it(self, tmp_path, monkeypatch):
        install, binary, staged = self._install(tmp_path, monkeypatch, app=False)

        def _rename(src, dst):
            raise OSError(errno.EIO, "rename failed")

        monkeypatch.setattr(self_update.os, "rename", _rename)

        assert apply_update("tray", staged, restart=False) is False
        assert binary.read_bytes() == b"v1"


class TestRunningFromDiskImage:
    @pytest.mark.parametrize(
        "exe",
        [
            "/Volumes/Runway Sidecar/Runway Sidecar.app/Contents/MacOS/RunwaySidecar",
            "/private/var/folders/x/AppTranslocation/ABCD/d/Runway Sidecar.app/Contents/MacOS/RunwaySidecar",
        ],
    )
    def test_dmg_and_translocated_paths(self, exe):
        assert self_update.running_from_disk_image(exe, "darwin") is True

    def test_installed_app_is_not_disk_image(self):
        exe = "/Applications/Runway Sidecar.app/Contents/MacOS/RunwaySidecar"
        assert self_update.running_from_disk_image(exe, "darwin") is False

    def test_non_macos_never_disk_image(self):
        assert self_update.running_from_disk_image("/Volumes/x/RunwaySidecar", "linux") is False

    def test_blocks_self_update_support(self, monkeypatch):
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(self_update, "_is_docker", lambda: False)
        monkeypatch.setattr(self_update, "running_from_disk_image", lambda: True)
        assert self_update.self_update_supported() is False

    def test_self_update_noops_from_disk_image(self, monkeypatch):
        monkeypatch.setattr(sys, "frozen", True, raising=False)
        monkeypatch.setattr(self_update, "_is_docker", lambda: False)
        monkeypatch.setattr(self_update, "running_from_disk_image", lambda: True)
        monkeypatch.setattr(
            self_update, "check_once", lambda *a: pytest.fail("must not reach the network")
        )
        assert self_update.self_update("1.0.0", "stable") is False


# ---------------------------------------------------------------------------
# Single-slot rollback (.previous) + Windows bookkeeping
# ---------------------------------------------------------------------------


class TestRollback:
    @pytest.fixture
    def cli_install(self, tmp_path, monkeypatch):
        """A frozen one-file Linux CLI install at tmp/bin/runway-sidecar-cli."""
        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setattr(self_update, "self_update_supported", lambda: True)
        monkeypatch.setattr(self_update, "_sidecar_dir", lambda: tmp_path / "cfg")
        bindir = tmp_path / "bin"
        bindir.mkdir()
        install = bindir / "runway-sidecar-cli"
        install.write_bytes(b"v1")
        monkeypatch.setattr(self_update, "_install_path", lambda: install)
        monkeypatch.setattr(self_update, "_detect_target", lambda: "cli")
        return install

    def _stage(self, tmp_path, payload):
        staged = tmp_path / "staged"
        staged.mkdir(exist_ok=True)
        new = staged / "runway-sidecar-cli"
        new.write_bytes(payload)
        new.chmod(0o755)
        return staged

    def test_update_keeps_previous_and_version(self, tmp_path, cli_install):
        legacy_old = cli_install.with_name("runway-sidecar-cli.old")
        legacy_old.write_bytes(b"ancient")

        ok = apply_update(
            "cli", self._stage(tmp_path, b"v2"), restart=False, current_version="1.0.0"
        )

        assert ok is True
        assert cli_install.read_bytes() == b"v2"
        assert cli_install.with_name("runway-sidecar-cli.previous").read_bytes() == b"v1"
        assert self_update.rollback_available() == "1.0.0"
        assert not legacy_old.exists()  # superseded breadcrumb cleaned up

    def test_rollback_swaps_back_and_is_undoable(self, tmp_path, cli_install):
        apply_update("cli", self._stage(tmp_path, b"v2"), restart=False, current_version="1.0.0")

        assert self_update.rollback("2.0.0", restart=False) is True

        assert cli_install.read_bytes() == b"v1"
        assert cli_install.with_name("runway-sidecar-cli.previous").read_bytes() == b"v2"
        assert self_update.rollback_available() == "2.0.0"
        assert not cli_install.with_name("runway-sidecar-cli.rollback").exists()

    def test_rollback_without_backup_is_a_noop(self, cli_install):
        assert self_update.rollback_available() is None
        assert self_update.rollback("1.0.0", restart=False) is False
        assert cli_install.read_bytes() == b"v1"

    def test_rollback_on_a_full_disk_keeps_install_and_backup(
        self, tmp_path, cli_install, monkeypatch, caplog
    ):
        apply_update("cli", self._stage(tmp_path, b"v2"), restart=False, current_version="1.0.0")
        _fail_move(monkeypatch, errno.ENOSPC)

        assert self_update.rollback("2.0.0", restart=False) is False

        assert cli_install.read_bytes() == b"v2"
        assert cli_install.with_name("runway-sidecar-cli.previous").read_bytes() == b"v1"
        assert not cli_install.with_name("runway-sidecar-cli.rollback").exists()
        assert self_update.rollback_available() == "1.0.0"
        _assert_disk_full_reported_once(caplog, cli_install.parent)

    def test_rollback_failing_after_the_move_keeps_the_backup(
        self, tmp_path, cli_install, monkeypatch
    ):
        apply_update("cli", self._stage(tmp_path, b"v2"), restart=False, current_version="1.0.0")

        def _boom(*a, **k):
            raise OSError(errno.EIO, "chmod failed")

        monkeypatch.setattr(self_update.os, "chmod", _boom)

        assert self_update.rollback("2.0.0", restart=False) is False

        assert cli_install.read_bytes() == b"v2"
        assert cli_install.with_name("runway-sidecar-cli.previous").read_bytes() == b"v1"

    def test_rollback_unavailable_when_not_self_updatable(self, cli_install, monkeypatch):
        cli_install.with_name("runway-sidecar-cli.previous").write_bytes(b"v0")
        monkeypatch.setattr(self_update, "self_update_supported", lambda: False)
        assert self_update.rollback_available() is None
        assert self_update.rollback("1.0.0", restart=False) is False


class TestWindowsSwapScript:
    def _script(self, **kw):
        base = pathlib.PureWindowsPath(r"C:\Users\u\AppData\Local\Programs\Runway Sidecar")
        return self_update._windows_swap_script(
            4242,
            base / "RunwaySidecar.exe",
            base / "RunwaySidecar.new.exe",
            base / "RunwaySidecar.exe.previous",
            previous_version_path=self_update._previous_version_path,
            version_suffix=self_update._VERSION_SUFFIX,
            windows_transaction_path=self_update._windows_transaction_path,
            uninstall_key=self_update._WIN_UNINSTALL_KEY,
            **kw,
        )

    def test_keeps_previous_and_refreshes_display_version(self):
        script = self._script(restart=True, display_version="2.13.0")
        assert 'move /Y "' in script and 'RunwaySidecar.exe.previous" >NUL 2>&1' in script
        assert "reg query" in script
        assert '/v DisplayVersion /t REG_SZ /d "2.13.0" /f' in script
        # Only touches the installer's key, and only if it exists (portable
        # installs have none): query guards the add.
        assert "Uninstall\\Runway Sidecar" in script
        assert script.index("reg query") < script.index("reg add")
        assert 'start "" "' in script

    def test_no_registry_write_without_version(self):
        script = self._script(restart=False, display_version=None)
        assert "reg " not in script
        assert "rem no relaunch" in script

    def test_failed_replace_restores_backup(self):
        script = self._script(restart=True, display_version="2.13.0")
        recovery = script[script.index(":restore_previous") : script.index(":restore_failed")]
        assert "del " not in recovery
        assert "if not exist" in recovery
        assert (
            'move /Y "C:\\Users\\u\\AppData\\Local\\Programs\\Runway Sidecar\\RunwaySidecar.exe.previous"'
            in recovery
        )
        assert "if errorlevel 1 goto restore_failed" in recovery
        restore_failure = script[script.index(":restore_failed") : script.index(":swap_failed")]
        assert "Failed to restore previous sidecar from backup" in restore_failure
        failure_branch = script[script.index(":swap_failed") :]
        assert "if exist" in failure_branch and 'start "" "' in failure_branch
        assert "exit /b 1" in failure_branch

    def test_logs_swap_result_and_checks_each_move(self):
        script = self._script(restart=True, display_version="2.13.0")
        assert 'set "LOG=%~dp0runway-self-update.log"' in script
        assert "if %wait_attempts% GEQ 120 goto move_failed" in script
        assert "if errorlevel 1 goto restore_previous" in script
        assert "if errorlevel 1 goto restore_failed" in script
        assert "Failed to restore previous sidecar from backup" in script
        assert "Installed updated sidecar" in script
        assert "locked after %wait_attempts% move attempts" in script
        assert 'tasklist /FI "IMAGENAME eq RunwaySidecar.exe" >>"%LOG%" 2>&1' in script
        assert script.index(":move_failed") < script.index(":swap_failed")
        assert 'del "%~f0"\r\nexit /b 1' in script
        assert "Relaunch requested" not in script
        assert script.index('set "LOG=%~dp0runway-self-update.log"') < script.index("echo [")
        assert 'Self-update helper started.>"%LOG%"' in script
        assert script.index('Self-update helper started.>"%LOG%"') < script.index(
            "Waiting for sidecar PID"
        )

    def test_relaunch_uses_fresh_onefile_runtime_after_parent_releases_exe(self):
        script = self._script(restart=True, display_version=None)
        assert script.index('set "PYINSTALLER_RESET_ENVIRONMENT=1"') < script.index('start "" "')
        assert script.index(":move_original") < script.index(":install_new")
        assert "goto move_original" in script
        assert "timeout /t" not in script

    def test_windows_helper_spawn_failure_is_reported(self, tmp_path, monkeypatch, caplog):
        helper = tmp_path / "runway-self-update.bat"
        incoming = tmp_path / "RunwaySidecar.new.exe"
        incoming.write_bytes(b"staged update")

        def fail_spawn(*_args, **_kwargs):
            raise OSError("cmd.exe unavailable")

        monkeypatch.setattr(self_update.subprocess, "Popen", fail_spawn)
        assert (
            self_update._apply_windows(
                tmp_path / "RunwaySidecar.exe",
                incoming,
                restart=False,
            )
            is False
        )
        assert not helper.exists()
        assert not incoming.exists()
        assert "Could not start Windows self-update helper" in caplog.text
        assert "cmd.exe unavailable" in caplog.text

    def test_windows_helper_launch_quotes_path_and_hides_console(self, tmp_path, monkeypatch):
        install_dir = tmp_path / "Runway Sidecar"
        install_dir.mkdir()
        install = install_dir / "RunwaySidecar.exe"
        incoming = install_dir / "RunwaySidecar.new.exe"
        calls = []
        monkeypatch.setattr(self_update.subprocess, "Popen", lambda *a, **kw: calls.append((a, kw)))

        assert self_update._apply_windows(install, incoming, restart=False)
        (args, kwargs) = calls[0]
        command_processor = (
            pathlib.Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "cmd.exe"
        )
        # cmd /s strips the outer repair pair while keeping a spaced batch path quoted.
        assert (
            args[0]
            == f'"{command_processor}" /d /s /c ""{install_dir / "runway-self-update.bat"}""'
        )
        assert kwargs["executable"] == str(command_processor)
        assert kwargs["creationflags"] & 0x08000000

    def test_version_label_is_not_committed_before_native_swap(self, tmp_path, monkeypatch):
        install = tmp_path / "RunwaySidecar.exe"
        version = self_update._previous_version_path(install)
        version.write_text("1.0.0\n")
        monkeypatch.setattr(self_update.subprocess, "Popen", lambda *a, **kw: None)
        assert self_update._apply_windows(
            install, tmp_path / "incoming", restart=False, backup_version="2.0.0"
        )
        assert version.read_text().strip() == "1.0.0"
        pending = install.with_name(install.name + ".previous.pending.version")
        assert pending.read_text().strip() == "2.0.0"

    def test_the_pid_lock_is_released_before_the_process_exits(self, tmp_path, monkeypatch):
        """A Windows update ends in os._exit, which skips atexit.

        The single-instance lock therefore has to be released explicitly, or the
        relaunched sidecar reads the outgoing (dead) PID from it, reports
        "another sidecar is already running" and exits.
        """
        from scripts import sidecar

        pid_file = tmp_path / "sidecar.pid"
        monkeypatch.setattr(sidecar, "get_pid_file_path", lambda: pid_file)
        assert sidecar.write_pid_file() is True
        assert pid_file.exists()

        monkeypatch.setattr(self_update, "_PRE_EXEC_HOOKS", [])
        monkeypatch.setattr(self_update.subprocess, "Popen", lambda *a, **kw: None)
        self_update.register_pre_exec_hook(sidecar.remove_pid_file)

        class _ExitError(Exception):
            """Stands in for the process exit the real path performs."""

        def fake_exit(code):
            raise _ExitError(code)

        monkeypatch.setattr(self_update.os, "_exit", fake_exit)
        try:
            with pytest.raises(_ExitError):
                self_update._apply_windows(
                    tmp_path / "RunwaySidecar.exe",
                    tmp_path / "RunwaySidecar.new.exe",
                    restart=True,
                )
            assert not pid_file.exists()
        finally:
            sidecar.remove_pid_file()

    def test_failed_helper_spawn_preserves_rollback_backup(self, tmp_path, monkeypatch):
        install = tmp_path / "RunwaySidecar.exe"
        install.write_bytes(b"current")
        previous = self_update._previous_path(install)
        previous.write_bytes(b"backup")
        self_update._previous_version_path(install).write_text("1.0.0\n")
        monkeypatch.setattr(self_update, "self_update_supported", lambda: True)
        monkeypatch.setattr(self_update, "_install_path", lambda: install)
        monkeypatch.setattr(self_update, "_sidecar_dir", lambda: tmp_path / "config")
        monkeypatch.setattr(self_update.sys, "platform", "win32")

        def fail_spawn(*args, **kwargs):
            raise OSError("fixture spawn failure")

        monkeypatch.setattr(self_update.subprocess, "Popen", fail_spawn)
        assert self_update.rollback("2.0.0", restart=False) is False
        assert install.read_bytes() == b"current"
        assert previous.read_bytes() == b"backup"
        assert self_update.rollback_available() == "1.0.0"
        assert not install.with_name(install.name + ".rollback").exists()

    def test_failed_helper_write_cleanup_does_not_prevent_backup_restore(
        self, tmp_path, monkeypatch
    ):
        install = tmp_path / "RunwaySidecar.exe"
        install.write_bytes(b"current")
        previous = self_update._previous_path(install)
        previous.write_bytes(b"backup")
        self_update._previous_version_path(install).write_text("1.0.0\n")
        monkeypatch.setattr(self_update, "self_update_supported", lambda: True)
        monkeypatch.setattr(self_update, "_install_path", lambda: install)
        monkeypatch.setattr(self_update, "_sidecar_dir", lambda: tmp_path / "config")
        monkeypatch.setattr(self_update.sys, "platform", "win32")
        write = pathlib.Path.write_text
        unlink = pathlib.Path.unlink

        def locked_write(path, *args, **kwargs):
            if path.name == "runway-self-update.bat":
                raise PermissionError("fixture locked helper")
            return write(path, *args, **kwargs)

        def locked_unlink(path, *args, **kwargs):
            if path.name == "runway-self-update.bat":
                raise PermissionError("fixture locked helper")
            return unlink(path, *args, **kwargs)

        monkeypatch.setattr(pathlib.Path, "write_text", locked_write)
        monkeypatch.setattr(pathlib.Path, "unlink", locked_unlink)
        assert self_update.rollback("2.0.0", restart=False) is False
        assert install.read_bytes() == b"current"
        assert previous.read_bytes() == b"backup"
        assert self_update.rollback_available() == "1.0.0"


class TestPreExecHooks:
    """execve keeps the PID and skips atexit: cleanup must run just before it."""

    @pytest.fixture(autouse=True)
    def _clean_hooks(self, monkeypatch):
        monkeypatch.setattr(self_update, "_PRE_EXEC_HOOKS", [])

    def test_hooks_run_after_the_lock_release_and_before_exec(self, monkeypatch, tmp_path):
        calls: list[str] = []
        self_update.register_pre_exec_hook(lambda: calls.append("hook"))
        monkeypatch.setattr(self_update, "_release_lock", lambda: calls.append("lock"))
        monkeypatch.setattr(self_update.os, "execve", lambda path, argv, env: calls.append("exec"))
        self_update._relaunch_posix("cli", tmp_path / "x")
        assert calls == ["lock", "hook", "exec"]

    def test_registration_is_idempotent(self):
        def hook():
            pass

        self_update.register_pre_exec_hook(hook)
        self_update.register_pre_exec_hook(hook)
        assert [h for h, _ in self_update._PRE_EXEC_HOOKS] == [hook]

    def test_a_failing_hook_does_not_block_the_exec_or_later_hooks(
        self, monkeypatch, tmp_path, caplog
    ):
        calls: list[str] = []

        def boom():
            raise RuntimeError("nope")

        self_update.register_pre_exec_hook(boom)
        self_update.register_pre_exec_hook(lambda: calls.append("second"))
        monkeypatch.setattr(self_update, "_release_lock", lambda: None)
        monkeypatch.setattr(self_update.os, "execve", lambda path, argv, env: calls.append("exec"))
        self_update._relaunch_posix("cli", tmp_path / "x")
        assert calls == ["second", "exec"]
        assert "Pre-exec hook" in caplog.text

    def test_the_tray_relaunch_does_not_run_cli_hooks(self, monkeypatch, tmp_path):
        ran: list[str] = []
        self_update.register_pre_exec_hook(lambda: ran.append("hook"))
        monkeypatch.setattr(self_update, "_release_lock", lambda: None)
        monkeypatch.setattr(self_update.subprocess, "Popen", lambda *a, **k: None)
        monkeypatch.setattr(self_update.os, "_exit", lambda code: ran.append("exit"))
        self_update._relaunch_posix("tray", tmp_path / "tray")
        assert ran == ["exit"]

    def test_the_sidecar_pid_file_is_gone_by_the_time_of_exec(self, monkeypatch, tmp_path):
        """End to end: the real remove_pid_file hook leaves nothing for the new image to trip on."""
        from scripts import sidecar

        pid_file = tmp_path / "sidecar.pid"
        monkeypatch.setattr(sidecar, "get_pid_file_path", lambda: pid_file)
        assert sidecar.write_pid_file() is True
        assert pid_file.exists()
        self_update.register_pre_exec_hook(sidecar.remove_pid_file)

        seen: dict[str, bool] = {}
        monkeypatch.setattr(self_update, "_release_lock", lambda: None)
        monkeypatch.setattr(
            self_update.os,
            "execve",
            lambda path, argv, env: seen.update(pid_file=pid_file.exists()),
        )
        self_update._relaunch_posix("cli", tmp_path / "x")

        assert seen == {"pid_file": False}
        # …and the re-exec'd image (same PID) can claim it again.
        assert sidecar.write_pid_file() is True
        sidecar.remove_pid_file()


class TestFreshRuntimeOnRelaunch:
    """A relaunched onefile build must unpack its own runtime, not reuse the old _MEI dir."""

    @pytest.fixture(autouse=True)
    def _env(self, monkeypatch):
        monkeypatch.setattr(self_update, "_PRE_EXEC_HOOKS", [])
        monkeypatch.setattr(self_update, "_release_lock", lambda: None)
        monkeypatch.setenv("_PYI_APPLICATION_HOME_DIR", "/opt/x/tmp/_MEIold")
        monkeypatch.setenv("_PYI_ARCHIVE_FILE", "/opt/x/runway-sidecar-cli")
        monkeypatch.setenv("KEEP_ME", "1")

    @staticmethod
    def _assert_fresh(env):
        assert env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
        assert not [k for k in env if k.startswith("_PYI_")]
        assert env["KEEP_ME"] == "1"

    def test_cli_exec_gets_a_scrubbed_env(self, monkeypatch, tmp_path):
        seen: dict = {}
        monkeypatch.setattr(self_update.os, "execve", lambda path, argv, env: seen.update(env=env))
        self_update._relaunch_posix("cli", tmp_path / "x")
        self._assert_fresh(seen["env"])

    def test_linux_tray_spawn_gets_a_scrubbed_env(self, monkeypatch, tmp_path):
        seen: dict = {}
        monkeypatch.setattr(self_update.sys, "platform", "linux")
        monkeypatch.setattr(self_update.subprocess, "Popen", lambda *a, **k: seen.update(k))
        monkeypatch.setattr(self_update.os, "_exit", lambda code: None)
        self_update._relaunch_posix("tray", tmp_path / "tray")
        self._assert_fresh(seen["env"])

    def test_macos_open_spawn_gets_a_scrubbed_env(self, monkeypatch, tmp_path):
        seen: dict = {}
        monkeypatch.setattr(self_update.sys, "platform", "darwin")
        monkeypatch.setattr(
            self_update.subprocess, "Popen", lambda *a, **k: seen.update(k, argv=a[0])
        )
        monkeypatch.setattr(self_update.os, "_exit", lambda code: None)
        self_update._relaunch_posix("tray", tmp_path / "tray")
        assert seen["argv"][:2] == ["open", "-n"]
        self._assert_fresh(seen["env"])

    def test_cleanup_runs_before_exec(self, monkeypatch, tmp_path):
        download = tmp_path / "runway-update-x"
        download.mkdir()
        gone_at_exec: list[bool] = []
        monkeypatch.setattr(
            self_update.os, "execve", lambda p, a, e: gone_at_exec.append(not download.exists())
        )
        self_update._relaunch_posix("cli", tmp_path / "x", cleanup=lambda: shutil.rmtree(download))
        assert gone_at_exec == [True]

    def test_a_failing_cleanup_does_not_block_the_exec(self, monkeypatch, tmp_path, caplog):
        calls: list[str] = []
        monkeypatch.setattr(self_update.os, "execve", lambda p, a, e: calls.append("exec"))

        def boom():
            raise OSError("rmtree failed")

        self_update._relaunch_posix("cli", tmp_path / "x", cleanup=boom)
        assert calls == ["exec"]
        assert "Pre-relaunch cleanup" in caplog.text


class TestRetiredRuntimeHandOff:
    def test_execve_env_names_the_runtime_being_abandoned(self, monkeypatch, tmp_path):
        runtime = tmp_path / "_MEIabc123"
        runtime.mkdir()
        monkeypatch.setattr(self_update.sys, "frozen", True, raising=False)
        monkeypatch.setattr(self_update.sys, "_MEIPASS", str(runtime), raising=False)
        monkeypatch.setattr(self_update, "_release_lock", lambda: None)
        seen: dict = {}
        monkeypatch.setattr(self_update.os, "execve", lambda p, a, e: seen.update(env=e))
        self_update._relaunch_posix("cli", tmp_path / "x")
        assert seen["env"]["RUNWAY_RETIRED_MEIPASS"] == str(runtime)

    def test_the_tray_spawn_does_not_hand_off_a_runtime(self, monkeypatch, tmp_path):
        runtime = tmp_path / "_MEIabc123"
        runtime.mkdir()
        monkeypatch.setattr(self_update.sys, "frozen", True, raising=False)
        monkeypatch.setattr(self_update.sys, "_MEIPASS", str(runtime), raising=False)
        monkeypatch.setattr(self_update.sys, "platform", "linux")
        monkeypatch.setattr(self_update, "_release_lock", lambda: None)
        seen: dict = {}
        monkeypatch.setattr(self_update.subprocess, "Popen", lambda *a, **k: seen.update(k))
        monkeypatch.setattr(self_update.os, "_exit", lambda code: None)
        self_update._relaunch_posix("tray", tmp_path / "tray")
        assert "RUNWAY_RETIRED_MEIPASS" not in seen["env"]


OWN_CMDLINE = b"/opt/runway-sidecar/runway-sidecar-cli\0--daemon\0"
SERVICE_CGROUP = "0::/system.slice/runway-sidecar.service\n"
USER_CGROUP = "0::/user.slice/user-1000.slice/user@1000.service/app.slice/runway.service\n"


class TestSystemdSupervision:
    """Exit for systemd only when it is demonstrably our direct supervisor."""

    @pytest.fixture
    def probe(self, monkeypatch, tmp_path):
        monkeypatch.setattr(self_update.sys, "platform", "linux")
        monkeypatch.setenv("INVOCATION_ID", "abc")
        monkeypatch.setattr(self_update.os, "getppid", lambda: 4242)
        cgroup = tmp_path / "cgroup"
        cgroup.write_text(SERVICE_CGROUP)
        real_path = self_update.pathlib.Path
        proc_root = tmp_path / "proc"
        (proc_root / "self").mkdir(parents=True)
        (proc_root / "self" / "cmdline").write_bytes(OWN_CMDLINE)

        def fake_path(p):
            if str(p) == "/proc/self/cgroup":
                return cgroup
            if str(p).startswith("/proc/"):
                return real_path(proc_root / str(p)[len("/proc/") :])
            return real_path(p)

        monkeypatch.setattr(self_update.pathlib, "Path", fake_path)
        calls: list[list[str]] = []

        def add_proc(pid, ppid, cmdline=OWN_CMDLINE, comm="runway-sidecar-cli"):
            (proc_root / str(pid)).mkdir(exist_ok=True)
            (proc_root / str(pid) / "cmdline").write_bytes(cmdline)
            (proc_root / str(pid) / "stat").write_text(f"{pid} ({comm}) S {ppid} 1 1 0 -1\n")

        def configure(*, main_pid="4242", restart="always", returncode=0, raises=None, cg=None):
            if cg is not None:
                cgroup.write_text(cg)

            def run(cmd, **kwargs):
                calls.append(cmd)
                assert kwargs["timeout"] == self_update._SYSTEMCTL_TIMEOUT_S
                if raises:
                    raise raises
                out = f"MainPID={main_pid}\nRestart={restart}\n"
                return self_update.subprocess.CompletedProcess(cmd, returncode, out, "")

            monkeypatch.setattr(self_update.subprocess, "run", run)
            return calls

        configure.proc = add_proc  # type: ignore[attr-defined]
        return configure

    def test_restart_always_exits_zero(self, probe):
        probe(restart="always")
        assert self_update._systemd_restart_exit_code() == 0

    def test_restart_on_failure_exits_nonzero(self, probe):
        probe(restart="on-failure")
        assert self_update._systemd_restart_exit_code() == 75

    def test_a_policy_that_does_not_respawn_falls_back(self, probe):
        probe(restart="no")
        assert self_update._systemd_restart_exit_code() is None

    def test_invocation_id_without_matching_main_pid_falls_back(self, probe):
        """Started from a shell inside some other service: exiting would just kill us."""
        probe(main_pid="999", restart="always")
        assert self_update._systemd_restart_exit_code() is None

    def test_a_chain_nested_by_earlier_execve_updates_exits(self, probe):
        """MainPID -> stale bootloader -> us: what every pre-#570 update left behind."""
        probe(main_pid="4000")
        probe.proc(4242, 4100)
        probe.proc(4100, 4000)
        assert self_update._systemd_restart_exit_code() == 0

    def test_a_comm_with_parentheses_does_not_break_the_walk(self, probe):
        probe(main_pid="4000")
        probe.proc(4242, 4000, comm="a) S 1 (b")
        assert self_update._systemd_restart_exit_code() == 0

    def test_a_foreign_process_in_the_chain_falls_back(self, probe):
        """A wrapper between us and MainPID: our exit might not end the unit."""
        probe(main_pid="4000")
        probe.proc(4242, 4000, cmdline=b"/bin/sh\0-c\0wrapper\0")
        assert self_update._systemd_restart_exit_code() is None

    def test_a_chain_that_never_reaches_main_pid_falls_back(self, probe):
        probe(main_pid="4000")
        probe.proc(4242, 1)
        assert self_update._systemd_restart_exit_code() is None

    def test_an_unreadable_proc_entry_falls_back(self, probe):
        probe(main_pid="4000")
        probe.proc(4242, 4100)  # 4100 has no /proc entry
        assert self_update._systemd_restart_exit_code() is None

    def test_a_cyclic_chain_is_capped(self, probe):
        probe(main_pid="4000")
        probe.proc(4242, 4100)
        probe.proc(4100, 4242)
        assert self_update._systemd_restart_exit_code() is None

    def test_a_malformed_stat_falls_back(self, probe):
        probe(main_pid="4000")
        probe.proc(4242, 4000)
        (self_update.pathlib.Path("/proc/4242/stat")).write_text("garbage")
        assert self_update._systemd_restart_exit_code() is None

    def test_no_invocation_id_never_probes(self, probe, monkeypatch):
        calls = probe()
        monkeypatch.delenv("INVOCATION_ID")
        assert self_update._systemd_restart_exit_code() is None
        assert calls == []

    @pytest.mark.parametrize(
        "raises",
        [
            OSError("no systemctl"),
            self_update.subprocess.TimeoutExpired("systemctl", 5),
        ],
    )
    def test_a_failing_probe_falls_back(self, probe, raises):
        probe(raises=raises)
        assert self_update._systemd_restart_exit_code() is None

    def test_a_failing_systemctl_falls_back(self, probe):
        probe(returncode=1)
        assert self_update._systemd_restart_exit_code() is None

    def test_a_non_service_cgroup_falls_back(self, probe):
        calls = probe(cg="0::/user.slice/session-3.scope\n")
        assert self_update._systemd_restart_exit_code() is None
        assert calls == []

    def test_a_user_manager_service_is_queried_with_user(self, probe):
        calls = probe(cg=USER_CGROUP)
        assert self_update._systemd_restart_exit_code() == 0
        assert calls[0][:3] == ["systemctl", "--user", "show"]
        assert calls[0][-1] == "runway.service"

    def test_a_system_service_is_not_queried_with_user(self, probe):
        calls = probe()
        self_update._systemd_restart_exit_code()
        assert calls[0][:2] == ["systemctl", "show"]
        assert calls[0][-1] == "runway-sidecar.service"

    def test_non_linux_never_probes(self, probe, monkeypatch):
        calls = probe()
        monkeypatch.setattr(self_update.sys, "platform", "darwin")
        assert self_update._systemd_restart_exit_code() is None
        assert calls == []


class TestSupervisedRelaunch:
    def test_exits_for_systemd_after_lock_hooks_and_cleanup(self, monkeypatch, tmp_path):
        calls: list = []
        monkeypatch.setattr(self_update, "_PRE_EXEC_HOOKS", [])
        self_update.register_pre_exec_hook(lambda: calls.append("hook"))
        monkeypatch.setattr(self_update, "_systemd_restart_exit_code", lambda: 0)
        monkeypatch.setattr(self_update, "_release_lock", lambda: calls.append("lock"))
        monkeypatch.setattr(self_update.os, "_exit", lambda code: calls.append(("exit", code)))
        monkeypatch.setattr(self_update.os, "execve", lambda *a: calls.append("execve"))
        self_update._relaunch_posix("cli", tmp_path / "x", cleanup=lambda: calls.append("clean"))
        assert calls[:3] == ["lock", "hook", "clean"]
        assert ("exit", 0) in calls
        assert "execve" not in calls

    def test_falls_back_to_execve_without_a_supervisor(self, monkeypatch, tmp_path):
        calls: list = []
        monkeypatch.setattr(self_update, "_PRE_EXEC_HOOKS", [])
        monkeypatch.setattr(self_update, "_systemd_restart_exit_code", lambda: None)
        monkeypatch.setattr(self_update, "_release_lock", lambda: None)
        monkeypatch.setattr(self_update.os, "_exit", lambda code: calls.append("exit"))
        monkeypatch.setattr(self_update.os, "execve", lambda *a: calls.append("execve"))
        self_update._relaunch_posix("cli", tmp_path / "x")
        assert calls == ["execve"]


class TestRecoverStrandedRollback:
    @pytest.fixture
    def install(self, monkeypatch, tmp_path):
        exe = tmp_path / "runway-sidecar-cli"
        exe.write_bytes(b"current")
        monkeypatch.setattr(self_update, "_is_frozen", lambda: True)
        monkeypatch.setattr(self_update, "_install_path", lambda: exe)
        return exe

    @staticmethod
    def _age(path: pathlib.Path) -> float:
        # ctime cannot be set; judge "old enough" by moving the clock instead.
        return path.lstat().st_ctime + 3600

    def test_restores_the_backup_when_previous_is_missing(self, install):
        stranded = install.with_name(install.name + ".rollback")
        stranded.write_bytes(b"backup")
        self_update.recover_stranded_rollback(now=self._age(stranded))
        assert not stranded.exists()
        assert install.with_name(install.name + ".previous").read_bytes() == b"backup"

    def test_drops_the_duplicate_when_previous_exists(self, install):
        stranded = install.with_name(install.name + ".rollback")
        stranded.write_bytes(b"dup")
        previous = install.with_name(install.name + ".previous")
        previous.write_bytes(b"keep")
        assert self_update.recover_stranded_rollback(now=self._age(stranded)) == 3
        assert not stranded.exists()
        assert previous.read_bytes() == b"keep"

    def test_leaves_a_rollback_that_may_still_be_running(self, install):
        stranded = install.with_name(install.name + ".rollback")
        stranded.write_bytes(b"backup")
        self_update.recover_stranded_rollback()
        assert stranded.exists()

    def test_noop_when_nothing_is_stranded(self, install):
        assert self_update.recover_stranded_rollback() == 0

    def test_noop_when_not_frozen(self, install, monkeypatch):
        monkeypatch.setattr(self_update, "_is_frozen", lambda: False)
        stranded = install.with_name(install.name + ".rollback")
        stranded.write_bytes(b"backup")
        self_update.recover_stranded_rollback(now=self._age(stranded))
        assert stranded.exists()


class TestWindowsTransactionRecovery:
    @pytest.fixture
    def transaction(self, tmp_path, monkeypatch):
        install = tmp_path / "RunwaySidecar.exe"
        install.write_bytes(b"replacement")
        previous = self_update._previous_path(install)
        previous.write_bytes(b"original")
        self_update._previous_version_path(install).write_text("old-backup-version\n")
        record = {
            "original": {
                "sha256": hashlib.sha256(b"original").hexdigest(),
                "version": "original-version",
            },
            "incoming": {
                "sha256": hashlib.sha256(b"replacement").hexdigest(),
                "version": "replacement-version",
            },
            "previous": {
                "sha256": hashlib.sha256(b"old-backup").hexdigest(),
                "version": "old-backup-version",
            },
            "helper_pid": 12345,
        }
        self_update._write_windows_transaction(install, record)
        saved = previous.with_name(previous.name + "_old")
        saved.write_bytes(b"old-backup")
        saved.with_name(saved.name + ".version").write_text("old-backup-version\n")
        monkeypatch.setattr(self_update, "_is_frozen", lambda: True)
        monkeypatch.setattr(self_update, "_is_docker", lambda: False)
        monkeypatch.setattr(self_update, "_install_path", lambda: install)
        monkeypatch.setattr(self_update, "_windows_helper_is_alive", lambda pid: False)
        return install

    @staticmethod
    def age(install):
        return self_update._windows_transaction_path(install).stat().st_mtime + 3600

    @pytest.mark.parametrize("metadata_committed", [False, True])
    def test_recovers_interrupted_commit_and_correct_label(self, transaction, metadata_committed):
        install = transaction
        if metadata_committed:
            self_update._previous_version_path(install).write_text("original-version\n")
        assert self_update.rollback_available() == "original-version"
        self_update.recover_stranded_rollback(now=self.age(install))
        assert install.read_bytes() == b"replacement"
        assert self_update._previous_path(install).read_bytes() == b"original"
        assert self_update.rollback_available() == "original-version"
        assert not self_update._windows_transaction_path(install).exists()
        assert not install.with_name(install.name + ".previous_old").exists()

    def test_recovers_partial_restore_without_losing_prior_backup(self, transaction):
        install = transaction
        install.unlink()
        incoming = install.with_name(install.name + ".new.exe")
        incoming.write_bytes(b"replacement")
        self_update.recover_stranded_rollback(now=self.age(install))
        assert install.read_bytes() == b"original"
        assert self_update._previous_path(install).read_bytes() == b"old-backup"
        assert self_update.rollback_available() == "old-backup-version"
        assert incoming.read_bytes() == b"replacement"

    def test_recovers_interrupted_rollback_staging(self, transaction):
        install = transaction
        install.write_bytes(b"original")
        self_update._previous_path(install).unlink()
        saved = install.with_name(install.name + ".previous_old")
        saved.unlink()
        incoming = install.with_name(install.name + ".rollback")
        incoming.write_bytes(b"old-backup")
        self_update.recover_stranded_rollback(now=self.age(install))
        assert install.read_bytes() == b"original"
        assert self_update._previous_path(install).read_bytes() == b"old-backup"
        assert self_update.rollback_available() == "old-backup-version"
        assert not incoming.exists()

    @pytest.mark.parametrize(
        "reason",
        ["live-helper", "unknown-helper", "fresh", "unmatched-installed", "unmatched-saved"],
    )
    def test_preserves_unresolved_state(self, transaction, monkeypatch, reason):
        install = transaction
        now = self.age(install)
        if reason == "live-helper":
            monkeypatch.setattr(self_update, "_windows_helper_is_alive", lambda pid: True)
        elif reason == "unknown-helper":
            record = self_update._windows_transaction(install)
            record["helper_pid"] = None
            self_update._write_windows_transaction(install, record)
        elif reason == "fresh":
            now = self_update._windows_transaction_path(install).stat().st_mtime
        elif reason == "unmatched-installed":
            install.write_bytes(b"unidentified")
        else:
            install.with_name(install.name + ".previous_old").write_bytes(b"unidentified")
        before = {p.name: p.read_bytes() for p in install.parent.iterdir()}
        self_update.recover_stranded_rollback(now=now)
        assert {p.name: p.read_bytes() for p in install.parent.iterdir()} == before

    def test_unmatched_backup_does_not_inherit_stale_label(self, transaction):
        self_update._previous_path(transaction).write_bytes(b"unidentified")
        assert self_update.rollback_available() == ""

    def test_unresolved_transaction_refuses_new_rollback_before_staging(
        self, transaction, monkeypatch
    ):
        monkeypatch.setattr(self_update.sys, "platform", "win32")
        monkeypatch.setattr(self_update, "_sidecar_dir", lambda: transaction.parent / "config")
        assert self_update.rollback("replacement-version", restart=False) is False
        assert self_update._previous_path(transaction).read_bytes() == b"original"
        assert not transaction.with_name(transaction.name + ".rollback").exists()


class TestReclaimStaleState:
    def test_runs_the_sweep_and_the_rollback_recovery(self, monkeypatch):
        calls: list[str] = []
        monkeypatch.setattr(
            self_update.runtime_cleanup, "startup_cleanup", lambda: calls.append("sweep")
        )
        monkeypatch.setattr(
            self_update, "recover_stranded_rollback", lambda: calls.append("rollback") or 0
        )
        self_update.reclaim_stale_state()
        assert calls == ["sweep", "rollback"]

    def test_a_failing_rollback_recovery_never_raises(self, monkeypatch):
        def boom() -> int:
            raise OSError("nope")

        monkeypatch.setattr(self_update.runtime_cleanup, "startup_cleanup", lambda: None)
        monkeypatch.setattr(self_update, "recover_stranded_rollback", boom)
        self_update.reclaim_stale_state()


class TestExecFailureRestoresHooks:
    """If execve fails the old image keeps running: it must get back what the hooks released."""

    @pytest.fixture(autouse=True)
    def _clean_hooks(self, monkeypatch):
        monkeypatch.setattr(self_update, "_PRE_EXEC_HOOKS", [])
        monkeypatch.setattr(self_update, "_release_lock", lambda: None)

    @staticmethod
    def _failing_execv(msg):
        def execve(path, argv, env):
            raise OSError(msg)

        return execve

    def test_a_failed_execve_undoes_the_hooks_and_still_raises(self, monkeypatch, tmp_path):
        calls: list[str] = []
        self_update.register_pre_exec_hook(
            lambda: calls.append("released"), on_failure=lambda: calls.append("restored")
        )

        def failing_execv(path, argv, env):
            calls.append("exec")
            raise OSError("Exec format error")

        monkeypatch.setattr(self_update.os, "execve", failing_execv)
        with pytest.raises(OSError, match="Exec format"):
            self_update._relaunch_posix("cli", tmp_path / "x")
        assert calls == ["released", "exec", "restored"]

    def test_an_undo_is_optional_and_a_failing_undo_does_not_mask_the_error(
        self, monkeypatch, tmp_path
    ):
        def bad_undo():
            raise RuntimeError("undo broke")

        self_update.register_pre_exec_hook(lambda: None)  # no undo
        self_update.register_pre_exec_hook(lambda: None, on_failure=bad_undo)
        monkeypatch.setattr(self_update.os, "execve", self._failing_execv("denied"))
        with pytest.raises(OSError, match="denied"):
            self_update._relaunch_posix("cli", tmp_path / "x")

    def test_a_successful_execve_never_runs_the_undo(self, monkeypatch, tmp_path):
        calls: list[str] = []
        self_update.register_pre_exec_hook(lambda: None, on_failure=lambda: calls.append("undo"))
        monkeypatch.setattr(self_update.os, "execve", lambda p, a, e: None)
        self_update._relaunch_posix("cli", tmp_path / "x")
        assert calls == []

    def test_after_a_failed_execv_the_real_pid_file_is_back(self, monkeypatch, tmp_path):
        from scripts import sidecar

        pid_file = tmp_path / "sidecar.pid"
        monkeypatch.setattr(sidecar, "get_pid_file_path", lambda: pid_file)
        assert sidecar.write_pid_file() is True
        self_update.register_pre_exec_hook(
            sidecar.remove_pid_file, on_failure=sidecar.write_pid_file
        )
        monkeypatch.setattr(self_update.os, "execve", self._failing_execv("ENOEXEC"))
        with pytest.raises(OSError):
            self_update._relaunch_posix("cli", tmp_path / "x")
        assert pid_file.exists()
        sidecar.remove_pid_file()


@pytest.mark.parametrize("error,alive", [(87, False), (5, True), (6, True), (0, True)])
def test_windows_helper_unknown_status_blocks_recovery(monkeypatch, error, alive):
    import ctypes

    def open_process(*args):
        return None

    def wait(*args):
        raise AssertionError("No process handle was opened")

    def close(*args):
        raise AssertionError("No process handle was opened")

    kernel = SimpleNamespace(OpenProcess=open_process, WaitForSingleObject=wait, CloseHandle=close)
    monkeypatch.setattr(self_update, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **kw: kernel, raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: error, raising=False)
    assert self_update._windows_helper_is_alive(12345) is alive


@pytest.mark.skipif(os.name == "nt", reason="Windows cannot reclaim a lock whose handle is open")
def test_superseded_lock_lease_closes_its_descriptor(tmp_path, monkeypatch):
    """A stale reclaim in the same process must not orphan the older lease's handle."""
    monkeypatch.setattr(self_update, "_sidecar_dir", lambda: tmp_path)
    lock = tmp_path / self_update._LOCK_NAME
    older = self_update._single_flight()
    assert older.__enter__()
    older_lease = self_update._ACTIVE_LOCK_LEASE
    older_fd = older_lease[0].fileno()
    os.utime(lock, (0, 0))
    with self_update._single_flight() as reclaimed:
        assert reclaimed
        newer_lease = self_update._ACTIVE_LOCK_LEASE
        older.__exit__(None, None, None)
        with pytest.raises(OSError):
            os.fstat(older_fd)
        assert not newer_lease[0].closed
        assert lock.exists()
    assert newer_lease[0].closed
    assert not lock.exists()
