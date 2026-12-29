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
from tests.unit._self_update_helpers import (
    _no_real_systemd_probe,  # noqa: F401
)

pytestmark = pytest.mark.usefixtures("_no_real_systemd_probe")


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


def _cross_device(monkeypatch):
    """Renames between directories fail with ``EXDEV``, as from a tmpfs ``/tmp``."""
    real_rename = os.rename

    def _rename(src, dst):
        if pathlib.Path(src).parent != pathlib.Path(dst).parent:
            raise OSError(errno.EXDEV, "cross-device link")
        real_rename(src, dst)

    monkeypatch.setattr(self_update.os, "rename", _rename)


def _fail_copy(monkeypatch, code, exc=None):
    """A cross-device copy leaves a partial destination behind, then raises."""
    monkeypatch.setattr(self_update, "_last_skip_reason", None)
    _cross_device(monkeypatch)

    def _copy(src, dst, **kwargs):
        dst = pathlib.Path(dst)
        if pathlib.Path(src).is_dir():
            (dst / "Contents").mkdir(parents=True)
            (dst / "Contents" / "partial").write_bytes(b"par")
        else:
            dst.write_bytes(b"par")
        raise exc or OSError(code, os.strerror(code))

    monkeypatch.setattr(self_update.shutil, "copy2", _copy)
    monkeypatch.setattr(self_update.shutil, "copytree", _copy)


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
        assert [p.name for p in install.parent.iterdir()] == [install.name]

    @pytest.mark.parametrize("app", [False, True])
    @pytest.mark.parametrize("code", [errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)])
    def test_full_disk(self, tmp_path, monkeypatch, caplog, app, code):
        install, binary, staged = self._install(tmp_path, monkeypatch, app=app)
        _fail_copy(monkeypatch, code)

        assert apply_update("tray", staged, restart=False) is False

        self._assert_restored(install, binary)
        _assert_disk_full_reported_once(caplog, install.parent)

    def test_full_disk_during_a_bundle_copy(self, tmp_path, monkeypatch, caplog):
        # What copytree really raises: no errno, only each file's error text.
        install, binary, staged = self._install(tmp_path, monkeypatch, app=True)
        why = str(OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), "x"))
        _fail_copy(monkeypatch, errno.ENOSPC, shutil.Error([("src", "dst", why)]))

        assert apply_update("tray", staged, restart=False) is False

        self._assert_restored(install, binary)
        _assert_disk_full_reported_once(caplog, install.parent)

    @pytest.mark.parametrize("code", [errno.EIO, errno.EACCES])
    def test_other_errors_restore_without_a_disk_report(self, tmp_path, monkeypatch, caplog, code):
        install, binary, staged = self._install(tmp_path, monkeypatch, app=False)
        _fail_copy(monkeypatch, code)

        assert apply_update("tray", staged, restart=False) is False

        self._assert_restored(install, binary)
        assert "disk space" not in caplog.text
        assert self_update.last_skip_reason() is None

    @pytest.mark.parametrize("app", [False, True])
    def test_cross_device_update_installs(self, tmp_path, monkeypatch, app):
        install, binary, staged = self._install(tmp_path, monkeypatch, app=app)
        _cross_device(monkeypatch)

        assert apply_update("tray", staged, restart=False) is True

        assert binary.read_bytes() == b"v2"
        assert sorted(p.name for p in install.parent.iterdir()) == [
            install.name,
            install.name + ".previous",
            install.name + ".previous.version",
        ]

    @pytest.mark.parametrize("app", [False, True])
    def test_killed_copy_leaves_the_old_build(self, tmp_path, monkeypatch, app):
        install, binary, staged = self._install(tmp_path, monkeypatch, app=app)
        # BaseException: nothing in the swap gets to clean up, as with a real kill.
        _fail_copy(monkeypatch, errno.EIO, KeyboardInterrupt())

        with pytest.raises(KeyboardInterrupt):
            apply_update("tray", staged, restart=False)

        assert binary.read_bytes() == b"v1"
        leftover = install.with_name(f"{install.name}.staging-{os.getpid()}")
        assert leftover.exists()

        monkeypatch.setattr(self_update, "_is_frozen", lambda: True)
        monkeypatch.setattr(self_update.runtime_cleanup, "startup_cleanup", lambda: None)
        self_update.reclaim_stale_state()

        assert not leftover.exists()
        assert binary.read_bytes() == b"v1"

    @pytest.mark.parametrize("alive", [False, True])
    def test_start_keeps_only_a_live_writers_copy(self, tmp_path, monkeypatch, alive):
        install, binary, _staged = self._install(tmp_path, monkeypatch, app=False)
        other = install.with_name(f"{install.name}.staging-{os.getpid() + 1}")
        other.write_bytes(b"par")
        monkeypatch.setattr(self_update, "_is_frozen", lambda: True)
        monkeypatch.setattr(self_update, "_windows_helper_is_alive", lambda pid: alive)
        monkeypatch.setattr(self_update.runtime_cleanup, "startup_cleanup", lambda: None)

        self_update.reclaim_stale_state()

        assert other.exists() is alive
        assert binary.read_bytes() == b"v1"

    def test_next_update_removes_an_older_leftover(self, tmp_path, monkeypatch):
        install, binary, staged = self._install(tmp_path, monkeypatch, app=True)
        leftover = install.with_name(f"{install.name}.staging-{os.getpid() + 1}")
        (leftover / "Contents").mkdir(parents=True)

        assert apply_update("tray", staged, restart=False) is True

        assert not leftover.exists()
        assert binary.read_bytes() == b"v2"

    def test_failing_to_move_the_original_aside_leaves_it(self, tmp_path, monkeypatch):
        install, binary, staged = self._install(tmp_path, monkeypatch, app=False)

        real_rename = os.rename

        def _rename(src, dst):
            if pathlib.Path(src) == install:
                raise OSError(errno.EIO, "rename failed")
            real_rename(src, dst)

        monkeypatch.setattr(self_update.os, "rename", _rename)

        assert apply_update("tray", staged, restart=False) is False
        assert binary.read_bytes() == b"v1"
        assert [p.name for p in install.parent.iterdir()] == [install.name]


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
        monkeypatch.setattr(self_update, "_last_skip_reason", None)

        def _full(fd):
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

        monkeypatch.setattr(self_update.os, "fsync", _full)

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

    def test_killed_rollback_keeps_the_backup_outside_the_staging_name(
        self, tmp_path, cli_install, monkeypatch
    ):
        # Leftover staging siblings are deleted, so the only backup must never be one.
        apply_update("cli", self._stage(tmp_path, b"v2"), restart=False, current_version="1.0.0")

        def _kill(fd):
            raise KeyboardInterrupt

        monkeypatch.setattr(self_update.os, "fsync", _kill)

        with pytest.raises(KeyboardInterrupt):
            self_update.rollback("2.0.0", restart=False)

        assert cli_install.read_bytes() == b"v2"
        assert cli_install.with_name("runway-sidecar-cli.rollback").read_bytes() == b"v1"

    def test_rollback_unavailable_when_not_self_updatable(self, cli_install, monkeypatch):
        cli_install.with_name("runway-sidecar-cli.previous").write_bytes(b"v0")
        monkeypatch.setattr(self_update, "self_update_supported", lambda: False)
        assert self_update.rollback_available() is None
        assert self_update.rollback("1.0.0", restart=False) is False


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

    def test_the_tray_relaunch_releases_the_pid_file_before_spawning(self, monkeypatch, tmp_path):
        ran: list[str] = []
        self_update.register_pre_exec_hook(lambda: ran.append("hook"))
        monkeypatch.setattr(self_update, "_release_lock", lambda: None)
        monkeypatch.setattr(self_update.subprocess, "Popen", lambda *a, **k: ran.append("spawn"))
        monkeypatch.setattr(self_update.os, "_exit", lambda code: ran.append("exit"))
        self_update._relaunch_posix("tray", tmp_path / "tray")
        assert ran == ["hook", "spawn", "exit"]

    def test_a_failed_tray_spawn_takes_the_pid_file_back(self, monkeypatch, tmp_path):
        ran: list[str] = []
        self_update.register_pre_exec_hook(
            lambda: ran.append("hook"), on_failure=lambda: ran.append("undo")
        )

        def refuse(*args, **kwargs):
            raise OSError("spawn refused")

        monkeypatch.setattr(self_update.subprocess, "Popen", refuse)
        with pytest.raises(OSError, match="spawn refused"):
            self_update._relaunch_posix("tray", tmp_path / "tray")
        assert ran == ["hook", "undo"]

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
