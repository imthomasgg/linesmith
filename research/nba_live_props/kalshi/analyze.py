# In-play evidence + calibration from props_markets.parquet / props_candles.parquet (+ trades_sample.jsonl if present)
import pandas as pd, numpy as np, json, os
OUT="/home/user/work/lp/kalshi/"
pd.set_option("display.width",250); pd.set_option("display.max_columns",40); pd.set_option("display.max_rows",200)
mk=pd.read_parquet(OUT+"props_markets.parquet"); cd=pd.read_parquet(OUT+"props_candles.parquet")
mk=mk[mk.candles_fetched].copy()
print("games",mk.groupby(["game_date","game"]).ngroups,"dates",mk.game_date.min(),mk.game_date.max(),"markets",len(mk),"candles",len(cd))
# ---------- A. all games: do markets stay open / trade after tip?
mk["vol_post"]=(mk.vol_window-mk.vol_window_pretip-mk.vol_in_game).fillna(0)
mk["vol_before_tip"]=(mk.volume-mk.vol_in_game.fillna(0)-mk.vol_post).clip(lower=0)
mk["open_at_tip"]=(mk.open_time<=mk.tip_utc_est)&(mk.close_time>mk.tip_utc_est)
mk["mins_open_after_tip"]=((mk.close_time.clip(upper=mk.game_end_utc)-mk[["open_time","tip_utc_est"]].max(axis=1)).dt.total_seconds()/60)
a=mk.groupby("stat").agg(markets=("market_ticker","size"),listed_pre_tip=("opened_in_game",lambda s:(~s).sum()),listed_in_game=("opened_in_game","sum"),
    closed_before_tip=("close_time",lambda s:(s<=mk.loc[s.index,"tip_utc_est"]).sum()),
    traded_in_game=("vol_in_game",lambda s:(s>0).sum()),vol_total=("volume","sum"),vol_before_tip=("vol_before_tip","sum"),vol_in_game=("vol_in_game","sum"))
a.loc["ALL"]=a.sum(); a["pct_mkts_traded_in_game"]=(100*a.traded_in_game/a.markets).round(1); a["pct_vol_in_game"]=(100*a.vol_in_game/a.vol_total).round(1)
print("\nA. ALL GAMES, by stat (volume = contracts)\n",a.round(0).astype({c:int for c in a.columns if c not in("pct_mkts_traded_in_game","pct_vol_in_game")}))
pg=mk.groupby(["game_date","game"]).agg(markets=("market_ticker","size"),vol_total=("volume","sum"),vol_in_game=("vol_in_game","sum"))
print("per game: median markets",pg.markets.median(),"median total volume",round(pg.vol_total.median()),"median in-game volume",round(pg.vol_in_game.median()),
      "median in-game share %.1f%%"%(100*(pg.vol_in_game/pg.vol_total).median()),"min share %.1f%%"%(100*(pg.vol_in_game/pg.vol_total).min()))
print("pre-tip-listed markets: median minutes open after tip (capped at game end)",mk[~mk.opened_in_game].mins_open_after_tip.median())
# ---------- 5-minute grid of forward-filled quotes (candles exist only for minutes with a quote change or trade)
def grid(mk,cd):
    rows=[]
    tip=mk.tip_utc_est.values.astype("datetime64[s]").astype("int64"); end=mk.game_end_utc.values.astype("datetime64[s]").astype("int64")
    op=mk.open_time.values.astype("datetime64[s]").astype("int64"); cl=mk.close_time.values.astype("datetime64[s]").astype("int64")
    tk=mk.market_ticker.values
    T=[];K=[];S=[]
    for i in range(len(mk)):
        t=np.arange(tip[i]+300,end[i]+1,300); t=t[(t>=op[i])&(t<cl[i])]
        T.append(t);K.append(np.repeat(tk[i],len(t)));S.append((t-tip[i])//60)
    gdf=pd.DataFrame({"market_ticker":np.concatenate(K),"t":np.concatenate(T),"mins_from_tip":np.concatenate(S)}).sort_values("t")
    c=cd[["market_ticker","ts_utc","yes_bid","yes_ask","last_price"]].copy(); c["t"]=c.ts_utc.values.astype("datetime64[s]").astype("int64"); c=c.sort_values("t")
    gdf=pd.merge_asof(gdf,c.drop(columns="ts_utc"),on="t",by="market_ticker",direction="backward")
    return gdf
gd=grid(mk,cd).merge(mk[["market_ticker","stat","player","strike","result","game","game_date","event_ticker"]],on="market_ticker")
gd["quoted"]=gd.yes_bid.notna(); gd["two_sided"]=(gd.yes_bid>=1)&(gd.yes_ask<=99); gd["spread"]=gd.yes_ask-gd.yes_bid; gd["mid"]=(gd.yes_ask+gd.yes_bid)/2
gd.to_parquet(OUT+"grid5.parquet",index=False)
print("\nB. IN-GAME QUOTES on a 5-min grid (tip+5 .. game end; market open at that time): samples",len(gd),
      "| quote seen in window %.1f%%"%(100*gd.quoted.mean()),"| two-sided (bid>=1c & ask<=99c) %.1f%%"%(100*gd.two_sided.mean()))
ts_=gd[gd.two_sided]
def sp(d): return pd.Series({"n_two_sided":len(d),"spread_median":d.spread.median(),"spread_mean":round(d.spread.mean(),2),"p25":d.spread.quantile(.25),"p75":d.spread.quantile(.75),"p90":d.spread.quantile(.9),
    "pct<=2c":round(100*(d.spread<=2).mean(),1),"pct<=4c":round(100*(d.spread<=4).mean(),1)})
s=ts_.groupby("stat").apply(sp,include_groups=False); s.loc["ALL"]=sp(ts_); print(s)
mid=ts_[(ts_.mid>=10)&(ts_.mid<=90)]; s2=mid.groupby("stat").apply(sp,include_groups=False); s2.loc["ALL"]=sp(mid); print("same, only mid 10-90c (live, undecided markets)\n",s2)
# ---------- C. sample of 10 recent games
if os.path.exists(OUT+"trades_sample.jsonl"):
    tr=pd.DataFrame([json.loads(l) for l in open(OUT+"trades_sample.jsonl")]).drop_duplicates("ticker")
    done=set(map(tuple,json.load(open(OUT+"trades_groups_done.json")))) if os.path.exists(OUT+"trades_groups_done.json") else set()
    mm=mk.assign(suffix=mk.event_ticker.str.split("-").str[1]); samp=sorted(tr.suffix.unique()); mm=mm[mm.suffix.isin(samp)]
    gg=gd.assign(suffix=gd.event_ticker.str.split("-").str[1]); gg=gg[gg.suffix.isin(samp)&gg.two_sided]
    cc=cd[cd.event_ticker.str.split("-").str[1].isin(samp)].assign(suffix=lambda d:d.event_ticker.str.split("-").str[1])
    t=mm.groupby("suffix").agg(markets=("market_ticker","size"),listed_in_game=("opened_in_game","sum"),traded_in_game=("vol_in_game",lambda s:(s>0).sum()),
        vol_total=("volume","sum"),vol_before_tip=("vol_before_tip","sum"),vol_in_game=("vol_in_game","sum"))
    t["pct_vol_in_game"]=(100*t.vol_in_game/t.vol_total).round(1)
    t["mkt_minutes_traded_pre30"]=cc[cc.traded&(cc.mins_from_tip<=0)].groupby("suffix").size(); t["mkt_minutes_traded_in_game"]=cc[cc.traded&cc.in_game].groupby("suffix").size()
    t["spread_med"]=gg.groupby("suffix").spread.median(); t["spread_med_mid10_90"]=gg[(gg.mid>=10)&(gg.mid<=90)].groupby("suffix").spread.median()
    t["pct_spread<=4_mid10_90"]=(100*gg[(gg.mid>=10)&(gg.mid<=90)].assign(x=lambda d:d.spread<=4).groupby("suffix").x.mean()).round(1)
    print("\nC1. SAMPLE GAMES, all four stats, from market totals + candles (volume in contracts; before_tip = everything from listing to est. tip)\n",t.round(0).to_string())
    tr=tr.merge(mm[["market_ticker","series_ticker","stat"]],left_on="ticker",right_on="market_ticker")
    tr=tr[[ (a,b) in done for a,b in zip(tr.suffix,tr.series_ticker)]]
    p=tr[tr.stat=="PTS"].groupby("suffix")[["n_pre","n_pre30","n_in","n_post","v_pre","v_pre30","v_in","v_post"]].sum()
    p["pct_trades_in_game"]=(100*p.n_in/(p.n_pre+p.n_in+p.n_post)).round(1); p.loc["TOTAL"]=p.sum(); p.loc["TOTAL","pct_trades_in_game"]=round(100*p.loc["TOTAL","n_in"]/(p.loc["TOTAL",["n_pre","n_in","n_post"]].sum()),1)
    print("\nC2. TRADES endpoint, PTS markets (n = trade count, v = contracts; pre = listing..tip, pre30 = last 30 min before tip, in = tip..game end, post = after)\n",p.round(0).to_string())
    full=[s_ for s_ in samp if all((s_,x) in done for x in ("KXNBAPTS","KXNBAREB","KXNBAAST","KXNBA3PT"))]
    q=tr[tr.suffix.isin(full)].groupby(["suffix","stat"])[["n_pre","n_pre30","n_in","n_post","v_pre","v_in"]].sum(); q["pct_trades_in_game"]=(100*q.n_in/(q.n_pre+q.n_in+q.n_post)).round(1)
    print("\nC3. TRADES endpoint, games with all four stats pulled:",full,"\n",q.round(0).to_string())
    print("groups complete:",sorted(done))
    chk=tr.merge(mm[["market_ticker","vol_in_game","volume"]],on="market_ticker"); print("check trades vs candles: sum v_in",round(chk.v_in.sum()),"candle vol_in_game",round(chk.vol_in_game.sum()),"| sum all trades",round((chk.v_pre+chk.v_in+chk.v_post).sum()),"market volume",round(chk.volume.sum()))
ig=cd[cd.in_game&(cd.volume>0)]
print("\nin-game volume by last-trade price band (all games): ",(ig.groupby(pd.cut(ig.last_price,[0,5,10,90,95,100],include_lowest=True),observed=True).volume.sum()/ig.volume.sum()*100).round(1).to_dict())
# ---------- D. calibration: spread<=4c, two-sided, in-game 5-min grid samples, yes/no settled markets only
cal=gd[gd.two_sided&(gd.spread<=4)&gd.result.isin(["yes","no"])].copy(); cal["y"]=(cal.result=="yes").astype(int)
cal["bucket"]=pd.cut(cal.mid,[0,10,20,30,40,50,60,70,80,90,100],right=False)
def ct(d):
    n=len(d); p=d.y.mean(); 
    # SE clustered by game (markets of one game / one player ladder are strongly correlated)
    g=d.groupby(["game_date","game"]).agg(s=("y","sum"),n=("y","size"),m=("mid","sum")); k=len(g)
    se=np.sqrt(k/(k-1)*((g.s-p*g.n)**2).sum())/n if k>1 else np.nan
    return pd.Series({"n":n,"markets":d.market_ticker.nunique(),"games":k,"mean_mid":round(d.mid.mean(),1),"yes_rate":round(100*p,1),"diff":round(100*p-d.mid.mean(),1),"se_clustered":round(100*se,1)})
print("\nD. CALIBRATION (one sample per market per 5-min grid point, in-game, spread<=4c)\n",cal.groupby("bucket",observed=True).apply(ct,include_groups=False))
for st in ("PTS","REB","AST","3PM"):
    print(st,"\n",cal[cal.stat==st].groupby("bucket",observed=True).apply(ct,include_groups=False)[["n","mean_mid","yes_rate","diff","se_clustered"]].T)
# stricter dedupe (must not depend on the outcome: markets close early when YES hits, so "random sample per market" would be biased)
one=cal.sort_values("t").drop_duplicates("market_ticker")
print("\nD2. one sample per market: its FIRST qualifying in-game grid point\n",one.groupby("bucket",observed=True).apply(ct,include_groups=False))
snap=cal[cal.mins_from_tip.isin([30,60,90,120])]
print("\nD3. fixed snapshots only (tip+30, +60, +90, +120 min)\n",snap.groupby("bucket",observed=True).apply(ct,include_groups=False))
# by game phase
cal["phase"]=pd.cut(cal.mins_from_tip,[0,40,80,120,400],labels=["0-40m","40-80m","80-120m","120m+"])
x=cal.groupby(["phase","bucket"],observed=True).agg(n=("y","size"),mid=("mid","mean"),yes=("y","mean")); x["diff"]=(100*x.yes-x.mid).round(1); print(x.assign(yes=(100*x.yes).round(1),mid=x.mid.round(1)).unstack(0)[["n","diff"]])
