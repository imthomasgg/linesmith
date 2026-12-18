# Pull 1-minute candlesticks for every NBA player-prop market (PTS/REB/AST/3PM), from 30 min before the
# estimated tip to 5 min after the game-winner market closed (or the prop's own close, if earlier).
# Batch endpoint /markets/candlesticks (<=100 tickers, <=10000 requested candles per call). GET only.
# Most recent games first; resumable (one gzip jsonl per game in candles_raw/).
import kapi,json,os,gzip,time,collections,sys
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor,as_completed
OUT="/home/user/work/lp/kalshi/"; RAW=OUT+"candles_raw/"; os.makedirs(RAW,exist_ok=True)
def ts(s): return datetime.fromisoformat(s.replace("Z","+00:00")).timestamp()
G=json.load(open(OUT+"games.json")); M=json.load(open(OUT+"raw_markets.json"))
props=collections.defaultdict(list)
for m in M:
    if not m["ticker"].startswith("KXNBAGAME"): props[m["event_ticker"].split("-")[1]].append(m)
PRE,POST=30*60,5*60
def chunks(g):
    a=int(g["tip"]-PRE)//60*60; gend=g["game_close"]+POST; out=[]
    ms=[]
    for m in props[g["suffix"]]:
        e=min(ts(m["close_time"]),gend)
        if e<=a: continue   # closed before the window
        ms.append((int(e)//60*60+120,m["ticker"]))
    ms.sort(); cur=[]
    for e,t in ms:
        if cur and ((len(cur)+1)*((e-a)//60+1)>10000 or len(cur)>=100): out.append((a,cur[-1][0],[x[1] for x in cur])); cur=[]
        cur.append((e,t))
    if cur: out.append((a,cur[-1][0],[x[1] for x in cur]))
    return out
def f(x): return None if x is None else round(float(x)*100)
def job(ch):
    a,b,tk=ch
    d=kapi.g(f"/markets/candlesticks?market_tickers={','.join(tk)}&start_ts={a}&end_ts={b}&period_interval=1")
    if d is None: return None
    res={}
    for m in d["markets"]:
        rows=[]
        for c in m["candlesticks"]:
            p=c.get("price") or {}; yb=c.get("yes_bid") or {}; ya=c.get("yes_ask") or {}
            rows.append([c["end_period_ts"],f(yb.get("open_dollars")),f(yb.get("close_dollars")),f(ya.get("open_dollars")),f(ya.get("close_dollars")),
                         f(p.get("close_dollars")),f(p.get("previous_dollars")),float(c.get("volume_fp") or 0),float(c.get("open_interest_fp") or 0)])
        res[m["market_ticker"]]=rows
    for t in tk: res.setdefault(t,[])
    return res
order=sorted(G.values(),key=lambda g:-g["sched"])
todo=[g for g in order if not os.path.exists(RAW+g["suffix"]+".jsonl.gz")]
BUDGET=float(sys.argv[1]) if len(sys.argv)>1 else 1500   # seconds
t0=time.time(); print(len(todo),"games to fetch;",sum(len(chunks(g)) for g in todo),"requests",flush=True)
with ThreadPoolExecutor(6) as ex:
    for i,g in enumerate(todo):
        if time.time()-t0>BUDGET: print("time budget reached; stopped before",g["suffix"],flush=True); break
        rs=[fu.result() for fu in as_completed([ex.submit(job,c) for c in chunks(g)])]
        if any(r is None for r in rs): print("FAILED",g["suffix"],flush=True); continue
        with gzip.open(RAW+g["suffix"]+".tmp","wt") as fo:
            for r in rs:
                for t,rows in r.items(): fo.write(json.dumps({"t":t,"c":rows})+"\n")
        os.rename(RAW+g["suffix"]+".tmp",RAW+g["suffix"]+".jsonl.gz")
        if i%10==0: print(i,g["suffix"],round(time.time()-t0),"s",kapi.stats,flush=True)
print("done",round(time.time()-t0),"s",kapi.stats,flush=True)
