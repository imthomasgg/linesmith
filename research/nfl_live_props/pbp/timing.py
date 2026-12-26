# Independent check of play times: when a play takes a player over a Kalshi line, how long after the play does Kalshi's bid jump to 95c+?
import pandas as pd, numpy as np, json, gzip, glob, os, bisect
W="/home/user/work/nfl/"; O=W+"pbp/"; E=pd.read_parquet(O+"events.parquet"); J=pd.read_pickle(O+"scripts/kalshi_join.pkl").set_index("ticker")
R=[]; ng=0
for f in sorted(glob.glob(W+"kal/candles/*.jsonl.gz")):
    s=os.path.basename(f)[:-9]; e=E[E.suffix==s]; ng+=1; by={k:d for k,d in e.groupby(["player","stat"])}
    for l in gzip.open(f,"rt"):
        x=json.loads(l); t=x["t"]; c=x.get("c") or []
        if t not in J.index or not c: continue
        m=J.loc[t]; d=by.get((m.player,m.stat))
        if m.result!="yes" or d is None: continue
        u=d[d.running>m.strike]
        if not len(u): continue
        r=u.iloc[0]
        if d.running.max()!=d.running.iloc[-1] and (d[d.t_utc>r.t_utc].running<=m.strike).any(): continue  # dipped back under
        pre=[q for q in c if q[0]<=r.t_utc and q[1] is not None]; b0=pre[-1][1] if pre else None
        hit=next((q[0] for q in c if q[1] is not None and q[1]>=.95 and q[0]>=r.t_utc-900),None)
        if b0 is None or b0>.80 or hit is None: continue   # needs a real jump
        end=r.t_end_utc if pd.notna(r.t_end_utc) else r.t_utc+6
        R.append((s,t,m.stat,b0,hit-r.t_utc,hit-end,r.t_utc%1==0))
D=pd.DataFrame(R,columns=["suffix","ticker","stat","bid_before","lag_start","lag_end","whole"])
print("candle files",ng,"jumps",len(D)); print(D.groupby("stat").lag_end.describe(percentiles=[.01,.05,.25,.5,.75,.95]).round(0)); print(D.lag_start.describe(percentiles=[.01,.05,.25,.5,.75,.95]).round(0))
print("minute-end stamp BEFORE the play start:",(D.lag_start<0).sum(),"| within 2 min after:",((D.lag_start>=0)&(D.lag_start<=120)).mean().round(3)); print(D.groupby("suffix").lag_end.median().round(0).to_dict()); print(D[D.lag_start<0].to_string())
