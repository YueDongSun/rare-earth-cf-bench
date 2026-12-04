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
  printf '1\n' > "$reward"
else
  printf '0\n' > "$reward"
fi
exit "$status"
