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
def boot(S,f,B=400):
    by=defaultdict(list)
    for x in S: by[x["game"]].append(x)
    ks=list(by); o=[]
    for _ in range(B): o.append(f([x for k in random.choices(ks,k=len(ks)) for x in by[k]]))
    o.sort(); return o[int(.025*B)],o[int(.975*B)]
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

import sys as _s
w=csv.writer(_s.stdout)
w.writerow(["book","phase","quote_age","edge_min","slice","bets","games","roi_pct","lo_pct","hi_pct","clears_zero"])
BANDS=[("all",lambda b:True),("fav",lambda b:b["p"]>=.5),("dog",lambda b:b["p"]<.5),("p<20",lambda b:b["p"]<.2),("p20-50",lambda b:.2<=b["p"]<.5),("p50-80",lambda b:.5<=b["p"]<.8),("p80+",lambda b:b["p"]>=.8)]
STAGES=[("Q1",0,24),("Q2",24,60),("Q3",60,95),("Q4+",95,400)]
books=["ALL"]+sorted({x["book"] for x in R})
N=0;POS=0;NEG=0
def emit(book,ph,fresh,thr,lab,S):
    global N,POS,NEG
    if len(S)<20: return
    lo,hi=boot(S,roi,200); r=roi(S); N+=1
    flag="yes" if lo>0 else ("neg" if hi<0 else "")
    POS+=flag=="yes"; NEG+=flag=="neg"
    w.writerow([book,ph,"<=60s" if fresh else "any",f"{thr:.0%}",lab,len(S),len({b['game'] for b in S}),f"{r*100:.1f}",f"{lo*100:.1f}",f"{hi*100:.1f}",flag])
for book in books:
    RB=[x for x in R if book=="ALL" or x["book"]==book]
    for ph in ("live","pre"):
        S0=[x for x in RB if x["ph"]==ph]
        for fresh in (None,60):
            for thr in (0.02,0.05,0.10):
                B=bets(S0,thr,fresh)
                for lab,f in (BANDS if ph=="live" else BANDS[:1]):
                    emit(book,ph,fresh,thr,lab,[b for b in B if f(b)])
                if ph=="live" and fresh is None and thr>=0.05:
                    for lab,a,c in STAGES: emit(book,ph,fresh,thr,lab,[b for b in B if a<=b["mins"]<c])
print(f"# slices with 20+ bets: {N}; range above zero: {POS}; range below zero: {NEG}; expected above zero by chance alone if nothing were real: ~{N*0.025:.0f}",file=_s.stderr)
