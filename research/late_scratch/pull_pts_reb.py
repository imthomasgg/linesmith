"""Historical NBA points and rebounds props for the late-scratch backtest's games (Thomas approved, 2026-12-17,
about 45k credits). Same two snapshots and books as nba-props' full_pull.py (60 and 5 minutes before tip), so they
line up with the saved 3s and assists. Main lines only.

Usage: python pull_pts_reb.py <events.json> <outdir>   (events: [{id, commence_time, home_team, away_team, slate}])
Key: ODDS_API_KEY. Resumable; stops at CREDIT_CAP (cumulative in <outdir>/spent.txt). Writes props_ptsreb.csv.gz in
the props_<season>_r1 format (event_id, slate, commence, home, away, snap, snap_time, book, market, player, side,
point, price).
"""
import csv, datetime as dt, gzip, json, os, sys, time, urllib.error, urllib.parse, urllib.request

MARKETS = "player_points,player_rebounds"
BOOKS = "draftkings,fanduel,betmgm,williamhill_us,betrivers,espnbet,fanatics,pinnacle,bovada,betonlineag"
SNAPS = {"bet": 60, "close": 5}
CREDIT_CAP = 45000
BASE = "https://api.the-odds-api.com/v4"


def main(events_path, out):
    key = os.environ["ODDS_API_KEY"]
    os.makedirs(out, exist_ok=True)
    sp = os.path.join(out, "spent.txt")
    spent = int(open(sp).read()) if os.path.exists(sp) else 0
    donep = os.path.join(out, "done.txt")
    done = set(open(donep).read().split()) if os.path.exists(donep) else set()
    csvp = os.path.join(out, "props_ptsreb.csv.gz")
    new = not os.path.exists(csvp)
    events = sorted(json.load(open(events_path)), key=lambda e: e["commence_time"])
    with gzip.open(csvp, "at", newline="", encoding="utf-8") as cf, open(donep, "a") as df:
        w = csv.writer(cf)
        if new:
            w.writerow(["event_id", "slate", "commence", "home", "away", "snap", "snap_time", "book", "market", "player",
                        "side", "point", "price"])
        for i, e in enumerate(events):
            tip = dt.datetime.strptime(e["commence_time"], "%Y-%m-%dT%H:%M:%SZ")
            for snap, mins in SNAPS.items():
                tag = f"{e['id']}:{snap}"
                if tag in done:
                    continue
                if spent + 20 > CREDIT_CAP:
                    print(f"STOP: credit cap ({spent})", flush=True); return
                q = urllib.parse.urlencode({"apiKey": key, "date": (tip - dt.timedelta(minutes=mins)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                            "bookmakers": BOOKS, "markets": MARKETS, "oddsFormat": "american"})
                data = None
                for attempt in range(6):
                    try:
                        with urllib.request.urlopen(f"{BASE}/historical/sports/basketball_nba/events/{e['id']}/odds?{q}", timeout=60) as r:
                            spent += int(r.headers.get("x-requests-last") or 0)
                            data = json.load(r)
                        break
                    except urllib.error.HTTPError as x:
                        if x.code in (404, 422):
                            break
                        if x.code == 429 or x.code >= 500:
                            time.sleep(3 * (attempt + 1)); continue
                        raise
                    except (urllib.error.URLError, TimeoutError, ConnectionError):
                        time.sleep(5 * (attempt + 1))
                ev = (data or {}).get("data") or {}
                for b in ev.get("bookmakers", []):
                    for m in b.get("markets", []):
                        for o in m.get("outcomes", []):
                            w.writerow([e["id"], e["slate"], e["commence_time"], e["home_team"], e["away_team"], snap,
                                        (data or {}).get("timestamp"), b["key"], m["key"], o.get("description"),
                                        o.get("name"), o.get("point"), o.get("price")])
                cf.flush()
                df.write(tag + "\n"); df.flush()
                open(sp, "w").write(str(spent))
            if i % 50 == 0:
                print(f"{i}/{len(events)} games, {spent} credits", flush=True)
    print(f"DONE {len(events)} games, {spent} credits", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
