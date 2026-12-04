"""Task-format validator, scaffolder, and the format-demo meta-test."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from cfbench.taskfmt.validate import (
    TaskFormatError,
    load_manifest,
    parse_task_id,
    validate_task,
    validate_tasks,
)
from tools.new_task import scaffold_task


def test_parse_task_id_accepts_the_documented_shape() -> None:
    parsed = parse_task_id("cf_t2_001_laf3_er_levels")
    assert parsed.family == "cf_t2"
    assert parsed.number == "001"
    assert parsed.slug == "laf3_er_levels"
    parsed_demo = parse_task_id("example_000_smoke")
    assert parsed_demo.family == "example"
    with pytest.raises(TaskFormatError):
        parse_task_id("NotATask")


def test_scaffold_writes_the_contract_and_refuses_to_overwrite(tmp_path: Path) -> None:
    created = scaffold_task("cf_t1_001_placeholder", tmp_path)
    assert (created / "task.toml").is_file()
    assert (created / "instruction.md").is_file()
    assert (created / "environment" / "Dockerfile").is_file()
    assert (created / "solution" / "solve.sh").is_file()
    test_sh = created / "tests" / "test.sh"
    assert test_sh.is_file()
    assert test_sh.stat().st_mode & 0o111
    smoke = Path("tasks/example_000_smoke")
    assert test_sh.read_text(encoding="utf-8") == (smoke / "tests" / "test.sh").read_text(
        encoding="utf-8"
    )
    assert (created / "environment" / "Dockerfile").read_text(encoding="utf-8") == (
        smoke / "environment" / "Dockerfile"
    ).read_text(encoding="utf-8")
    manifest = (created / "task.toml").read_text(encoding="utf-8")
    assert 'schema_version = "1.4"' in manifest
    assert 'environment_mode = "separate"' in manifest
    assert "build_timeout_sec = 60" in manifest
    assert "timeout_sec = 60" in manifest
    assert "[timeouts]" not in manifest
    assert (created / "tests" / "test_outputs.py").is_file()
    with pytest.raises(TaskFormatError, match="already exists"):
        scaffold_task("cf_t1_001_placeholder", tmp_path)


def _fake_repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "spec").mkdir(parents=True)
    (root / "spec" / "TASKS.md").write_text("# Tasks\n", encoding="utf-8")
    (root / "pyproject.toml").write_text("[project]\nname = 't'\n", encoding="utf-8")
    return root


def test_placeholder_solution_does_not_pass_validate(tmp_path: Path) -> None:
    root = _fake_repo(tmp_path)
    created = scaffold_task("cf_t1_001_placeholder", root / "tasks")
    with pytest.raises(TaskFormatError, match="exited"):
        validate_task(created)


def test_vacuous_verifier_is_rejected(tmp_path: Path) -> None:
    root = _fake_repo(tmp_path)
    task = _write_task(
        root,
        "example_009_vacuous",
        "#!/bin/sh\nexit 0\n",
        "def test_always() -> None:\n    assert True\n",
        (60, 60),
    )
    with pytest.raises(TaskFormatError, match="do-nothing"):
        validate_task(task)


def _write_task(
    root: Path,
    task_id: str,
    solve: str,
    test: str,
    limits: tuple[int, int],
) -> Path:
    agent_sec, verifier_sec = limits
    task = root / "tasks" / task_id
    (task / "environment").mkdir(parents=True)
    (task / "solution").mkdir()
    (task / "tests").mkdir()
    (task / "task.toml").write_text(
        "\n".join(
            (
                'schema_version = "1.4"',
                "",
                "[metadata]",
                f'id = "{task_id}"',
                'family = "example"',
                'difficulty = "trivial"',
                'spec_reference = "spec/TASKS.md"',
                'author = "test"',
                'status = "draft"',
                "",
                "[verifier]",
                f"timeout_sec = {verifier_sec}",
                'environment_mode = "separate"',
                "",
                "[agent]",
                f"timeout_sec = {agent_sec}",
                "",
                "[environment]",
                "build_timeout_sec = 60",
                'workdir = "/workspace"',
                "",
            )
        ),
        encoding="utf-8",
    )
    (task / "instruction.md").write_text("demo\n", encoding="utf-8")
    (task / "environment" / "Dockerfile").write_text(
        "FROM python:3.12.7-slim-bookworm\n",
        encoding="utf-8",
    )
    (task / "solution" / "solve.sh").write_text(solve, encoding="utf-8")
    (task / "tests" / "test_outputs.py").write_text(test, encoding="utf-8")
    _install_test_sh(task)
    return task


def _install_test_sh(task: Path) -> None:
    source = Path("tasks/example_000_smoke/tests/test.sh")
    destination = task / "tests" / "test.sh"
    destination.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    destination.chmod(0o755)


def test_solution_timeout_is_a_validation_failure(tmp_path: Path) -> None:
    root = _fake_repo(tmp_path)
    task = _write_task(
        root,
        "example_011_slow_solution",
        "#!/bin/sh\nsleep 30\n",
        "def test_ok() -> None:\n    assert True\n",
        (1, 30),
    )
    with pytest.raises(TaskFormatError, match="reference solution exceeded 1s"):
        validate_task(task)


def test_verifier_timeout_is_a_validation_failure(tmp_path: Path) -> None:
    root = _fake_repo(tmp_path)
    task = _write_task(
        root,
        "example_012_slow_verifier",
        "#!/bin/sh\nexit 0\n",
        "import time\n\ndef test_slow() -> None:\n    time.sleep(30)\n",
        (30, 1),
    )
    with pytest.raises(TaskFormatError, match="verifier exceeded 1s"):
        validate_task(task)


def test_missing_file_is_rejected(tmp_path: Path) -> None:
    root = _fake_repo(tmp_path)
    task = root / "tasks" / "example_010_broken"
    task.mkdir(parents=True)
    with pytest.raises(TaskFormatError, match="missing"):
        validate_task(task)


def test_fractional_timeout_is_rejected(tmp_path: Path) -> None:
    root = _fake_repo(tmp_path)
    task = _write_task(
        root,
        "example_013_fractional",
        "#!/bin/sh\nexit 0\n",
        "def test_ok() -> None:\n    assert True\n",
        (30, 30),
    )
    path = task / "task.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "timeout_sec = 30\n\n[environment]",
            "timeout_sec = 1.5\n\n[environment]",
        ),
        encoding="utf-8",
    )
    with pytest.raises(TaskFormatError, match="whole number"):
        validate_task(task)


def test_whole_float_timeout_is_accepted(tmp_path: Path) -> None:
    root = _fake_repo(tmp_path)
    agent_sec = 30
    task = _write_task(
        root,
        "example_014_whole_float",
        "#!/bin/sh\nexit 0\n",
        "def test_ok() -> None:\n    assert True\n",
        (agent_sec, agent_sec),
    )
    path = task / "task.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            f"timeout_sec = {agent_sec}\n\n[environment]",
            f"timeout_sec = {agent_sec}.0\n\n[environment]",
        ),
        encoding="utf-8",
    )
    manifest = load_manifest(task)
    assert manifest.timeouts.agent_sec == agent_sec


def test_smoke_test_sh_writes_reward_without_logs(tmp_path: Path) -> None:
    """The committed smoke script writes reward 1 after solve.sh and 0 when empty."""
    task = Path("tasks/example_000_smoke").resolve()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    reward = tmp_path / "reward.txt"
    env = os.environ.copy()
    env["CFBENCH_WORKSPACE"] = str(workspace)
    env["CFBENCH_PYTHON"] = sys.executable
    env["CFBENCH_TEST_FILE"] = str((task / "tests" / "test_outputs.py").resolve())
    env["CFBENCH_REWARD_PATH"] = str(reward)
    empty = subprocess.run(
        ["bash", str(task / "tests" / "test.sh")],
        cwd=workspace,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    assert empty.returncode != 0
    assert reward.read_text(encoding="utf-8") == "0\n"
    solved = subprocess.run(
        ["sh", str(task / "solution" / "solve.sh")],
        cwd=workspace,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    assert solved.returncode == 0, solved.stderr
    graded = subprocess.run(
        ["bash", str(task / "tests" / "test.sh")],
        cwd=workspace,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    assert graded.returncode == 0, graded.stdout + graded.stderr
    assert reward.read_text(encoding="utf-8") == "1\n"


def test_every_task_solution_passes_and_empty_fails() -> None:
    """Meta-test: every committed task passes, and a do-nothing run does not."""
    report = validate_tasks(Path("tasks"))
    assert "example_000_smoke: solution verifier passed" in report
    assert "do-nothing verifier failed as required" in report
