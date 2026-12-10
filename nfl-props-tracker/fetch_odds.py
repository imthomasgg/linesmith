"""Pull NFL player prop odds from The Odds API (live or historical) into a consensus CSV.

Key: set ODDS_API_KEY, or put it in ~/.config/nfl/odds_api_key (never commit it).

  python fetch_odds.py live                       -> data/odds/live_<date>.csv
  python fetch_odds.py history 2023 2024 2025 2026 -> data/odds/hist_<season>.csv
  python fetch_odds.py early 2023 2024 2025 2026   -> data/odds/hist_<season>_early.csv (48h before kickoff)
      (historical props exist from May 2023; ~100 credits per game)

Output columns: event_id,commence,home,away,market,player,line,over_med,under_med,over_best,under_best,n_books
For each player/market the line offered by the most books is kept; prices are the
median and best across books at that line. Historical snapshots are taken 1 hour before kickoff.
"""
import csv, json, os, statistics, sys, time, urllib.parse, urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "data", "odds")
BASE = "https://api.the-odds-api.com/v4"
SPORT = "americanfootball_nfl"
MARKETS = {"player_pass_yds": "pass_yds", "player_pass_attempts": "pass_att",
           "player_pass_completions": "pass_cmp", "player_pass_tds": "pass_tds",
           "player_rush_yds": "rush_yds", "player_rush_attempts": "rush_att",
           "player_receptions": "rec", "player_reception_yds": "rec_yds",
           "player_rush_reception_yds": "rush_rec_yds", "player_anytime_td": "anytime_td"}
# NFL season windows (regular season + playoffs)
SEASONS = {2023: ("2023-09-07", "2024-02-12"), 2024: ("2024-09-05", "2025-02-10"),
           2025: ("2025-09-04", "2026-02-09"), 2026: ("2026-09-09", "2027-02-15")}

def key():
    k = os.environ.get("ODDS_API_KEY")
    if not k:
        p = os.path.expanduser("~/.config/nfl/odds_api_key")
        k = open(p).read().strip() if os.path.exists(p) else None
    if not k:
        sys.exit("Set ODDS_API_KEY or ~/.config/nfl/odds_api_key")
    return k

def get(path, **params):
    params["apiKey"] = key()
    url = f"{BASE}{path}?{urllib.parse.urlencode(params)}"
    for attempt in range(5):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                return json.load(r), r.headers.get("x-requests-remaining")
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and attempt < 4:
                time.sleep(2 ** attempt); continue
            if e.code in (404, 422):  # event / snapshot not available
                return None, None
            raise

def consensus(ev):
    agg = defaultdict(lambda: {"over": [], "under": [], "books": set()})
    for b in ev.get("bookmakers", []):
        for m in b["markets"]:
            if m["key"] not in MARKETS:
                continue
            for o in m["outcomes"]:
                k = (MARKETS[m["key"]], o.get("description"), o.get("point", 0.5))
                side = "over" if o["name"] in ("Over", "Yes") else "under"
                agg[k][side].append(o["price"]); agg[k]["books"].add(b["key"])
    best = {}
    for (mk, pl, pt), v in agg.items():
        if not pl or "D/ST" in pl or "Defense" in pl:
            continue
        if (mk, pl) not in best or len(v["books"]) > len(best[(mk, pl)][1]["books"]):
            best[(mk, pl)] = (pt, v)
    med = lambda a: statistics.median_low(sorted(a)) if a else ""
    mx = lambda a: max(a) if a else ""
    for (mk, pl), (pt, v) in best.items():
        yield [ev["id"], ev["commence_time"], ev["home_team"], ev["away_team"], mk, pl, pt,
               med(v["over"]), med(v["under"]), mx(v["over"]), mx(v["under"]), len(v["books"])]

HEADER = ["event_id", "commence", "home", "away", "market", "player", "line",
          "over_med", "under_med", "over_best", "under_best", "n_books"]

def live():
    events, _ = get(f"/sports/{SPORT}/events")
    now = datetime.now(timezone.utc)
    events = [e for e in events if now < datetime.fromisoformat(e["commence_time"].replace("Z", "+00:00"))
              < now + timedelta(days=8)]
    rows, rem = [], None
    for e in events:
        d, rem = get(f"/sports/{SPORT}/events/{e['id']}/odds", regions="us",
                     markets=",".join(MARKETS), oddsFormat="american")
        rows += list(consensus(d))
    path = os.path.join(OUT, f"live_{now:%Y%m%d_%H%M}.csv")
    write(path, rows); print(f"{len(rows)} props from {len(events)} games -> {path} (credits left {rem})")

def history(season, hours_before=1, tag=""):
    start, end = (datetime.fromisoformat(x).replace(tzinfo=timezone.utc) for x in SEASONS[season])
    end = min(end, datetime.now(timezone.utc))
    path = os.path.join(OUT, f"hist_{season}{tag}.csv")
    done = set()
    if os.path.exists(path):
        with open(path) as f:
            done = {r["event_id"] for r in csv.DictReader(f)}
    # list events: snapshot every 3 days catches every game's listing
    events, t = {}, start - timedelta(days=1)
    while t < end:
        d, _ = get(f"/historical/sports/{SPORT}/events", date=t.strftime("%Y-%m-%dT%H:%M:%SZ"))
        for e in (d or {}).get("data", []):
            ct = datetime.fromisoformat(e["commence_time"].replace("Z", "+00:00"))
            if start - timedelta(days=1) <= ct <= end:
                events[e["id"]] = e
        t += timedelta(days=3)
    # the same game can show up under more than one id: keep one per matchup and day
    uniq = {}
    for e in events.values():
        uniq.setdefault((e["home_team"], e["away_team"], e["commence_time"][:10]), e)
    events = {e["id"]: e for e in uniq.values()}
    todo = [e for e in events.values() if e["id"] not in done]
    print(f"{season}: {len(events)} games, {len(todo)} to fetch")
    new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(HEADER)
        for i, e in enumerate(sorted(todo, key=lambda e: e["commence_time"])):
            ct = datetime.fromisoformat(e["commence_time"].replace("Z", "+00:00"))
            snap = (ct - timedelta(hours=hours_before)).strftime("%Y-%m-%dT%H:%M:%SZ")
            d, rem = get(f"/historical/sports/{SPORT}/events/{e['id']}/odds", date=snap,
                         regions="us", markets=",".join(MARKETS), oddsFormat="american")
            if d and d.get("data"):
                w.writerows(consensus(d["data"])); f.flush()
            if i % 25 == 0:
                print(f"  {i+1}/{len(todo)} credits left {rem}")

BOOK_HEADER = ["event_id", "commence", "home", "away", "book", "market", "player", "line", "side", "price"]

def live_books(days=8, hours=None):
    """Every book's individual price for every prop in games starting in the next `days` days."""
    events, _ = get(f"/sports/{SPORT}/events")
    now = datetime.now(timezone.utc)
    horizon = timedelta(hours=hours) if hours else timedelta(days=days)
    events = [e for e in events if now < datetime.fromisoformat(e["commence_time"].replace("Z", "+00:00"))
              < now + horizon]
    rows, rem = [], None
    for e in events:
        d, rem = get(f"/sports/{SPORT}/events/{e['id']}/odds", regions="us",
                     markets=",".join(MARKETS), oddsFormat="american")
        for b in (d or {}).get("bookmakers", []):
            for m in b["markets"]:
                for o in m["outcomes"]:
                    pl = o.get("description")
                    if not pl or "D/ST" in pl or "Defense" in pl:
                        continue
                    rows.append([d["id"], d["commence_time"], d["home_team"], d["away_team"], b["key"],
                                 MARKETS[m["key"]], pl, o.get("point", 0.5),
                                 "over" if o["name"] in ("Over", "Yes") else "under", o["price"]])
    return rows, rem, len(events)

def history_book(season, book="fanduel", hours_before=1):
    """One book's own lines and prices, same snapshots and games as hist_<season>.csv."""
    src = os.path.join(OUT, f"hist_{season}.csv")
    ev = {}
    with open(src) as f:
        for r in csv.DictReader(f):
            ev[r["event_id"]] = r["commence"]
    path = os.path.join(OUT, f"hist_{season}_{book}.csv")
    done = set()
    if os.path.exists(path):
        with open(path) as f:
            done = {r["event_id"] for r in csv.DictReader(f)}
    todo = [(k, v) for k, v in ev.items() if k not in done]
    print(f"{season}: {len(todo)} games to fetch for {book}")
    new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["event_id", "market", "player", "line", "over", "under"])
        for i, (eid, ct) in enumerate(todo):
            t = datetime.fromisoformat(ct.replace("Z", "+00:00")) - timedelta(hours=hours_before)
            d, rem = get(f"/historical/sports/{SPORT}/events/{eid}/odds", date=t.strftime("%Y-%m-%dT%H:%M:%SZ"),
                         bookmakers=book, markets=",".join(MARKETS), oddsFormat="american")
            prices = defaultdict(dict)
            for b in ((d or {}).get("data") or {}).get("bookmakers", []):
                for m in b["markets"]:
                    for o in m["outcomes"]:
                        k = (MARKETS[m["key"]], o.get("description"), o.get("point", 0.5))
                        prices[k]["over" if o["name"] in ("Over", "Yes") else "under"] = o["price"]
            w.writerows([eid, mk, pl, pt, v.get("over", ""), v.get("under", "")] for (mk, pl, pt), v in prices.items())
            f.flush()
            if i % 50 == 0:
                print(f"  {i+1}/{len(todo)} credits left {rem}")

def write(path, rows):
    os.makedirs(OUT, exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.writer(f); w.writerow(HEADER); w.writerows(rows)

if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    if sys.argv[1:2] == ["live"]:
        live()
    elif sys.argv[1:2] == ["history"]:
        for s in sys.argv[2:] or SEASONS:
            history(int(s))
    elif sys.argv[1:2] == ["fanduel"]:
        for s in sys.argv[2:] or SEASONS:
            history_book(int(s), "fanduel")
    elif sys.argv[1:2] == ["early"]:  # lines ~48h before kickoff, for closing-line-value tests
        for s in sys.argv[2:] or SEASONS:
            history(int(s), hours_before=48, tag="_early")
    else:
        print(__doc__)
