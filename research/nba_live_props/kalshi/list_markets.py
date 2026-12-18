# List all settled NBA player-prop markets (4 series) + KXNBAGAME markets closing in the window. GET only.
import kapi,json,sys,collections
from datetime import datetime,timezone
OUT="/home/user/work/lp/kalshi/"
def ts(s): return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp())
A=ts("2026-11-08T12:00:00"); Bx=ts("2026-12-17T14:00:00")
SER=["KXNBAPTS","KXNBAREB","KXNBAAST","KXNBA3PT","KXNBAGAME"]
allm=[]
for s in SER:
    cur="";n=0
    while True:
        d=kapi.g(f"/markets?series_ticker={s}&min_close_ts={A}&max_close_ts={Bx}&limit=1000"+(f"&cursor={cur}" if cur else ""))
        if d is None: print("FAIL",s); break
        for m in d["markets"]:
            m.pop("rules_secondary",None); m.pop("price_ranges",None); m.pop("early_close_condition",None)
            allm.append(m)
        n+=len(d["markets"]); cur=d.get("cursor")
        if not cur or not d["markets"]: break
    print(s,n,flush=True)
json.dump(allm,open(OUT+"raw_markets.json","w"))
print(collections.Counter((m["ticker"].split("-")[0],m["status"],m["result"]) for m in allm))
