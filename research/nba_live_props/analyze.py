import pandas as pd, numpy as np, sys
rng=np.random.default_rng(7)
T=pd.read_parquet("cand.parquet")
T=T[T.final.notna()&T.cur.notna()].copy()
T["mid"]=(T.yes_bid+T.yes_ask)/200; T["spr"]=T.yes_ask-T.yes_bid
T["k_age"]=(T.snap_ts-T.k_ts).dt.total_seconds()
# long format: one row per side
def side(df,s):
    d=df.copy(); d["side"]=s
    if s=="over":
        d["price"]=d.over_price; d["kf"]=d.mid; d["kf_cons"]=d.yes_bid/100; d["cf"]=d.cons_fair; d["win"]=(d.final>d.line).astype(float)
    else:
        d["price"]=d.under_price; d["kf"]=1-d.mid; d["kf_cons"]=1-d.yes_ask/100; d["cf"]=1-d.cons_fair; d["win"]=(d.final<d.line).astype(float)
    d.loc[d.final==d.line,"win"]=np.nan
    return d
L=pd.concat([side(T,"over"),side(T,"under")],ignore_index=True)
L["pl"]=np.where(L.win.isna(),0,L.win*L.price-1)
L["k_edge"]=L.kf*L.price-1; L["k_edge_c"]=L.kf_cons*L.price-1; L["c_edge"]=L.cf*L.price-1
L["decided"]=L.cur>L.line      # over already hit
L["moved"]=(L.cur_t1!=L.cur_t0) # player's stat changed inside the staleness window
L["moved_b"]=(L.cur_t1!=L.cur_tb)
L["q"]=np.minimum((L.game_seconds_elapsed//720+1),5)
base=L[(~L.decided)&(L.quote_age_s<=60)&(L.price>=1.05)&(L.price<=15)].copy()
def boot(d,n=1000):
    if len(d)==0: return (np.nan,np.nan)
    gsum=d.groupby("game_id").pl.agg(["sum","size"]); a=gsum.values; idx=rng.integers(0,len(a),(n,len(a)))
    s=a[idx]; r=s[:,:,0].sum(1)/s[:,:,1].sum(1); return tuple(np.percentile(r,[2.5,97.5])*100)
def row(name,d):
    lo,hi=boot(d)
    return dict(slice=name,bets=len(d),games=d.game_id.nunique(),win=round(100*d.win.mean(),1) if len(d) else None,avg_price=round(d.price.mean(),2) if len(d) else None,
                roi=round(100*d.pl.mean(),1) if len(d) else None,lo=round(lo,1),hi=round(hi,1),units=round(d.pl.sum(),1))
def first(d,edgecol):
    # one bet per game, player, stat, side: first qualifying snapshot, best price across the two books
    d=d.sort_values(["snap_ts",edgecol],ascending=[True,False])
    return d.drop_duplicates(["game_id","pkey","stat","side"],keep="first")
out=[]
K=base[(base.spr<=4)&base.kf.notna()&(base.k_age<=120)]
print("universe rows (FD/DK live, fresh, undecided):",len(base)," with tight Kalshi quote:",len(K))
# control: all matched quotes, one random per game/player/stat/side
ctrl=K.sample(frac=1,random_state=1).drop_duplicates(["game_id","pkey","stat","side"])
out.append(row("CONTROL random quote, any edge",ctrl))
for lo_,hi_ in [(-1,-0.05),(-0.05,0),(0,0.03),(0.03,0.05),(0.05,0.10),(0.10,0.20),(0.20,9)]:
    d=K[(K.k_edge>=lo_)&(K.k_edge<hi_)].sample(frac=1,random_state=1).drop_duplicates(["game_id","pkey","stat","side"])
    out.append(row(f"edge bucket {lo_:+.2f}..{hi_:+.2f} (all quotes, 1 per player-stat-side)",d))
for th in (0.03,0.05,0.10):
    d=first(K[K.k_edge>=th],"k_edge"); out.append(row(f"KALSHI edge >= {int(th*100)}% first hit",d))
    d2=first(K[(K.k_edge>=th)&(~K.moved)],"k_edge"); out.append(row(f"  .. and no stat change in the stale window",d2))
    d3=first(K[(K.k_edge_c>=th)&(~K.moved)],"k_edge_c"); out.append(row(f"  .. vs Kalshi's worse side (not mid), no stat change",d3))
C=K[(~K.moved)&(~K.est_near)]
for th in (0.05,0.10):
    d=first(C[C.k_edge>=th],"k_edge"); out.append(row(f"CLEAN (no stat change, no estimated times) edge >= {int(th*100)}%",d))
    for b in ("fanduel","draftkings"): out.append(row(f"  {b}",first(C[(C.k_edge>=th)&(C.book==b)],"k_edge")))
    for s in ("over","under"): out.append(row(f"  {s}",first(C[(C.k_edge>=th)&(C.side==s)],"k_edge")))
    for s in ("PTS","REB","AST","FG3M"): out.append(row(f"  {s}",first(C[(C.k_edge>=th)&(C.stat==s)],"k_edge")))
    for a,b_ in ((0,0.2),(0.2,0.5),(0.5,0.8),(0.8,1.01)): out.append(row(f"  Kalshi fair {a:.0%}-{b_:.0%}",first(C[(C.k_edge>=th)&(C.kf>=a)&(C.kf<b_)],"k_edge")))
    for qq in (1,2,3,4): out.append(row(f"  quarter {qq}",first(C[(C.k_edge>=th)&(C.q==qq)],"k_edge")))
    for a_ in (15,30): out.append(row(f"  book quote <= {a_}s old",first(C[(C.k_edge>=th)&(C.quote_age_s<=a_)],"k_edge")))
    out.append(row("  spread <= 2c",first(C[(C.k_edge>=th)&(C.spr<=2)],"k_edge")))
    out.append(row("  other books agree (consensus edge >= 2%, 2+ books)",first(C[(C.k_edge>=th)&(C.c_edge>=0.02)&(C.cons_n>=2)],"k_edge")))
    out.append(row("  games Dec 10+ (true free-throw times)",first(C[(C.k_edge>=th)&(C.game_date>="2026-12-10")],"k_edge")))
    out.append(row("  games before Dec 10",first(C[(C.k_edge>=th)&(C.game_date<"2026-12-10")],"k_edge")))
# consensus-only rule (no Kalshi)
B=base[(base.cons_n>=2)&(~base.moved_b)&(~base.est_near)]
for th in (0.03,0.05,0.10):
    out.append(row(f"CONSENSUS of other books, edge >= {int(th*100)}% (no Kalshi)",first(B[B.c_edge>=th],"c_edge")))
R=pd.DataFrame(out); pd.set_option("display.width",250); pd.set_option("display.max_colwidth",70); pd.set_option("display.max_rows",200)
print(R.to_string(index=False)); R.to_csv("results.csv",index=False)
# predicted vs realized
d=first(C[C.k_edge>=0.10],"k_edge"); print("clean 10%+: predicted edge",round(100*d.k_edge.mean(),1),"realized",round(100*d.pl.mean(),1),"median edge",round(100*d.k_edge.median(),1))
d=first(C[C.k_edge>=0.05],"k_edge"); print("clean 5%+: predicted edge",round(100*d.k_edge.mean(),1),"realized",round(100*d.pl.mean(),1))
d.to_parquet("bets_clean5.parquet")
print("moved share among 10%+ quotes:",round(K[K.k_edge>=0.10].moved.mean(),3)," among all:",round(K.moved.mean(),3))
