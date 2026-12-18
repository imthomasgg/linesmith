"""Historical NBA points and rebounds props for the late-scratch backtest's games (Thomas approved, 2026-12-17,
about 45k credits). Same two snapshots and books as nba-props' full_pull.py (60 and 5 minutes before tip), so they
line up with the saved 3s and assists. Main lines only.

Usage: python pull_pts_reb.py <events.json> <outdir>   (events: [{id, commence_time, home_team, away_team, slate}])
Key: ODDS_API_KEY. Resumable; stops at CREDIT_CAP (cumulative in <outdir>/spent.txt) and at the research credit
rules (research/odds_budget.py: 25,000 a run unless RESEARCH_CREDITS says otherwise). Writes props_ptsreb.csv.gz in
the props_<season>_r1 format (event_id, slate, commence, home, away, snap, snap_time, book, market, player, side,
point, price).
"""
import csv, datetime as dt, gzip, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # research/
from odds_budget import Budget, Stop

MARKETS = "player_points,player_rebounds"
BOOKS = "draftkings,fanduel,betmgm,williamhill_us,betrivers,espnbet,fanatics,pinnacle,bovada,betonlineag"
SNAPS = {"bet": 60, "close": 5}
CREDIT_CAP = 45000


def main(events_path, out):
    B = Budget()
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
                before = B.spent
                try:
                    data = B.get(f"/historical/sports/basketball_nba/events/{e['id']}/odds", cost=20,
                                 date=(tip - dt.timedelta(minutes=mins)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                 bookmakers=BOOKS, markets=MARKETS, oddsFormat="american")
                except Stop as x:
                    print(f"STOP: {x}", flush=True); return
                spent += B.spent - before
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
    print(f"DONE {len(events)} games, {spent} credits. {B.note()}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
