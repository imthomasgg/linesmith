#!/usr/bin/env bash
# Runs the checks a new commit must pass before it goes live.
# Usage: deploy/test.sh [repo_dir] [python]   (defaults: this checkout, .venv python)
set -euo pipefail
# the tests see a bare environment: a setting in the server's env file (KALSHI_PAPER_OFF, NFL_SCAN, a webhook) failed a test,
# and with it every later deploy, or could have reached a real channel (self-audit 2026-12-27)
for v in $(compgen -e); do
  case "$v" in PATH|HOME|LANG|LC_*|TZ|USER|LOGNAME|SHELL|TERM|LD_LIBRARY_PATH) ;; *) unset "$v" 2>/dev/null || true ;; esac
done
R="${1:-$(cd "$(dirname "$0")/.." && pwd)}"
PY="${2:-/srv/linesmith/.venv/bin/python}"
cd "$R"
# the tests' scratch folders go in one place, removed at the end: each run left about 36 in /tmp (2,196 on the server by
# 2026-12-22)
TMPDIR=$(mktemp -d); export TMPDIR
trap 'rm -rf "$TMPDIR" || true' EXIT  # a failed cleanup is not a failed test
echo "compile"
"$PY" -m compileall -q nfl-props-tracker Model/tennis-longshots nba-props stale-lines deploy >/dev/null
test -s nfl-props-tracker/app.html
# the lock on Thomas's no-orders rule (2026-12-20): a commit without it doesn't go live
test -s Model/tennis-longshots/tests/test_no_orders.py
for t in Model/tennis-longshots/tests/test_*.py nba-props/tests/test_*.py stale-lines/tests/test_*.py nfl-props-tracker/tests/test_*.py; do
  echo "test $t"
  timeout 300 "$PY" "$t" >/dev/null
done
echo "ALL TESTS PASSED"
