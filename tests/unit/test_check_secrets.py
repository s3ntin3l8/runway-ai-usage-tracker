"""Native baseline paths must not weaken secret or staging failures."""

import json
from types import SimpleNamespace

import pytest

from scripts import check_secrets as cs

BASELINE = {
    "filters_used": [
        {"path": "detect_secrets.filters.common.is_baseline_file", "filename": ".secrets.baseline"}
    ],
    "results": {
        "app/file.py": [
            {
                "filename": "app/file.py",
                "hashed_secret": "fingerprint",  # pragma: allowlist secret - synthetic fingerprint fixture
                "line_number": 1,
            }
        ]
    },
}


def test_path_conversion_preserves_fingerprints_and_the_original():
    native = cs.baseline_paths(BASELINE, "\\")
    assert "app\\file.py" in native["results"]
    assert native["results"]["app\\file.py"][0]["filename"] == "app\\file.py"
    restored = cs.baseline_paths(native, "/")
    assert restored == BASELINE
    assert json.dumps(restored, sort_keys=True) == json.dumps(BASELINE, sort_keys=True)
    assert "app/file.py" in BASELINE["results"]


@pytest.mark.parametrize("code", [0, 1, 3])
def test_hook_keeps_failure_codes_and_only_saves_actual_updates(tmp_path, monkeypatch, code):
    baseline = tmp_path / "baseline.json"
    before = json.dumps(BASELINE)
    baseline.write_text(before, encoding="utf-8")
    monkeypatch.setattr(cs, "raise_exception_if_baseline_file_is_unstaged", lambda name: None)

    def scan(command, **kwargs):
        assert kwargs["check"] is False
        assert kwargs["env"]["PYTHONUTF8"] == "1"
        assert command[1:3] == ["-X", "utf8"]
        assert "detect_secrets.pre_commit_hook" in command
        assert str(baseline) not in command
        if code == 3:
            native = tmp_path.__class__(command[command.index("--baseline") + 1])
            updated = json.loads(native.read_text(encoding="utf-8"))
            for values in updated["results"].values():
                values[0]["line_number"] = 9
            updated["filters_used"][0]["filename"] = str(native)
            native.write_text(json.dumps(updated), encoding="utf-8")
        return SimpleNamespace(returncode=code)

    monkeypatch.setattr(cs.subprocess, "run", scan)
    assert cs.run_hook(baseline, ["app/file.py", str(baseline)]) == code
    if code == 3:
        assert (
            json.loads(baseline.read_text(encoding="utf-8"))["results"]["app/file.py"][0][
                "line_number"
            ]
            == 9
        )
    else:
        assert baseline.read_text(encoding="utf-8") == before


def test_unstaged_baseline_is_still_rejected(tmp_path, monkeypatch):
    def reject(name):
        raise ValueError("unstaged")

    monkeypatch.setattr(cs, "raise_exception_if_baseline_file_is_unstaged", reject)
    monkeypatch.setattr(cs.subprocess, "run", lambda *a, **k: pytest.fail("scan bypassed staging"))
    assert cs.run_hook(tmp_path / "baseline.json", []) == 1


DOCS_BASELINE = {
    "filters_used": [],
    "results": {
        "docs/collectors/minimax.md": [
            {
                "filename": "docs/collectors/minimax.md",
                "hashed_secret": "fingerprint",  # pragma: allowlist secret - synthetic fingerprint fixture
                "line_number": 531,
            }
        ]
    },
}


def _capture_scan(tmp_path, monkeypatch, baseline_data):
    """Write *baseline_data*, stub the scan and return (baseline, scanned-name calls)."""
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps(baseline_data), encoding="utf-8")
    monkeypatch.setattr(cs, "raise_exception_if_baseline_file_is_unstaged", lambda name: None)
    calls: list[list[str]] = []

    def scan(command, **kwargs):
        native = command.index("--baseline") + 1
        calls.append([name.replace("\\", "/") for name in command[native + 1 :]])
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(cs.subprocess, "run", scan)
    return baseline, calls


def test_hook_keeps_baselined_docs_and_drops_unbaselined_ones(tmp_path, monkeypatch):
    baseline, calls = _capture_scan(tmp_path, monkeypatch, DOCS_BASELINE)
    names = ["docs/collectors/minimax.md", "docs/other.md", "app/file.py"]
    assert cs.run_hook(baseline, names, skip_unbaselined_docs=True) == 0
    assert calls == [["docs/collectors/minimax.md", "app/file.py"]]


def test_hook_flag_is_wired_through_main(tmp_path, monkeypatch):
    baseline, calls = _capture_scan(tmp_path, monkeypatch, DOCS_BASELINE)
    argv = ["check_secrets.py", "--baseline", str(baseline), "--skip-unbaselined-docs"]
    monkeypatch.setattr(cs.sys, "argv", [*argv, "docs/other.md", "app/file.py"])
    assert cs.main() == 0
    assert calls == [["app/file.py"]]


def test_manual_runs_scan_docs_unfiltered(tmp_path, monkeypatch):
    baseline, calls = _capture_scan(tmp_path, monkeypatch, DOCS_BASELINE)
    monkeypatch.setattr(
        cs.sys, "argv", ["check_secrets.py", "--baseline", str(baseline), "docs/other.md"]
    )
    assert cs.main() == 0
    assert calls == [["docs/other.md"]]


def test_only_unbaselined_docs_skip_the_scan(tmp_path, monkeypatch):
    baseline, _ = _capture_scan(tmp_path, monkeypatch, DOCS_BASELINE)
    monkeypatch.setattr(cs.subprocess, "run", lambda *a, **k: pytest.fail("scan ran"))
    names = ["docs/other.md", "docs\\nested\\page.md"]
    assert cs.run_hook(baseline, names, skip_unbaselined_docs=True) == 0


def test_windows_separators_match_in_filenames_and_baseline_keys(tmp_path, monkeypatch):
    windows_baseline = cs.baseline_paths(DOCS_BASELINE, "\\")
    assert "docs\\collectors\\minimax.md" in windows_baseline["results"]
    baseline, calls = _capture_scan(tmp_path, monkeypatch, windows_baseline)
    names = ["docs\\collectors\\minimax.md", "docs\\other.md", "app\\file.py"]
    assert cs.run_hook(baseline, names, skip_unbaselined_docs=True) == 0
    assert calls == [["docs/collectors/minimax.md", "app/file.py"]]


def test_drop_unbaselined_docs_matches_posix_keys_against_windows_names():
    names = ["docs\\collectors\\minimax.md", "docs\\other.md", "README.md"]
    kept = cs.drop_unbaselined_docs(names, DOCS_BASELINE)
    assert kept == ["docs\\collectors\\minimax.md", "README.md"]


def test_baselined_doc_line_move_updates_the_baseline(tmp_path, monkeypatch):
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps(DOCS_BASELINE), encoding="utf-8")
    monkeypatch.setattr(cs, "raise_exception_if_baseline_file_is_unstaged", lambda name: None)

    def scan(command, **kwargs):
        native = tmp_path.__class__(command[command.index("--baseline") + 1])
        assert [n.replace("\\", "/") for n in command[command.index("--baseline") + 2 :]] == [
            "docs/collectors/minimax.md"
        ]
        updated = json.loads(native.read_text(encoding="utf-8"))
        for values in updated["results"].values():
            values[0]["line_number"] = 544
        native.write_text(json.dumps(updated), encoding="utf-8")
        return SimpleNamespace(returncode=3)

    monkeypatch.setattr(cs.subprocess, "run", scan)
    names = ["docs/collectors/minimax.md", "docs/other.md"]
    assert cs.run_hook(baseline, names, skip_unbaselined_docs=True) == 3
    saved = json.loads(baseline.read_text(encoding="utf-8"))
    assert saved["results"]["docs/collectors/minimax.md"][0]["line_number"] == 544
