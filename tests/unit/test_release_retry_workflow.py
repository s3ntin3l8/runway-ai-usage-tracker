"""The release retry is wired to the release run by names GitHub never validates."""

from fnmatch import fnmatchcase
from pathlib import Path

import yaml

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"


def load(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def triggers(workflow: dict) -> dict:
    return workflow[True]  # YAML 1.1 reads the `on:` key as a boolean.


def job_names(workflow: dict, job_id: str) -> list[str]:
    """Names GitHub gives a job: `caller / callee` for a reusable workflow."""
    job = workflow["jobs"][job_id]
    name = job.get("name", job_id)
    target = job.get("uses")
    if target is None:
        return [name]
    if target.startswith("./"):
        called = load(Path(target).name)
        return [f"{name} / {inner}" for i in called["jobs"] for inner in job_names(called, i)]
    # The one external workflow `verify-sidecar` reaches has a single job, `verify`.
    return [f"{name} / verify"]


def test_trigger_names_the_release_workflow():
    trigger = triggers(load("release-retry.yml"))["workflow_run"]
    assert trigger["workflows"] == [load("release-please.yml")["name"]]
    assert trigger["types"] == ["completed"]
    assert trigger["branches"] == ["main"]


def test_ignore_jobs_covers_verify_sidecar_and_nothing_else():
    release = load("release-please.yml")
    patterns = load("release-retry.yml")["jobs"]["rerun"]["with"]["ignore-jobs"].split("\n")
    patterns = [pattern.strip() for pattern in patterns if pattern.strip()]

    def ignored(job_name: str) -> bool:
        return any(fnmatchcase(job_name, pattern) for pattern in patterns)

    verify = job_names(release, "verify-sidecar")
    assert sorted(verify) == ["verify-sidecar / expected", "verify-sidecar / verify / verify"]
    assert all(ignored(name) for name in verify)

    others = [job_id for job_id in release["jobs"] if job_id != "verify-sidecar"]
    assert not any(ignored(job_id) or ignored(f"{job_id} / build") for job_id in others)


def test_grants_only_what_the_rerun_needs():
    retry = load("release-retry.yml")
    assert retry["permissions"] == {}
    assert list(retry["jobs"]) == ["rerun"]
    job = retry["jobs"]["rerun"]
    assert job["permissions"] == {"actions": "write", "checks": "read"}
    assert "secrets" not in job
    assert "steps" not in job
