"""Test 2: live sportsbook moneylines vs Kalshi in-play prices at the same moment.
Usage: python3 test2.py kalshi_games.jsonl.gz odds1.csv [odds2.csv ...] > test2_report.txt
Uses Kalshi as the fair-price benchmark. Pregame snapshots are the control group."""
import sys,csv,gzip,json,math,random
from datetime import datetime
from collections import defaultdict
random.seed(1)
def ts(s): return datetime.fromisoformat(s.replace("Z","+00:00")).timestamp()
CODE={"Atlanta Hawks":"ATL","Boston Celtics":"BOS","Brooklyn Nets":"BKN","Charlotte Hornets":"CHA","Chicago Bulls":"CHI",
"Cleveland Cavaliers":"CLE","Dallas Mavericks":"DAL","Denver Nuggets":"DEN","Detroit Pistons":"DET","Golden State Warriors":"GSW",
"Houston Rockets":"HOU","Indiana Pacers":"IND","Los Angeles Clippers":"LAC","LA Clippers":"LAC","Los Angeles Lakers":"LAL",
"Memphis Grizzlies":"MEM","Miami Heat":"MIA","Milwaukee Bucks":"MIL","Minnesota Timberwolves":"MIN","New Orleans Pelicans":"NOP",
"New York Knicks":"NYK","Oklahoma City Thunder":"OKC","Orlando Magic":"ORL","Philadelphia 76ers":"PHI","Phoenix Suns":"PHX",
"Portland Trail Blazers":"POR","Sacramento Kings":"SAC","San Antonio Spurs":"SAS","Toronto Raptors":"TOR","Utah Jazz":"UTA","Washington Wizards":"WAS"}
# --- Kalshi games
K={}  # (codeA,codeB sorted) -> list of games
op=gzip.open if sys.argv[1].endswith(".gz") else open
for l in op(sys.argv[1],"rt"):
    g=json.loads(l); yes=g["ticker"].split("-")[-1]; ev=g["event"].split("-")[-1][7:]
    other=ev[len(yes):] if ev.startswith(yes) else ev[:len(ev)-len(yes)]
    pr=dict(zip(g["m"],g["p"])); cnt=dict(zip(g["m"],g["n"]))
    base=sorted(cnt.get(k,0) for k in range(-90,-20)); b=max(1,base[len(base)//2]); tip=None
    for k in range(-20,46):
        if sum(cnt.get(k+j,0) for j in range(5))>=15*b and sum(cnt.get(k+j,0) for j in range(5,15))>=30*b: tip=k;break
    tip=max(tip if tip is not None else 10,0)
    K.setdefault(tuple(sorted((yes,other))),[]).append(dict(yes=yes,y=1 if g["result"]=="yes" else 0,sched=g["sched"],close=g["close"],tip=g["sched"]+tip*60,pr=pr,ev=g["event"]))
def kprice(g,t):
    """Kalshi yes price at time t: last trade in the last 2 minutes, else None."""
    k=int((t-g["sched"])//60)
    for j in (k,k-1,k-2):
        if j in g["pr"]: return g["pr"][j]
    return None
def dec(a):
    a=float(a); return 1+a/100 if a>0 else 1+100/-a
# --- odds rows
seen=set(); R=[]; nomatch=0
for fn in sys.argv[2:]:
    for r in csv.DictReader(open(fn)):
        key=(r["snapshot_ts"],r["event_id"],r["book"])
        if key in seen or not r["home_price"] or not r["away_price"]: continue
        seen.add(key)
        h,a=CODE.get(r["home"]),CODE.get(r["away"])
        if not h or not a: continue
        c=ts(r["commence_time"]); t=ts(r["snapshot_ts"])
        gs=[g for g in K.get(tuple(sorted((h,a))),[]) if abs(g["sched"]-c)<3*3600]
        if not gs: nomatch+=1; continue
        g=gs[0]
        if t>=g["tip"]+5*60 and t<g["close"]-60: ph="live"
        elif t<min(c,g["sched"])-5*60 and t>g["sched"]-3*3600: ph="pre"
        else: continue
        kp=kprice(g,t)
        if kp is None or not (0.02<=kp<=0.98): continue
        kh=kp if g["yes"]==h else 1-kp           # Kalshi prob home wins
        yh=g["y"] if g["yes"]==h else 1-g["y"]   # home won?
        dh,da=dec(r["home_price"]),dec(r["away_price"])
        ih,ia=1/dh,1/da; hold=ih+ia-1; nh=ih/(ih+ia)
        lu=r["last_update"]; age=t-ts(lu) if lu else None
        mins=(t-g["tip"])/60
        R.append(dict(game=g["ev"],ph=ph,book=r["book"],t=t,mins=mins,kh=kh,nh=nh,hold=hold,dh=dh,da=da,yh=yh,age=age))
import os
if os.environ.get("BOOK"): R=[x for x in R if x["book"]==os.environ["BOOK"]]; print("BOOK FILTER:",os.environ["BOOK"])
print(f"odds rows matched: {len(R)} (live {sum(r['ph']=='live' for r in R)}, pregame {sum(r['ph']=='pre' for r in R)}); unmatched rows {nomatch}")
print(f"games: live {len({r['game'] for r in R if r['ph']=='live'})}, pregame {len({r['game'] for r in R if r['ph']=='pre'})}")
def boot(S,f,B=400):
    by=defaultdict(list)
    for x in S: by[x["game"]].append(x)
    ks=list(by); o=[]
    for _ in range(B): o.append(f([x for k in random.choices(ks,k=len(ks)) for x in by[k]]))
    o.sort(); return o[int(.025*B)],o[int(.975*B)]
def brier(S,k): return sum((x[k]-x["yh"])**2 for x in S)/len(S)
print("\n== 1. Who predicts better at the same moments: book (vig removed) or Kalshi? (Brier, lower is better) ==")
for ph in ("pre","live"):
    S=[x for x in R if x["ph"]==ph]
    if not S: continue
    d=lambda s:brier(s,"nh")-brier(s,"kh")
    lo,hi=boot(S,d,200)
    print(f"{ph}: n={len(S)} book {brier(S,'nh'):.4f} vs Kalshi {brier(S,'kh'):.4f}; book minus Kalshi {d(S):+.4f} (95% {lo:+.4f} to {hi:+.4f})")
print("\n== 2. Book vs Kalshi by book (live) ==")
print("book | rows | games | avg hold | avg |book-Kalshi| | median quote age s | Brier book-Kalshi")
books=sorted({x["book"] for x in R})
for b in books:
    for ph in ("pre","live"):
        S=[x for x in R if x["book"]==b and x["ph"]==ph]
        if len(S)<50: continue
        ages=sorted(x["age"] for x in S if x["age"] is not None)
        print(f"{b} {ph} | {len(S)} | {len({x['game'] for x in S})} | {sum(x['hold'] for x in S)/len(S):.3f} | {sum(abs(x['nh']-x['kh']) for x in S)/len(S):.3f} | {ages[len(ages)//2] if ages else '-'} | {brier(S,'nh')-brier(S,'kh'):+.4f}")
print("\n== 3. Betting the book when its price beats Kalshi's fair price by a margin ==")
print("EV at Kalshi = kalshi_prob x book_decimal - 1. One bet per game/book/side/phase (first time it qualifies), flat 1 unit.")
def bets(S,thr,fresh=None,first=True):
    out=[];got=set()
    for x in sorted(S,key=lambda x:x["t"]):
        if fresh is not None and (x["age"] is None or x["age"]>fresh): continue
        for side,p,d,y in (("h",x["kh"],x["dh"],x["yh"]),("a",1-x["kh"],x["da"],1-x["yh"])):
            ev=p*d-1
            if ev<thr: continue
            k=(x["game"],x["book"],side,x["ph"])
            if first and k in got: continue
            got.add(k); out.append(dict(game=x["game"],ev=ev,pnl=(d-1) if y else -1,p=p,book=x["book"],mins=x["mins"]))
    return out
def roi(B): return sum(b["pnl"] for b in B)/len(B) if B else float("nan")
for ph in ("pre","live"):
    for fresh in (None,60):
        for thr in (0.02,0.05,0.10):
            S=[x for x in R if x["ph"]==ph]
            B=bets(S,thr,fresh)
            if len(B)<20: print(f"{ph} edge>={thr:.0%} {'quote<=60s old' if fresh else 'any quote age'}: {len(B)} bets, too few"); continue
            lo,hi=boot(B,roi,300)
            print(f"{ph} edge>={thr:.0%} {'quote<=60s old' if fresh else 'any quote age'}: {len(B)} bets in {len({b['game'] for b in B})} games, avg Kalshi EV {sum(b['ev'] for b in B)/len(B):+.1%}, realized ROI {roi(B):+.1%} (95% {lo:+.1%} to {hi:+.1%})")
print("\n== 4. Live, edge>=5%, by book (any quote age) ==")
B=bets([x for x in R if x["ph"]=="live"],0.05)
for b in books:
    s=[x for x in B if x["book"]==b]
    if len(s)>=20: lo,hi=boot(s,roi,200); print(f"{b}: {len(s)} bets, ROI {roi(s):+.1%} ({lo:+.1%} to {hi:+.1%})")
print("\n== 5. Live, edge>=5%, by game stage ==")
for lo_,hi_,lab in ((0,24,"1st q"),(24,60,"2nd q/half"),(60,95,"3rd q"),(95,400,"4th q+")):
    s=[x for x in B if lo_<=x["mins"]<hi_]
    if len(s)>=20: lo,hi=boot(s,roi,200); print(f"{lab}: {len(s)} bets, ROI {roi(s):+.1%} ({lo:+.1%} to {hi:+.1%})")
print("\n== 6. How often is a live book price better than Kalshi at all (EV>0 vs Kalshi), share of quotes ==")
for ph in ("pre","live"):
    S=[x for x in R if x["ph"]==ph]
    if S: print(f"{ph}: {sum(1 for x in S if max(x['kh']*x['dh'],(1-x['kh'])*x['da'])>1)/len(S):.1%} of quotes")

print("\n== 7. Live, by side and price (edge thresholds 5% and 10%) ==")
for thr in (0.05,0.10):
    B=bets([x for x in R if x["ph"]=="live"],thr)
    for lab,f in (("dog (Kalshi <50%)",lambda b:b["p"]<.5),("fav (Kalshi >=50%)",lambda b:b["p"]>=.5),("Kalshi <20%",lambda b:b["p"]<.2),("Kalshi 20-50%",lambda b:.2<=b["p"]<.5),("Kalshi 50-80%",lambda b:.5<=b["p"]<.8),("Kalshi 80%+",lambda b:b["p"]>=.8)):
        s=[b for b in B if f(b)]
        if len(s)>=20: lo,hi=boot(s,roi,200); print(f"edge>={thr:.0%} {lab}: {len(s)} bets, avg EV {sum(b['ev'] for b in s)/len(s):+.1%}, ROI {roi(s):+.1%} ({lo:+.1%} to {hi:+.1%})")
print("\n== 8. Live, edge>=5%, by stage, quote<=60s old ==")
B=bets([x for x in R if x["ph"]=="live"],0.05,60)
for lo_,hi_,lab in ((0,24,"1st q"),(24,60,"2nd q/half"),(60,95,"3rd q"),(95,400,"4th q+")):
    s=[x for x in B if lo_<=x["mins"]<hi_]
    if len(s)>=20: lo,hi=boot(s,roi,200); print(f"{lab}: {len(s)} bets, ROI {roi(s):+.1%} ({lo:+.1%} to {hi:+.1%})")
print("\n== 9. Every qualifying live quote (not just first per game/side), edge>=5% and 10% ==")
for thr in (0.05,0.10):
    B=bets([x for x in R if x["ph"]=="live"],thr,first=False)
    if len(B)>=20: lo,hi=boot(B,roi,200); print(f"edge>={thr:.0%}: {len(B)} quotes in {len({b['game'] for b in B})} games, ROI {roi(B):+.1%} ({lo:+.1%} to {hi:+.1%})")
