import pandas as pd, numpy as np
STAT={"player_points":"PTS","player_rebounds":"REB","player_assists":"AST","player_threes":"FG3M"}
q=pd.read_parquet("quotes.parquet")
q["stat"]=q.market.map(STAT)
q["game_date"]=(q.commence_time-pd.Timedelta(hours=5)).dt.strftime("%Y-%m-%d")
g=pd.read_parquet("pbp/games.parquet")
ev=q[["event_id","game_date","home_team","away_team"]].drop_duplicates()
ev["home_team"]=ev.home_team.replace({"LA Clippers":"Los Angeles Clippers"}); ev["away_team"]=ev.away_team.replace({"LA Clippers":"Los Angeles Clippers"})
m=ev.merge(g[["game_id","game_date","home_team","away_team","tip_utc","last_event_utc","oncourt_reliable"]],on=["game_date","home_team","away_team"],how="left")
m2=ev.merge(g[["game_id","game_date","home_team","away_team"]].rename(columns={"home_team":"away_team","away_team":"home_team"}),on=["game_date","home_team","away_team"],how="left")
print("events",len(ev),"matched",m.game_id.notna().sum(),"swapped",m2.game_id.notna().sum())
m.loc[m.game_id.isna(),"game_id"]=m2.loc[m.game_id.isna(),"game_id"]
m=m[["event_id","game_id"]].dropna().merge(g[["game_id","tip_utc","last_event_utc"]],on="game_id")
q=q.drop(columns=["home_team","away_team"]).merge(m,on="event_id")
for c in ("snap_ts","last_update","tip_utc","last_event_utc"): q[c]=q[c].astype("datetime64[ms, UTC]")
q=q[(q.snap_ts>q.tip_utc+pd.Timedelta(minutes=3))&(q.snap_ts<q.last_event_utc-pd.Timedelta(minutes=1))]
q=q[q.over_price.notna()&q.under_price.notna()].copy()
q["po"]=1/q.over_price; q["pu"]=1/q.under_price; q["hold"]=q.po+q.pu-1; q["fo"]=q.po/(q.po+q.pu)
# consensus of other books (fresh, two-sided, not novig)
key=["event_id","snap_ts","stat","pkey","line"]
ob=q[(q.quote_age_s<=60)&(q.book!="novig")&(q.hold<0.15)][key+["book","fo"]]
T=q[q.book.isin(["fanduel","draftkings"])].copy()
x=T[key+["book"]].merge(ob,on=key,suffixes=("","_o")); x=x[x.book!=x.book_o]
c=x.groupby(key+["book"]).fo.agg(cons_fair="median",cons_n="size").reset_index()
T=T.merge(c,on=key+["book"],how="left")
# timeline: stat at times
tl=pd.read_parquet("pbp/timeline.parquet"); tl=tl[tl.player_key.notna()].sort_values("wallclock_utc")
T["game_id"]=T.game_id.astype("int64")
def stat_at(df,tcol,out):
    df[tcol]=df[tcol].astype("datetime64[ms, UTC]")
    df=df.sort_values(tcol)
    for c in ("cur","on_court","sec_played"):
        pass
    r=pd.merge_asof(df, tl[["game_id","player_key","wallclock_utc","PTS","REB","AST","FG3M","on_court","seconds_played"]].rename(columns={"player_key":"pkey"}),
                    left_on=tcol,right_on="wallclock_utc",by=["game_id","pkey"],direction="backward")
    df[out]=np.select([df.stat.values==s for s in ("PTS","REB","AST","FG3M")],[r[s].astype("float").values for s in ("PTS","REB","AST","FG3M")],np.nan)
    if out=="cur": df["on_court"]=r.on_court.values; df["sec_played"]=r.seconds_played.values
    return df
T=stat_at(T,"snap_ts","cur")
# game state
gs=tl.drop_duplicates(["game_id","wallclock_utc"],keep="last")[["game_id","wallclock_utc","period","game_seconds_elapsed","home_score","away_score"]]
T=pd.merge_asof(T.sort_values("snap_ts"),gs,left_on="snap_ts",right_on="wallclock_utc",by="game_id",direction="backward").drop(columns="wallclock_utc")
# kalshi
km=pd.read_parquet("kalshi/props_markets.parquet",columns=["market_ticker","game_date","player_norm","stat","strike","result","final_stat","close_time"])
km=km[km.result.isin(["yes","no"])]; km["stat"]=km.stat.replace({"3PM":"FG3M"})
kc=pd.read_parquet("kalshi/props_candles.parquet",columns=["market_ticker","ts_utc","yes_bid","yes_ask","volume"]).merge(km[["market_ticker","game_date","player_norm","stat","strike","close_time"]],on="market_ticker")
kc=kc.rename(columns={"player_norm":"pkey","strike":"line","ts_utc":"k_ts"}).sort_values("k_ts")
kc["k_ts"]=kc.k_ts.astype("datetime64[ms, UTC]")
T=pd.merge_asof(T.sort_values("snap_ts"),kc[["game_date","pkey","stat","line","k_ts","yes_bid","yes_ask","close_time","market_ticker"]],left_on="snap_ts",right_on="k_ts",by=["game_date","pkey","stat","line"],direction="backward")
T.loc[T.snap_ts>=T.close_time.astype("datetime64[ms, UTC]"),["yes_bid","yes_ask"]]=np.nan
# stat at start of the stale window: earliest of book update and kalshi quote, minus 10 s
T["t0"]=pd.concat([T.last_update,T.k_ts.fillna(T.last_update)],axis=1).min(axis=1)-pd.Timedelta(seconds=10)
T["last_update"]=T.last_update.astype("datetime64[ms, UTC]"); T=stat_at(T,"t0","cur_t0")
T["t1"]=T.snap_ts+pd.Timedelta(seconds=10); T=stat_at(T,"t1","cur_t1")
T["t_b"]=T.last_update-pd.Timedelta(seconds=10); T=stat_at(T,"t_b","cur_tb")
# estimated-time events near the snapshot for this player+stat
e=tl[tl.wallclock_estimated][["game_id","player_key","wallclock_utc"]].rename(columns={"player_key":"pkey","wallclock_utc":"e_ts"}).sort_values("e_ts")
T=pd.merge_asof(T.sort_values("snap_ts"),e,left_on="snap_ts",right_on="e_ts",by=["game_id","pkey"],direction="nearest",tolerance=pd.Timedelta(seconds=150))
T["est_near"]=T.e_ts.notna()
# result
bx=pd.read_parquet("pbp/box.parquet"); bx=bx[~bx.did_not_play]
bl=bx.melt(id_vars=["game_id","player_key","starter","minutes"],value_vars=["PTS","REB","AST","FG3M"],var_name="stat",value_name="final").rename(columns={"player_key":"pkey"})
bl["final"]=bl.final.astype(float)
T=T.merge(bl,on=["game_id","pkey","stat"],how="left")
print("rows",len(T),"no final",T.final.isna().mean().round(4),"no cur",T.cur.isna().mean().round(4),"kalshi match",T.yes_bid.notna().mean().round(3),"cons>=2",(T.cons_n>=2).mean().round(3))
T.to_parquet("cand.parquet",index=False)
