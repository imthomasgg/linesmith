"""Newest game first: one-minute Kalshi quotes for every line FanDuel / DraftKings / Fanatics showed in-game. Resumable, waits for new games."""
import sys,time,collections; sys.path.insert(0,"/home/user/work/nfl/kal")
from common import *; import k
from concurrent.futures import ThreadPoolExecutor
OUT=W+"kal/candles/"; os.makedirs(OUT,exist_ok=True)
G=sorted(games().values(),key=lambda g:g["commence_time"],reverse=True); M=markets(); IX=collections.defaultdict(dict)
for t,m in M.items():
    if m["floor_strike"] is not None: IX[m["event_ticker"].split("-")[1]][(m["event_ticker"].split("-")[0],player(m),float(m["floor_strike"]))]=t
rep={}; f2=lambda x:None if x in(None,"") else float(x)
def want(g):
    ix=IX[g["suffix"]]; hit=set(); miss=collections.Counter(); names={k[1] for k in ix}; T0=None
    for l in gzip.open(W+f"snaps/{g['id']}.jsonl.gz","rt"):
        r=json.loads(l); T=P(r["snap"]).timestamp(); T0=P(r["commence"]).timestamp()
        if T<T0+600: continue
        for b in r["books"]:
            if b["key"] not in("fanduel","draftkings","fanatics"): continue
            for m in b["markets"]:
                if T-P(m["last_update"]).timestamp()>60: continue
                for o in m["outcomes"]:
                    if o.get("point") is None: continue
                    p=1/o["price"]; p=p if o["name"]=="Over" else 1-p
                    n=norm(o["description"])
                    if n not in names: miss[n]+=1
                    if not .08<=p<=.95: continue
                    t=ix.get((SER[m["key"].replace("_alternate","")],n,float(o["point"])))
                    # one-at-a-time history is slow: there, skip lines whose price can't reach a 5% edge inside Kalshi's 20-80c band
                    # (checked on 40 games: 0 of 1,563 bets missed)
                    if t and M[t]["src"]!="/markets" and not (.12<=1/o["price"]<=.765 if o["name"]=="Over" else .15<=1/o["price"]<=.765): continue
                    if t: hit.add(t)
    return hit,miss,T0
def row(c):
    yb,ya,p=c.get("yes_bid") or {},c.get("yes_ask") or {},c.get("price") or {}
    z=lambda d:f2(d.get("close_dollars",d.get("close")))
    return [c["end_period_ts"],z(yb),z(ya),z(p),f2(c.get("volume_fp",c.get("volume"))) or 0]
def batch(a):
    ts,s,e=a; d=k.g(f"/markets/candlesticks?market_tickers={','.join(ts)}&start_ts={s}&end_ts={e}&period_interval=1")
    return None if d is None or "error" in d else {m["market_ticker"]:[row(c) for c in m["candlesticks"]] for m in d["markets"]}
def single(a):
    t,s,e=a; d=k.g(f"/historical/markets/{t}/candlesticks?start_ts={s}&end_ts={e}&period_interval=1")
    return None if d is None or "error" in d else {t:[row(c) for c in d["candlesticks"]]}
def game(g,ex):
    hit,miss,T0=want(g); s,e=int(T0)-900,int(T0)+205*60
    new=sorted(t for t in hit if M[t]["src"]=="/markets"); old=sorted(t for t in hit if M[t]["src"]!="/markets")
    res={}; bad=0
    for r in list(ex.map(batch,[(new[i:i+40],s,e) for i in range(0,len(new),40)]))+list(ex.map(single,[(t,s,e) for t in old])):
        if r is None: bad+=1
        else: res.update(r)
    rep[g["suffix"]]={"want":len(hit),"got":sum(bool(v) for v in res.values()),"failed_calls":bad,"names_not_on_kalshi":dict(miss.most_common(8))}
    json.dump(rep,open(W+"kal/candles_report.json","w"))
    if bad: print("FAILED",g["suffix"],bad,flush=True); return False
    with gzip.open(OUT+g["suffix"]+".tmp","wt") as fo:
        for t,c in res.items(): fo.write(json.dumps({"t":t,"c":c})+"\n")
    os.replace(OUT+g["suffix"]+".tmp",OUT+g["suffix"]+".jsonl.gz"); return True
if __name__=="__main__":
    rng=json.loads(sys.argv[1]) if len(sys.argv)>1 else None; t0=time.time()
    with ThreadPoolExecutor(4) as ex:
        while True:
            left=[g for g in G if not os.path.exists(OUT+g["suffix"]+".jsonl.gz")]
            if not left: print("ALL DONE",k.st,flush=True); break
            ready=[g for g in left if os.path.exists(W+f"snaps/{g['id']}.jsonl.gz")]
            if not ready: time.sleep(10); continue
            import hashlib; ready.sort(key=lambda g:hashlib.md5(g["suffix"].encode()).hexdigest())   # mixed weeks, so a partial set is balanced
            g=ready[0]; ok=game(g,ex); print(g["suffix"],rep[g["suffix"]],round(time.time()-t0),"s",k.st["n"],k.st["429"],"left",len(left)-1,flush=True)
            if not ok: G.remove(g); G.append(g)
