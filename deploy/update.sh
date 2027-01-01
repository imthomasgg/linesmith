#!/usr/bin/env bash
# Runs every 2 minutes as root, from root's own copy of GitHub main (/var/lib/linesmith/src), started by
# /usr/local/sbin/linesmith-update (deploy/linesmith-update), which fetches that copy first.
# If GitHub main has a new commit: test it in a scratch copy, and only if the tests pass,
# move the live checkout to it and restart just the services whose code changed.
# A failing commit is never deployed; Discord gets one message per failing commit.
# Root runs nothing from the live checkout: it belongs to linesmith (the app's user), and root touches it only
# through git and pip run as linesmith.
set -uo pipefail
R=/srv/linesmith
SRC=$(cd "$(dirname "$0")/.." && pwd)   # root's copy, the one this script runs from
cd /   # never run with a folder the app's user can write as the current directory (python3 would import from it)
PY=$R/.venv/bin/python
STATE=/var/lib/linesmith
if [ "$SRC" = "$R" ] || [ "$(stat -c %u "$SRC")" != 0 ] || [ "$(stat -c %u "$0")" != 0 ]; then
  echo "update.sh runs only from root's own copy: use /usr/local/sbin/linesmith-update (see deploy/linesmith-update)" >&2
  exit 1
fi
mkdir -p "$STATE"
exec 9>"$STATE/update.lock"; flock -n 9 || exit 0
as() { runuser -u linesmith -- "$@" 8>&- 9>&-; }   # without root's lock files: a process left behind can't hold them
notify() {  # one short Discord line; webhook comes from /etc/linesmith.env, never printed
  [ -n "${DISCORD_WEBHOOK:-}" ] || return 0
  python3 -I - "$1" <<'PY'
import json, os, sys, urllib.request
req = urllib.request.Request(os.environ["DISCORD_WEBHOOK"], data=json.dumps({"content": sys.argv[1][:1900], "allowed_mentions": {"parse": []}}).encode(),
                             headers={"Content-Type": "application/json", "User-Agent": "linesmith-server"})
try: urllib.request.urlopen(req, timeout=15)
except Exception as e: print("discord:", e)
PY
}

# A fetch that hangs would hold the lock and stop every later run; one that keeps failing would stop deploys silently.
# Both copies fetch: root's (linesmith-update, just before this ran) decides which commit goes live; the live
# checkout's own fetch brings that commit's files to it (if it hasn't got them, that counts as a failed fetch too).
NEW=$(git -C "$SRC" rev-parse HEAD)
# a git command killed partway (a reboot, say) leaves its lock file behind, and every fetch or reset after it fails: one
# over 10 minutes old is nobody's
as find "$R/.git" -name '*.lock' -type f -mmin +10 -delete
if [ "${LINESMITH_SRC_FETCH:-}" != ok ] || ! as timeout 120 git -C "$R" fetch -q origin main \
   || ! as git -C "$R" cat-file -e "$NEW^{commit}" 2>/dev/null; then
  N=$(( $(cat "$STATE/fetch_fails" 2>/dev/null || echo 0) + 1 )); echo "$N" > "$STATE/fetch_fails"
  [ "$N" = 30 ] && notify "Linesmith: the server hasn't reached GitHub for an hour (30 tries), so no new code can go live. It keeps trying."
  exit 0
fi
rm -f "$STATE/fetch_fails"

# The units and root's two scripts must match root's copy of main, checked on root's side every run (not from what
# changed in the live checkout, which the app's user could move to main itself and so skip a reinstall).
units_stale() {
  cmp -s "$SRC/deploy/linesmith-update" /usr/local/sbin/linesmith-update || return 0
  cmp -s "$SRC/deploy/backup.sh" /usr/local/sbin/linesmith-backup || return 0
  for f in "$SRC"/deploy/systemd/*.service "$SRC"/deploy/systemd/*.timer; do
    cmp -s "$f" "/etc/systemd/system/${f##*/}" || return 0
  done
  return 1
}
OLD=$(as git -C "$R" rev-parse HEAD)
if [ "$OLD" = "$NEW" ]; then
  rm -f "$STATE/reset_fails"
  # A tracked file changed by hand on the live checkout (the app's user can) stays changed until the next update, and some
  # are read without a restart: the alert list, the page, health.py. Nothing looked for that (self-audit 2027-01-01). Said
  # once for each set of files and commit, in the log and on Discord; nothing is put back. It only looks: no lock, a time
  # limit (the checkout's own git settings can name programs to run), and a status that fails is said too, not read as clean.
  ALL=$(as timeout 60 git -C "$R" --no-optional-locks status --porcelain --untracked-files=no 2>/dev/null); RC=$?
  N=$(printf '%s' "$ALL" | grep -c . || true)
  DRIFT=$(printf '%s\n' "$ALL" | cut -c4- | head -5 | tr '\n' ' ' | cut -c1-300 || true)
  if [ "$N" -gt 5 ]; then DRIFT="$DRIFT(and $((N - 5)) more) "; fi
  if [ $RC != 0 ]; then ALL="status ended with $RC"; fi
  KEY=$(printf '%s\n' "$NEW" "$ALL" | sha256sum | cut -c1-32)
  if [ -z "$ALL" ]; then
    rm -f "$STATE/drift"
  elif [ "$(cat "$STATE/drift" 2>/dev/null)" != "$KEY" ] && printf '%s\n' "$KEY" > "$STATE/drift"; then  # not said if it can't be noted
    if [ $RC != 0 ]; then
      echo "$(date -Is) live checkout could not be compared with ${NEW:0:7}: git status ended with $RC" >> "$STATE/deploy.log"
      notify "Linesmith: the server could not compare its files with GitHub's version ${NEW:0:7} (git status ended with $RC). If this comes again, have it looked at."
    else
      echo "$(date -Is) live checkout differs from ${NEW:0:7}: $DRIFT" >> "$STATE/deploy.log"
      notify "Linesmith: files on the server differ from GitHub's version ${NEW:0:7}: $DRIFT. They stay that way until the next update. If nobody changed them on purpose, have it looked at."
    fi
  fi
  if [ "$(cat "$STATE/bad_commit" 2>/dev/null)" != "$NEW" ] && units_stale; then
    "$SRC/deploy/setup.sh" --units-only && echo "$(date -Is) reinstalled units and root's scripts from ${NEW:0:7}" >> "$STATE/deploy.log"
  fi
  exit 0
fi
[ "$(cat "$STATE/bad_commit" 2>/dev/null)" = "$NEW" ] && exit 0   # already failed, wait for a newer push
CHANGED=$(as git -C "$R" diff --name-only "$OLD" "$NEW")

T=$(mktemp -d); chown linesmith: "$T"
if ! as mkdir -m 700 "$T/home" || ! as git -C "$R" worktree add -q --detach "$T/w" "$NEW" > "$STATE/last_test.log" 2>&1; then
  # the scratch copy couldn't be made (disk full, git trouble): not the commit's fault, so try again next run
  as git -C "$R" worktree prune; rm -rf "$T"
  echo "$(date -Is) could not set up the test copy of ${NEW:0:7}, will retry" >> "$STATE/deploy.log"
  exit 1
fi
TPY=$PY
if echo "$CHANGED" | grep -qx requirements.txt; then
  # new package pins: test with them in a scratch venv, so the tests run on what will go live
  if as python3 -m venv "$T/venv" >> "$STATE/last_test.log" 2>&1 \
     && as timeout 1200 "$T/venv/bin/pip" install -q -r "$T/w/requirements.txt" >> "$STATE/last_test.log" 2>&1; then
    TPY=$T/venv/bin/python
  else
    TPY=""
  fi
fi
# the tests run without the server's keys in their environment and with an empty home folder (GitHub's run has
# neither), so no test spends credits, posts to Discord or opens the Polymarket stream by accident: the code falls back
# to key and webhook files under ~/.config when the environment has none (self-audit 2026-12-20). They run as
# linesmith, who can read /etc/linesmith.env and ~/.config: an accident guard, not a secret barrier.
if [ -n "$TPY" ] && as env -u ODDS_API_KEY -u ODDSPAPI_KEY -u DISCORD_WEBHOOK -u HC_NFL \
     -u HC_TENNIS -u HC_KALSHI -u HC_STALE -u XDG_CONFIG_HOME HOME="$T/home" \
     "$T/w/deploy/test.sh" "$T/w" "$TPY" >> "$STATE/last_test.log" 2>&1; then OK=1; else OK=0; fi
as git -C "$R" worktree remove --force "$T/w"; rm -rf "$T"

SHORT=${NEW:0:7}; MSG=$(as git -C "$R" log -1 --format=%s "$NEW")
if [ $OK = 0 ]; then
  echo "$NEW" > "$STATE/bad_commit"
  notify "Linesmith: new code $SHORT (\"$MSG\") FAILED its tests, so the server kept running the old version. $(tail -3 "$STATE/last_test.log" | tr '\n' ' ')"
  exit 1
fi

# What restarts. The dashboard imports every tracker module except the offline research (research/) and runs
# kalshi_tracker.view(); kalshi-tracker runs kalshi_tracker.py, which imports longshots.py. New packages or a changed
# unit file restart the service they belong to.
# The alert scanner (linesmith-scanner, stale-lines/scanner.py) runs the stale-lines code except the modules only the
# dashboard runs (NOT_SCANNER). It restarts only when that code changes, so no other update stops the alerts.
# stale-lines/tests/test_scanner.py runs these lines and checks NOT_SCANNER against the code.
# --- scanner rule
NOT_SCANNER='stale-lines/(alerted|kalshi_temp|kalshi_new_series|kalshi_rewards|weekly_report)\.py'
SCAN=0
echo "$CHANGED" | grep -E '^stale-lines/[^/]+\.py$' | grep -vxE "$NOT_SCANNER" | grep -q . && SCAN=1
echo "$CHANGED" | grep -qxE 'requirements\.txt|deploy/systemd/linesmith-scanner\.service' && SCAN=1
# --- end scanner rule
DASH=0; KT=0
echo "$CHANGED" | grep -E '\.py$|rules\.json$' | grep -vE '/tests/|^deploy/|^research/' | grep -q . && DASH=1
echo "$CHANGED" | grep -qxE 'requirements\.txt|deploy/systemd/linesmith\.service' && DASH=1
echo "$CHANGED" | grep -qxE 'Model/tennis-longshots/(kalshi_tracker|longshots)\.py|requirements\.txt|deploy/systemd/kalshi-tracker\.service' && KT=1

if [ $DASH = 1 ]; then
  # let a running scan finish first (up to 10 minutes), before the code changes under the running dashboard
  for i in $(seq 60); do
    S=$(curl -s -m 5 http://127.0.0.1:8050/api/state | python3 -I -c 'import sys,json;print(json.load(sys.stdin)["state"]["scanning"])' 2>/dev/null)
    TN=$(curl -s -m 5 http://127.0.0.1:8050/api/tennis | python3 -I -c 'import sys,json;print(json.load(sys.stdin).get("running"))' 2>/dev/null)
    [ "$S" != "True" ] && { [ "$TN" = "None" ] || [ -z "$TN" ]; } && break
    sleep 10
  done
fi

if ! as git -C "$R" reset -q --hard "$NEW"; then     # tracked code only; data folders are untracked and untouched
  # back to the old files (a reset can stop halfway), and nothing restarts. Until 2026-12-31 this went unseen: the services
  # restarted on what was there and Discord said "deployed", again at every run (self-audit)
  as git -C "$R" reset -q --hard "$OLD"
  N=$(( $(cat "$STATE/reset_fails" 2>/dev/null || echo 0) + 1 )); echo "$N" > "$STATE/reset_fails"
  [ "$N" = 1 ] && echo "$(date -Is) could not move the live checkout to $SHORT, will retry" >> "$STATE/deploy.log"
  [ "$N" = 5 ] && notify "Linesmith: new code $SHORT (\"$MSG\") passed its tests, but the server couldn't switch to it (5 tries). It keeps running the old version and keeps trying."
  exit 1
fi
rm -f "$STATE/reset_fails"
PIP=""
if echo "$CHANGED" | grep -qx requirements.txt; then
  as timeout 1200 "$PY" -m pip install -q -r "$R/requirements.txt" || PIP=" pip install into the live venv FAILED (see journalctl -u linesmith-update)."
fi
if units_stale; then "$SRC/deploy/setup.sh" --units-only; fi   # root's copy, never the live one

RESTARTED=""
if [ $KT = 1 ]; then systemctl restart kalshi-tracker; RESTARTED="$RESTARTED kalshi-tracker"; fi
# The scanner goes first: if an update ever moved the scanner back into the dashboard, the service would be stopped
# before the dashboard started its own (two scanners would send every alert twice).
if [ $SCAN = 1 ]; then
  if systemctl restart linesmith-scanner; then RESTARTED="$RESTARTED scanner"; else RESTARTED="$RESTARTED scanner-NOT-restarted(stopped-on-purpose-or-failed)"; fi
fi
if [ $DASH = 1 ]; then systemctl restart linesmith; RESTARTED="$RESTARTED dashboard"; fi
rm -f "$STATE/bad_commit"
echo "$(date -Is) deployed $SHORT restarted:${RESTARTED:- none}${PIP}" >> "$STATE/deploy.log"
notify "Linesmith: deployed $SHORT (\"$MSG\"). Restarted:${RESTARTED:- nothing (page-only change)}.${PIP}"
