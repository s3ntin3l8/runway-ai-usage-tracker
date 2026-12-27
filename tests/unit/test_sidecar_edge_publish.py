"""The edge ``publish`` job ships the signed set even when a platform leg is lost."""

import os
import pathlib
import shutil
import subprocess
import sys

import pytest
import yaml

from scripts.sidecar_pkg import asset_names

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "sidecar-edge.yml"
FOUND = "steps.assets.outputs.found == 'true'"


def _publish() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["publish"]


def _step(name: str) -> dict:
    return next(s for s in _publish()["steps"] if s.get("name") == name)


def test_publish_condition_ignores_the_build_result():
    assert _publish()["if"] == (
        "${{ always() && !cancelled() && needs.guard.result == 'success' }}"
    )


def test_every_step_after_the_artifact_check_requires_the_artifact():
    first, *rest = _publish()["steps"]
    assert first["id"] == "assets"
    assert "name=sidecar-release-assets" in first["run"]
    assert rest
    assert all(step.get("if") == FOUND for step in rest)
    assert _publish()["permissions"]["actions"] == "read"


def _bash() -> str:
    bash = shutil.which("bash")
    if sys.platform == "win32" or bash is None:
        pytest.skip("the step runs on ubuntu-latest only")
    return bash


@pytest.mark.parametrize(("count", "found"), [("1", "found=true\n"), ("0", "")])
def test_artifact_check(tmp_path, count, found):
    bash = _bash()
    gh = tmp_path / "gh"
    gh.write_text(f"#!/bin/sh\necho {count}\n")
    gh.chmod(0o755)
    output, summary = tmp_path / "output", tmp_path / "summary"
    output.touch()
    summary.touch()
    env = {
        **os.environ,
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "GITHUB_OUTPUT": str(output),
        "GITHUB_STEP_SUMMARY": str(summary),
    }
    run = _step("Look for the signed asset set")["run"]
    subprocess.run([bash, "-eo", "pipefail", "-c", run], env=env, check=True)
    assert output.read_text() == found
    assert ("Nothing published" in summary.read_text()) == (count == "0")


@pytest.mark.parametrize("lost", [(), (asset_names.MACOS,), ("Windows", "Linux-CLI")])
def test_summary_names_the_missing_platforms(tmp_path, lost):
    bash = _bash()
    dist = tmp_path / "edge-dist"
    dist.mkdir()
    for platform in asset_names.PLATFORMS:
        if platform in lost:
            continue
        payload = asset_names.payload_name(platform, "edge")
        installer = asset_names.installer_name(platform, "edge")
        for name in (payload, asset_names.build_metadata_name(payload), installer):
            if name:
                (dist / name).touch()
    summary = tmp_path / "summary"
    env = {
        **os.environ,
        "PATH": f"{pathlib.Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}",
        "PYTHONPATH": str(ROOT),
        "GITHUB_STEP_SUMMARY": str(summary),
    }
    run = _step("Name the missing platforms")["run"]
    subprocess.run([bash, "-eo", "pipefail", "-c", run], cwd=tmp_path, env=env, check=True)
    text = summary.read_text()
    if lost:
        assert f"Missing platforms: {', '.join(lost)}." in text
    else:
        assert "All platforms" in text
