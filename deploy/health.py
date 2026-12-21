"""Every 5 minutes: ping a Healthchecks.io check for each job that looks healthy.
A check that stops getting pings alerts Discord (set up on healthchecks.io).
HC_NFL, HC_TENNIS, HC_KALSHI, HC_STALE are ping URLs in /etc/linesmith.env; a missing one is skipped."""
import json, os, time, urllib.request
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

# NFL: dashboard answers, the last scan did not error, and it finished in the last hour (scans run every 15 min;
# a scan stuck behind a hung download keeps the old last_scan and no error). With the NFL scan off on purpose
# (Thomas, 2026-12-20) the check says only that the dashboard answers.
try:
    s = get("http://127.0.0.1:8050/api")["state"]
    if s.get("off"):
        ping("HC_NFL", True, "NFL scan off (Thomas, 2026-12-20); dashboard answers")
    else:
        ping("HC_NFL", s.get("last_scan") and not s.get("last_error") and minutes_ago(s["last_scan"]) < 60,
             f"last scan {s.get('last_scan')}")
except Exception as e:
    ping("HC_NFL", False, str(e))

# Tennis: tour_scan (every 30 min) ran in the last 2 hours
try:
    last = json.load(open(f"{R}/Model/tennis-longshots/tracking/dashboard_state.json")).get("last", {})
    age = (time.time() - last.get("tour_scan", 0)) / 60
    ping("HC_TENNIS", age < 120, f"tour_scan {age:.0f} min ago")
except Exception as e:
    ping("HC_TENNIS", False, str(e))

# Kalshi tracker: its log was written in the last 10 minutes
try:
    age = (time.time() - os.path.getmtime(f"{R}/Model/tennis-longshots/tracking/kalshi_tracker.log")) / 60
    ping("HC_KALSHI", age < 10, f"log {age:.0f} min old")
except Exception as e:
    ping("HC_KALSHI", False, str(e))

# Stale lines: both loops and the odds feed came through in the last 15 minutes
try:
    st = json.load(open(f"{R}/stale-lines/tracking/stale_board.json")).get("status", {})
    ping("HC_STALE", *scanner(st, time.time()))
except Exception as e:
    ping("HC_STALE", False, str(e))
