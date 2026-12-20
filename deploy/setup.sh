#!/usr/bin/env bash
# One-time server setup (safe to re-run). Run as root after /srv/linesmith is cloned, always from root's own copy of
# main, never from /srv/linesmith (the app's user can edit that one):
#   sudo /var/lib/linesmith/src/deploy/setup.sh       full setup (linesmith-finish from cloud-config.yaml runs it)
#   .../deploy/setup.sh --units-only                  just reinstall systemd units and root's two entry points
#                                                     (update.sh runs this from root's copy when they differ from it)
set -euo pipefail
R=/srv/linesmith
HERE=$(cd "$(dirname "$0")/.." && pwd)   # the copy this script runs from
cd /
install_units() {
  cp "$HERE"/deploy/systemd/*.service "$HERE"/deploy/systemd/*.timer /etc/systemd/system/
  # What root runs on a timer, as root-owned copies: the app's user (linesmith) owns /srv/linesmith and must never
  # be able to edit a file root runs. linesmith-update keeps root's own copy of main and runs update.sh from it.
  install -o root -g root -m 755 "$HERE/deploy/linesmith-update" /usr/local/sbin/linesmith-update
  install -o root -g root -m 755 "$HERE/deploy/backup.sh" /usr/local/sbin/linesmith-backup
  # cloud-config's first-boot helper on servers set up before 2026-12-19 ran setup.sh from /srv: point it at root's copy
  if [ -f /usr/local/sbin/linesmith-finish ]; then
    sed -i 's#^\$R/deploy/setup.sh$#/var/lib/linesmith/src/deploy/setup.sh#' /usr/local/sbin/linesmith-finish
  fi
  systemctl daemon-reload
  key_keeper
}
# The Polymarket US key keeper (Thomas, 2026-12-20: "Lock it to its own user"): its own system user, the only one that
# can read the key, with no network (linesmith-pmus.service). Its key folder is its own (700); its socket's folder lets
# group linesmith (the dashboard) in and nobody else (2750). A key an older version saved in linesmith's home moves to
# it, passed from one user to the other through a pipe, and the old copy is wiped: each step runs as the user that owns
# its file, on the system Python, with a time limit and without root's lock files (fds 8 and 9, see update.sh).
# The keeper runs a root-owned copy of pmus_stream.py installed here, last, so it only ever runs a commit that passed
# the tests (update.sh runs this after they pass, and again whenever the copy differs from root's copy of main).
key_keeper() {
  local KD=/var/lib/linesmith-pmus PM="$HERE/Model/tennis-longshots/pmus_stream.py" PY=/usr/bin/python3
  id linesmith-pmus >/dev/null 2>&1 \
    || useradd --system --user-group --no-create-home --home-dir "$KD" --shell /usr/sbin/nologin linesmith-pmus
  install -d -o root -g root -m 755 "$KD" /usr/local/lib/linesmith
  install -d -o linesmith-pmus -g linesmith-pmus -m 700 "$KD/key"
  install -d -o linesmith-pmus -g linesmith -m 2750 "$KD/run"
  if timeout -k 5 30 runuser -u linesmith -- "$PY" -I "$PM" has-old 8>&- 9>&-; then
    if timeout -k 5 30 runuser -u linesmith -- "$PY" -I "$PM" export-old 8>&- 9>&- \
       | timeout -k 5 30 runuser -u linesmith-pmus -- "$PY" -I "$PM" import 8>&- 9>&-; then
      timeout -k 5 30 runuser -u linesmith -- "$PY" -I "$PM" drop-old 8>&- 9>&- \
        || echo "key keeper: the old key file could not be wiped" >&2
    else
      echo "key keeper: the saved key could not be moved; it stays where it was" >&2
    fi
  fi
  install -o root -g root -m 644 "$PM" /usr/local/lib/linesmith/pmus_stream.py
  systemctl enable linesmith-pmus
  systemctl restart linesmith-pmus
}
if [ "${1:-}" = "--units-only" ]; then install_units; exit 0; fi

timedatectl set-timezone America/New_York
id linesmith >/dev/null 2>&1 || useradd -m -s /bin/bash linesmith
chown -R linesmith: "$R"
mkdir -p /var/lib/linesmith /var/backups/linesmith

# Python venv with pinned packages
[ -x "$R/.venv/bin/python" ] || runuser -u linesmith -- python3 -m venv "$R/.venv"
runuser -u linesmith -- "$R/.venv/bin/pip" install -q --upgrade pip
runuser -u linesmith -- "$R/.venv/bin/pip" install -q -r "$R/requirements.txt"

# Keys file (filled in by hand; never in git)
if [ ! -f /etc/linesmith.env ]; then
  cat > /etc/linesmith.env <<'ENV'
# Paste each value after the = sign. No quotes, no spaces.
ODDS_API_KEY=
ODDSPAPI_KEY=
DISCORD_WEBHOOK=
HC_NFL=
HC_TENNIS=
HC_KALSHI=
HC_STALE=
ENV
fi
chown root:linesmith /etc/linesmith.env; chmod 640 /etc/linesmith.env

install_units
runuser -u linesmith -- "$R/deploy/test.sh" "$R" "$R/.venv/bin/python"
systemctl enable --now linesmith-update.timer linesmith-health.timer linesmith-backup.timer
# The dashboard, the alert scanner and the Kalshi tracker are enabled but NOT started here: they start at cutover,
# after the data is copied from the PC (so the PC and server never run the same scans at once).
systemctl enable linesmith linesmith-scanner kalshi-tracker

# Phone access over Tailscale only (https://<server>.<tailnet>.ts.net), nothing open to the internet
tailscale serve --bg 8050 || echo "tailscale serve: run again once Tailscale is up"
echo "SETUP DONE"
