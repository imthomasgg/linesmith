#!/usr/bin/env bash
# One-time server setup (safe to re-run). Run as root after /srv/linesmith is cloned.
#   sudo /srv/linesmith/deploy/setup.sh               full setup
#   sudo /srv/linesmith/deploy/setup.sh --units-only  just reinstall systemd units (used by update.sh)
set -euo pipefail
R=/srv/linesmith
install_units() {
  cp "$R"/deploy/systemd/*.service "$R"/deploy/systemd/*.timer /etc/systemd/system/
  systemctl daemon-reload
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
