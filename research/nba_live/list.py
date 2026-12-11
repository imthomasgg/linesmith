import kapi,json
K=("ticker","event_ticker","yes_sub_title","occurrence_datetime","open_time","close_time","result","volume_fp","settlement_ts","expected_expiration_time")
allm=[]
for base,h in (("/markets?series_ticker=KXNBAGAME&status=settled",0),("/historical/markets?series_ticker=KXNBAGAME",1)):
    cur=""
    while True:
        d=kapi.g(f"{base}&limit=1000"+(f"&cursor={cur}" if cur else ""))
        allm+=[{k:m.get(k) for k in K}|{"hist":h} for m in d["markets"]]
        cur=d.get("cursor")
        if not cur or not d["markets"]: break
json.dump(allm,open("markets.json","w"))
import collections
print(len(allm)); c=collections.Counter(m["close_time"][:7] for m in allm); print(sorted(c.items()))
print(collections.Counter(m["result"] for m in allm))
