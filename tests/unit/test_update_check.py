"""Unit tests for the sidecar-side update check (scripts/sidecar_pkg/update_check.py)."""

import io
import json
import logging
import sys
import time
from email.message import Message
from unittest.mock import MagicMock, Mock, patch
from urllib import error

import pytest

from scripts.sidecar_pkg import update_check as uc
from scripts.sidecar_pkg.update_check import (
    GitHubRateLimitError,
    UpdateCheckThread,
    _edge_update,
    check_once,
    parse_channel,
)


def _urlopen_returning(payload: object):
    cm = MagicMock()
    reader = io.BytesIO(json.dumps(payload).encode())
    cm.__enter__ = MagicMock(return_value=reader)
    cm.__exit__ = MagicMock(return_value=False)
    return cm


def _make_urlopen(by_url: dict):
    """Dispatch urlopen by a substring of the requested URL; OSError otherwise."""

    def _open(req, timeout=None, context=None):
        url = getattr(req, "full_url", req)
        for key, payload in by_url.items():
            if key in url:
                return _urlopen_returning(payload)
        raise OSError("404 not found")

    return _open


# ---------------------------------------------------------------------------
# parse_channel
# ---------------------------------------------------------------------------


class TestParseChannel:
    def test_edge_version_returns_sha(self):
        assert parse_channel("1.1.0+edge.abc1234") == ("edge", "abc1234")

    def test_stable_version(self):
        assert parse_channel("1.1.0") == ("stable", None)

    def test_none(self):
        assert parse_channel(None) == ("stable", None)

    def test_edge_marker_without_sha(self):
        assert parse_channel("1.1.0+edge.") == ("edge", None)

    def test_numbered_beta_version(self):
        assert parse_channel("3.0.0-beta.1") == ("beta", None)

    @pytest.mark.parametrize(
        "version",
        [" 3.0.0-beta.1", "\ufeff3.0.0-beta.1", "vv3.0.0-beta.1"],
    )
    def test_normalizes_beta_version(self, version):
        assert parse_channel(version) == ("beta", None)


# ---------------------------------------------------------------------------
# check_once
# ---------------------------------------------------------------------------


class TestCheckOnceStable:
    def test_reports_newer_stable(self):
        opener = _make_urlopen({"releases/latest": {"tag_name": "v1.2.0"}})
        with patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=opener):
            assert check_once("1.1.0") == "v1.2.0"

    def test_none_when_up_to_date(self):
        opener = _make_urlopen({"releases/latest": {"tag_name": "v1.1.0"}})
        with patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=opener):
            assert check_once("1.1.0") is None

    def test_none_on_network_failure(self):
        with patch(
            "scripts.sidecar_pkg.update_check.request.urlopen",
            side_effect=OSError("no network"),
        ):
            assert check_once("1.1.0") is None

    def test_manual_check_reports_network_failure(self):
        with patch(
            "scripts.sidecar_pkg.update_check.request.urlopen",
            side_effect=OSError("no network"),
        ):
            with pytest.raises(OSError, match="no network"):
                check_once("1.1.0", strict=True)

    @pytest.mark.parametrize("payload", [[], "unexpected"])
    def test_malformed_stable_response_is_tolerated_or_reported(self, payload):
        opener = _make_urlopen({"releases/latest": payload})
        with patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=opener):
            assert check_once("1.1.0") is None
            with pytest.raises(ValueError, match="not an object"):
                check_once("1.1.0", strict=True)

    def test_manual_check_reports_missing_stable_tag(self):
        opener = _make_urlopen({"releases/latest": {}})
        with patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=opener):
            assert check_once("1.1.0") is None
            with pytest.raises(ValueError, match="no tag"):
                check_once("1.1.0", strict=True)


class TestCheckOnceEdge:
    @pytest.mark.parametrize("embedded_sha", ["", " ", "\t\n"])
    def test_empty_embedded_sha_is_tolerated_or_reported_without_network(
        self, embedded_sha, caplog
    ):
        response = _make_urlopen({"Runway-Sidecar-": {"sha": "bbbbbbb2222ffff"}})
        with patch(
            "scripts.sidecar_pkg.update_check.request.urlopen", side_effect=response
        ) as opener:
            assert _edge_update(embedded_sha) is None
            with pytest.raises(ValueError, match="embedded commit SHA"):
                _edge_update(embedded_sha, strict=True)
        opener.assert_not_called()
        assert "no embedded commit SHA" in caplog.text

    def test_reports_new_edge_build(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setattr(sys, "executable", "/usr/bin/RunwaySidecar")
        opener = _make_urlopen(
            {"Runway-Sidecar-Linux-edge.tar.gz.build.json": {"sha": "bbbbbbb2222ffff"}}
        )
        with patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=opener):
            result = check_once("1.1.0+edge.aaa1111")
        assert result == "edge build bbbbbbb2222f"

    def test_none_when_same_edge_build(self, monkeypatch):
        # Build sha starts with the embedded short sha → same build.
        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setattr(sys, "executable", "/usr/bin/RunwaySidecar")
        opener = _make_urlopen(
            {"Runway-Sidecar-Linux-edge.tar.gz.build.json": {"sha": "aaa1111ffffffff"}}
        )
        with patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=opener):
            assert check_once("1.1.0+edge.aaa1111") is None

    def test_decides_from_own_platform_asset_not_edge_tag(self, monkeypatch):
        # Edge tag / Linux moved to commit B, while macOS asset is still at commit A.
        opener = _make_urlopen(
            {
                "Runway-Sidecar-macOS-edge.zip.build.json": {"sha": "aaa1111ffffffff"},
                "Runway-Sidecar-Linux-edge.tar.gz.build.json": {"sha": "bbb2222ffffffff"},
                "git/refs/tags/edge": {"object": {"sha": "bbb2222ffffffff"}},
            }
        )
        monkeypatch.setattr(sys, "executable", "/Applications/Runway Sidecar")
        with patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=opener):
            monkeypatch.setattr(sys, "platform", "darwin")
            assert check_once("1.1.0+edge.aaa1111") is None

            monkeypatch.setattr(sys, "platform", "linux")
            assert check_once("1.1.0+edge.aaa1111") == "edge build bbb2222fffff"

    def test_linux_cli_uses_linux_cli_build_file(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setattr(sys, "executable", "/usr/local/bin/runway-sidecar-cli")
        opener = _make_urlopen(
            {"Runway-Sidecar-Linux-CLI-edge.tar.gz.build.json": {"sha": "bbb2222ffffffff"}}
        )
        with patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=opener):
            assert check_once("1.1.0+edge.aaa1111") == "edge build bbb2222fffff"

    def test_missing_build_file_returns_none_and_logs_info(self, monkeypatch, caplog):
        monkeypatch.setattr(sys, "platform", "darwin")

        def _not_found(req, timeout=None, context=None):
            url = getattr(req, "full_url", req)
            raise error.HTTPError(url, 404, "Not Found", Message(), None)

        with (
            caplog.at_level(logging.INFO, logger="scripts.sidecar_pkg.update_check"),
            patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=_not_found),
        ):
            assert check_once("1.1.0+edge.aaa1111") is None
            assert check_once("1.1.0+edge.aaa1111", strict=True) is None
        assert "has not been published for the newest edge commit" in caplog.text

    def test_manual_check_reports_malformed_edge_metadata(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setattr(sys, "executable", "/usr/bin/RunwaySidecar")
        opener = _make_urlopen({"Runway-Sidecar-Linux-edge.tar.gz.build.json": {}})
        with patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=opener):
            with pytest.raises(ValueError, match="no commit SHA"):
                check_once("1.1.0+edge.aaa1111", strict=True)

    def test_nonobject_edge_metadata_is_tolerated_or_reported(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setattr(sys, "executable", "/usr/bin/RunwaySidecar")
        opener = _make_urlopen({"Runway-Sidecar-Linux-edge.tar.gz.build.json": []})
        with patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=opener):
            assert check_once("1.1.0+edge.aaa1111") is None
            with pytest.raises(ValueError, match="not an object"):
                check_once("1.1.0+edge.aaa1111", strict=True)

    def test_stable_binary_on_edge_channel_falls_back_to_stable(self):
        # A stable build (no embedded sha) asked to track edge can't diff shas,
        # so it should still surface stable releases rather than go blind.
        opener = _make_urlopen({"releases/latest": {"tag_name": "v1.3.0"}})
        with patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=opener):
            assert check_once("1.1.0", channel="edge") == "v1.3.0"


_STABLE_AND_BETA = [
    {"tag_name": "v3.0.0", "prerelease": False},
    {"tag_name": "v3.0.0-beta.20", "prerelease": True},
]


class TestCheckOnceBeta:
    def test_reports_newest_numbered_beta(self):
        releases = [
            {"tag_name": "v3.0.0-beta.2", "prerelease": True},
            {"tag_name": "v3.0.0-beta.1", "prerelease": True},
            {"tag_name": "v3.0.0-rc.1", "prerelease": True},
            {"tag_name": "v2.9.0", "prerelease": False},
        ]
        opener = _make_urlopen({"releases?per_page=100": releases})
        with patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=opener):
            assert check_once("3.0.0-beta.1", channel="beta") == "v3.0.0-beta.2"

    @pytest.mark.parametrize("channel", ["beta", None])
    def test_offers_stable_release_that_supersedes_the_beta(self, channel):
        opener = _make_urlopen({"releases?per_page=100": _STABLE_AND_BETA})
        with patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=opener):
            assert check_once("3.0.0-beta.20", channel=channel) == "v3.0.0"

    def test_offers_next_beta_after_a_stable_release(self):
        releases = [{"tag_name": "v3.1.0-beta.1", "prerelease": True}, *_STABLE_AND_BETA]
        opener = _make_urlopen({"releases?per_page=100": releases})
        with patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=opener):
            assert check_once("3.0.0", channel="beta") == "v3.1.0-beta.1"

    def test_inferred_channel_of_a_stable_build_ignores_newer_betas(self):
        opener = _make_urlopen(
            {
                "releases/latest": {"tag_name": "v3.0.0"},
                "releases?per_page=100": [
                    {"tag_name": "v3.1.0-beta.1", "prerelease": True},
                    *_STABLE_AND_BETA,
                ],
            }
        )
        with patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=opener):
            assert check_once("3.0.0") is None

    def test_ignores_drafts_and_the_edge_release(self):
        releases = [
            {"tag_name": "v3.0.1", "prerelease": False, "draft": True},
            {"tag_name": "edge", "prerelease": True},
            *_STABLE_AND_BETA,
        ]
        opener = _make_urlopen({"releases?per_page=100": releases})
        with patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=opener):
            assert check_once("3.0.0", channel="beta") is None

    def test_none_when_beta_head_is_current(self):
        releases = [{"tag_name": "v3.0.0-beta.1", "prerelease": True}]
        opener = _make_urlopen({"releases?per_page=100": releases})
        with patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=opener):
            assert check_once("3.0.0-beta.1", channel="beta") is None

    def test_none_when_no_numbered_beta_exists(self):
        opener = _make_urlopen({"releases?per_page=100": []})
        with patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=opener):
            assert check_once("3.0.0-beta.1", channel="beta") is None

    def test_manual_check_reports_malformed_release_list(self):
        opener = _make_urlopen({"releases?per_page=100": {"unexpected": "object"}})
        with patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=opener):
            with pytest.raises(ValueError, match="not a list"):
                check_once("3.0.0-beta.1", channel="beta", strict=True)


class TestRecheckAfterFirstCheckIn:
    """The first update check runs before any check-in has delivered the fleet's
    auto-update flag; a check-in that changes it must trigger another check."""

    def test_poke_runs_another_check_without_waiting_the_interval(self):
        import threading

        from scripts.sidecar_pkg.update_check import UpdateCheckThread

        seen = []
        second = threading.Event()

        def on_available(desc):
            seen.append(desc)
            if len(seen) == 2:
                second.set()

        with patch("scripts.sidecar_pkg.update_check.check_once", return_value="v9"):
            t = UpdateCheckThread("1.0.0", on_update_available=on_available, interval=3600)
            t.start()
            try:
                deadline = time.monotonic() + 5
                while not seen and time.monotonic() < deadline:
                    time.sleep(0.01)
                t.poke()
                assert second.wait(5), "poke() did not trigger a second check"
            finally:
                t.stop()

    def test_stop_wakes_the_thread(self):
        from scripts.sidecar_pkg.update_check import UpdateCheckThread

        with patch("scripts.sidecar_pkg.update_check.check_once", return_value=None):
            t = UpdateCheckThread("1.0.0", interval=3600)
            t.start()
            t.stop()
            t._thread.join(5)
            assert not t._thread.is_alive()

    def test_ingest_triggers_a_recheck_when_the_fleet_flag_or_channel_changes(self, monkeypatch):
        from scripts import sidecar

        calls = []
        monkeypatch.setattr(sidecar, "_UPDATE_RECHECK", lambda: calls.append(1))
        monkeypatch.setattr(sidecar, "_AUTO_UPDATE_SERVER", False)
        monkeypatch.setattr(sidecar, "_UPDATE_CHANNEL", None)
        runner = sidecar.DaemonRunner.__new__(sidecar.DaemonRunner)

        runner._apply_ingest_instructions({"sidecar_auto_update": False}, [], False, False, False)
        assert calls == []  # nothing changed
        runner._apply_ingest_instructions({"sidecar_auto_update": True}, [], False, False, False)
        assert calls == [1]
        runner._apply_ingest_instructions({"sidecar_auto_update": True}, [], False, False, False)
        assert calls == [1]  # unchanged
        runner._apply_ingest_instructions(
            {"sidecar_auto_update": True, "sidecar_update_channel": "edge"}, [], False, False, False
        )
        assert calls == [1, 1]


class TestReportedUpdateSettings:
    """What the sidecar tells the dashboard it effectively uses."""

    def test_nothing_is_reported_before_the_first_check_in(self, monkeypatch):
        from scripts import sidecar

        monkeypatch.delenv("RUNWAY_UPDATE_CHANNEL", raising=False)
        monkeypatch.setattr(sidecar, "_UPDATE_CHANNEL", None)
        monkeypatch.setattr(sidecar, "_AUTO_UPDATE_LOCAL", None)
        monkeypatch.setattr(sidecar, "_AUTO_UPDATE_SERVER", False)
        assert sidecar._reported_update_settings() == (None, None)

    def test_the_fleet_values_are_reported_once_synced(self, monkeypatch):
        from scripts import sidecar

        monkeypatch.delenv("RUNWAY_UPDATE_CHANNEL", raising=False)
        monkeypatch.setattr(sidecar, "_UPDATE_CHANNEL", "beta")
        monkeypatch.setattr(sidecar, "_AUTO_UPDATE_LOCAL", None)
        monkeypatch.setattr(sidecar, "_AUTO_UPDATE_SERVER", True)
        assert sidecar._reported_update_settings() == ("beta", True)

    def test_local_config_and_env_win_and_are_reported_as_such(self, monkeypatch):
        from scripts import sidecar

        monkeypatch.setenv("RUNWAY_UPDATE_CHANNEL", "edge")
        monkeypatch.setattr(sidecar, "_UPDATE_CHANNEL", "stable")
        monkeypatch.setattr(sidecar, "_AUTO_UPDATE_LOCAL", False)
        monkeypatch.setattr(sidecar, "_AUTO_UPDATE_SERVER", True)
        assert sidecar._reported_update_settings() == ("edge", False)

    def test_local_auto_update_is_reported_even_before_the_first_check_in(self, monkeypatch):
        from scripts import sidecar

        monkeypatch.delenv("RUNWAY_UPDATE_CHANNEL", raising=False)
        monkeypatch.setattr(sidecar, "_UPDATE_CHANNEL", None)
        monkeypatch.setattr(sidecar, "_AUTO_UPDATE_LOCAL", True)
        assert sidecar._reported_update_settings() == (None, True)


class TestServerLogLevel:
    """The dashboard can raise the sidecar's log level without a restart."""

    def _reset(self, monkeypatch, base="INFO"):
        import logging

        from scripts import sidecar

        monkeypatch.setattr(sidecar, "_BASE_LOG_LEVEL", base)
        monkeypatch.setattr(sidecar, "_LOG_LEVEL_SERVER", None)
        root = logging.getLogger()
        monkeypatch.setattr(root, "level", logging.INFO)
        return sidecar, root

    def test_the_server_level_applies_immediately_and_null_restores_the_startup_level(
        self, monkeypatch
    ):
        import logging

        sidecar, root = self._reset(monkeypatch, base="WARNING")
        assert sidecar._apply_server_log_level("debug") is True
        assert root.level == logging.DEBUG and sidecar._effective_log_level() == "DEBUG"
        assert sidecar._apply_server_log_level("DEBUG") is False  # unchanged
        assert sidecar._apply_server_log_level(None) is True
        assert root.level == logging.WARNING and sidecar._effective_log_level() == "WARNING"

    def test_junk_falls_back_to_the_startup_level(self, monkeypatch):
        sidecar, root = self._reset(monkeypatch)
        assert sidecar._apply_server_log_level("chatty") is False
        assert sidecar._apply_server_log_level(5) is False
        assert sidecar._effective_log_level() == "INFO"

    def test_ingest_response_applies_the_level_and_an_absent_key_is_untouched(self, monkeypatch):
        sidecar, _root = self._reset(monkeypatch)
        runner = sidecar.DaemonRunner.__new__(sidecar.DaemonRunner)
        runner._apply_ingest_instructions({"log_level": "DEBUG"}, [], False, False, False)
        assert sidecar._effective_log_level() == "DEBUG"
        runner._apply_ingest_instructions({}, [], False, False, False)  # older server
        assert sidecar._effective_log_level() == "DEBUG"
        runner._apply_ingest_instructions({"log_level": None}, [], False, False, False)
        assert sidecar._effective_log_level() == "INFO"

    def test_setup_logging_records_the_configured_level_as_the_fallback(self, monkeypatch):
        import logging

        sidecar, root = self._reset(monkeypatch)
        monkeypatch.setattr(sidecar, "ensure_dirs", lambda: None)
        sidecar.setup_logging("error", False)
        try:
            assert sidecar._BASE_LOG_LEVEL == "ERROR" and root.level == logging.ERROR
            sidecar._apply_server_log_level("DEBUG")
            assert root.level == logging.DEBUG
        finally:
            monkeypatch.undo()
            logging.basicConfig(level=logging.INFO, force=True)


class TestAutoUpdateSkipReason:
    def test_it_names_where_the_off_setting_came_from(self, monkeypatch):
        from scripts import sidecar

        monkeypatch.setattr(sidecar, "_AUTO_UPDATE_LOCAL", None)
        monkeypatch.setattr(sidecar, "_AUTO_UPDATE_SERVER", False)
        assert "the fleet default" in sidecar._auto_update_skip_reason()
        monkeypatch.setattr(sidecar, "_AUTO_UPDATE_LOCAL", False)
        assert "config.json" in sidecar._auto_update_skip_reason()

    def test_there_is_no_reason_when_auto_update_is_on(self, monkeypatch):
        from scripts import sidecar

        monkeypatch.setattr(sidecar, "_AUTO_UPDATE_LOCAL", None)
        monkeypatch.setattr(sidecar, "_AUTO_UPDATE_SERVER", True)
        assert sidecar._auto_update_skip_reason() is None
        monkeypatch.setattr(sidecar, "_AUTO_UPDATE_LOCAL", True)
        monkeypatch.setattr(sidecar, "_AUTO_UPDATE_SERVER", False)
        assert sidecar._auto_update_skip_reason() is None


def _http_error(code: int, headers: dict[str, str] | None = None) -> error.HTTPError:
    msg = Message()
    for key, value in (headers or {}).items():
        msg[key] = value
    return error.HTTPError(
        "https://api.github.com/repos/s3ntin3l8/runway-ai-usage-tracker/releases/latest",
        code,
        "Rate Limit" if code in (403, 429) else "Error",
        msg,
        None,
    )


class TestUpdateCheckFailureLogging:
    def test_urlerror_logs_one_line_at_info_and_deduplicates_within_hour(self, caplog):
        now = 100.0
        thread = UpdateCheckThread("1.1.0", clock=lambda: now)

        with (
            caplog.at_level(logging.INFO, logger="scripts.sidecar_pkg.update_check"),
            patch(
                "scripts.sidecar_pkg.update_check.request.urlopen",
                side_effect=error.URLError("dns lookup failed"),
            ),
        ):
            thread._check()
            assert len(caplog.records) == 1
            record = caplog.records[0]
            assert record.levelno == logging.INFO
            assert "URLError" in record.message
            assert "dns lookup failed" in record.message
            assert record.exc_info is None

            # Second identical failure within the hour is suppressed.
            now += 1800.0
            thread._check()
            assert len(caplog.records) == 1

            # After 1 hour, the same failure is logged again.
            now += 1800.0
            thread._check()
            assert len(caplog.records) == 2

    def test_different_failure_within_hour_is_logged(self, caplog):
        now = 0.0
        thread = UpdateCheckThread("1.1.0", clock=lambda: now)

        with caplog.at_level(logging.INFO, logger="scripts.sidecar_pkg.update_check"):
            with patch(
                "scripts.sidecar_pkg.update_check.request.urlopen",
                side_effect=error.URLError("dns lookup failed"),
            ):
                thread._check()
            now += 60.0
            with patch(
                "scripts.sidecar_pkg.update_check.request.urlopen",
                side_effect=error.URLError("timed out"),
            ):
                thread._check()

        assert len(caplog.records) == 2
        assert "dns lookup failed" in caplog.records[0].message
        assert "timed out" in caplog.records[1].message

    def test_traceback_is_kept_at_debug(self, caplog):
        thread = UpdateCheckThread("1.1.0", clock=lambda: 0.0)
        with (
            caplog.at_level(logging.DEBUG, logger="scripts.sidecar_pkg.update_check"),
            patch(
                "scripts.sidecar_pkg.update_check.request.urlopen",
                side_effect=error.URLError("offline"),
            ),
        ):
            thread._check()

        info_records = [r for r in caplog.records if r.levelno == logging.INFO]
        debug_records = [r for r in caplog.records if r.levelno == logging.DEBUG]
        assert len(info_records) == 1
        assert info_records[0].exc_info is None
        assert len(debug_records) == 1
        assert debug_records[0].exc_info is not None

    @pytest.mark.parametrize("status_code", [403, 429])
    def test_rate_limit_error_logs_reset_time(self, status_code, caplog):
        thread = UpdateCheckThread("1.1.0", clock=lambda: 0.0)
        exc = _http_error(
            status_code,
            {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1700000000"},
        )
        with (
            caplog.at_level(logging.INFO, logger="scripts.sidecar_pkg.update_check"),
            patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=exc),
        ):
            thread._check()

        assert len(caplog.records) == 1
        msg = caplog.records[0].message
        assert "GitHub API rate limit reached, resets at 2023-11-14 22:13:20 UTC" in msg

    def test_rate_limit_check_once_strict_and_non_strict(self):
        exc = _http_error(
            403,
            {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1700000000"},
        )
        with patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=exc):
            assert check_once("1.1.0") is None
            with pytest.raises(
                GitHubRateLimitError,
                match="GitHub API rate limit reached, resets at 2023-11-14 22:13:20 UTC",
            ):
                check_once("1.1.0", strict=True)

    def test_403_without_zero_remaining_is_not_treated_as_rate_limit(self, caplog):
        thread = UpdateCheckThread("1.1.0", clock=lambda: 0.0)
        exc = _http_error(403, {"X-RateLimit-Remaining": "42"})
        with (
            caplog.at_level(logging.INFO, logger="scripts.sidecar_pkg.update_check"),
            patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=exc),
        ):
            thread._check()

        assert len(caplog.records) == 1
        assert "GitHub API rate limit reached" not in caplog.records[0].message
        assert "HTTPError" in caplog.records[0].message

    def test_successful_check_logs_only_the_result_line_at_info(self, caplog):
        thread = UpdateCheckThread("1.1.0", clock=lambda: 0.0)
        opener = _make_urlopen({"releases/latest": {"tag_name": "v1.1.0"}})
        with (
            caplog.at_level(logging.INFO, logger="scripts.sidecar_pkg.update_check"),
            patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=opener),
        ):
            thread._check()

        assert [r.getMessage() for r in caplog.records if r.levelno == logging.INFO] == [
            "Update check: running 1.1.0 (stable); up to date"
        ]

    @pytest.mark.parametrize(
        "reset_headers",
        [
            {"X-RateLimit-Remaining": "0"},
            {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "not-a-timestamp"},
        ],
    )
    def test_rate_limit_missing_or_invalid_reset_logs_unknown_time(self, reset_headers, caplog):
        thread = UpdateCheckThread("1.1.0", clock=lambda: 0.0)
        exc = _http_error(403, reset_headers)
        with (
            caplog.at_level(logging.INFO, logger="scripts.sidecar_pkg.update_check"),
            patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=exc),
        ):
            thread._check()

        assert len(caplog.records) == 1
        assert "GitHub API rate limit reached, resets at unknown time" in caplog.records[0].message

    def test_rate_limit_plain_dict_headers_matched_case_insensitively(self, caplog):
        thread = UpdateCheckThread("1.1.0", clock=lambda: 0.0)
        exc = error.HTTPError(
            "https://api.github.com/repos/s3ntin3l8/runway-ai-usage-tracker/releases/latest",
            403,
            "Rate Limit",
            {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1700000000"},  # type: ignore[arg-type]
            None,
        )
        with (
            caplog.at_level(logging.INFO, logger="scripts.sidecar_pkg.update_check"),
            patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=exc),
        ):
            thread._check()

        assert len(caplog.records) == 1
        assert (
            "GitHub API rate limit reached, resets at 2023-11-14 22:13:20 UTC"
            in caplog.records[0].message
        )

    def test_http_error_with_none_headers_does_not_crash(self, caplog):
        thread = UpdateCheckThread("1.1.0", clock=lambda: 0.0)
        exc = error.HTTPError(
            "https://api.github.com/repos/s3ntin3l8/runway-ai-usage-tracker/releases/latest",
            403,
            "Forbidden",
            None,  # type: ignore[arg-type]
            None,
        )
        with (
            caplog.at_level(logging.INFO, logger="scripts.sidecar_pkg.update_check"),
            patch("scripts.sidecar_pkg.update_check.request.urlopen", side_effect=exc),
        ):
            thread._check()

        assert len(caplog.records) == 1
        assert "HTTPError" in caplog.records[0].message
        assert "GitHub API rate limit reached" not in caplog.records[0].message


class TestCheckResultLog:
    def _info(self, caplog):
        return [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]

    def test_up_to_date_logs_one_line_with_the_channel(self, monkeypatch, caplog):
        monkeypatch.setattr(uc, "check_once", lambda *a, **k: None)
        thread = uc.UpdateCheckThread("3.0.0", channel_getter=lambda: "beta")
        with caplog.at_level(logging.INFO, logger=uc.__name__):
            thread._check()
        (line,) = self._info(caplog)
        assert "up to date" in line
        assert "(beta)" in line

    def test_an_update_left_alone_names_version_and_source(self, monkeypatch, caplog):
        from scripts import sidecar

        monkeypatch.setattr(sidecar, "_AUTO_UPDATE_LOCAL", False)
        monkeypatch.setattr(sidecar, "_AUTO_UPDATE_SERVER", True)
        monkeypatch.setattr(uc, "check_once", lambda *a, **k: "v3.1.0")
        thread = uc.UpdateCheckThread("3.0.0", auto_update_getter=sidecar.auto_update_decision)
        with caplog.at_level(logging.INFO, logger=uc.__name__):
            thread._check()
        (line,) = self._info(caplog)
        assert "newer build available: v3.1.0" in line
        assert "auto-update off (config.json)" in line

    def test_a_failing_source_lookup_does_not_break_the_check(self, monkeypatch):
        monkeypatch.setattr(uc, "check_once", lambda *a, **k: "v3.1.0")
        seen: list[str] = []
        uc.UpdateCheckThread(
            "3.0.0",
            on_update_available=seen.append,
            auto_update_getter=Mock(side_effect=RuntimeError("boom")),
        )._check()
        assert seen == ["v3.1.0"]

    @pytest.mark.parametrize(
        ("response", "source"),
        [
            ({"sidecar_auto_update_source": "sidecar override"}, "sidecar override"),
            ({"sidecar_auto_update_source": "fleet"}, "fleet"),
            ({}, "fleet"),
        ],
    )
    def test_the_server_says_where_its_value_came_from(self, monkeypatch, response, source):
        from scripts import sidecar

        monkeypatch.setattr(sidecar, "_AUTO_UPDATE_LOCAL", None)
        monkeypatch.setattr(sidecar, "_AUTO_UPDATE_SERVER", False)
        monkeypatch.setattr(sidecar, "_AUTO_UPDATE_SERVER_SOURCE", "fleet")
        monkeypatch.setattr(sidecar, "_UPDATE_RECHECK", None)
        runner = sidecar.DaemonRunner({"api_url": "http://x", "api_key": "k"})
        runner._apply_ingest_instructions(
            {"sidecar_auto_update": True, **response}, [], False, False, False
        )
        assert sidecar.auto_update_decision() == (True, source)


@pytest.mark.parametrize(
    ("local", "channel", "expected"),
    [
        (None, None, None),
        (None, "stable", (True, "fleet")),
        (False, None, (False, "config.json")),
    ],
)
def test_auto_update_is_not_logged_before_the_first_check_in(
    monkeypatch, caplog, local, channel, expected
):
    from scripts import sidecar

    monkeypatch.setattr(sidecar, "_AUTO_UPDATE_LOCAL", local)
    monkeypatch.setattr(sidecar, "_AUTO_UPDATE_SERVER", True)
    monkeypatch.setattr(sidecar, "_AUTO_UPDATE_SERVER_SOURCE", "fleet")
    monkeypatch.setattr(sidecar, "_UPDATE_CHANNEL", channel)
    monkeypatch.setattr(uc, "check_once", lambda *a, **k: None)
    thread = uc.UpdateCheckThread("3.0.0", auto_update_getter=sidecar.logged_auto_update_decision)
    with caplog.at_level(logging.INFO, logger=uc.__name__):
        thread._check()
    (record,) = caplog.records
    assert sidecar.logged_auto_update_decision() == expected
    assert ("auto-update" in record.getMessage()) == (expected is not None)


def test_tray_checker_logs_the_result_too(monkeypatch, caplog):
    from sidecar_app import updater

    monkeypatch.setattr(updater, "check_once", lambda *a, **k: None)
    monkeypatch.setattr(updater, "_resolve_channel", lambda: "edge")
    checker = updater.UpdateChecker(Mock(), auto_update_getter=lambda: (True, "fleet"))
    with caplog.at_level(logging.INFO, logger=updater.__name__):
        checker.check_now()
    (record,) = caplog.records
    assert "(edge); up to date; auto-update on (fleet)" in record.getMessage()
