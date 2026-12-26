"""Join every in-game book quote to Kalshi's one-minute quote for the same line. Re-runnable, one cache file per game.
usage: venv/bin/python -I eng/build.py [procs=2]      -> eng/quotes.parquet, eng/games.json, eng/unmatched.json
One row = one book, market (main or _alternate), player, line, side, snapshot. Only rows whose line exists on Kalshi are kept.
Times are epoch seconds. A Kalshi candle is used only if its end is at or before the moment looked at; an empty book is carried forward as empty."""
import sys,os,json,gzip,glob,hashlib,collections,time,importlib.util
import numpy as np, pandas as pd
W="/home/user/work/nfl/"; HERE=W+"eng/"
_s=importlib.util.spec_from_file_location("nflcommon",W+"kal/common.py"); K=importlib.util.module_from_spec(_s); _s.loader.exec_module(K)
BET=("fanduel","draftkings","fanatics"); SKIP=("pinnacle",)
MAX_AGE=60; MIN_IN=600; NEXT_GAP=900; LATER_SPR=0.10; WIN_END=205*60; BIG=10**11
STATS={v:k for k,v in K.SER.items()}
ts=lambda s:K.P(s).timestamp()

def read_snaps(path):
    """-> list of raw quotes (T, commence, book, kind, stat, last_update, raw name, side, line, price), list of (T, commence) of distinct snapshots"""
    Q=[]; S={}
    with gzip.open(path,"rt") as f:
        for l in f:
            r=json.loads(l)
            if not r.get("snap") or not r.get("commence"): continue
            T=ts(r["snap"]); c=ts(r["commence"])
            if T in S: continue                       # the same snapshot returned for two requests
            S[T]=c
            for b in r["books"]:
                if b["key"] in SKIP: continue
                for m in b["markets"]:
                    base=m["key"].replace("_alternate",""); kind="alt" if m["key"].endswith("_alternate") else "main"
                    if base not in K.SER: continue
                    lu=ts(m["last_update"])
                    for o in m["outcomes"]:
                        if o["name"] not in("Over","Under") or o.get("point") is None or not o.get("price") or o["price"]<=1: continue
                        Q.append((T,c,b["key"],kind,base,lu,o["description"],o["name"],float(o["point"]),float(o["price"])))
    return Q,sorted(S.items())

def kal_index(mk):
    """markets of one game -> {(stat, player, line): ticker}. A key with two tickers (two players, one name) is left out."""
    ix={}; amb=set(); bad=[]
    for t,m in mk.items():
        st=STATS.get(m["event_ticker"].split("-")[0])
        if st is None or m["floor_strike"] is None: continue
        try: n=float(m["yes_sub_title"].rsplit(":",1)[1].strip().rstrip("+"))
        except Exception: n=None
        if n is None or abs(n-0.5-float(m["floor_strike"]))>1e-9: bad.append(t); continue   # "15+" must be strike 14.5
        k=(st,K.player(m),float(m["floor_strike"]))
        if k in ix: amb.add(k)
        ix[k]=t
    for k in amb: ix.pop(k)
    return ix,amb,bad

class Kal:
    """last candle at or before a moment, for many (ticker, time) pairs at once"""
    def __init__(s,cand,tick,mk,wend):
        s.id={t:i for i,t in enumerate(tick)}; k=[];b=[];a=[]
        for t,c in cand.items():
            if t not in s.id: continue
            i=s.id[t]
            for x in c: k.append(i*BIG+int(x[0])); b.append(x[1]); a.append(x[2])
        o=np.argsort(np.array(k,dtype=np.int64),kind="stable") if k else np.array([],dtype=int)
        s.k=np.array(k,dtype=np.int64)[o]; f=lambda v:np.array([np.nan if y is None else y for y in v],dtype=float)[o]
        s.b=f(b); s.a=f(a); s.wend=wend
        s.close=np.array([ts(mk[t]["close_time"]) if mk[t].get("close_time") else np.inf for t in tick]) if tick else np.array([])
        s.res=np.array([{"yes":1.0,"no":0.0}.get(mk[t].get("result"),np.nan) for t in tick])
    def at(s,tid,t):
        """bid, ask (nan if that side is empty), age of the candle, market already closed"""
        t=np.asarray(t,float); q=tid.astype(np.int64)*BIG+np.floor(t).astype(np.int64)
        i=np.searchsorted(s.k,q,side="right")-1; ok=i>=0; j=np.where(ok,i,0)
        if len(s.k)==0: z=np.full(len(t),np.nan); return z,z.copy(),z.copy(),t>=s.close[tid]
        ok&=s.k[j]//BIG==tid; b=np.where(ok,s.b[j],np.nan); a=np.where(ok,s.a[j],np.nan); age=np.where(ok,t-s.k[j]%BIG,np.nan)
        closed=t>=s.close[tid]; dead=closed|(t>s.wend); b=np.where(dead|~(b>0),np.nan,b); a=np.where(dead|~(a<1),np.nan,a)
        return b,a,np.where(dead,np.nan,age),closed
    def fair(s,tid,t):
        """Kalshi's probability of Over at t for the staleness looks: 1/0 once closed, else the mid (an empty bid counts 0, an empty ask 1) if the spread is 10c or less"""
        b,a,age,closed=s.at(tid,t); b0=np.where(np.isnan(b),0,b); a0=np.where(np.isnan(a),1,a)
        return np.where(closed,s.res[tid],np.where(~np.isnan(age)&(a0-b0<=LATER_SPR+1e-9),(a0+b0)/2,np.nan))

def build(Q,snaps,mk,cand,meta):
    st=collections.Counter(); miss=collections.Counter(); wend=(snaps[-1][1] if snaps else 0)+WIN_END
    ix,amb,bad=kal_index(mk); st["kalshi_two_players_one_name"]=len(amb); st["kalshi_title_vs_strike_bad"]=len(bad)
    d=pd.DataFrame(Q,columns=["T","commence","book","kind","stat","lu","name","side","line","price"])
    nx={a[0]:(b[0] if b[0]-a[0]<=NEXT_GAP else np.nan) for a,b in zip(snaps,snaps[1:])}
    d=d[d["T"]-d.commence>=MIN_IN].reset_index(drop=True); st["snapshots_in_game"]=d["T"].nunique()
    if d.empty: return d,st,miss
    nm={n:K.norm(n) for n in d.name.unique()}; d["player"]=d.name.map(nm); d["age"]=d["T"]-d.lu; d["bettable"]=d.book.isin(BET)
    key=["T","book","kind","stat","player","line","side"]
    # one book showing two different raw names that shorten to the same name in one market: cannot tell them apart, drop
    two=d.groupby(["T","book","kind","stat","player"]).name.transform("nunique")>1; st["rows_two_names"]=int(two.sum()); d=d[~two]
    dup=d.duplicated(key,keep=False); st["rows_duplicate_offer"]=int(dup.sum()); st["rows_duplicate_other_price"]=int((d[dup].groupby(key).price.nunique()>1).sum())
    d=d.sort_values(key+["price"],kind="stable").drop_duplicates(key,keep="first").reset_index(drop=True)   # keep the worse price
    d["ticker"]=[ix.get(k) for k in zip(d.stat,d.player,d.line)]
    B=d.bettable&(d.age<=MAX_AGE); names={k[1] for k in ix}
    st["fresh_bettable_rows"]=int(B.sum()); st["fresh_bettable_matched"]=int((B&d.ticker.notna()).sum())
    for n,c in d[B&~d.player.isin(names)].player.value_counts().items(): miss[n]+=int(c)
    # no-vig price of the OTHER books at the same line: two-sided, fresh, hold under 15%
    v=d[d.age<=MAX_AGE]; two=v[v.side=="Over"].merge(v[v.side=="Under"],on=["T","book","kind","stat","player","line"],suffixes=("","_u"))
    two["hold"]=1/two.price+1/two.price_u-1; two["nv"]=(1/two.price)/(1/two.price+1/two.price_u)
    two=two[two.hold.between(-0.02,0.15,inclusive="left")].sort_values("kind",ascending=False,kind="stable").drop_duplicates(["T","book","stat","player","line"])  # main first
    d=d[d.ticker.notna()].reset_index(drop=True); d["rid"]=np.arange(len(d))
    x=d[["rid","T","stat","player","line","book"]].merge(two[["T","stat","player","line","book","nv"]],on=["T","stat","player","line"],suffixes=("","_o")); x=x[x.book!=x.book_o]
    for tag,y in(("cons",x[x.book_o!="novig"]),("consx",x)):
        g=y.groupby("rid").nv.agg(["median","size"]); d[tag+"_over"]=d.rid.map(g["median"]); d[tag+"_n"]=d.rid.map(g["size"]).fillna(0).astype(int)
    # same offer (either market of that book) at the next snapshot, and still fresh there
    f=d[d.age<=MAX_AGE].groupby(["T","book","stat","player","line","side"]).price.max().rename("next_price").reset_index()
    d["T_next"]=d["T"].map(nx).astype(float); d=d.merge(f.rename(columns={"T":"T_next"}),on=["T_next","book","stat","player","line","side"],how="left")
    d["still"]=np.where(d.T_next.isna(),np.nan,(d.next_price>=d.price-1e-9).astype(float))
    # Kalshi
    tick=sorted(d.ticker.unique()); kal=Kal(cand,tick,mk,wend); tid=d.ticker.map(kal.id).to_numpy(); T=d["T"].to_numpy()
    b,a,kage,closed=kal.at(tid,T); d["yes_bid"]=b; d["yes_ask"]=a; d["k_age"]=kage; d["k_closed"]=closed; d["spread"]=a-b; d["mid"]=(a+b)/2
    d["has_candles"]=d.ticker.isin(cand.keys()); d["res_over"]=kal.res[tid]
    ov=(d.side=="Over").to_numpy(); s=lambda p:np.where(ov,p,1-np.asarray(p,float))
    d["fair"]=s(d.mid); d["fair_worse"]=np.where(ov,b,1-a); d["fair_lu"]=s(kal.fair(tid,np.minimum(d.lu.to_numpy(),T)))
    d["fair_1m"]=s(kal.fair(tid,T+60)); d["fair_5m"]=s(kal.fair(tid,T+300)); d["cons"]=s(d.cons_over); d["consx"]=s(d.consx_over)
    for c in("fair","fair_worse","fair_lu","fair_1m","fair_5m","cons","consx"): d["edge"+c[4:] if c.startswith("fair") else "edge_"+c]=d[c]*d.price-1
    d["win"]=s(d.res_over); d["pl"]=d.win*d.price-1     # nan if Kalshi has no yes/no result = void
    d["mins"]=(d["T"]-d.commence)/60
    for k,v_ in meta.items(): d[k]=v_
    miss_c=d.bettable&(d.age<=MAX_AGE)&~d.has_candles; st["fresh_matched_without_candles"]=int(miss_c.sum())
    return d.drop(columns=["rid","cons_over","consx_over","name"]),st,miss

def quality(d,mk,cand):
    """sanity numbers for one game, all lines: Kalshi results must fall as the line rises; last two-sided price must agree with the result"""
    q=collections.Counter(); g=collections.defaultdict(list)
    for t,m in mk.items():
        if m["result"] in("yes","no"): g[(m["event_ticker"],K.player(m))].append((m["floor_strike"],m["result"]=="yes"))
    for v in g.values(): v.sort(); q["ladders"]+=1; q["ladders_out_of_order"]+=any(b[1]>a[1] for a,b in zip(v,v[1:]))
    return q

SIG=hashlib.md5(open(os.path.abspath(__file__) if "__file__" in globals() else HERE+"build.py","rb").read()).hexdigest()[:8]
def one(a):
    eid,g,mk,out=a; sp=W+f"snaps/{eid}.jsonl.gz"; cp=W+f"kal/candles/{g['suffix']}.jsonl.gz"
    sig=f"{SIG}_{os.path.getmtime(sp):.0f}_{os.path.getmtime(cp):.0f}_{len(mk)}"; fo=out+eid+".parquet"; fj=out+eid+".json"
    if os.path.exists(fo) and os.path.exists(fj):
        j=json.load(open(fj))
        if j["sig"]==sig: return eid,j,True
    Q,S=read_snaps(sp); cand={r["t"]:r["c"] for r in map(json.loads,gzip.open(cp,"rt"))}
    meta=dict(event_id=eid,suffix=g["suffix"],week=int(g["week"]),day=str((K.P(g["commence_time"])-K.timedelta(hours=5)).date()))
    d,st,miss=build(Q,S,mk,cand,meta); st.update(quality(d,mk,cand))
    if len(d):
        for c in d.columns:
            if d[c].dtype==object: d[c]=d[c].astype(str)
        d.to_parquet(fo+".tmp",index=False,compression="zstd"); os.replace(fo+".tmp",fo)
    j=dict(sig=sig,suffix=g["suffix"],week=g["week"],rows=len(d),snapshots=len(S),stats=dict(st),unmatched=dict(miss.most_common(20)))
    json.dump(j,open(fj,"w")); return eid,j,False

if __name__=="__main__":
    import multiprocessing as mp, pyarrow.parquet as pq, pyarrow as pa
    t0=time.time(); procs=int(sys.argv[1]) if len(sys.argv)>1 else 2; out=HERE+"cache/"; os.makedirs(out,exist_ok=True)
    G=K.games(); M=collections.defaultdict(dict)
    for t,m in K.markets().items(): M[m["event_ticker"].split("-")[1]][t]=m
    ready=[(i,g,M[g["suffix"]],out) for i,g in G.items() if os.path.exists(W+f"snaps/{i}.jsonl.gz") and os.path.exists(W+f"kal/candles/{g['suffix']}.jsonl.gz")]
    with mp.get_context("fork").Pool(procs) as p: R=list(p.imap_unordered(one,ready,chunksize=1))
    J={i:j for i,j,_ in R}; w=None; n=0
    for i in sorted(J,key=lambda i:G[i]["commence_time"]):
        if not J[i]["rows"]: continue
        tb=pa.Table.from_pandas(pd.read_parquet(out+i+".parquet"),preserve_index=False).replace_schema_metadata(None)
        if w is None: w=pq.ParquetWriter(HERE+"quotes.parquet.tmp",tb.schema,compression="zstd")
        w.write_table(tb.cast(w.schema)); n+=len(tb)
    if w: w.close(); os.replace(HERE+"quotes.parquet.tmp",HERE+"quotes.parquet")
    tot=collections.Counter(); um={}
    for j in J.values(): tot.update(j["stats"]); um.update({f'{j["suffix"]} {k}':v for k,v in j["unmatched"].items()})
    json.dump(dict(games_total=len(G),games_ready=len(ready),snap_files=len(glob.glob(W+"snaps/*.jsonl.gz")),candle_files=len(glob.glob(W+"kal/candles/*.jsonl.gz")),totals=dict(tot),
        per_game={j["suffix"]:dict(week=j["week"],rows=j["rows"],snapshots=j["snapshots"],**j["stats"]) for j in J.values()}),open(HERE+"games.json","w"),indent=0)
    json.dump(dict(sorted(um.items(),key=lambda x:-x[1])),open(HERE+"unmatched.json","w"),indent=0)
    print(f"{len(ready)} of {len(G)} games ({sum(c for *_,c in R)} from cache), {n} rows, {time.time()-t0:.0f} s"); print(dict(tot))
