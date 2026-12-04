"""Scaffold a task directory. The scaffold does not pass ``make validate``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from cfbench.taskfmt.validate import TaskFormatError, parse_task_id

_DOCKERFILE = """\
FROM python:3.12.7-slim-bookworm

# Harbor's docker environment requires bash. This Debian base provides /bin/bash.
# pytest is installed here so the verifier does not use the network.
# The pin matches uv.lock. NumPy and SciPy are not installed: docs/adr/0003-tooling.md.
COPY --from=ghcr.io/astral-sh/uv:0.9.18 /uv /usr/local/bin/uv
RUN uv pip install --system pytest==9.2.0

WORKDIR /workspace
ENV CFBENCH_WORKSPACE=/workspace
"""

_SOLVE = """\
#!/bin/sh
echo "reference solution is not written" >&2
exit 1
"""

_TEST_SH = """\
#!/bin/bash
set -u
reward="${CFBENCH_REWARD_PATH:-/logs/verifier/reward.txt}"
mkdir -p "$(dirname "$reward")"
if [ -z "${CFBENCH_WORKSPACE:-}" ]; then
  export CFBENCH_WORKSPACE=/workspace
fi
if [ -n "${CFBENCH_TEST_FILE:-}" ]; then
  test_file="$CFBENCH_TEST_FILE"
elif [ -f /tests/test_outputs.py ]; then
  test_file=/tests/test_outputs.py
else
  test_file="$(cd "$(dirname "$0")" && pwd)/test_outputs.py"
fi
py="${CFBENCH_PYTHON:-python3}"
set +e
"$py" -m pytest -q "$test_file"
status=$?
set -e
if [ "$status" -eq 0 ]; then
  printf '1\\n' > "$reward"
else
  printf '0\\n' > "$reward"
fi
exit "$status"
"""

_TEST = '''\
"""Placeholder verifier.

Replace this with deterministic checks. Numeric tolerances must be read by name
from spec/TOLERANCES.md. Do not hard-code a threshold.
"""

import os
from pathlib import Path


def test_placeholder_output() -> None:
    workspace = Path(os.environ["CFBENCH_WORKSPACE"])
    assert (workspace / "TODO_OUTPUT").is_file()
'''

_INSTRUCTION = """\
# Task

TODO: state what the agent under test must produce. Do not describe the hidden
verifier and do not include the answer.

Spec reference: see `spec_reference` in `task.toml`. If that section does not
define the inputs, outputs, and pass criteria, stop and open a
`needs-science-decision` issue.
"""


def scaffold_task(task_id: str, tasks_root: Path) -> Path:
    """Create ``tasks_root/task_id`` and return that path."""
    parsed = parse_task_id(task_id)
    destination = tasks_root / parsed.text
    if destination.exists():
        raise TaskFormatError(f"{destination} already exists")
    (destination / "environment").mkdir(parents=True)
    (destination / "solution").mkdir()
    (destination / "tests").mkdir()
    manifest = "\n".join(
        (
            'schema_version = "1.4"',
            "",
            "[metadata]",
            f'id = "{parsed.text}"',
            f'family = "{parsed.family}"',
            'difficulty = "unspecified"',
            'spec_reference = "spec/TASKS.md#task-families"',
            'author = "unassigned"',
            'status = "draft"',
            "",
            "[verifier]",
            "timeout_sec = 60",
            'environment_mode = "separate"',
            "",
            "[agent]",
            "timeout_sec = 60",
            "",
            "[environment]",
            "build_timeout_sec = 60",
            'workdir = "/workspace"',
            "",
        )
    )
    (destination / "task.toml").write_text(manifest, encoding="utf-8")
    (destination / "instruction.md").write_text(_INSTRUCTION, encoding="utf-8")
    (destination / "environment" / "Dockerfile").write_text(_DOCKERFILE, encoding="utf-8")
    solve = destination / "solution" / "solve.sh"
    solve.write_text(_SOLVE, encoding="utf-8")
    solve.chmod(0o755)
    test_sh = destination / "tests" / "test.sh"
    test_sh.write_text(_TEST_SH, encoding="utf-8")
    test_sh.chmod(0o755)
    (destination / "tests" / "test_outputs.py").write_text(_TEST, encoding="utf-8")
    return destination


def main(argv: list[str] | None = None) -> int:
    """CLI wrapper around ``scaffold_task``."""
    parser = argparse.ArgumentParser(description="Scaffold a task directory.")
    parser.add_argument("task_id")
    parser.add_argument("--tasks-root", type=Path, default=Path("tasks"))
    args = parser.parse_args(argv)
    try:
        destination = scaffold_task(args.task_id, args.tasks_root)
    except TaskFormatError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(destination)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
