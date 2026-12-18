#!/usr/bin/env bash
# Runs the checks a new commit must pass before it goes live.
# Usage: deploy/test.sh [repo_dir] [python]   (defaults: this checkout, .venv python)
set -euo pipefail
R="${1:-$(cd "$(dirname "$0")/.." && pwd)}"
PY="${2:-/srv/linesmith/.venv/bin/python}"
cd "$R"
echo "compile"
"$PY" -m compileall -q nfl-props-tracker Model/tennis-longshots nba-props stale-lines deploy >/dev/null
test -s nfl-props-tracker/app.html
for t in Model/tennis-longshots/tests/test_*.py nba-props/tests/test_*.py stale-lines/tests/test_*.py nfl-props-tracker/tests/test_*.py; do
  echo "test $t"
  timeout 300 "$PY" "$t" >/dev/null
done
echo "ALL TESTS PASSED"
