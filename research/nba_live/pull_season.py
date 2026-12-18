"""Pull historical NBA h2h odds (The Odds API, us region) at every timestamp in
season_snapshots.txt (5-min grid over each 2026-27 game night). Includes in-play games.
Sequential, a few MB of RAM, streams to CSV, resumable. Run with nice -n 19.
Usage: python3 pull_season.py <snapshots.txt> <out.csv>   (key from ODDS_API_KEY)
Credits: the research rules in research/odds_budget.py (25,000 a run unless RESEARCH_CREDITS says otherwise)."""
import os,sys,csv
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # research/
from odds_budget import Budget, Stop
snaps=[l.strip() for l in open(sys.argv[1]) if l.strip()]
OUT=sys.argv[2]
os.environ.get("ODDS_API_KEY") or sys.exit("set ODDS_API_KEY")
B=Budget()
done=set()
if os.path.exists(OUT): done={r["snapshot_req"] for r in csv.DictReader(open(OUT))}
new=not os.path.exists(OUT)
f=open(OUT,"a",newline=""); w=csv.writer(f)
if new: w.writerow(["snapshot_req","snapshot_ts","event_id","commence_time","home","away","book","last_update","home_price","away_price"])
used=0;k=0
for iso in snaps:
    if iso in done: continue
    try: d=B.get("/historical/sports/basketball_nba/odds",cost=10,tries=5,regions="us",markets="h2h",oddsFormat="american",date=iso)
    except Stop as e: print("stopping:",e,flush=True); break
    if d is None: print("skipped",iso,flush=True); continue
    used=B.spent
    for ev in d.get("data",[]):
        for b in ev.get("bookmakers",[]):
            for m in b.get("markets",[]):
                if m["key"]!="h2h": continue
                pr={o["name"]:o["price"] for o in m["outcomes"]}
                w.writerow([iso,d.get("timestamp"),ev["id"],ev["commence_time"],ev["home_team"],ev["away_team"],b["key"],m.get("last_update",b.get("last_update")),pr.get(ev["home_team"]),pr.get(ev["away_team"])])
    f.flush(); k+=1
    if k%100==0: print(iso,"snapshots",k,"used",used,"remaining",B.left,flush=True)
print("done; snapshots",k,"credits used",used,"|",B.note(),flush=True)
