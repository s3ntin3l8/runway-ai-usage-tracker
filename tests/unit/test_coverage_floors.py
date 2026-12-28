"""Python coverage measures the server and the sidecar, each with its own floor."""

import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.coverage_floors import CoverageFloors, check_floors, group_of, load_floors

ROOT = Path(__file__).resolve().parents[2]


def coverage_run() -> dict:
    with (ROOT / "pyproject.toml").open("rb") as handle:
        return tomllib.load(handle)["tool"]["coverage"]["run"]


def measured(covered: int, statements: int) -> dict:
    return {"summary": {"covered_lines": covered, "num_statements": statements}}


def test_the_coverage_configuration_names_every_source():
    run = coverage_run()
    assert sorted(run["source_dirs"]) == ["app", "scripts/sidecar_pkg", "sidecar_app"]
    assert run["source_pkgs"] == ["scripts.sidecar"]
    # `source` would be replaced by a `--cov=<name>` on the command line.
    assert "source" not in run


def test_ci_adds_no_source_of_its_own():
    """The shared workflow always passes `--cov=<coverage-source>`.

    Naming a module that is already listed adds nothing, and, unlike the
    default `app` directory, keeps coverage.xml's paths relative to the
    repository root for every file.
    """
    workflow = (ROOT / ".github" / "workflows" / "ci-cd.yml").read_text(encoding="utf-8")
    sources = re.findall(r"^\s+coverage-source: '([^']*)'$", workflow, re.MULTILINE)
    assert sources == coverage_run()["source_pkgs"]


def test_make_test_cov_uses_the_configured_sources():
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    recipe = makefile.split("\ntest-cov:", 1)[1].splitlines()[1]
    assert "--cov " in recipe
    assert "--cov=" not in recipe
    # Without a threshold the plugin does not check the per-half floors.
    assert "--cov-fail-under=85" in recipe


def test_floors():
    floors = load_floors()
    assert floors["server"] >= 85
    assert 0 < floors["sidecar"] <= 100


@pytest.mark.parametrize(
    ("path", "group"),
    [
        ("app/main.py", "server"),
        ("app\\core\\db.py", "server"),
        ("sidecar_app/__main__.py", "sidecar"),
        ("scripts/sidecar.py", "sidecar"),
        ("scripts\\sidecar_pkg\\daemon.py", "sidecar"),
        ("scripts/coverage_floors.py", None),
    ],
)
def test_group_of(path, group):
    assert group_of(path) == group


def test_each_half_is_held_to_its_own_floor():
    files = {"app/main.py": measured(100, 100), "sidecar_app/tray.py": measured(7, 10)}
    results = check_floors(files, {"server": 85, "sidecar": 80})
    assert [passed for passed, _ in results] == [True, False]
    assert results[1][1] == "FAIL sidecar coverage: 70.00% of 10 lines (floor 80%)"


def test_a_half_with_nothing_measured_fails():
    results = check_floors({"app/main.py": measured(1, 1)}, {"server": 85, "sidecar": 80})
    assert [passed for passed, _ in results] == [True, False]


def test_a_file_that_neither_half_claims_fails():
    files = {
        "app/main.py": measured(1, 1),
        "sidecar_app/tray.py": measured(1, 1),
        "tools/new.py": measured(1, 1),
    }
    results = check_floors(files, {"server": 85, "sidecar": 80})
    assert [passed for passed, _ in results] == [False, True, True]
    assert results[0][1] == "FAIL coverage: no floor claims tools/new.py"


def run_loop(files: dict, *, fail_under: int | None) -> int:
    """Drive the plugin's run-loop wrapper; returns the failures it recorded."""

    def json_report(outfile, **_kwargs):
        Path(outfile).write_text(json.dumps({"files": files}), encoding="utf-8")

    cov_plugin = SimpleNamespace(
        cov_controller=SimpleNamespace(cov=SimpleNamespace(json_report=json_report))
    )
    config = SimpleNamespace(
        pluginmanager=SimpleNamespace(getplugin=lambda name: cov_plugin),
        option=SimpleNamespace(collectonly=False, cov_fail_under=fail_under),
    )
    session = SimpleNamespace(config=config, testsfailed=0)
    wrapper = CoverageFloors().pytest_runtestloop(session)
    next(wrapper)
    with pytest.raises(StopIteration):
        wrapper.send(True)
    return session.testsfailed


def test_a_missed_floor_fails_the_run():
    files = {"app/main.py": measured(10, 10), "sidecar_app/tray.py": measured(0, 10)}
    assert run_loop(files, fail_under=85) == 1


def test_met_floors_leave_the_run_alone():
    files = {"app/main.py": measured(10, 10), "sidecar_app/tray.py": measured(10, 10)}
    assert run_loop(files, fail_under=85) == 0


def test_a_run_without_a_threshold_is_not_checked():
    assert run_loop({}, fail_under=None) == 0


def test_the_suite_registers_the_plugin(request):
    plugin = request.config.pluginmanager.get_plugin("runway-coverage-floors")
    assert isinstance(plugin, CoverageFloors)


def test_the_floors_see_the_combined_data_of_an_xdist_run(tmp_path):
    """A real run: the check has to come after pytest-cov combines the workers."""
    files = {
        "pytest.ini": "[pytest]\n",
        "conftest.py": (
            "from scripts.coverage_floors import CoverageFloors\n"
            "def pytest_configure(config):\n"
            "    config.pluginmanager.register(CoverageFloors())\n"
        ),
        "app/__init__.py": "",
        "app/used.py": "def f():\n" + "    x = 1\n" * 50 + "    return x\n",
        "sidecar_app/__init__.py": "",
        "sidecar_app/unused.py": "def f():\n    x = 1\n    return x\n",
        "test_one.py": "from app.used import f\ndef test_f():\n    assert f() == 1\n",
        "test_two.py": "import sidecar_app.unused\ndef test_import():\n    pass\n",
    }
    for name, content in files.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(content, encoding="utf-8")
    # Nothing of the outer run's pytest or coverage settings may leak in.
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COV", "PYTEST"))}
    env["PYTHONPATH"] = os.pathsep.join([str(tmp_path), str(ROOT)])

    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-n", "2", "--dist", "loadfile"]
        + ["--cov=app", "--cov=sidecar_app", "--cov-fail-under=50"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )

    # The combined total passes, so only the sidecar floor can fail this run.
    assert run.returncode == 1, run.stdout + run.stderr
    assert "server coverage: 100.00%" in run.stdout
    assert "FAIL sidecar coverage:" in run.stdout
