#!/bin/bash
set -u

mkdir -p /logs/verifier

# When running with Harbor [verifier].environment_mode = "separate", restore agent /app snapshot
if [ -d /logs/artifacts/app ]; then
  rm -rf /app
  cp -a /logs/artifacts/app /app
fi

cd /app || { echo "0.0" > /logs/verifier/reward.txt; exit 0; }
export PYTHONPATH="/app/src:/app:${PYTHONPATH:-}"

# 1. Execute pass_to_pass baseline regression tests first.
# Per Innodata Harbor rubric: if any regression test fails, reward must be 0.0.
if [ -f /tests/pass_to_pass.json ]; then
  mapfile -t REGRESSION_TARGETS < <(python3 -c '
import json
with open("/tests/pass_to_pass.json", encoding="utf-8") as fh:
    items = json.load(fh)
for item in items:
    if isinstance(item, str) and item.strip():
        print(item.strip())
')
  if [ "${#REGRESSION_TARGETS[@]}" -gt 0 ]; then
    if ! pytest -q "${REGRESSION_TARGETS[@]}" > /logs/verifier/regression.log 2>&1; then
      cat /logs/verifier/regression.log || true
      echo "0.0" > /logs/verifier/reward.txt
      exit 0
    fi
  fi
fi

# 2. Execute fail_to_pass feature tests and compute exact share of passing tests.
mapfile -t FEATURE_TARGETS < <(python3 -c '
import json, pathlib
p = pathlib.Path("/tests/fail_to_pass.json")
if p.exists():
    items = json.loads(p.read_text(encoding="utf-8"))
    for item in items:
        if isinstance(item, str) and item.strip():
            print(item.strip())
')

if [ "${#FEATURE_TARGETS[@]}" -eq 0 ]; then
  FEATURE_TARGETS=(/tests)
fi

pytest --ctrf /logs/verifier/ctrf.json -rA "${FEATURE_TARGETS[@]}" > /logs/verifier/feature.log 2>&1 || true
cat /logs/verifier/feature.log || true

python3 - <<'PYEOF'
import json
from pathlib import Path

ctrf_path = Path("/logs/verifier/ctrf.json")
reward_path = Path("/logs/verifier/reward.txt")
if not ctrf_path.exists():
    reward_path.write_text("0.0\n", encoding="utf-8")
    raise SystemExit(0)

try:
    data = json.loads(ctrf_path.read_text(encoding="utf-8"))
    summary = data.get("results", {}).get("summary", {})
    tests = data.get("results", {}).get("tests", [])
    total = int(summary.get("tests") or len(tests) or 0)
    passed = int(summary.get("passed") or sum(1 for t in tests if t.get("status") == "passed") or 0)
    failed = int(summary.get("failed") or 0)
    other = int(summary.get("other") or 0)
    if total <= 0:
        reward = "0.0"
    elif passed == total and failed == 0 and other == 0:
        reward = "1.0"
    else:
        reward = f"{passed / total:.4f}".rstrip("0").rstrip(".") or "0.0"
        if reward in {"0", "1"}:
            reward = f"{reward}.0"
    reward_path.write_text(reward + "\n", encoding="utf-8")
except Exception:
    reward_path.write_text("0.0\n", encoding="utf-8")
PYEOF
