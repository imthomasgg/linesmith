import json,urllib.request,urllib.error,time,threading
B="https://api.elections.kalshi.com/trade-api/v2"
lock=threading.Lock(); last=[0]; GAP=0.055
def g(p):
    for i in range(10):
        with lock:
            w=GAP-(time.time()-last[0])
            if w>0: time.sleep(w)
            last[0]=time.time()
        try: return json.load(urllib.request.urlopen(urllib.request.Request(B+p,headers={"User-Agent":"research (read-only)"}),timeout=60))
        except urllib.error.HTTPError as e:
            if e.code==429: time.sleep(2*(i+1)); continue
            if e.code>=500: time.sleep(10); continue
            print("HTTP",e.code,p,flush=True); return None
        except Exception as e: time.sleep(5)
    return None
