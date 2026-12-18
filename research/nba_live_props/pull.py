"""Pull in-play NBA prop snapshots from the Odds API history. Hard credit cap. Resumable."""
import os, sys, json, gzip, time, threading, urllib.request, urllib.parse, urllib.error
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
K=os.environ["ODDS_API_KEY"]; B="https://api.the-odds-api.com/v4"
CAP=int(sys.argv[1]) if len(sys.argv)>1 else 360_000
FIRST, LAST = sys.argv[2], sys.argv[3]   # ET game dates, pulled LAST -> FIRST
OUT="snaps"; os.makedirs(OUT, exist_ok=True)
BOOKS="fanduel,draftkings,fanatics,novig,pinnacle,betmgm,williamhill_us,espnbet,hardrockbet,betrivers"
MK="player_points,player_rebounds,player_assists,player_threes"
lock=threading.Lock(); S={"start":None,"used":None,"spent":0,"calls":0,"stop":False}
def get(path, **q):
    q["apiKey"]=K; u=f"{B}{path}?{urllib.parse.urlencode(q)}"
    for a in range(6):
        try:
            with urllib.request.urlopen(u, timeout=60) as r:
                used=int(float(r.headers.get("x-requests-used") or 0)); last=int(float(r.headers.get("x-requests-last") or 0))
                with lock:
                    if S["start"] is None: S["start"]=used-last
                    S["used"]=max(S["used"] or 0, used); S["spent"]+=last; S["calls"]+=1
                    if S["spent"]>=CAP or S["used"]-S["start"]>=CAP+20000: S["stop"]=True
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code==429: time.sleep(2+2*a); continue
            if e.code in (404,422): return None
            time.sleep(1+a)
        except Exception: time.sleep(1+a)
    return None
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
            r=get("/historical/sports/basketball_nba/events", date=iso(t)); day=[x for x in (r or {}).get("data",[]) if iso(t)<=x["commence_time"]<iso(t+timedelta(hours=16))]
            json.dump(day, open(cf,"w"))
        evs+=day; d-=timedelta(days=1)
    print("events", len(evs), flush=True)
    with ThreadPoolExecutor(6) as ex:
        for i,_ in enumerate(ex.map(game, evs)):
            if i%10==0: print(i, S["spent"], S["calls"], S["stop"], flush=True)
    print("done", S, flush=True)
main()
