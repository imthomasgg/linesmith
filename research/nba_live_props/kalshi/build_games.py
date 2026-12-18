# Build per-game table (sched, estimated tip, end) from KXNBAGAME markets + 1-min candles. GET only.
import kapi,json,collections,statistics
from datetime import datetime,timezone,timedelta
OUT="/home/user/work/lp/kalshi/"
def ts(s): return datetime.fromisoformat(s.replace("Z","+00:00")).timestamp()
MON={m:i+1 for i,m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split())}
M=json.load(open(OUT+"raw_markets.json"))
G=collections.defaultdict(list)
for m in M:
    if m["ticker"].startswith("KXNBAGAME"): G[m["event_ticker"].split("-")[1]].append(m)
props=collections.defaultdict(list)
for m in M:
    if not m["ticker"].startswith("KXNBAGAME"): props[m["event_ticker"].split("-")[1]].append(m)
games={}
for suf,ms in G.items():
    d=suf[:7]; date=f"20{d[:2]}-{MON[d[2:5]]:02d}-{d[5:7]}"
    if not ("2026-11-08"<=date<="2026-12-16"): continue
    ms.sort(key=lambda m:m["ticker"]); codes=[m["ticker"].rsplit("-",1)[1] for m in ms]
    tm=suf[7:]; a=next(c for c in codes if tm.startswith(c)); h=tm[len(a):]
    names={m["ticker"].rsplit("-",1)[1]:m["yes_sub_title"] for m in ms}
    sched=ts(ms[0]["expected_expiration_time"])-3*3600
    pm=props.get(suf,[])
    games[suf]=dict(suffix=suf,game_date=date,away=a,home=h,away_name=names.get(a),home_name=names.get(h),game=f"{a}@{h}",
        sched=sched,game_close=ts(ms[0]["close_time"]),gticker=ms[0]["ticker"],n_props=len(pm),
        props_last_close=max((ts(m["close_time"]) for m in pm),default=None))
print(len(games),"games in window;",sum(1 for g in games.values() if g["n_props"]==0),"without props")
# 1-min candles of the game-winner market around scheduled start.
# Tip estimate = first minute k>=0 after scheduled start where the traded price range over [k,k+5) is >=3c
# and over [k,k+15) is >=4c (pre-game the price only flickers 1c between bid and ask; in play it moves).
gl=list(games.values()); bydate=collections.defaultdict(list)
for g in gl: bydate[g["game_date"]].append(g)
for date,gs in sorted(bydate.items()):
    a=int(min(g["sched"] for g in gs)-30*60); b=int(max(g["sched"] for g in gs)+75*60)
    assert len(gs)*(b-a)/60<=10000
    d=kapi.g(f"/markets/candlesticks?market_tickers={','.join(g['gticker'] for g in gs)}&start_ts={a}&end_ts={b}&period_interval=1")
    for m in d["markets"]:
        g=next(x for x in gs if x["gticker"]==m["market_ticker"]); sched=g["sched"]; g["gc"]={}
        for c in m["candlesticks"]:
            p=c["price"]
            if "low_dollars" in p: g["gc"][int((c["end_period_ts"]-sched)//60)]=(float(p["low_dollars"]),float(p["high_dollars"]))
offs=[]
def rng(gc,k,n):
    xs=[gc[j] for j in range(k,k+n) if j in gc]
    return (max(x[1] for x in xs)-min(x[0] for x in xs)) if xs else 0
for g in gl:
    gc=g.pop("gc",{}); tip=None
    for k in range(0,60):
        if rng(gc,k,5)>=0.03-1e-9 and rng(gc,k,15)>=0.04-1e-9: tip=k;break
    g["tip_detected"]=tip is not None; g["tip_off_min"]=tip
    if tip is not None: offs.append(tip)
med=statistics.median(offs)
for g in gl:
    t=g["tip_off_min"] if g["tip_detected"] else med
    g["tip"]=g["sched"]+t*60
print("tip detected",len(offs),"of",len(gl),"median offset min after sched",med,"deciles",statistics.quantiles(offs,n=10))
for g in gl:
    if g["tip_off_min"] is not None and g["tip_off_min"]<5: g["tip"]=g["sched"]+med*60; g["tip_detected"]=False  # implausibly early: pre-tip news move
json.dump(games,open(OUT+"games.json","w"),indent=0)
print(kapi.stats)
