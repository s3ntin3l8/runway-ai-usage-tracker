"""A build-only sidecar run off main skips signing; a publishing run never does.

The signing identity is pinned to main, so a branch dispatch of
``sidecar-release.yml`` could not verify what it signed. ``attest`` is skipped
there, and only there.
"""

import pathlib

import pytest
import yaml

from scripts.sidecar_pkg import signatures

WORKFLOWS = pathlib.Path(__file__).resolve().parents[2] / ".github" / "workflows"
MAIN_IDENTITY_SUFFIX = "/.github/workflows/sidecar-build.yml@refs/heads/main"


def _workflow(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _build_calls() -> dict[str, dict]:
    calls = {}
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for job_id, job in _workflow(path.name)["jobs"].items():
            if job.get("uses") == "./.github/workflows/sidecar-build.yml":
                calls[f"{path.name}:{job_id}"] = job["with"]
    return calls


def test_attest_is_skipped_only_for_a_build_only_run_off_main():
    condition = _workflow("sidecar-build.yml")["jobs"]["attest"]["if"]
    assert condition == (
        "${{ !cancelled() && (needs.build.result == 'success' || inputs.allow-partial)"
        " && (!inputs.build-only || github.ref == 'refs/heads/main') }}"
    )


def test_build_only_defaults_to_false():
    # PyYAML reads the `on:` key as the boolean True.
    inputs = _workflow("sidecar-build.yml")[True]["workflow_call"]["inputs"]
    assert inputs["build-only"]["default"] is False


def test_only_the_tagless_manual_run_is_build_only():
    build_only = {
        caller: given["build-only"]
        for caller, given in _build_calls().items()
        if "build-only" in given
    }
    assert build_only == {"sidecar-release.yml:build": "${{ inputs.tag == '' }}"}
    # The same run publishes nothing: upload needs a tag.
    assert _workflow("sidecar-release.yml")["jobs"]["upload"]["if"] == (
        "${{ !cancelled() && inputs.tag != '' && needs.build.outputs.assets-ready == 'true' }}"
    )


@pytest.mark.parametrize("caller", ["release-please.yml:build-sidecar", "sidecar-edge.yml:build"])
def test_publishing_callers_cannot_skip_attest(caller):
    assert "build-only" not in _build_calls()[caller]


def test_signing_identity_stays_pinned_to_main():
    assert signatures.SIGNING_IDENTITY == (
        f"https://github.com/s3ntin3l8/runway-ai-usage-tracker{MAIN_IDENTITY_SUFFIX}"
    )
    steps = _workflow("sidecar-build.yml")["jobs"]["attest"]["steps"]
    verify = next(s for s in steps if s.get("name") == "Verify signatures")
    assert (
        f'--certificate-identity "https://github.com/${{GITHUB_REPOSITORY}}{MAIN_IDENTITY_SUFFIX}"'
        in verify["run"]
    )
