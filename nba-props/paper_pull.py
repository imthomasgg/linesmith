"""Paper test (experiment log row 9): 3s main-line odds for games since the freeze, two snapshots per game.

Approved by Thomas 2026-12-12 03:53 UTC: up to 18,000 more Odds API credits for the rest of the 2026-27 season.
Pulls only finished game days (up to yesterday, Eastern), market player_threes, same books and snapshots as the
backtest (60 and 5 minutes before the listed start). Each run also appends the game days it found to
<stats>/game_dates.txt so the injury pull picks them up.
Key: ODDS_API_KEY env var or ~/.config/nfl/odds_api_key. Never print or commit it.
Usage: python paper_pull.py <outdir> <statsdir>     Resumable and safe to rerun; it only fetches what is missing.
On the server it runs nightly from server_paper.py (key from /etc/linesmith.env).
"""
import glob, os, re, sys, json, csv, gzip, signal, threading, time, urllib.request, urllib.parse, urllib.error, datetime as dt

SPORT = "basketball_nba"
MARKETS = "player_threes"
BOOKS = "draftkings,fanduel,betmgm,williamhill_us,betrivers,espnbet,fanatics,pinnacle,bovada,betonlineag"
START = dt.date(2026, 12, 11)
SEASON_END = dt.date(2027, 4, 11)          # last regular-season day; later days are ignored
SNAPS = {"bet": 60, "close": 5}
CREDIT_CAP = 18000                          # this test only, counted in paper_spent.txt
BASE = "https://api.the-odds-api.com/v4"

spent, rem, k = 0, None, None


def key():
    v = os.environ.get("ODDS_API_KEY")
    if not v:
        p = os.path.expanduser("~/.config/nfl/odds_api_key")
        v = open(p).read().strip() if os.path.exists(p) else None
    if not v:
        raise SystemExit("Set ODDS_API_KEY or ~/.config/nfl/odds_api_key")
    return v


def get(path, **params):
    global spent, rem
    params["apiKey"] = k
    url = f"{BASE}{path}?{urllib.parse.urlencode(params)}"
    for attempt in range(6):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                spent += int(r.headers.get("x-requests-last") or 0)
                rem = r.headers.get("x-requests-remaining")
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (404, 422):
                return None
            if e.code == 429 or e.code >= 500:
                time.sleep(3 * (attempt + 1)); continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(5 * (attempt + 1))
        except Exception as e:  # a malformed URL's error quotes the whole URL, key and all, and server_paper.py puts a
            # step's error in status.json (the dashboard shows it) and run.log: mask the key (self-audit 2026-12-22)
            raise RuntimeError(re.sub(r"apiKey=[^&\s'\"]*", "apiKey=***", f"{type(e).__name__}: {e}")) from None
    raise RuntimeError("API failed 6 times: " + path)


def put(path, text):
    """Write a small file whole or not at all: a restart halfway through a plain write left a cut-off file that stopped
    every later night (self-audit 2026-12-31). The two .gz files below are renamed once they are whole, for the same reason."""
    with open(path + ".tmp", "w") as f:
        f.write(text)
    os.replace(path + ".tmp", path)


iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")


def main(out=None, stats=None):
    out, stats = out or sys.argv[1], stats or sys.argv[2]
    os.makedirs(out, exist_ok=True); os.makedirs(stats, exist_ok=True)
    global spent, k
    k = key()
    spent_p = os.path.join(out, "paper_spent.txt")
    spent = int(open(spent_p).read()) if os.path.exists(spent_p) else 0
    save = lambda: put(spent_p, str(spent))
    ev_p = os.path.join(out, "paper_events.json")
    events = json.load(open(ev_p)) if os.path.exists(ev_p) else {}
    days_p = os.path.join(out, "paper_days.txt")
    days_done = set(open(days_p).read().split()) if os.path.exists(days_p) else set()
    log = open(os.path.join(out, "paper_log.txt"), "a", encoding="utf-8")
    def say(s):
        s = f"{dt.datetime.now(dt.timezone.utc):%Y-%m-%d %H:%M:%S} {s}"; print(s, flush=True); log.write(s + "\n"); log.flush()

    et_now = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=5)
    last = min(et_now.date() - dt.timedelta(days=1), SEASON_END)
    d = START
    while d <= last:                                   # events per finished day (1 credit each, cached)
        if d.isoformat() not in days_done:
            if spent >= CREDIT_CAP: say(f"STOP: credit cap reached ({spent})"); save(); return {"spent": spent, "cap_reached": True}
            lo = dt.datetime.combine(d, dt.time(15, 0)); hi = lo + dt.timedelta(hours=24)
            data = get(f"/historical/sports/{SPORT}/events", date=iso(lo), commenceTimeFrom=iso(lo), commenceTimeTo=iso(hi))
            if data is None:    # refused (404 or 422), which isn't "no games": marked as done, the day would stay missing
                say(f"{d}: no answer, asked again on the next run"); save()
            else:
                for e in data.get("data", []):
                    e["slate"] = d.isoformat(); events[e["id"]] = e
                put(ev_p, json.dumps(events)); days_done.add(d.isoformat())
                put(days_p, "\n".join(sorted(days_done))); save()
        d += dt.timedelta(days=1)

    gd_p = os.path.join(stats, "game_dates.txt")       # feed the injury pull
    have = set(open(gd_p).read().split()) if os.path.exists(gd_p) else set()
    new = sorted({e["slate"] for e in events.values()} - have)
    if new:
        open(gd_p, "a").write("".join(x + "\n" for x in new))

    done = set()
    for f in glob.glob(os.path.join(out, "paper_raw_r*.jsonl.gz")):
        try:
            with gzip.open(f, "rt", encoding="utf-8") as fh:
                for line in fh:
                    try: r = json.loads(line); done.add((r["event_id"], r["snap"]))
                    except (json.JSONDecodeError, KeyError): pass
        except (EOFError, OSError, gzip.BadGzipFile):
            pass
    todo = [(e, s, m) for e in sorted(events.values(), key=lambda e: e["commence_time"]) for s, m in SNAPS.items()
            if (e["id"], s) not in done]
    say(f"{len(events)} games known through {last}; {len(todo)} snapshots to pull; {len(new)} new game days for injuries")
    if not todo:
        return {"spent": spent, "remaining": rem}
    run = 1 + len(glob.glob(os.path.join(out, "paper_raw_r*.jsonl.gz")))
    raw_p, props_p = (os.path.join(out, f"paper_{n}_r{run}.{x}.gz") for n, x in (("raw", "jsonl"), ("props", "csv")))
    raw = gzip.open(raw_p + ".tmp", "wt", encoding="utf-8")
    cf = gzip.open(props_p + ".tmp", "wt", newline="", encoding="utf-8"); w = csv.writer(cf)
    w.writerow(["event_id", "slate", "commence", "home", "away", "snap", "snap_time", "book",
                "market", "player", "side", "point", "price"])
    stop, main_thread = [], threading.current_thread() is threading.main_thread()
    if main_thread:   # a restart of the dashboard ends this run too: finish the snapshot and keep what was paid for first
        signal.signal(signal.SIGTERM, lambda *a: stop.append(1))
    try:
        for e, snap, mins in todo:
            if stop:
                say("stopped by a restart; the next run pulls the rest"); break
            if spent >= CREDIT_CAP:
                say(f"STOP: credit cap reached ({spent})"); break
            tip = dt.datetime.strptime(e["commence_time"], "%Y-%m-%dT%H:%M:%SZ")
            data = get(f"/historical/sports/{SPORT}/events/{e['id']}/odds", date=iso(tip - dt.timedelta(minutes=mins)),
                       bookmakers=BOOKS, markets=MARKETS, oddsFormat="american")
            if data is None and e["slate"] >= (et_now.date() - dt.timedelta(days=3)).isoformat():
                say(f"{e['id']} {snap}: no answer, asked again on the next run"); save()   # the next three nights, then it has none
                continue
            ev = (data or {}).get("data") or {}
            for b in ev.get("bookmakers", []):
                for m in b.get("markets", []):
                    for o in m.get("outcomes", []):
                        w.writerow([e["id"], e["slate"], e["commence_time"], e["home_team"], e["away_team"], snap,
                                    (data or {}).get("timestamp"), b["key"], m["key"], o.get("description"),
                                    o.get("name"), o.get("point"), o.get("price")])
            cf.flush()
            raw.write(json.dumps({"event_id": e["id"], "snap": snap, "resp": data}) + "\n"); raw.flush(); save()
    finally:
        raw.close(); cf.close(); save()
        os.replace(props_p + ".tmp", props_p)          # first: it is the raw file that marks these snapshots as pulled
        os.replace(raw_p + ".tmp", raw_p)
        if main_thread:
            signal.signal(signal.SIGTERM, signal.SIG_DFL)
    if stop:
        os.kill(os.getpid(), signal.SIGTERM)           # and now end, as asked
    say(f"done; paper credits used in total {spent} of {CREDIT_CAP}, account remaining {rem}")
    return {"spent": spent, "remaining": rem}


if __name__ == "__main__":
    main()
