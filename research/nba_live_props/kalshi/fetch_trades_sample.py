# Trade-level evidence for a sample of 10 recent games: every trade of every prop market (4 stats),
# counted before the estimated tip / during the game / after the game-winner market closed. GET only.
import kapi,json,collections,sys,time,os
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor,as_completed
OUT="/home/user/work/lp/kalshi/"
def ts(s): return datetime.fromisoformat(s.replace("Z","+00:00")).timestamp()
G=json.load(open(OUT+"games.json")); M=json.load(open(OUT+"raw_markets.json"))
# sample: two games (alphabetical by ticker suffix) from each of the last five game dates in the window
dates=sorted({g["game_date"] for g in G.values()})[-5:]
sample=[s for d in dates for s in sorted(k for k,g in G.items() if g["game_date"]==d)[:2]]
print(sample,flush=True)
tasks=[m for m in M if not m["ticker"].startswith("KXNBAGAME") and m["event_ticker"].split("-")[1] in sample and float(m["volume_fp"])>0]
print(len(tasks),"markets with volume",flush=True)
def job(m):
    g=G[m["event_ticker"].split("-")[1]]; tip=g["tip"]; end=g["game_close"]; cur=""
    r=dict(ticker=m["ticker"],suffix=g["suffix"],n_pre=0,n_in=0,n_post=0,v_pre=0.0,v_in=0.0,v_post=0.0,n_pre30=0,v_pre30=0.0)
    while True:
        d=kapi.g(f"/markets/trades?ticker={m['ticker']}&limit=1000"+(f"&cursor={cur}" if cur else ""))
        if d is None: return None
        for x in d["trades"]:
            u=ts(x["created_time"]); c=float(x["count_fp"]); k="pre" if u<tip else "in" if u<=end else "post"
            r["n_"+k]+=1; r["v_"+k]+=c
            if tip-1800<=u<tip: r["n_pre30"]+=1; r["v_pre30"]+=c
        cur=d.get("cursor")
        if not cur or not d["trades"]: break
    return r
# Resumable, with a time budget (the shared rate limit gives only ~1.5 requests/s). Order: PTS markets of all
# 10 games first, then REB / AST / 3PT game by game (most recent first). A (game, series) group is only started
# if the budget is not yet used up, so every group in trades_groups_done.json is complete.
BUDGET=float(sys.argv[1]) if len(sys.argv)>1 else 840
done={}
if os.path.exists(OUT+"trades_sample.jsonl"):
    for l in open(OUT+"trades_sample.jsonl"):
        try: r=json.loads(l); done[r["ticker"]]=r
        except Exception: pass
grp=collections.defaultdict(list)
for m in tasks: grp[(m["event_ticker"].split("-")[1],m["ticker"].split("-")[0])].append(m)
order=[(s,"KXNBAPTS") for s in sample[::-1]]+[(s,ser) for s in sample[::-1] for ser in ("KXNBAREB","KXNBAAST","KXNBA3PT")]
t0=time.time(); complete=[]
with ThreadPoolExecutor(6) as ex:
    for key in order:
        if time.time()-t0>BUDGET: print("budget reached before",key,flush=True); break
        ms=[m for m in grp[key] if m["ticker"] not in done]
        rs=[fu.result() for fu in as_completed([ex.submit(job,m) for m in ms])]
        for r in rs:
            if r: done[r["ticker"]]=r
        if all(m["ticker"] in done for m in grp[key]): complete.append(key)
        print(key,len(grp[key]),round(time.time()-t0),kapi.stats,flush=True)
        with open(OUT+"trades_sample.jsonl","w") as f:
            for r in done.values(): f.write(json.dumps(r)+"\n")
        json.dump(complete,open(OUT+"trades_groups_done.json","w"))
print("done",round(time.time()-t0),len(complete),"of",len(order),"groups",kapi.stats,flush=True)
