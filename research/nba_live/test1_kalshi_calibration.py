import json,random,statistics as st,sys
from collections import defaultdict
FEE=lambda p:0.07*p*(1-p)
G=[json.loads(l) for l in open("games.jsonl")]
rows=[]   # (game_idx, phase, minute_since_tip, p_yes, y)
moves=[]  # overreaction samples
ntip=0;TIPS=[]
SEASON=sys.argv[1] if len(sys.argv)>1 else "all"
import datetime as _d
def season(g):
    d=_d.datetime.utcfromtimestamp(g["sched"]); return "2026-27" if d>=_d.datetime(2026,9,1) else ("2025-26" if d>=_d.datetime(2025,9,1) else "2024-25 playoffs")
G=[g for g in G if SEASON=="all" or season(g)==SEASON]
for gi,g in enumerate(G):
    m=g["m"];p=g["p"];n=g["n"];y=1 if g["result"]=="yes" else 0
    cnt=dict(zip(m,n)); pr=dict(zip(m,p))
    base=sorted(cnt.get(k,0) for k in range(-90,-20)); b=max(1,base[len(base)//2])
    tip=None
    for k in range(-20,46):
        if sum(cnt.get(k+j,0) for j in range(5))>=5*3*b and sum(cnt.get(k+j,0) for j in range(5,15))>=10*3*b: tip=k;break
    if tip is None: tip=10
    else: ntip+=1; TIPS.append(tip)
    tip=max(tip,0)
    endm=int((g["close"]-g["sched"])//60)-1
    # carry-forward price
    def at(k):
        while k>=-90:
            if k in pr: return pr[k]
            k-=1
        return None
    pre=at(tip-2)
    if pre is None: continue
    rows.append((gi,"pre",-1,pre,y))
    for t in range(tip+10,endm,5):
        q=at(t)
        if q is not None and t-tip>=10: rows.append((gi,"live",t-tip,q,y))
    # overreaction: move over 5 minutes >= X, then entry at t+1
    t=tip+10
    while t+1<endm:
        a,b2,c=at(t-5),at(t),at(t+1)
        if None not in (a,b2,c) and abs(b2-a)>=0.15 and 0.05<=c<=0.95:
            moves.append((gi,b2-a,c,y,t-tip)); t+=15; continue
        t+=1
TIPS.sort();print("season",SEASON,"games",len(G),"tip detected",ntip,"tip min after sched: median",TIPS[len(TIPS)//2] if TIPS else None,"5-95%",TIPS[int(len(TIPS)*.05)] if TIPS else None,TIPS[int(len(TIPS)*.95)] if TIPS else None)
def boot(vals,keyf,stat,B=500):
    by=defaultdict(list)
    for v in vals: by[keyf(v)].append(v)
    ks=list(by); out=[]
    for _ in range(B):
        s=[v for k in random.choices(ks,k=len(ks)) for v in by[k]]
        out.append(stat(s))
    out.sort(); return out[int(.025*B)],out[int(.975*B)]
def fold(r):  # view from the side priced >=50c
    p,y=r[3],r[4]
    return (p,y) if p>=.5 else (1-p,1-y)
random.seed(1)
print("\n== Calibration (folded to favourite side) ==")
bins=[(.5,.6),(.6,.7),(.7,.8),(.8,.9),(.9,.95),(.95,.99)]
for ph in ("pre","live"):
    R=[r for r in rows if r[1]==ph]
    print(f"\n{ph}: {len(R)} samples from {len({r[0] for r in R})} games")
    print("bin | n | avg price | fav win% | diff | 95% CI of diff (game bootstrap)")
    for lo,hi in bins:
        S=[r for r in R if lo<=fold(r)[0]<hi]
        if len(S)<30: continue
        f=lambda s:(sum(fold(r)[1] for r in s)/len(s))-(sum(fold(r)[0] for r in s)/len(s))
        ci=boot(S,lambda r:r[0],f,300)
        print(f"{lo:.2f}-{hi:.2f} | {len(S)} | {sum(fold(r)[0] for r in S)/len(S):.3f} | {sum(fold(r)[1] for r in S)/len(S):.3f} | {f(S):+.3f} | {ci[0]:+.3f} to {ci[1]:+.3f}")
    br=sum((r[3]-r[4])**2 for r in R)/len(R); print("Brier",round(br,4))
print("\n== Live calibration by game stage (folded) ==")
for lo,hi,lab in ((10,40,"1st half early"),(40,75,"around half"),(75,110,"3rd q"),(110,200,"4th q / late")):
    R=[r for r in rows if r[1]=="live" and lo<=r[2]<hi]
    if not R: continue
    f=lambda s:(sum(fold(r)[1] for r in s)/len(s))-(sum(fold(r)[0] for r in s)/len(s))
    ci=boot(R,lambda r:r[0],f,300)
    print(f"{lab}: n={len(R)} fav avg price {sum(fold(r)[0] for r in R)/len(R):.3f} win {sum(fold(r)[1] for r in R)/len(R):.3f} diff {f(R):+.3f} ({ci[0]:+.3f} to {ci[1]:+.3f})")
print("\n== Simple bets at Kalshi price + taker fee, one per sample (ROI per $1 staked) ==")
def roi(S,side):
    tot=0;stk=0
    for r in S:
        p,y=r[3],r[4]
        if side=="dog": q,w=(p,y) if p<.5 else (1-p,1-y)
        else: q,w=(p,y) if p>=.5 else (1-p,1-y)
        c=q+FEE(q); tot+=w-c; stk+=c
    return tot/stk if stk else 0
for ph in ("pre","live"):
    for lo,hi in ((.03,.15),(.15,.3),(.3,.5)):
        S=[r for r in rows if r[1]==ph and lo<=min(r[3],1-r[3])<hi]
        if len(S)<30: continue
        for side in ("dog","fav"):
            ci=boot(S,lambda r:r[0],lambda s:roi(s,side),300)
            print(f"{ph} dog price {lo:.2f}-{hi:.2f}, back {side}: n={len(S)} ROI {roi(S,side):+.1%} ({ci[0]:+.1%} to {ci[1]:+.1%})")
print("\n== Overreaction: after a 15c+ move in 5 min, back the side that just fell (entry next minute, + fee) ==")
def mr(S):
    tot=stk=0
    for gi,mv,c,y,_ in S:
        # if yes rose, back NO at 1-c
        q,w=(1-c,1-y) if mv>0 else (c,y)
        cost=q+FEE(q); tot+=w-cost; stk+=cost
    return tot/stk if stk else 0
for lab,S in (("all",moves),("first half",[x for x in moves if x[4]<75]),("second half",[x for x in moves if x[4]>=75])):
    if len(S)<20: continue
    ci=boot(S,lambda x:x[0],mr,300)
    print(f"{lab}: n={len(S)} games={len({x[0] for x in S})} ROI {mr(S):+.1%} ({ci[0]:+.1%} to {ci[1]:+.1%})")

import math
def slope(R):
    X=[math.log(max(min(r[3],.99),.01)/(1-max(min(r[3],.99),.01))) for r in R]; Y=[r[4] for r in R]
    a,b=0.0,1.0
    for _ in range(25):
        ga=gb=haa=hab=hbb=0
        for x,y in zip(X,Y):
            p=1/(1+math.exp(-(a+b*x))); e=y-p; w=p*(1-p)
            ga+=e;gb+=e*x;haa+=w;hab+=w*x;hbb+=w*x*x
        det=haa*hbb-hab*hab; a+=(hbb*ga-hab*gb)/det; b+=(haa*gb-hab*ga)/det
    return b
print("\n== Calibration slope (1.0 = perfect; <1 = prices too extreme; >1 = too timid) ==")
for ph in ("pre","live"):
    R=[r for r in rows if r[1]==ph]
    if len(R)<30: continue
    ci=boot(R,lambda r:r[0],slope,150)
    print(f"{ph}: slope {slope(R):.3f} (95% {ci[0]:.3f} to {ci[1]:.3f})")
