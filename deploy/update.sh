#!/usr/bin/env bash
# Runs every 2 minutes (linesmith-update.timer, as root).
# If GitHub main has a new commit: test it in a scratch copy, and only if the tests pass,
# move the live checkout to it and restart just the services whose code changed.
# A failing commit is never deployed; Discord gets one message per failing commit.
set -uo pipefail
R=/srv/linesmith
PY=$R/.venv/bin/python
STATE=/var/lib/linesmith
mkdir -p "$STATE"
exec 9>"$STATE/update.lock"; flock -n 9 || exit 0
as() { runuser -u linesmith -- "$@"; }
notify() {  # one short Discord line; webhook comes from /etc/linesmith.env, never printed
  [ -n "${DISCORD_WEBHOOK:-}" ] || return 0
  python3 - "$1" <<'PY'
import json, os, sys, urllib.request
req = urllib.request.Request(os.environ["DISCORD_WEBHOOK"], data=json.dumps({"content": sys.argv[1][:1900]}).encode(),
                             headers={"Content-Type": "application/json", "User-Agent": "linesmith-server"})
try: urllib.request.urlopen(req, timeout=15)
except Exception as e: print("discord:", e)
PY
}

as git -C "$R" fetch -q origin main || exit 0
OLD=$(as git -C "$R" rev-parse HEAD); NEW=$(as git -C "$R" rev-parse origin/main)
[ "$OLD" = "$NEW" ] && exit 0
[ "$(cat "$STATE/bad_commit" 2>/dev/null)" = "$NEW" ] && exit 0   # already failed, wait for a newer push

T=$(mktemp -d); chown linesmith: "$T"
as git -C "$R" worktree add -q --detach "$T/w" "$NEW"
if as "$T/w/deploy/test.sh" "$T/w" "$PY" > "$STATE/last_test.log" 2>&1; then OK=1; else OK=0; fi
as git -C "$R" worktree remove --force "$T/w"; rm -rf "$T"

SHORT=${NEW:0:7}; MSG=$(as git -C "$R" log -1 --format=%s "$NEW")
if [ $OK = 0 ]; then
  echo "$NEW" > "$STATE/bad_commit"
  notify "Linesmith: new code $SHORT (\"$MSG\") FAILED its tests, so the server kept running the old version. $(tail -3 "$STATE/last_test.log" | tr '\n' ' ')"
  exit 1
fi

CHANGED=$(as git -C "$R" diff --name-only "$OLD" "$NEW")
as git -C "$R" reset -q --hard "$NEW"     # tracked code only; data folders are untracked and untouched
echo "$CHANGED" | grep -qx requirements.txt && as "$PY" -m pip install -q -r "$R/requirements.txt"
if echo "$CHANGED" | grep -q '^deploy/'; then "$R/deploy/setup.sh" --units-only; fi

RESTARTED=""
if echo "$CHANGED" | grep -qE '^Model/tennis-longshots/kalshi_tracker\.py$'; then
  systemctl restart kalshi-tracker; RESTARTED="$RESTARTED kalshi-tracker"
fi
if echo "$CHANGED" | grep -E '\.py$|rules\.json$' | grep -vE '/tests/|kalshi_tracker\.py$|^deploy/' | grep -q .; then
  # let a running scan finish first (up to 10 minutes)
  for i in $(seq 60); do
    S=$(curl -s -m 5 http://127.0.0.1:8050/api | python3 -c 'import sys,json;print(json.load(sys.stdin)["state"]["scanning"])' 2>/dev/null)
    TN=$(curl -s -m 5 http://127.0.0.1:8050/api/tennis | python3 -c 'import sys,json;print(json.load(sys.stdin).get("running"))' 2>/dev/null)
    [ "$S" != "True" ] && { [ "$TN" = "None" ] || [ -z "$TN" ]; } && break
    sleep 10
  done
  systemctl restart linesmith; RESTARTED="$RESTARTED dashboard"
fi
rm -f "$STATE/bad_commit"
echo "$(date -Is) deployed $SHORT restarted:${RESTARTED:- none}" >> "$STATE/deploy.log"
notify "Linesmith: deployed $SHORT (\"$MSG\"). Restarted:${RESTARTED:- nothing (page-only change)}."
