# Read-only Kalshi public API helper (GET only, no credentials). Token bucket seen in headers:
# limit 600, every request costs 50, refill ~200/s -> ~4 req/s; back off on 429.
import json,urllib.request,urllib.error,time,threading
B="https://api.elections.kalshi.com/trade-api/v2"
lock=threading.Lock(); last=[0]; GAP=0.27; stats={"n":0,"429":0}
def g(p):
    for i in range(12):
        with lock:
            w=GAP-(time.time()-last[0])
            if w>0: time.sleep(w)
            last[0]=time.time()
        try:
            r=urllib.request.urlopen(urllib.request.Request(B+p,headers={"User-Agent":"research (read-only)","Accept":"application/json"}),timeout=90)
            d=json.load(r); stats["n"]+=1
            rem=r.headers.get("x-ratelimit-remaining")
            if rem is not None and float(rem)<100:
                with lock: last[0]=max(last[0],time.time()+0.5)
            return d
        except urllib.error.HTTPError as e:
            if e.code==429:
                stats["429"]+=1
                with lock: last[0]=max(last[0],time.time()+1.0+0.5*i)
                time.sleep(1.0+0.5*i); continue
            if e.code>=500: time.sleep(5); continue
            print("HTTP",e.code,p[:200],e.read()[:200],flush=True); return None
        except Exception as e: time.sleep(3)
    return None
