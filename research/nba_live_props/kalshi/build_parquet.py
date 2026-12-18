# Build props_markets.parquet (one row per market) and props_candles.parquet (one row per market-minute candle)
# from raw_markets.json, games.json and candles_raw/*.jsonl.gz. Prices in cents (0-100).
import json,gzip,os,glob,collections,unicodedata,re
import pandas as pd, numpy as np
from datetime import datetime
OUT="/home/user/work/lp/kalshi/"; RAW=OUT+"candles_raw/"
def ts(s): return datetime.fromisoformat(s.replace("Z","+00:00")).timestamp()
STAT={"KXNBAPTS":"PTS","KXNBAREB":"REB","KXNBAAST":"AST","KXNBA3PT":"3PM"}
G=json.load(open(OUT+"games.json")); M=json.load(open(OUT+"raw_markets.json"))
def norm(n):
    n=unicodedata.normalize("NFKD",n).encode("ascii","ignore").decode().lower()
    n=re.sub(r"[.'’]","",n); n=re.sub(r"\b(jr|sr|ii|iii|iv|v)$","",n.strip()); return re.sub(r"[^a-z]+"," ",n).strip()
rows=[]
for m in M:
    ser=m["ticker"].split("-")[0]
    if ser not in STAT: continue
    suf=m["event_ticker"].split("-")[1]; g=G.get(suf)
    if g is None: continue          # game date outside 2026-11-08..2026-12-16
    pid=m["ticker"].split("-")[2]; team=g["away"] if pid.startswith(g["away"]) else g["home"] if pid.startswith(g["home"]) else None
    sub=m.get("yes_sub_title") or m.get("title") or ""; player=sub.rsplit(":",1)[0].strip()
    rows.append(dict(event_ticker=m["event_ticker"],market_ticker=m["ticker"],series_ticker=ser,game=g["game"],game_date=g["game_date"],
        away=g["away"],home=g["home"],away_name=g["away_name"],home_name=g["home_name"],stat=STAT[ser],player=player,player_norm=norm(player),
        player_key=pid,team=team,kalshi_label=sub,strike=float(m["floor_strike"]),result=m["result"],
        final_stat=pd.to_numeric(m.get("expiration_value"),errors="coerce"),settlement_value=float(m.get("settlement_value_dollars") or "nan"),
        open_time=pd.Timestamp(m["open_time"]),close_time=pd.Timestamp(m["close_time"]),created_time=pd.Timestamp(m["created_time"]),
        volume=float(m["volume_fp"]),open_interest_final=float(m["open_interest_fp"]),
        sched_utc=pd.Timestamp(g["sched"],unit="s",tz="UTC"),tip_utc_est=pd.Timestamp(g["tip"],unit="s",tz="UTC"),
        tip_detected=g["tip_detected"],game_end_utc=pd.Timestamp(g["game_close"],unit="s",tz="UTC")))
mk=pd.DataFrame(rows)
for c in ("open_time","close_time","created_time"): mk[c]=pd.to_datetime(mk[c],utc=True,format="ISO8601")
mk["opened_in_game"]=mk.open_time>=mk.tip_utc_est
mk["closed_before_game_end"]=mk.close_time<mk.game_end_utc
# candles
cols=collections.defaultdict(list); fetched=set()
for fn in sorted(glob.glob(RAW+"*.jsonl.gz")):
    fetched.add(os.path.basename(fn).split(".")[0])
    for l in gzip.open(fn,"rt"):
        d=json.loads(l)
        for c in d["c"]:
            cols["market_ticker"].append(d["t"])
            for k,v in zip(("ts","yes_bid_open","yes_bid","yes_ask_open","yes_ask","pc","pp","volume","open_interest"),c): cols[k].append(v)
cd=pd.DataFrame(cols)
cd["last_price"]=cd.pc.where(cd.pc.notna(),cd.pp)       # last trade price at minute end (carried from before if no trade in the minute)
cd["traded"]=cd.pc.notna()
cd["ts_utc"]=pd.to_datetime(cd.ts,unit="s",utc=True)
cd=cd.merge(mk[["market_ticker","event_ticker","game","game_date","stat","player","strike","tip_utc_est","game_end_utc"]],on="market_ticker",how="inner")
cd["mins_from_tip"]=((cd.ts_utc-cd.tip_utc_est).dt.total_seconds()/60).round().astype("int32")
cd["in_game"]=(cd.ts_utc>cd.tip_utc_est)&(cd.ts_utc<=cd.game_end_utc+pd.Timedelta(seconds=59))
for c in ("yes_bid_open","yes_bid","yes_ask_open","yes_ask","last_price"): cd[c]=cd[c].astype("float32")
cd=cd.sort_values(["game_date","event_ticker","market_ticker","ts_utc"])
cd=cd[["event_ticker","market_ticker","game","game_date","stat","player","strike","ts_utc","yes_bid","yes_ask","last_price","volume",
       "yes_bid_open","yes_ask_open","traded","open_interest","mins_from_tip","in_game"]].reset_index(drop=True)
# per-market volume split from the candles
v=cd.assign(pre=np.where(cd.mins_from_tip<=0,cd.volume,0),ing=np.where(cd.in_game,cd.volume,0)).groupby("market_ticker").agg(
    n_candles=("volume","size"),vol_window_pretip=("pre","sum"),vol_in_game=("ing","sum"),vol_window=("volume","sum"))
mk=mk.merge(v,on="market_ticker",how="left")
mk["candles_fetched"]=mk.event_ticker.str.split("-").str[1].isin(fetched)
mk["n_candles"]=mk.n_candles.fillna(0).astype(int)
mk=mk.sort_values(["game_date","event_ticker","market_ticker"]).reset_index(drop=True)
mk.to_parquet(OUT+"props_markets.parquet",index=False); cd.to_parquet(OUT+"props_candles.parquet",index=False,compression="zstd")
print("markets",mk.shape,"candles",cd.shape,"games fetched",len(fetched),"of",len(G))
print(mk.groupby("stat").size().to_dict(), mk.result.value_counts().to_dict())
