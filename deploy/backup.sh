#!/usr/bin/env bash
# Nightly snapshot of the small, irreplaceable data (tracking logs, state, bet history, the NBA 3s paper test's
# paid odds pulls and credit counter). Big re-downloadable folders (nflverse data/, hoopR box scores,
# NBA injury reports, analysis/out, analysis/data, analysis/ext) are left out;
# Hetzner's daily server backup covers everything. Keeps 30 nights.
set -euo pipefail
R=/srv/linesmith; D=/var/backups/linesmith
mkdir -p "$D"
tar -C "$R" -czf "$D/tracking-$(date +%F).tgz" --ignore-failed-read \
  nfl-props-tracker/tracking nfl-props-tracker/props_v2_bets.csv Model/tennis-longshots/tracking stale-lines/tracking \
  nba-props/data/paper
find "$D" -name 'tracking-*.tgz' -mtime +30 -delete
