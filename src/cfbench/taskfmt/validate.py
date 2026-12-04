"""Validate Harbor task directories on the local machine.

The workspace directory is the path in ``CFBENCH_WORKSPACE``. Timeouts come
from the Harbor sections of ``task.toml``
(``docs/adr/0004-harbor-task-package.md``, which extends
``docs/adr/0002-task-format.md``). Science tasks take numeric tolerances by
name from ``spec/TOLERANCES.md``; this module does not define any.
"""

from __future__ import annotations

import argparse
import os
import re
import signal
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

_TASK_ID = re.compile(
    r"^(?P<family>[a-z][a-z0-9]*(?:_[a-z][a-z0-9]*)*)"
    r"_(?P<number>[0-9]{3})"
    r"_(?P<slug>[a-z][a-z0-9]*(?:_[a-z][a-z0-9]*)*)$"
)
_STATUSES = frozenset({"draft", "ready"})
_REQUIRED_FILES = (
    "task.toml",
    "instruction.md",
    "environment/Dockerfile",
    "solution/solve.sh",
    "tests/test.sh",
    "tests/test_outputs.py",
)
_SCHEMA_VERSION = "1.4"
_WORK_DIR = "/workspace"
_SEPARATE = "separate"
_REWARD_PASS = "1\n"
_REWARD_FAIL = "0\n"


class TaskFormatError(Exception):
    """A task directory breaks the format contract in ADR 0002 and ADR 0004."""


@dataclass(frozen=True)
class TaskId:
    """Parsed ``<family>_<nnn>_<slug>`` task id."""

    family: str
    number: str
    slug: str

    @property
    def text(self) -> str:
        """Return the id as a single snake_case string."""
        return f"{self.family}_{self.number}_{self.slug}"


@dataclass(frozen=True)
class Timeouts:
    """Per-stage limits from Harbor sections of ``task.toml``, in seconds.

    ``build_sec`` is ``[environment].build_timeout_sec``. ``agent_sec`` is
    ``[agent].timeout_sec``. ``verifier_sec`` is ``[verifier].timeout_sec``.
    Local validate checks ``build_sec`` and does not build the image.
    """

    build_sec: int
    agent_sec: int
    verifier_sec: int


@dataclass(frozen=True)
class TaskManifest:
    """Required fields of ``task.toml``."""

    id: str
    family: str
    difficulty: str
    spec_reference: str
    author: str
    status: str
    timeouts: Timeouts


@dataclass(frozen=True)
class VerifierRun:
    """One run of ``tests/test.sh``."""

    returncode: int
    output: str
    reward: str


def parse_task_id(value: str) -> TaskId:
    """Parse a task id. Raise ``TaskFormatError`` when the shape is wrong."""
    match = _TASK_ID.fullmatch(value)
    if match is None:
        raise TaskFormatError(f"task id must be <family>_<nnn>_<slug> in snake_case, got {value!r}")
    return TaskId(
        family=match.group("family"),
        number=match.group("number"),
        slug=match.group("slug"),
    )


def validate_tasks(tasks_root: Path) -> str:
    """Validate every task directory under ``tasks_root``."""
    if not tasks_root.is_dir():
        raise TaskFormatError(f"tasks root is not a directory: {tasks_root}")
    task_dirs = sorted(
        path for path in tasks_root.iterdir() if path.is_dir() and not path.name.startswith(".")
    )
    if not task_dirs:
        raise TaskFormatError(f"no tasks under {tasks_root}")
    return "\n".join(validate_task(task_dir) for task_dir in task_dirs)


def validate_task(task_dir: Path) -> str:
    """Check structure, require the solution to pass, and require do-nothing to fail."""
    manifest = load_manifest(task_dir)
    solved = _run_with_solution(task_dir, manifest.timeouts)
    if solved.returncode != 0 or solved.reward != _REWARD_PASS:
        raise TaskFormatError(
            f"{task_dir.name}: reference solution failed its verifier "
            f"(exit {solved.returncode}, reward {solved.reward!r})\n{solved.output}"
        )
    empty = run_empty_verifier(task_dir)
    if empty.returncode == 0 or empty.reward != _REWARD_FAIL:
        raise TaskFormatError(
            f"{task_dir.name}: do-nothing run must exit non-zero and write reward 0\n{empty.output}"
        )
    return "\n".join(
        (
            f"{task_dir.name}: structure ok",
            f"{task_dir.name}: solution verifier passed",
            f"{task_dir.name}: do-nothing verifier failed as required",
            empty.output.rstrip(),
        )
    )


def run_empty_verifier(task_dir: Path) -> VerifierRun:
    """Run the verifier in an empty workspace, without the reference solution."""
    manifest = load_manifest(task_dir)
    with tempfile.TemporaryDirectory(prefix="cfbench-empty-") as empty:
        return _verifier(task_dir, Path(empty), manifest.timeouts.verifier_sec)


def load_manifest(task_dir: Path) -> TaskManifest:
    """Read ``task.toml`` and check the directory shape.

    Timeouts are the Harbor ``timeout_sec`` and ``build_timeout_sec`` fields.
    No physics is interpreted.
    """
    for relative in _REQUIRED_FILES:
        _require_nonempty(task_dir, relative)
    _require_dockerfile(task_dir / "environment" / "Dockerfile")
    manifest = _parse_manifest(task_dir / "task.toml")
    parsed = parse_task_id(manifest.id)
    if task_dir.name != manifest.id:
        raise TaskFormatError(f"{task_dir.name}: directory name must equal id {manifest.id!r}")
    if manifest.family != parsed.family:
        raise TaskFormatError(
            f"{manifest.id}: family {manifest.family!r} does not match the id family "
            f"{parsed.family!r}"
        )
    if manifest.status not in _STATUSES:
        raise TaskFormatError(f"{manifest.id}: status must be draft or ready")
    _require_reference_file(manifest.spec_reference, _find_repo_root(task_dir))
    return manifest


def _run_with_solution(task_dir: Path, timeouts: Timeouts) -> VerifierRun:
    with tempfile.TemporaryDirectory(prefix="cfbench-sol-") as solved_name:
        workspace = Path(solved_name)
        _run_solution(task_dir, workspace, timeouts.agent_sec)
        return _verifier(task_dir, workspace, timeouts.verifier_sec)


def _run_solution(task_dir: Path, workspace: Path, timeout_sec: int) -> None:
    script = (task_dir / "solution" / "solve.sh").resolve()
    completed = _run_bounded(
        ["bash", str(script)],
        workspace,
        timeout_sec,
        f"{task_dir.name}: reference solution exceeded {timeout_sec}s",
    )
    if completed.returncode != 0:
        raise TaskFormatError(
            f"{task_dir.name}: reference solution exited {completed.returncode}\n"
            f"{completed.stdout}{completed.stderr}"
        )


def _verifier(task_dir: Path, workspace: Path, timeout_sec: int) -> VerifierRun:
    script = (task_dir / "tests" / "test.sh").resolve()
    test_file = (task_dir / "tests" / "test_outputs.py").resolve()
    with tempfile.TemporaryDirectory(prefix="cfbench-reward-") as reward_dir:
        reward_path = Path(reward_dir) / "reward.txt"
        completed = _run_bounded(
            ["bash", str(script)],
            workspace,
            timeout_sec,
            f"{task_dir.name}: verifier exceeded {timeout_sec}s",
            extra_env={
                "CFBENCH_PYTHON": sys.executable,
                "CFBENCH_TEST_FILE": str(test_file),
                "CFBENCH_REWARD_PATH": str(reward_path),
            },
        )
        if not reward_path.is_file():
            raise TaskFormatError(
                f"{task_dir.name}: verifier did not write a reward file\n"
                f"{completed.stdout}{completed.stderr}"
            )
        reward = reward_path.read_text(encoding="utf-8")
    return VerifierRun(
        returncode=completed.returncode,
        output=completed.stdout + completed.stderr,
        reward=reward,
    )


def _run_bounded(
    command: list[str],
    workspace: Path,
    timeout_sec: int,
    timeout_message: str,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run ``command`` and stop the whole process group when ``timeout_sec`` elapses."""
    env = _workspace_env(workspace)
    if extra_env is not None:
        env.update(extra_env)
    process = subprocess.Popen(
        command,
        cwd=workspace,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=timeout_sec)
    except subprocess.TimeoutExpired as exc:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        raise TaskFormatError(timeout_message) from exc
    returncode = process.returncode
    if returncode is None:
        raise TaskFormatError(f"{timeout_message}: process exited without a return code")
    return subprocess.CompletedProcess(
        command,
        returncode,
        stdout=stdout,
        stderr=stderr,
    )


def _workspace_env(workspace: Path) -> dict[str, str]:
    env = dict(os.environ)
    env["CFBENCH_WORKSPACE"] = str(workspace)
    return env


def _require_nonempty(task_dir: Path, relative: str) -> None:
    path = task_dir / relative
    if not path.is_file():
        raise TaskFormatError(f"{task_dir.name}: missing {relative}")
    if path.stat().st_size == 0:
        raise TaskFormatError(f"{task_dir.name}: {relative} is empty")


def _require_dockerfile(path: Path) -> None:
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("FROM "):
            return
        raise TaskFormatError(f"{path}: the first instruction must be FROM")
    raise TaskFormatError(f"{path}: missing FROM")


def _parse_manifest(path: Path) -> TaskManifest:
    table = _as_table(tomllib.loads(path.read_text(encoding="utf-8")), str(path))
    where = str(path)
    if "timeouts" in table:
        raise TaskFormatError(
            f"{where} custom [timeouts] is not a Harbor field; "
            "use agent, verifier, and environment timeout fields"
        )
    _require_schema_version(table, where)
    metadata = _as_table(table.get("metadata"), f"{where} metadata")
    verifier = _as_table(table.get("verifier"), f"{where} verifier")
    agent = _as_table(table.get("agent"), f"{where} agent")
    environment = _as_table(table.get("environment"), f"{where} environment")
    if _require_str(verifier, "environment_mode", f"{where} verifier") != _SEPARATE:
        raise TaskFormatError(f'{where} verifier.environment_mode must be "separate"')
    if _require_str(environment, "workdir", f"{where} environment") != _WORK_DIR:
        raise TaskFormatError(f'{where} environment.workdir must be "/workspace"')
    return TaskManifest(
        id=_require_str(metadata, "id", f"{where} metadata"),
        family=_require_str(metadata, "family", f"{where} metadata"),
        difficulty=_require_str(metadata, "difficulty", f"{where} metadata"),
        spec_reference=_require_str(metadata, "spec_reference", f"{where} metadata"),
        author=_require_str(metadata, "author", f"{where} metadata"),
        status=_require_str(metadata, "status", f"{where} metadata"),
        timeouts=Timeouts(
            build_sec=_require_positive_whole_number(
                environment,
                "build_timeout_sec",
                f"{where} environment",
            ),
            agent_sec=_require_positive_whole_number(
                agent,
                "timeout_sec",
                f"{where} agent",
            ),
            verifier_sec=_require_positive_whole_number(
                verifier,
                "timeout_sec",
                f"{where} verifier",
            ),
        ),
    )


def _require_schema_version(table: dict[str, object], where: str) -> None:
    if "schema_version" not in table:
        raise TaskFormatError(f"{where} missing schema_version")
    if table["schema_version"] != _SCHEMA_VERSION:
        raise TaskFormatError(f'{where} schema_version must be "1.4"')


def _require_reference_file(reference: str, repo_root: Path) -> None:
    path_part = reference.split("#", 1)[0]
    if path_part == "" or not (repo_root / path_part).is_file():
        raise TaskFormatError(f"spec_reference file does not exist: {path_part}")


def _as_table(value: object, where: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise TaskFormatError(f"{where} must be a table")
    table: dict[str, object] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            raise TaskFormatError(f"{where} has a non-string key")
        table[key] = item
    return table


def _require_str(table: dict[str, object], key: str, where: str) -> str:
    if key not in table:
        raise TaskFormatError(f"{where} missing {key}")
    value = table[key]
    if not isinstance(value, str) or value == "":
        raise TaskFormatError(f"{where} {key} must be a non-empty string")
    return value


def _whole_number(value: object) -> int | None:
    """Return ``value`` as an int when it is an int or a whole float."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if isinstance(value, float) and not value.is_integer():
        return None
    return int(value)


def _require_positive_whole_number(table: dict[str, object], key: str, where: str) -> int:
    if key not in table:
        raise TaskFormatError(f"{where} missing {key}")
    number = _whole_number(table[key])
    if number is None or number < 1:
        raise TaskFormatError(f"{where} {key} must be a positive whole number")
    return number


def _find_repo_root(start: Path) -> Path:
    for candidate in (start.resolve(), *start.resolve().parents):
        if (candidate / "pyproject.toml").is_file():
            return candidate
    raise TaskFormatError(f"no pyproject.toml above {start}")


def main(argv: list[str] | None = None) -> int:
    """CLI entry for ``python -m cfbench.taskfmt.validate``."""
    parser = argparse.ArgumentParser(description="Validate task directories.")
    parser.add_argument("--tasks-root", type=Path, default=Path("tasks"))
    parser.add_argument("--task", default=None, help="Validate one task id.")
    parser.add_argument(
        "--empty",
        action="store_true",
        help="Run only the do-nothing verifier and return its exit code.",
    )
    args = parser.parse_args(argv)
    if args.empty:
        if args.task is None:
            print("--empty requires --task", file=sys.stderr)
            return 2
        try:
            result = run_empty_verifier(args.tasks_root / args.task)
        except TaskFormatError as exc:
            print(exc, file=sys.stderr)
            return 1
        sys.stdout.write(result.output)
        return result.returncode
    try:
        if args.task is None:
            report = validate_tasks(args.tasks_root)
        else:
            report = validate_task(args.tasks_root / args.task)
    except TaskFormatError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
