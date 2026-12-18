"""Pull in-play NBA prop snapshots from the Odds API history. Hard credit cap. Resumable.
Credits: the research rules in research/odds_budget.py. The cap given here never gets past 25,000 a run unless
Thomas has approved more and the run says so with RESEARCH_CREDITS=<credits>; the pull also stops at the scanner's
reserve and is paced (this script's first run took 332,000 credits in 11 minutes on the live key)."""
import os, sys, json, gzip
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # research/
from odds_budget import Budget, Stop
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
os.environ["ODDS_API_KEY"]
BUD=Budget(cap=int(sys.argv[1]) if len(sys.argv)>1 else None)
FIRST, LAST = sys.argv[2], sys.argv[3]   # ET game dates, pulled LAST -> FIRST
OUT="snaps"; os.makedirs(OUT, exist_ok=True)
BOOKS="fanduel,draftkings,fanatics,novig,pinnacle,betmgm,williamhill_us,espnbet,hardrockbet,betrivers"
MK="player_points,player_rebounds,player_assists,player_threes"
S={"spent":0,"calls":0,"stop":False}
def get(path, cost=40, **q):
    """One call through the research budget (40 credits: 4 prop markets of one event's history; the events list is 1)."""
    if S["stop"]: return None
    try: d=BUD.get(path, cost=cost, **q)
    except Stop as e:
        if not S["stop"]: print("stopping:", e, flush=True)
        S["stop"]=True; return None
    S["spent"],S["calls"]=BUD.spent,BUD.calls
    return d
iso=lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
def game(e):
    f=f"{OUT}/{e['id']}.jsonl.gz"
    if os.path.exists(f): return
    tip=datetime.strptime(e["commence_time"],"%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    rows=[]; empty=0; seen=set()
    for off in [-10]+list(range(5,181,5)):
        if S["stop"]: return  # don't write a partial game
        d=get(f"/historical/sports/basketball_nba/events/{e['id']}/odds", date=iso(tip+timedelta(minutes=off)), regions="us", markets=MK, oddsFormat="decimal", bookmakers=BOOKS)
        bk=(d or {}).get("data",{}).get("bookmakers",[]) if d else []
        if d and d.get("timestamp") in seen: continue
        if d: seen.add(d.get("timestamp"))
        if not bk:
            empty+=1
            if off>=120 and empty>=2: break
            continue
        if off>=120: empty=0
        rows.append({"off":off,"snap":d["timestamp"],"ev":{k:e[k] for k in ("id","commence_time","home_team","away_team")},"books":bk})
    with gzip.open(f+".tmp","wt") as g:
        for r in rows: g.write(json.dumps(r)+"\n")
    os.replace(f+".tmp", f)
def main():
    d0=datetime.strptime(FIRST,"%Y-%m-%d"); d=datetime.strptime(LAST,"%Y-%m-%d"); evs=[]
    while d>=d0:
        t=d.replace(hour=16,tzinfo=timezone.utc)
        cf=f"{OUT}/events_{d:%Y%m%d}.json"
        if os.path.exists(cf): day=json.load(open(cf))
        else:
            r=get("/historical/sports/basketball_nba/events", cost=1, date=iso(t)); day=[x for x in (r or {}).get("data",[]) if iso(t)<=x["commence_time"]<iso(t+timedelta(hours=16))]
            json.dump(day, open(cf,"w"))
        evs+=day; d-=timedelta(days=1)
    print("events", len(evs), flush=True)
    with ThreadPoolExecutor(6) as ex:
        for i,_ in enumerate(ex.map(game, evs)):
            if i%10==0: print(i, S["spent"], S["calls"], S["stop"], flush=True)
    print("done", S, BUD.note(), flush=True)
main()
