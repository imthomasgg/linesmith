import sys,json,os; sys.path.insert(0,"/home/user/work/nfl/kal"); import k
from concurrent.futures import ThreadPoolExecutor
OUT="/home/user/work/nfl/kal/"
SER=["KXNFLRECYDS","KXNFLREC","KXNFLRSHYDS","KXNFLPASSYDS"]
keep=("ticker","event_ticker","floor_strike","yes_sub_title","volume_fp","result","status","close_time","open_time","settlement_ts","expiration_value")
def pages(a):
    path,s=a; cur="";out=[];n=0
    while True:
        d=k.g(f"{path}?series_ticker={s}&limit=1000"+("&status=settled" if path=="/markets" else "")+(f"&cursor={cur}" if cur else ""))
        if d is None or "error" in d: print("FAIL",a,d,flush=True); return a,out,False
        m=d.get("markets",[]); out+=[{x:y.get(x) for x in keep} for y in m]; n+=1; cur=d.get("cursor")
        print(path,s,n,len(out),out[-1]["event_ticker"] if out else "",k.st["429"],flush=True)
        if not cur or not m: return a,out,True
        if m[-1]["event_ticker"].split("-")[1][:2]=="25" or m[-1]["event_ticker"].split("-")[1][:5] in("26JAN","26FEB"): return a,out,True
with ThreadPoolExecutor(4) as ex: R=list(ex.map(pages,[(p,s) for s in SER for p in("/markets","/historical/markets")]))
M={m["ticker"]:dict(m,src=a[0]) for a,o,ok in reversed(R) for m in o if m["event_ticker"].split("-")[1][:2]=="26" and m["event_ticker"].split("-")[1][2:5] in("SEP","OCT","NOV","DEC")}
json.dump(M,open(OUT+"markets_all.json","w")); print("ALL OK" if all(x[2] for x in R) else "INCOMPLETE",len(M),"markets",len({m["event_ticker"].split("-")[1] for m in M.values()}),"games",k.st)
