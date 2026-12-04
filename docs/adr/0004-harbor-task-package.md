# 4. Harbor task package

Date: 2026-12-04

## Status

Accepted

## Context

ADR 0002 is the local task contract: an instruction, an environment, a reference solution, and a hidden verifier. `make validate` still rejects a task whose verifier passes when the solution does nothing.

Harbor schema 1.4 grades that same directory as a Terminal-Bench task. The local harness stays. Harbor's timeout fields are the timeout source, so the custom `[timeouts]` table is dropped. `harbor lint` flags `shared-verifier` by default, and `unknown-config-field` flags keys Harbor does not know.

`spec/` does not define crystal-field inputs, outputs, or tolerances. This decision adds none.

## Decision

ADR 0002 remains the local contract. This decision extends each `tasks/<task_id>/` directory so the same files are a Harbor task.

`task.toml` contains:

- `schema_version` = `"1.4"`.
- Bench identity in `[metadata]`, which Harbor treats as arbitrary metadata: `id`, `family`, `difficulty`, `spec_reference`, `author`, and `status` (`draft` or `ready`). The directory name equals `metadata.id`. `family` matches the family parsed from that id. `spec_reference` is a repository path, optionally followed by `#anchor`, and the path must exist.
- `[agent].timeout_sec` limits `solution/solve.sh`. The value is a positive whole number: an integer, or a float with no fractional part. The local harness uses it as seconds. Any other value is a task-format error.
- `[verifier].timeout_sec` limits each verifier run, including the do-nothing run, under the same whole-number rule.
- `[environment].build_timeout_sec` is a positive whole number. Local validate checks it and does not build the image.
- `[verifier].environment_mode` = `"separate"`.
- `[environment].workdir` = `/workspace`.

`tests/test.sh` is required, non-empty, and mode `0755`. The local harness runs that script, not pytest directly. The script runs pytest and writes the reward. The reward path is `CFBENCH_REWARD_PATH` when that variable is set, otherwise `/logs/verifier/reward.txt`. The test file is `CFBENCH_TEST_FILE` when set, otherwise `/tests/test_outputs.py` when that file exists, otherwise the script's sibling `test_outputs.py`. Python is `CFBENCH_PYTHON` when set, otherwise `python3`. When `CFBENCH_WORKSPACE` is unset, the script exports `/workspace`. The local harness still sets `CFBENCH_WORKSPACE` itself. It sets `CFBENCH_PYTHON` to `sys.executable`, points `CFBENCH_TEST_FILE` at the task's `tests/test_outputs.py`, and points `CFBENCH_REWARD_PATH` at a temporary file outside the workspace.

A solution run must exit 0 and leave reward text `1\n`. A do-nothing run must exit non-zero and leave reward text `0\n`. A missing reward file is a task-format error. Exceeding a timeout is a task-format failure, and the timed-out process group is killed.

Artifacts for a separate verifier are a top-level `artifacts` list of absolute container paths, placed before any table header. Harbor copies those paths back to the same paths in the verifier. `destination` only affects the host archive. `tasks/example_000_smoke` declares `artifacts = ["/workspace/smoke_marker.txt"]`.

The smoke task and `tools/new_task.py` use one image baseline: `python:3.12.7-slim-bookworm`, bash from that Debian image, and `pytest==9.2.0` installed with `uv` so the verifier does not use the network. The pytest pin matches `uv.lock`. NumPy and SciPy are not installed (`docs/adr/0003-tooling.md`). The smoke task remains a harness check that the solution wrote the marker file named in its instruction. That marker is not a physical quantity.

`tools/new_task.py` still writes a solution that exits non-zero. A scaffold is not a passing task. Its agent, verifier, and build timeouts are 60 seconds each.

## Consequences

`src/cfbench/taskfmt/` enforces this package and nothing about crystal-field physics. A science task still cannot be marked ready by this validator alone. The owner defines inputs, outputs, and tolerances in `spec/`. Harbor lint and an oracle run need a Harbor install. The oracle run also needs Docker. Local `make validate` does not call Harbor and does not build the image.
