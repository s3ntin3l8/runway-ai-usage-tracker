"""The edge ``guard`` picks the commit, and ``publish`` ships the signed set for it."""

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


def _guard_step() -> dict:
    jobs = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    return next(s for s in jobs["guard"]["steps"] if s.get("id") == "tip")


@pytest.mark.parametrize(
    ("event", "attempt", "main", "built"),
    [
        ("push", "1", "aaa", "aaa"),
        ("push", "1", "bbb", "bbb"),
        ("push", "2", "aaa", "aaa"),
        ("push", "2", "bbb", None),
        ("workflow_dispatch", "1", "aaa", "aaa"),
        ("workflow_dispatch", "1", "bbb", None),
        ("push", "1", "", None),
    ],
)
def test_guard_picks_the_commit_to_build(tmp_path, event, attempt, main, built):
    """The run's own commit is ``aaa``; ``main`` is what origin/main resolves to."""
    bash = _bash()
    git = tmp_path / "git"
    git.write_text(
        '#!/bin/sh\nif [ "$1" = rev-parse ]; then echo aaa\n'
        f"elif [ -n '{main}' ]; then printf '{main}\\trefs/heads/main\\n'; fi\n"
    )
    git.chmod(0o755)
    output = tmp_path / "output"
    output.touch()
    env = {
        **os.environ,
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "GITHUB_OUTPUT": str(output),
        "EVENT_NAME": event,
        "RUN_ATTEMPT": attempt,
    }
    run = _guard_step()["run"]
    result = subprocess.run([bash, "-eo", "pipefail", "-c", run], env=env, check=False)
    assert (result.returncode == 0) == (built is not None)
    assert output.read_text() == (f"sha={built}\n" if built else "")


def test_everything_downstream_uses_the_commit_the_guard_picked():
    jobs = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    picked = "${{ needs.guard.outputs.sha }}"
    assert jobs["build"]["with"]["ref"] == picked
    checkout = next(s for s in _publish()["steps"] if "actions/checkout" in s.get("uses", ""))
    assert checkout["with"]["ref"] == picked
    publish = _step("Publish to rolling edge prerelease")
    assert publish["env"]["BUILT_SHA"] == picked
    assert publish["run"].endswith('edge-dist "$BUILT_SHA"')
    assert "${{ github.sha }}" not in WORKFLOW.read_text(encoding="utf-8")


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
