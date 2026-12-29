"""Run the contributor checks on Windows, macOS and Linux without a shell or Make."""

from __future__ import annotations

import argparse
import contextlib
import fnmatch
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.isolation_env import LIVE_STATE_ENV_VARS  # noqa: E402
from scripts.pytest_shard import (  # noqa: E402
    DEFAULT_SHARDS,
    parse_durations,
    shard_deselections,
    shard_files,
    suite_files,
    weights_path,
    write_weight_payload,
    write_weights,
)
from scripts.remove_worktree import is_link  # noqa: E402

#: The dependency sets, by name. The suite needs one set, the static gate
#: another, and a checkout that wants to do both needs the union -- so a job
#: that only runs tests installs about 30 packages fewer than one that
#: installs everything, which is a third of a Windows job's install step.
REQUIREMENTS_FILES = {
    "all": "requirements-dev.txt",
    "test": "requirements-test.txt",
    "lint": "requirements-lint.txt",
}


#: The sidecar package's type check, as arguments to the interpreter. `mypy .`
#: excludes scripts/, so the package needs its own run.
#: tests/unit/test_sidecar_pkg_types.py runs the same command, which is how the
#: required CI check covers it.
SIDECAR_MYPY_ARGS = ("-m", "mypy", "--explicit-package-bases", "-p", "scripts.sidecar_pkg")


def _interpreter(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def own_venv_python() -> Path:
    """This checkout's own ``.venv`` interpreter, whether or not it exists."""
    return _interpreter(ROOT / ".venv")


def main_checkout() -> Path | None:
    """The main checkout when ROOT is a linked worktree, else None."""
    completed = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
        cwd=ROOT,
        env=without_git_env(),
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0 or not completed.stdout.strip():
        return None
    main = Path(completed.stdout.strip()).parent
    return None if main.resolve() == ROOT.resolve() else main


def venv_python() -> Path:
    """The interpreter the checks run with.

    This checkout's own ``.venv`` first. A worktree without one uses the main
    checkout's, as the git hook already does (``scripts/hooks/git-hook.sh``), so
    nobody needs to link the main ``.venv`` into a worktree. Such a link lets a
    ``pip install`` in the worktree write the worktree's interpreter path into the
    main venv's scripts, which then break when the worktree is removed
    (``install-python`` refuses a link for that reason). A link that exists
    anyway, from an older worktree, is resolved so the checks run with the
    interpreter's real path rather than one that disappears with the worktree.
    """
    own = ROOT / ".venv"
    if is_link(own):
        return _interpreter(Path(os.path.realpath(own)))
    if os.path.lexists(own):
        return _interpreter(own)
    main = main_checkout()
    if main is not None and _interpreter(main / ".venv").is_file():
        return _interpreter(main / ".venv")
    return _interpreter(own)


def without_git_env() -> dict[str, str]:
    """The environment without git's repository variables.

    A git hook sets them for the commands it runs, and the suite must not
    inherit them: during a commit, GIT_INDEX_FILE points at the temporary
    index git is about to write, so a test that runs git would act on the
    repository being committed instead of the throwaway one it created.

    Everything git sets is dropped, by prefix rather than by name: git also
    propagates arbitrary ``-c`` configuration to a hook as
    ``GIT_CONFIG_PARAMETERS``, so a list of names would be a list to keep in
    step with git. ``tests/conftest.py``'s ``isolated_git`` fixture drops them
    the same way, for the same reason.
    """
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


#: The repository root, captured before anything can repoint ROOT. The git
#: helpers below have to run in the real checkout even when a caller has
#: pointed ROOT somewhere else.
REPO_ROOT = Path(__file__).resolve().parents[1]

#: The hook script this repository installs. It resolves its interpreter at run
#: time, so a hook installed from a worktree keeps working when that worktree
#: is removed -- see ``scripts/hooks/git-hook.sh``.
HOOK_SCRIPT = REPO_ROOT / "scripts" / "hooks" / "git-hook.sh"
HOOK_TYPES = ("pre-commit", "pre-push")


def git_hooks_dir() -> Path:
    """The repository's shared hooks directory.

    Every worktree writes to the same two hook files: ``git rev-parse
    --git-path hooks`` resolves to the *common* git directory, not to the
    worktree's own.
    """
    completed = subprocess.run(
        ["git", "rev-parse", "--git-path", "hooks"],
        cwd=REPO_ROOT,
        env=without_git_env(),
        capture_output=True,
        text=True,
        check=True,
    )
    hooks = Path(completed.stdout.strip())
    return hooks if hooks.is_absolute() else REPO_ROOT / hooks


def install_git_hooks() -> None:
    """Install this repository's hook script into the shared hooks directory.

    ``pre-commit install`` writes a script that pins the interpreter that ran
    it, so installing from a worktree breaks every commit in every worktree
    once that worktree is removed. This script resolves its interpreter when
    it runs instead, so where it was installed from does not matter.
    """
    hooks = git_hooks_dir()
    hooks.mkdir(parents=True, exist_ok=True)
    source = HOOK_SCRIPT.read_text(encoding="utf-8")
    for hook_type in HOOK_TYPES:
        target = hooks / hook_type
        target.write_text(source, encoding="utf-8", newline="\n")
        target.chmod(0o755)
    print(f"installed {HOOK_SCRIPT.name} as {', '.join(HOOK_TYPES)} in {hooks}")
    print("  the hook resolves its interpreter when it runs, so it survives the")
    print("  worktree it was installed from being removed.")
    print("  a worktree without its own .venv runs the checks with the main")
    print("  checkout's; never link .venv into a worktree. A worktree that changes")
    print("  requirements needs its own: python scripts/dev_checks.py install-python")


def npm_command() -> list[str]:
    npm = shutil.which("npm")
    if npm is None:
        raise RuntimeError("Install Node.js with npm and put it on PATH before running web checks")
    path = Path(npm)
    if os.name == "nt" and path.suffix.lower() == ".cmd":
        # Run npm's JS entry directly: no cmd.exe quoting or shell interpolation.
        candidates = (
            path.parent / "node_modules/npm/bin/npm-cli.js",
            path.parent.parent / "npm/bin/npm-cli.js",
        )
        node = shutil.which("node")
        for cli in candidates:
            if node and cli.is_file():
                return [node, str(cli)]
        raise RuntimeError(
            "Cannot locate npm-cli.js beside npm.cmd; use a standard Node.js install"
        )
    return [npm]


#: The most Vitest workers ``web-test`` starts on its own. Vitest's default is one
#: per core minus one. With other work on the host (often other agents' gates)
#: those 27 workers on 28 cores starve each other until tests pass their 5 s
#: deadline.
#:
#: Full suite (2043 tests), 28 cores. The load is 48 busy loops in 6 systemd
#: scopes beside the session's own, one cgroup per "agent" as on a real host, on
#: top of other sessions' work:
#:
#:   workers  load (1 min)  duration            timeouts
#:        27        31-95   67s, 75s            20, 18
#:         4        65-25   141s, 176s          0, 1
#:         4        39-55   180s, 157s          0, 0  (after the fix below)
#:
#: The one timeout at 4, and one in an earlier run, were tests that typed long
#: values key by key; they paste them now. Without the added load (1 min 10-15)
#: 4, 8, 14 and 27 workers all took 16-18s with no timeouts.
#:
#: The limit is not a guarantee, and costs speed under load (about 2x above).
#: One busy loop per core never caused a timeout at any count. With 112 loops in
#: the session's own cgroup, where fewer workers also means a smaller CPU share,
#: 27 workers gave 17 and 13 timeouts and 4 workers gave 1, 2 and 16.
#: CI runs ``npm run test:coverage`` directly and is not affected.
WEB_TEST_MAX_WORKERS = 4


def available_cores() -> int:
    """The cores this process may run on."""
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0))
    return os.cpu_count() or 1


def web_test_worker_args(cores: int, env: Mapping[str, str], extra: list[str]) -> list[str]:
    """The Vitest arguments that bound ``web-test``'s worker count.

    Empty when the caller chose a count, with ``VITEST_MAX_WORKERS`` or a
    ``--maxWorkers`` argument. A small machine keeps Vitest's default of one
    worker per core minus one.
    """
    if env.get("VITEST_MAX_WORKERS"):
        return []
    if any(arg.startswith(("--maxWorkers", "--max-workers")) for arg in extra):
        return []
    return [f"--maxWorkers={max(1, min(WEB_TEST_MAX_WORKERS, cores - 1))}"]


def execute(
    command: list[str],
    *,
    isolated_paths: dict[str, str] | None = None,
    stdout: Path | None = None,
) -> subprocess.CompletedProcess[bytes]:
    env = {**without_git_env(), "PYTHONUTF8": "1"}
    if isolated_paths is not None:
        # Isolate filesystem state, not every runtime setting. Tests requiring
        # default API/CORS/auth settings must clear those inherited variables.
        for name in LIVE_STATE_ENV_VARS:
            env.pop(name, None)
        env.update(isolated_paths)
    if stdout is None:
        return subprocess.run(command, cwd=ROOT, env=env, check=True)
    with stdout.open("wb") as handle:
        return subprocess.run(command, cwd=ROOT, env=env, check=True, stdout=handle)


@contextlib.contextmanager
def isolated_environment() -> Iterator[tuple[Path, dict[str, str]]]:
    """A throwaway HOME/config root so the suite never reads the operator's files.

    Yields the temporary root plus the environment overrides that point HOME,
    APPDATA, the XDG directories and RUNWAY_CONFIG_DIR at it.

    The paths exported here are the serial run's. ``TEST_ISOLATION_ROOT``
    carries the root itself so the suite can specialise it per xdist worker:
    the four workers of a parallel run must not share one app database file,
    or two tests writing to the app engine at the same time contend on it.
    That specialisation happens in the worker (see ``tests/conftest.py``),
    because the worker id is only known there, so on the parallel path the
    exported HOME and config directory are the fallback the conftest
    re-derives per worker -- not the paths the workers end up using.
    """
    # A unique owned root avoids old pytest roots with another user's Windows ACLs.
    with tempfile.TemporaryDirectory(prefix="runway-pytest-") as tmp:
        root = Path(tmp)
        home = root / "home"
        config = root / "config"
        home.mkdir()
        config.mkdir()
        isolated_paths = {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "APPDATA": str(home / "AppData/Roaming"),
            "LOCALAPPDATA": str(home / "AppData/Local"),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "XDG_DATA_HOME": str(home / ".local/share"),
            "RUNWAY_CONFIG_DIR": str(config),
            "TEST_ISOLATION_ROOT": str(root),
        }
        yield root, isolated_paths


def parallel_args(jobs: int) -> list[str]:
    """The pytest arguments that run the suite in ``jobs`` parallel workers.

    ``--dist loadfile`` keeps every test module inside a single worker, so
    a module's module-scoped fixtures and anything it sets up at import time
    stay together. That is the same property ``scripts/pytest_shard.py``
    relies on when it splits the suite across CI runners, and the reason
    in-process parallelism is safe here.
    """
    if jobs <= 1:
        return []
    return ["-n", str(jobs), "--dist", "loadfile"]


#: The tasks that run without a virtualenv. ``install`` and ``install-python``
#: create one, the frontend tasks use Node, ``install-hooks`` only copies a
#: script, and ``remove-worktree`` has to work when the environment is exactly
#: what is broken.
TASKS_WITHOUT_VENV = {
    "install",
    "install-python",
    "install-hooks",
    "web-test",
    "web-lint",
    "remove-worktree",
    "resolve-generated",
}

BASELINE = ".secrets.baseline"
SECRETS_BATCH = 200  # paths per check_secrets.py call (Win32 command-line limit)
SHARD_TABLE_GLOB = "tests/shard_durations.*.json"


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=root,
        env=without_git_env(),
        capture_output=True,
        text=True,
        check=False,
    )


def _git_path_exists(root: Path, name: str) -> bool:
    completed = _git(root, "rev-parse", "--git-path", name)
    if completed.returncode != 0:
        return False
    path = Path(completed.stdout.strip())
    return (path if path.is_absolute() else root / path).exists()


def regenerate_baseline(root: Path) -> None:
    """Regenerate ``.secrets.baseline`` -- what ``make secrets-baseline`` runs."""
    binary = venv_python().parent / ("detect-secrets.exe" if os.name == "nt" else "detect-secrets")
    subprocess.run(
        [str(binary), "scan", "--baseline", BASELINE],
        cwd=root,
        env=without_git_env(),
        check=True,
    )


def check_secrets(root: Path) -> int:
    """Run the secrets gate the way ``make secrets`` does; returns its exit code."""
    tracked = _git(root, "ls-files", "-z").stdout.split("\0")
    names = [name for name in tracked if name]
    # Batch the paths: one command line holding every tracked file exceeds the
    # Win32 CreateProcess limit (32,767 chars) on native Windows.
    status = 0
    for start in range(0, len(names), SECRETS_BATCH):
        status = max(
            status,
            subprocess.run(
                [
                    str(venv_python()),
                    "scripts/check_secrets.py",
                    "--baseline",
                    BASELINE,
                    *names[start : start + SECRETS_BATCH],
                ],
                cwd=root,
                env=without_git_env(),
                check=False,
            ).returncode,
        )
    return status


def prune_shard_table(path: Path, root: Path) -> int:
    """Drop entries whose module is gone, keeping the header; returns how many."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    files = payload.get("files", {})
    kept = {name: secs for name, secs in files.items() if (root / name).exists()}
    payload["files"] = kept
    write_weight_payload(path, payload)
    return len(files) - len(kept)


def _label(name: str) -> str:
    """Display name for a conflicted path, chosen from constants.

    The baseline's name is never echoed (CodeQL treats it as a secret source);
    other paths are re-emitted as the matching literal or the tracked path.
    """
    if name == BASELINE:
        return "detect-secrets baseline"
    return name


def resolve_generated(
    root: Path,
    *,
    baseline_regenerator: Callable[[Path], object] = regenerate_baseline,
    secrets_checker: Callable[[Path], int] = check_secrets,
) -> int:
    """Resolve the generated files left conflicted by a rebase or a merge.

    Only ``.secrets.baseline`` and the shard-duration tables are touched; any
    other unmerged file is listed and left alone. Never commits or continues.
    """
    if _git_path_exists(root, "rebase-merge") or _git_path_exists(root, "rebase-apply"):
        # While rebasing, HEAD is the branch being rebuilt onto main: main is "ours".
        side, cont = "--ours", "git rebase --continue"
    elif _git_path_exists(root, "MERGE_HEAD"):
        # In a merge of main into the branch, main is "theirs".
        side, cont = "--theirs", "git commit"
    else:
        print("resolve-generated: no rebase or merge in progress; nothing changed")
        return 1

    def unmerged() -> list[str]:
        out = _git(root, "diff", "--name-only", "--diff-filter=U").stdout
        return [line for line in out.splitlines() if line]

    status = 0
    for name in unmerged():
        is_table = fnmatch.fnmatchcase(name, SHARD_TABLE_GLOB)
        if name != BASELINE and not is_table:
            continue
        taken = _git(root, "checkout", side, "--", name)
        if taken.returncode != 0:
            print(f"{_label(name)}: could not take main's copy (git checkout failed)")
            status = 1
            continue
        if is_table:
            dropped = prune_shard_table(root / name, root)
            _git(root, "add", "--", name)
            print(
                f"{_label(name)}: took main's copy, dropped {dropped} entries for deleted modules"
            )
        else:
            baseline_regenerator(root)
            _git(root, "add", "--", name)
            result = secrets_checker(root)
            if result == 0:
                print(
                    "detect-secrets baseline: took main's copy, regenerated; secrets check passed"
                )
            else:
                print(
                    "detect-secrets baseline: took main's copy, regenerated; secrets check FAILED"
                )
                status = 1

    remaining = unmerged()
    if remaining:
        print("Still unmerged, resolve by hand: " + ", ".join(_label(n) for n in remaining))
        return 1
    if status == 0:
        print(f"Generated files resolved; continue with: {cont}")
    return status


def check(
    task: str,
    extra: list[str],
    *,
    shard_id: int = 1,
    shards: int = DEFAULT_SHARDS,
    jobs: int = 0,
    requirements_set: str = "all",
) -> int:
    if task == "resolve-generated":
        return resolve_generated(ROOT)
    interpreter = venv_python()
    if task not in TASKS_WITHOUT_VENV and not interpreter.is_file():
        raise RuntimeError("Run python scripts/dev_checks.py install first to create .venv")
    python = str(interpreter)
    if task == "install-python":
        if is_link(ROOT / ".venv"):
            raise RuntimeError(
                ".venv is a link to another checkout's virtualenv; installing through it "
                "rewrites that venv's scripts with this worktree's path. Remove the link "
                "(the checks fall back to the main checkout's .venv on their own), or "
                "remove it and run install again to give this worktree its own .venv."
            )
        python = str(own_venv_python())
        if not own_venv_python().is_file():
            execute([sys.executable, "-m", "venv", str(ROOT / ".venv")])
        execute([python, "-m", "pip", "install", "--upgrade", "pip"])
        execute([python, "-m", "pip", "install", "-r", REQUIREMENTS_FILES[requirements_set]])
    elif task == "install":
        check("install-python", [])
        execute([*npm_command(), "--prefix", "webapp", "ci"])
        check("install-hooks", [])
    elif task == "install-hooks":
        install_git_hooks()
    elif task == "remove-worktree":
        # A worktree links the main checkout's .venv into itself, and
        # `git worktree remove` follows that link on Windows -- it deletes the
        # main checkout's virtualenv. The helper drops the links first, so the
        # removal only ever deletes the worktree's own files.
        if not extra:
            raise RuntimeError("remove-worktree needs the path of the worktree to remove")
        from scripts.remove_worktree import remove_worktree

        return remove_worktree(Path(extra[0]), cwd=ROOT)
    elif task == "lint":
        execute([python, "scripts/check_workflow_pins.py"])
        execute([python, "-m", "ruff", "check", "."])
        execute([python, "-m", "ruff", "format", "--check", "."])
        check("mypy", [])
        execute([python, "-m", "pip_audit", "-r", "requirements.txt"])
    elif task == "mypy":
        execute([python, "-m", "mypy", "."])
        execute([python, *SIDECAR_MYPY_ARGS])
    elif task in {"test", "unit"}:
        with isolated_environment() as (root, isolated_paths):
            args = ["tests/unit/", "-q"] if task == "unit" else []
            execute(
                [
                    python,
                    "-m",
                    "pytest",
                    *args,
                    *parallel_args(jobs),
                    "--basetemp",
                    str(root / "tests"),
                    *extra,
                ],
                isolated_paths=isolated_paths,
            )
    elif task == "test-windows":
        # The native Windows gate: only the modules whose subject is the
        # Windows platform. The rest of the suite runs on the Windows runner
        # in the full-suite workflow (main pushes and the nightly run).
        with isolated_environment() as (root, isolated_paths):
            execute(
                [
                    python,
                    "-m",
                    "pytest",
                    "tests/",
                    "-m",
                    "windows",
                    *parallel_args(jobs),
                    "--basetemp",
                    str(root / "tests"),
                    *extra,
                ],
                isolated_paths=isolated_paths,
            )
    elif task == "test-shard":
        # One shard of the suite: whole test modules only, so the fixed-port
        # helpers and tests/conftest.py's import-time setup stay in one process.
        with isolated_environment() as (root, isolated_paths):
            modules = suite_files()
            shard = shard_files(shard_id, shards, modules)
            print(f"Shard {shard_id}/{shards}: {len(shard)} of {len(modules)} test modules")
            for module in shard:
                print(f"  {module}")
            execute(
                [
                    python,
                    "-m",
                    "pytest",
                    "tests/",
                    *shard_deselections(modules, shard),
                    *parallel_args(jobs),
                    "--basetemp",
                    str(root / "tests"),
                    *extra,
                ],
                isolated_paths=isolated_paths,
            )
    elif task == "record-shard-weights":
        # Measure how long every test module takes so the shard planner can
        # balance by runtime instead of by file or test count.
        #
        # The measurement runs with the same worker count the shards use, so
        # the numbers describe the runs they plan: a module's cost inside a
        # four-worker shard is not its serial cost.
        with isolated_environment() as (root, isolated_paths):
            report = root / "durations.txt"
            print("Running the suite to measure per-module durations ...")
            execute(
                [
                    python,
                    "-m",
                    "pytest",
                    "--durations=0",
                    "-vv",
                    *parallel_args(jobs),
                    "--basetemp",
                    str(root / "tests"),
                ],
                isolated_paths=isolated_paths,
                stdout=report,
            )
            durations = parse_durations(report.read_text(encoding="utf-8", errors="replace"))
            target = weights_path()
            write_weights(target, durations)
            print(f"Wrote {len(durations)} module durations to {target}")
    elif task == "web-test":
        args = [*web_test_worker_args(available_cores(), os.environ, extra), *extra]
        execute([*npm_command(), "--prefix", "webapp", "test", *(["--", *args] if args else [])])
    elif task == "web-lint":
        # The frontend's lint. The shared CI workflow runs it inside the
        # required `test-frontend / lint-and-test` job, so a lint error blocks
        # a merge -- which means the local gate has to run it too, or
        # `make lint && make test && make web-test` can be green while CI is
        # red.
        # `npm lint` is not a builtin the way `npm test` is, so the
        # script has to be named explicitly.
        execute([*npm_command(), "--prefix", "webapp", "run", "lint"])
    elif task == "gate":
        # Only the pytest step runs the suite, so only it is told how many
        # workers to use. `lint` runs ruff and mypy; `web-lint` runs eslint;
        # `web-test` runs vitest, and bounds its own workers.
        check("lint", [])
        check("test", [], jobs=jobs)
        check("web-lint", [])
        check("web-test", [])
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "task",
        choices=(
            "install",
            "install-python",
            "install-hooks",
            "remove-worktree",
            "lint",
            "mypy",
            "test",
            "test-shard",
            "test-windows",
            "unit",
            "web-lint",
            "web-test",
            "gate",
            "record-shard-weights",
            "resolve-generated",
        ),
    )
    # The shard id and count come from the command line locally and from the
    # environment in CI, where the matrix value is passed through an env var
    # instead of being interpolated into the shell command.
    parser.add_argument("--shard-id", type=int, default=None, help="1-based shard to run")
    parser.add_argument("--shards", type=int, default=None, help="total number of shards")
    parser.add_argument(
        "--jobs",
        type=int,
        default=None,
        help="run the suite in this many parallel workers (1 = serial)",
    )
    parser.add_argument(
        "--set",
        dest="requirements_set",
        choices=tuple(REQUIREMENTS_FILES),
        default="all",
        help="which dependency set to install: 'test' for the suite's, "
        "'lint' for the static gate's, 'all' for both. Only "
        "'install-python' takes it -- 'install' is the full setup, hooks "
        "included",
    )
    args, extra = parser.parse_known_args()
    if extra and args.task not in {
        "test",
        "unit",
        "test-shard",
        "test-windows",
        "web-test",
        "remove-worktree",
    }:
        parser.error("additional arguments are supported only for test commands")
    if args.requirements_set != "all" and args.task != "install-python":
        parser.error("--set is supported only for the install-python task")
    if args.jobs is not None and args.task not in {
        "test",
        "unit",
        "test-shard",
        "test-windows",
        "record-shard-weights",
        "gate",
    }:
        parser.error(
            "--jobs is supported only for the test, unit, test-shard, test-windows, "
            "record-shard-weights and gate tasks"
        )
    shard_id = args.shard_id
    if shard_id is None:
        shard_id = int(os.environ.get("RUNWAY_PYTEST_SHARD_ID", "1"))
    shards = args.shards
    if shards is None:
        shards = int(os.environ.get("RUNWAY_PYTEST_SHARDS", str(DEFAULT_SHARDS)))
    jobs = args.jobs
    if jobs is None:
        # The recording has to measure what the shards run, and the shards
        # run four workers -- so the default here is four too, and the same
        # numbers come out whether the table is recorded locally or in CI.
        default = "4" if args.task == "record-shard-weights" else "0"
        jobs = int(os.environ.get("RUNWAY_TEST_JOBS", default))
    try:
        status = check(
            args.task,
            extra,
            shard_id=shard_id,
            shards=shards,
            jobs=jobs,
            requirements_set=args.requirements_set,
        )
    except subprocess.CalledProcessError as exc:
        return exc.returncode
    except RuntimeError as exc:
        parser.exit(1, f"{exc}\n")
    return status or 0


if __name__ == "__main__":
    raise SystemExit(main())
