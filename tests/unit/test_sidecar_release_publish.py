"""The stable upload jobs publish the signed set, and only the signed set."""

import os
import pathlib
import shutil
import subprocess
import sys

import pytest
import yaml

WORKFLOWS = pathlib.Path(__file__).resolve().parents[2] / ".github" / "workflows"
FOUND = "steps.assets.outputs.found == 'true'"
# (workflow, job, the condition it must carry)
JOBS = [
    (
        "release-please.yml",
        "publish-sidecar",
        "${{ always() && !cancelled() && needs.release-please.outputs.release_created == 'true' }}",
    ),
    ("sidecar-release.yml", "upload", "${{ always() && !cancelled() && inputs.tag != '' }}"),
]


def _job(workflow: str, job: str) -> dict:
    return yaml.safe_load((WORKFLOWS / workflow).read_text(encoding="utf-8"))["jobs"][job]


@pytest.mark.parametrize(("workflow", "job", "condition"), JOBS)
def test_condition_ignores_the_build_result(workflow, job, condition):
    assert _job(workflow, job)["if"] == condition


@pytest.mark.parametrize(("workflow", "job", "condition"), JOBS)
def test_every_publishing_step_requires_the_artifact(workflow, job, condition):
    publish = _job(workflow, job)
    first, *rest = publish["steps"]
    assert first["id"] == "assets"
    assert "if" not in first
    assert "name=sidecar-release-assets" in first["run"]
    assert rest
    assert all(step.get("if") == FOUND for step in rest)
    assert publish["permissions"]["actions"] == "read"


@pytest.mark.parametrize(("workflow", "job", "condition"), JOBS)
@pytest.mark.parametrize(("count", "found"), [("1", "found=true\n"), ("0", "")])
def test_artifact_check(tmp_path, workflow, job, condition, count, found):
    bash = shutil.which("bash")
    if sys.platform == "win32" or bash is None:
        pytest.skip("the step runs on ubuntu-latest only")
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
    run = _job(workflow, job)["steps"][0]["run"]
    subprocess.run([bash, "-eo", "pipefail", "-c", run], env=env, check=True)
    assert output.read_text() == found
    assert ("Nothing published" in summary.read_text()) == (count == "0")


def test_the_artifact_is_uploaded_only_after_signing_and_verifying():
    """The upload jobs trust the artifact's presence, so this order is what guards it."""
    steps = _job("sidecar-build.yml", "attest")["steps"]
    names = [step.get("name") for step in steps]
    upload = names.index("Upload release asset set")
    assert steps[upload]["with"]["name"] == "sidecar-release-assets"
    for gate in (
        "Sign assets (Sigstore keyless)",
        "Verify signatures",
        "Verify portable updates with the production updater",
    ):
        assert names.index(gate) < upload
        assert "if" not in steps[names.index(gate)]
        assert "continue-on-error" not in steps[names.index(gate)]
    # No `always()` / `failure()`: a failed step above skips the upload.
    assert "if" not in steps[upload]
