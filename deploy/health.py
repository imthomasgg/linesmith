"""Every 5 minutes: ping a Healthchecks.io check for each job that looks healthy.
A check that stops getting pings alerts Discord (set up on healthchecks.io).
HC_NFL, HC_TENNIS, HC_KALSHI are ping URLs in /etc/linesmith.env; a missing one is skipped."""
import json, os, time, urllib.request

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

# NFL: dashboard answers and the last scan did not error
try:
    s = get("http://127.0.0.1:8050/api")["state"]
    ping("HC_NFL", s.get("last_scan") and not s.get("last_error"), f"last scan {s.get('last_scan')}")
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
