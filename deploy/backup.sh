#!/usr/bin/env bash
# Nightly snapshot of the small, irreplaceable data (tracking logs, state, bet history, the NBA 3s paper test's
# paid odds pulls and credit counter). Big re-downloadable folders (nflverse data/, hoopR box scores,
# NBA injury reports, analysis/out, analysis/data, analysis/ext) are left out;
# Hetzner's daily server backup covers everything. Keeps 30 nights.
# The saved live scans (one file a day, up to 7 MB, done once that night's games are) are copied once each, into
# live-scans/, and kept: with all of them in every night's copy it grew by about 5 MB a night (self-audit 2026-12-31).
# Runs as root (linesmith-backup.timer, from the root-owned copy /usr/local/sbin/linesmith-backup), but reads the data
# as the app's user, so a link in /srv/linesmith can't make it copy a file only root can read.
set -euo pipefail
cd /
R=/srv/linesmith; D=/var/backups/linesmith
SCANS=Model/tennis-longshots/tracking/nba_live_props_polls
mkdir -p "$D/live-scans"
# tar answers 1 when a file or folder changed while it was read, as the logs do at any hour: the copy is whole, and the
# clean-up and the scans below still have to run. 2 is a real failure.
runuser -u linesmith -- tar -C "$R" -czf - --ignore-failed-read --exclude="$SCANS" \
  nfl-props-tracker/tracking nfl-props-tracker/props_v2_bets.csv Model/tennis-longshots/tracking stale-lines/tracking \
  nba-props/data/paper > "$D/tracking-$(date +%F).tgz" || [ $? = 1 ]
[ -s "$D/tracking-$(date +%F).tgz" ]   # empty: it never started, which also answers 1
FAIL=0
for f in "$R/$SCANS"/20??-??-??.jsonl.gz; do
  n=${f##*/}; to="$D/live-scans/$n"
  size=$(runuser -u linesmith -- stat -L -c %s "$f" 2>/dev/null) || continue   # no such file: no scans yet
  # copied when it isn't there yet, or has grown since; a file that shrank never replaces its good copy
  if [ "$size" -gt "$(stat -c %s "$to" 2>/dev/null || echo 0)" ]; then
    if runuser -u linesmith -- cat "$f" > "$to.tmp"; then mv "$to.tmp" "$to"; else rm -f "$to.tmp"; FAIL=1; fi
  fi
done
find "$D" -maxdepth 1 -name 'tracking-*.tgz' -mtime +30 -delete
exit $FAIL
