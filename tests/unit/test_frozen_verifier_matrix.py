"""A push to `main` must not request a macOS runner; every other run must."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "frozen-verifier.yml"
ALL_SPECS = ["linux-cli", "linux", "windows", "macos"]


def _jobs():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]


@pytest.mark.parametrize(
    ("event", "specs"),
    [("push", ALL_SPECS[:3]), ("schedule", ALL_SPECS), ("workflow_dispatch", ALL_SPECS)],
)
def test_the_matrix_per_event(tmp_path, event, specs):
    (step,) = _jobs()["plan-matrix"]["steps"]
    output = tmp_path / "output"
    subprocess.run(
        [sys.executable, "-c", step["run"]],
        env={**os.environ, "EVENT_NAME": event, "GITHUB_OUTPUT": str(output)},
        check=True,
    )
    name, _, value = output.read_text(encoding="utf-8").strip().partition("=")
    assert name == "include"
    include = json.loads(value)
    assert [entry["spec"] for entry in include] == specs
    assert ("macos-latest" in {entry["os"] for entry in include}) == ("macos" in specs)


def test_the_build_job_takes_its_whole_matrix_from_the_plan():
    """A static entry next to the planned ones would reach every event."""
    job = _jobs()["frozen-verifier"]
    assert "plan-matrix" in job["needs"]
    assert job["strategy"]["matrix"] == {
        "include": "${{ fromJSON(needs.plan-matrix.outputs.include) }}"
    }
