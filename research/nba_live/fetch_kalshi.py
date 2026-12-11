import kapi,json,os,time
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
def ts(s): return datetime.fromisoformat(s.replace("Z","+00:00")).timestamp()
M=json.load(open("markets.json"))
ev={}
for m in M:
    if m["result"] in ("yes","no"): ev.setdefault(m["event_ticker"],[]).append(m)
tasks=[]
for e,ms in ev.items():
    if len(ms)!=2: continue
    ms.sort(key=lambda m:m["ticker"]); m=ms[0]
    sched=ts(m["expected_expiration_time"])-3*3600; close=ts(m["close_time"])
    if not (120*60<=close-sched<=300*60): continue
    tasks.append(dict(event=e,ticker=m["ticker"],team=m["yes_sub_title"],other=ms[1]["yes_sub_title"],result=m["result"],hist=m["hist"],sched=sched,close=close))
OUT="games.jsonl"; done=set()
if os.path.exists(OUT): done={json.loads(l)["event"] for l in open(OUT)}
tasks=[t for t in tasks if t["event"] not in done]
print(len(tasks),"to fetch",flush=True)
def job(t):
    base="/historical/trades" if t["hist"] else "/markets/trades"
    a=int(t["sched"]-5400); b=int(t["close"])+1
    # minute buckets keyed off sched: last yes price, contracts, n trades
    last={};vol={};cnt={};cur="";first=True
    while True:
        d=kapi.g(f"{base}?ticker={t['ticker']}&limit=1000&min_ts={a}&max_ts={b}"+(f"&cursor={cur}" if cur else ""))
        if d is None: return None
        for x in d["trades"]:
            u=ts(x["created_time"]); k=int((u-t["sched"])//60)
            # trades come newest first: keep first seen per minute as that minute's last price
            if k not in last: last[k]=float(x["yes_price_dollars"])
            vol[k]=vol.get(k,0)+float(x["count_fp"]); cnt[k]=cnt.get(k,0)+1
        cur=d.get("cursor")
        if not cur or not d["trades"]: break
    ks=sorted(last)
    return t|dict(m=ks,p=[last[k] for k in ks],v=[round(vol[k]) for k in ks],n=[cnt[k] for k in ks])
n=0
from concurrent.futures import as_completed
with ThreadPoolExecutor(16) as ex, open(OUT,"a") as f:
    for fu in as_completed([ex.submit(job,t) for t in tasks]):
        r=fu.result()
        n+=1
        if r: f.write(json.dumps(r)+"\n"); f.flush()
        if n%100==0: print(n,time.strftime("%H:%M:%S"),flush=True)
print("done",flush=True)
