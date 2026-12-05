"""`make demo` holds DEMO_READY until the server's Data Health scan is in.

Without it the first page to ask for the report started the scan and got
`scanning` with no checks, so the Home banners that report drives came and went
between visual-check runs.
"""

from __future__ import annotations

import io
import json
from collections.abc import Iterator

import pytest

from scripts.demo import instance


def _serve(monkeypatch: pytest.MonkeyPatch, reports: list[dict]) -> list[str]:
    answers: Iterator[dict] = iter(reports)
    asked: list[str] = []

    def fake_urlopen(url: str, timeout: float) -> io.BytesIO:
        asked.append(url)
        return io.BytesIO(json.dumps(next(answers)).encode())

    monkeypatch.setattr(instance.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(instance.time, "sleep", lambda s: None)
    return asked


def test_waits_until_the_scan_has_finished(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = _serve(
        monkeypatch,
        [
            {"scanning": True, "checks": [], "scan_error": None, "last_scanned_at": None},
            {"scanning": True, "checks": [], "scan_error": None, "last_scanned_at": None},
            {"scanning": False, "checks": [], "scan_error": None, "last_scanned_at": "t"},
        ],
    )

    instance._wait_for_data_health("http://127.0.0.1:1")

    assert asked == ["http://127.0.0.1:1/api/v1/system/data-health/"] * 3


def test_a_report_that_was_never_scanned_is_not_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    # Not scanning yet is not the same as scanned: keep asking until there is a result.
    asked = _serve(
        monkeypatch,
        [
            {"scanning": False, "checks": [], "scan_error": None, "last_scanned_at": None},
            {"scanning": False, "checks": [], "scan_error": None, "last_scanned_at": "t"},
        ],
    )

    instance._wait_for_data_health("http://127.0.0.1:1")

    assert len(asked) == 2


def test_a_failed_scan_stops_the_demo(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(
        monkeypatch,
        [{"scanning": False, "checks": [], "scan_error": "boom", "last_scanned_at": None}],
    )

    with pytest.raises(RuntimeError, match="boom"):
        instance._wait_for_data_health("http://127.0.0.1:1")


def test_a_scan_that_never_finishes_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    scanning = {"scanning": True, "checks": [], "scan_error": None, "last_scanned_at": None}
    _serve(monkeypatch, [scanning] * 100)
    clock = iter(range(0, 1000, 10))
    monkeypatch.setattr(instance.time, "monotonic", lambda: next(clock))

    with pytest.raises(RuntimeError, match="timed out"):
        instance._wait_for_data_health("http://127.0.0.1:1", timeout=30)
