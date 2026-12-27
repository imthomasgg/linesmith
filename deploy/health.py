"""Every 5 minutes: ping a Healthchecks.io check for each job that looks healthy.
A check that stops getting pings alerts Discord (set up on healthchecks.io).
HC_NFL, HC_TENNIS, HC_KALSHI, HC_STALE are ping URLs in /etc/linesmith.env; a missing one is skipped.
HC_NFL is the stale-line scanner's alarm since 2026-12-21 (Thomas: "reuse the NFL check"): the scan it was made for is
off. Since 2026-12-24 it covers the two NBA live logs too. HC_STALE says the same on a check of its own, if one is ever set up."""
import json, os, re, sys, time, urllib.request
from datetime import datetime, timedelta

R = "/srv/linesmith"

def get(url):
    with urllib.request.urlopen(url, timeout=20) as r:
        return json.load(r)

def ping(var, ok, note=""):
    url = os.environ.get(var)
    if not url or not ok:
        print(var, "skip" if not url else "NOT OK", note)
        return
    try:
        urllib.request.urlopen(urllib.request.Request(url, data=note.encode()[:1000], headers={"User-Agent": "linesmith-server"}), timeout=15)
        print(var, "ok", note)
    except Exception as e:
        print(var, "ping failed:", e)

def minutes_ago(clock):
    """Age of a time of day like '09:45 PM' (the dashboard's last_scan, server time), taken as within the last 24 h."""
    now = datetime.now()
    t = datetime.combine(now.date(), datetime.strptime(clock, "%I:%M %p").time())
    if t > now + timedelta(minutes=1):
        t -= timedelta(days=1)
    return (now - t).total_seconds() / 60

def scanner(st, now):
    """(healthy, note) from the stale-line scanner's status: the 5-minute poll, the fast loop (when it runs) and the
    odds feed each came through in the last 15 minutes. Each on its own: one loop's clock stays fresh when the other
    is stuck, and both do when every odds pull fails, a dead key for one (self-audit 2026-12-21)."""
    need = {"last_poll": "poll", "last_feed": "odds feed"}
    if st.get("last_fast") or st.get("fast_error"):
        need["last_fast"] = "fast loop"
    age = {n: (now - datetime.fromisoformat(st[k].replace("Z", "+00:00")).timestamp()) / 60 if st.get(k) else None
           for k, n in need.items()}
    return (all(a is not None and a < 15 for a in age.values()),
            ", ".join(f"{n} never" if a is None else f"{n} {a:.0f} min ago" for n, a in age.items()))

def live(now):
    """(healthy, note) from the two NBA live logs, whose plays are alerted since 2026-12-22: each finished a poll in the
    last 30 minutes (they look every 10 minutes when no game is on). They stopped unseen before (self-audit 2026-12-24).
    A log its own credit guard stopped is named in the note, not a fault: a check stuck on red would hide the scanner's
    next one. A log that is switched off for good comes out of this list in the same change."""
    ok, note = True, []
    for name, label in (("nba_live_props", "live props"), ("nba_live_fav", "live favourites")):
        try:
            with open(f"{R}/Model/tennis-longshots/tracking/{name}_state.json") as f:
                st = json.load(f)
            if st.get("stopped"):
                note.append(f"{label} stopped, {st['stopped']}")
                continue
            age = (now - (st.get("last_ok", st.get("last_poll")) or 0)) / 60
            ok = ok and age < 30
            note.append(f"{label} {age:.0f} min ago")
        except Exception as e:
            ok = False
            note.append(f"{label}: {type(e).__name__}")
    return ok, ", ".join(note)

def channels():
    """(healthy, note): Discord still knows the webhooks of the two alert channels. With one deleted, every alert was lost
    with all checks green: only the log said so (self-audit 2026-12-27). A plain GET posts nothing. Only 401 and 404 count
    (deleted, or its token changed), as does a channel with no address: Discord being slow or down is no fault here."""
    sys.path += [f"{R}/stale-lines", f"{R}/Model/tennis-longshots"]
    import nba_live_alerts, stale_lines
    bad, note = [], "Discord channels known"
    for name, url in (("alerts", stale_lines.alert_webhook()), ("live alerts", nba_live_alerts.webhook())):
        if not re.fullmatch(r"https://[^\s/]+/\S+", url or ""):
            bad.append(f"no Discord channel set up for the {name}")
            continue
        try:
            urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "linesmith-server"}), timeout=10).close()
        except Exception as e:
            if getattr(e, "code", None) in (401, 404):
                bad.append(f"Discord no longer knows the webhook of the {name} (HTTP {e.code})")
            else:
                note = "Discord didn't answer"
    return not bad, "; ".join(bad) or note

# Stale lines: both loops and the odds feed came through in the last 15 minutes
try:
    stale = scanner(json.load(open(f"{R}/stale-lines/tracking/stale_board.json")).get("status", {}), time.time())
except Exception as e:
    stale = False, str(e)
ping("HC_STALE", *stale)

try:
    disc = channels()
except Exception as e:
    disc = False, f"Discord channels not checked: {type(e).__name__}"

# HC_NFL: the scanner and the NBA live logs are healthy, Discord knows both alert channels and the dashboard answers. The
# NFL scan is off (Thomas, 2026-12-20); if it is ever turned back on, its last scan must also have finished in the last hour without an error (scans run every 15 min; a
# scan stuck behind a hung download keeps the old last_scan and no error).
try:
    s = get("http://127.0.0.1:8050/api/state")["state"]
    nfl = s.get("off") or (s.get("last_scan") and not s.get("last_error") and minutes_ago(s["last_scan"]) < 60)
    nba = live(time.time())
    ping("HC_NFL", bool(stale[0] and nba[0] and disc[0] and nfl), f"stale-line scanner: {stale[1]}; {nba[1]}; {disc[1]}; "
         "dashboard answers; NFL scan " + ("off" if s.get("off") else f"last {s.get('last_scan')}"))
except Exception as e:
    ping("HC_NFL", False, f"stale-line scanner: {stale[1]}; dashboard: {e}")

# The tennis paper logs are off (Thomas, 2026-12-22), the Kalshi big-order tracker with them. Off on purpose is no
# fault: both checks keep getting their ping, so they raise no alarm. TENNIS_LOGS=1 turns the logs back on.
def tennis():
    """Tennis: tour_scan (every 30 min) ran in the last 2 hours."""
    last = json.load(open(f"{R}/Model/tennis-longshots/tracking/dashboard_state.json")).get("last", {})
    age = (time.time() - last.get("tour_scan", 0)) / 60
    return age < 120, f"tour_scan {age:.0f} min ago"

def kalshi():
    """Kalshi tracker: its log was written in the last 10 minutes."""
    age = (time.time() - os.path.getmtime(f"{R}/Model/tennis-longshots/tracking/kalshi_tracker.log")) / 60
    return age < 10, f"log {age:.0f} min old"

for var, look in (("HC_TENNIS", tennis), ("HC_KALSHI", kalshi)):
    try:
        ok, note = look() if os.environ.get("TENNIS_LOGS") == "1" else (True, "tennis paper logs off")
    except Exception as e:
        ok, note = False, str(e)
    ping(var, ok, note)
