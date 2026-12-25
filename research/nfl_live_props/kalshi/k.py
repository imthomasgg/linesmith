"""One shared, paced Kalshi reader (GET only). Goes by the rate headers, so it waits instead of hammering."""
import json,threading,time,urllib.error,urllib.request
B="https://api.elections.kalshi.com/trade-api/v2"; lock=threading.Lock(); st={"n":0,"429":0,"next":0.0,"gap":0.27}
def g(p,tries=60):
    for i in range(tries):
        with lock:
            w=st["next"]-time.time(); st["next"]=max(time.time(),st["next"])+st["gap"]
        if w>0: time.sleep(w)
        try:
            with urllib.request.urlopen(urllib.request.Request(B+p,headers={"User-Agent":"research (read-only)"}),timeout=60) as r:
                d=json.load(r); st["n"]+=1; rem=float(r.headers.get("x-ratelimit-remaining") or 600)
                if rem<50:
                    with lock: st["next"]=max(st["next"],time.time()+(50-rem)/200)
                return d
        except urllib.error.HTTPError as e:
            if e.code==429:
                st["429"]+=1
                with lock: st["next"]=max(st["next"],time.time()+0.5)
                time.sleep(min(8,.5+.5*i)); continue
            if e.code>=500: time.sleep(3); continue
            return {"error":e.code,"body":e.read()[:200].decode("utf8","ignore")}
        except Exception: time.sleep(2)
    return None
