"""Is Kalshi's in-game mid a fair price for NFL player props? One process, no network, re-runnable: only new or changed games are re-read.
usage: /home/user/work/nfl/venv/bin/python -I /home/user/work/nfl/calib/run.py      -> calib/results.txt, calib/results.csv, calib/samples.parquet
Sample = one Kalshi market at 10, 20 ... 190 min after the real kickoff (rounded up to the minute), last one-minute quote at or before that moment.
bias = how often Over (yes) won minus the mid, in points. + means Over wins more often than the mid says. Ranges: 95%, whole games resampled."""
import os,json,gzip,glob,sys,importlib.util
import numpy as np, pandas as pd
W="/home/user/work/nfl/"; HERE=W+"calib/"; CA=HERE+"cache/"; os.makedirs(CA,exist_ok=True)
_s=importlib.util.spec_from_file_location("nflcommon",W+"kal/common.py"); K=importlib.util.module_from_spec(_s); _s.loader.exec_module(K)
VER=5; DRAWS=10000; SEED=11; MAXS=.04; EPS=1e-9; STATS={v:k for k,v in K.SER.items()}; BET=("fanduel","draftkings","fanatics")
ts=lambda s:K.P(s).timestamp()
AL={**json.load(open(W+"pbp/aliases.json")),"matt hibner":"matthew hibner","greg desrosiers":"gregory desrosiers","bam knight":"zonovan knight"}
same=lambda n:AL.get(n,n)
OFF=np.arange(-5,21)      # minutes around a big gain; 0 = first minute stamp at or after the end of the play
BIG={"player_reception_yds":20,"player_rush_yds":20,"player_pass_yds":25}

def book_quotes(eid,ix):
    """{ticker: sorted snapshot times at which a book quote qualified the line for kal/candles} - same test as kal/candles.py want()"""
    H={}; S=set()
    for l in gzip.open(W+f"snaps/{eid}.jsonl.gz","rt"):
        r=json.loads(l); T=ts(r["snap"])
        if T<ts(r["commence"])+600: continue
        S.add(T)
        for b in r["books"]:
            if b["key"] not in BET: continue
            for m in b["markets"]:
                if T-ts(m["last_update"])>60: continue
                for o in m["outcomes"]:
                    if o.get("point") is None: continue
                    p=1/o["price"]; p=p if o["name"]=="Over" else 1-p
                    if not .08<=p<=.95: continue
                    t=ix.get((m["key"].replace("_alternate",""),K.norm(o["description"]),float(o["point"])))
                    if t: H.setdefault(t,set()).add(T)
    return {t:np.array(sorted(v)) for t,v in H.items()},np.array(sorted(S))

def game(path,g,kick,ev,mk):
    C=[json.loads(l) for l in gzip.open(path,"rt")]; C=[x for x in C if x["c"] and x["t"] in mk]
    ix={}
    for t,m in mk.items():
        if m["floor_strike"] is not None: ix[(STATS[m["event_ticker"].split("-")[0]],K.player(m),float(m["floor_strike"]))]=t
    H,S=book_quotes(g["id"],ix); n=len(C); m0=min(x["c"][0][0] for x in C)//60; m1=max(x["c"][-1][0] for x in C)//60+1; N=int(m1-m0+1)
    m1k=int(np.ceil(kick.final/60)); N=max(N,m1k-int(m0)+30)
    B=np.full((n,N),np.nan); A=B.copy(); V=np.zeros((n,N)); last=np.full((n,N),-1)
    for i,x in enumerate(C):
        a=np.array([[np.nan if v is None else v for v in c] for c in x["c"]],float); j=(a[:,0]//60-m0).astype(int); assert (a[:,0]%60==0).all()
        B[i,j]=a[:,1]; A[i,j]=a[:,2]; V[i,j]=np.nan_to_num(a[:,4]); last[i,j]=j
    last=np.maximum.accumulate(last,axis=1); r=np.arange(n)[:,None]; L=np.where(last<0,0,last); B=np.where(last<0,np.nan,B[r,L]); A=np.where(last<0,np.nan,A[r,L])   # carry the last minute forward
    cv=np.cumsum(V,axis=1); close=np.array([ts(mk[x["t"]]["close_time"]) for x in C]); res=np.array([{"yes":1.,"no":0.}.get(mk[x["t"]]["result"],np.nan) for x in C]); minute=(np.arange(N)+m0)*60
    shut=minute[None,:]>=close[:,None]; b0=np.where(np.isnan(B),0,B); a0=np.where(np.isnan(A),1,A)
    MID=np.where(shut,res[:,None],np.where((last>=0)&(a0-b0<=.10+EPS),(a0+b0)/2,np.nan))      # for the speed part only: 1/0 once closed, spread up to 10c
    by={k:d for k,d in ev.groupby(["pk","stat"])}; R=[]; X=[]; Gn=[]; chk=[0,0,0]
    k0=int(np.ceil(kick.kickoff/60))*60
    for i,x in enumerate(C):
        t=x["t"]; m=mk[t]; st=STATS[m["event_ticker"].split("-")[0]]; pl=same(K.player(m)); line=float(m["floor_strike"]); q=H.get(t,np.array([])); d=by.get((pl,st))
        e_t=d.t_utc.to_numpy() if d is not None else np.array([]); e_e=np.where(np.isnan(d.t_end_utc),d.t_utc+6,d.t_end_utc) if d is not None else np.array([]); run=d.running.to_numpy() if d is not None else np.array([])
        fin=run[-1] if len(run) else 0; chk[0]+=1; chk[1]+=(fin>line)==(res[i]==1); chk[2]+=d is None and res[i]==1
        base=dict(suffix=g["suffix"],week=g["week"],ticker=t,player=pl,stat=st,line=line,res=res[i])
        for k in range(10,191,10):
            T=k0+k*60; j=T//60-m0
            if j<0 or j>=N or T>=kick.final or shut[i,j]: continue
            b,a=B[i,j],A[i,j]
            if not(b>0 and a<1): continue
            w=np.searchsorted(e_e,T,side="right"); jl=max(j-10,0); s_=S[S<=T]; ls=s_[-1] if len(s_) else -1
            R.append(dict(base,mins=k,T=T,bid=b,ask=a,mid=(a+b)/2,spread=a-b,k_age=(j-last[i,j]),vol10=cv[i,j]-cv[i,jl],run=run[w-1] if w else 0,
                          before=bool(len(q) and q[0]<=T),live=bool(ls>0 and T-ls<=660 and ls in q)))
        if d is None: continue
        # a play that takes the player over the line
        z=np.flatnonzero((run>line)&(np.r_[0,run[:-1]]<=line))
        if len(z):
            z=z[0]; p=int(e_t[z]//60-m0)
            if 0<=p<N and not shut[i,p] and last[i,p]>=0:
                h=np.flatnonzero((minute>=e_t[z])&(shut[i]|(b0[i]>=.95))); j1=int(np.ceil(e_e[z]/60)-m0)
                X.append(dict(base,t=e_t[z],pre_bid=b0[i,p],pre_mid=MID[i,p],lag=(minute[h[0]]-e_e[z])/60 if len(h) else np.nan,closed_first=bool(len(h) and shut[i,h[0]] and not b0[i,h[0]]>=.95),reversed=bool((run[z:]<=line).any()),
                              **{f"m{o}":MID[i,j1+o] if j1+o<N else np.nan for o in(0,1,2,3,5)},
                              **{f"v{o}":bool(j1+o<N and not shut[i,j1+o] and b0[i,j1+o]>0 and a0[i,j1+o]<1 and a0[i,j1+o]-b0[i,j1+o]<=MAXS+EPS and .2-EPS<=(a0[i,j1+o]+b0[i,j1+o])/2<=.8+EPS) for o in(0,1,2,3,5)}))
        # a big gain that leaves the player short of the line
        if st in BIG:
            dl=d.delta.to_numpy()
            for z in np.flatnonzero((dl>=BIG[st])&(run<=line)):
                p=int(e_t[z]//60-m0); j1=int(np.ceil(e_e[z]/60)-m0)
                if p-5<0 or j1+OFF[-1]>=N or shut[i,p]: continue
                Gn.append(dict(base,t=e_t[z],delta=dl[z],pre=MID[i,p],**{f"o{o}":MID[i,(p+1+o) if o<0 else (j1+o)] for o in OFF}))
    return pd.DataFrame(R),pd.DataFrame(X),pd.DataFrame(Gn),dict(markets=n,agree=int(chk[1]),yes_without_pbp=int(chk[2]),void=int(np.isnan(res).sum()),snaps=len(S))

def load():
    global KICK
    G={g["suffix"]:g for g in K.games().values()}; KK=pd.read_parquet(W+"pbp/kick.parquet").set_index("suffix"); KICK=KK.kickoff.to_dict(); M=None; EV=None; O=[[],[],[]]; info={}
    for f in sorted(glob.glob(W+"kal/candles/*.jsonl.gz")):
        s=os.path.basename(f)[:-9]; st=os.stat(f); c=CA+s; key=[VER,st.st_size,int(st.st_mtime)]
        if s not in G or s not in KK.index or not os.path.exists(W+f"snaps/{G[s]['id']}.jsonl.gz"): print("skipped",s); continue
        try: J=json.load(open(c+".json")); ok=J["key"]==key
        except Exception: ok=False
        if not ok:
            if M is None:
                M={}
                for t,m in K.markets().items(): M.setdefault(m["event_ticker"].split("-")[1],{})[t]=m
                EV=pd.read_parquet(W+"pbp/events.parquet",columns=["suffix","player","stat","t_utc","t_end_utc","delta","running"]); EV["pk"]=EV.player.map(same); EV=dict(list(EV.groupby("suffix")))
            a,b,d,nf=game(f,G[s],KK.loc[s],EV[s],M[s]); J=dict(key=key,info=nf)
            for n,x in zip("sxg",(a,b,d)): x.to_parquet(c+f".{n}.parquet")
            json.dump(J,open(c+".json","w"))
        info[s]=J["info"]
        for i,n in enumerate("sxg"): O[i].append(pd.read_parquet(c+f".{n}.parquet"))
    return [pd.concat([x for x in o if len(x)],ignore_index=True) for o in O]+[info,len(KK)]

class Boot:
    def __init__(s,games):
        s.g={g:i for i,g in enumerate(sorted(games))}; n=len(s.g); s.w=np.random.default_rng(SEED).multinomial(n,np.ones(n)/n,size=DRAWS).astype(float)
    def mean(s,d,v,w=None):
        """weighted mean of v with a 95% range and standard error from resampling whole games"""
        v=np.asarray(v,float); w=np.ones(len(v)) if w is None else np.asarray(w,float); ok=~np.isnan(v)
        if not ok.any(): return (np.nan,)*4
        v,w=v[ok],w[ok]; i=d.suffix.map(s.g).to_numpy()[ok]; m=(v*w).sum()/w.sum(); a=np.c_[np.bincount(i,v*w,len(s.g)),np.bincount(i,w,len(s.g))]
        if len(np.unique(i))<8: return m,np.nan,np.nan,np.nan
        x=s.w@a; r=x[:,0]/np.where(x[:,1]>0,x[:,1],np.nan); return m,*np.nanpercentile(r,[2.5,97.5]),np.nanstd(r)

    def diff(s,d1,d2):
        """bias of d1 minus bias of d2, same resampled games for both"""
        z=[]
        for d in(d1,d2):
            i=d.suffix.map(s.g).to_numpy(); x=s.w@np.c_[np.bincount(i,d.dev,len(s.g)),np.bincount(i,minlength=len(s.g))]; z.append(x[:,0]/np.where(x[:,1]>0,x[:,1],np.nan))
        return d1.dev.mean()-d2.dev.mean(),*np.nanpercentile(z[0]-z[1],[2.5,97.5])

def main():
    D,X,Gn,info,tot=load(); ng=len(info); bt=Boot(info); void=D.res.isna(); D=D[~void].copy(); wide=(D.spread>MAXS+EPS); D["dev"]=100*(D.res-D.mid)
    allq=D; D=D[~wide].copy(); D["ladder"]=D.suffix+"|"+D.player+"|"+D.stat; need=(D.line+.5-D.run)/(D.line+.5); D["short"]=np.where(need<=0,"over",np.where(need>.5,"lot","little"))
    D.to_parquet(HERE+"samples.parquet"); Lg=[]; CSV=[]; P=lambda *a:Lg.append(" ".join(map(str,a)))
    U=D[(D.mid>=.05-EPS)&(D.mid<=.95+EPS)]; R=D[(D.mid>=.20-EPS)&(D.mid<=.80+EPS)]
    head=f"{'cut':<46}{'samples':>8}{'markets':>8}{'players':>8}{'games':>6}{'mid':>7}{'won':>7}{'bias':>7}{'95% range':>16}"
    f=lambda m,lo,hi:f"{m:>+7.1f}"+(f"{f'{lo:+.1f} to {hi:+.1f}':>16}" if lo==lo else f"{'-':>16}")
    def line(n,d,w=None):
        if not len(d): P(f"{n:<46}{0:>8}"); return
        m,lo,hi,se=bt.mean(d,d.dev,w); w_=np.ones(len(d)) if w is None else w; mid=np.average(d.mid,weights=w_); won=np.average(d.res,weights=w_)
        P(f"{n:<46}{len(d):>8}{d.ticker.nunique():>8}{d.ladder.nunique():>8}{d.suffix.nunique():>6}{100*mid:>7.1f}{100*won:>7.1f}"+f(m,lo,hi)); CSV.append(dict(cut=n,samples=len(d),markets=d.ticker.nunique(),players=d.ladder.nunique(),games=d.suffix.nunique(),mid=mid,won=won,bias=m,lo=lo,hi=hi,se=se)); return m,lo,hi,se
    P("Is Kalshi's in-game mid a fair price for NFL player props?"+("" if ng>=.97*tot else f"   *** PARTIAL DATA, {ng} of {tot} games: not a conclusion ***")); P(__doc__.split("\n")[2]); P(__doc__.split("\n")[3]); P("")
    P(f"two-sided quotes {len(allq):,}; kept with spread 4c or less {len(D):,} ({len(D)/len(allq):.0%}); void results left out {int(void.sum())}")
    P("\nOVERALL"); P(head); line("mid 0.05-0.95",U); A=line("mid 0.20-0.80 (the rule's band)",R)
    line("  same, each player+stat once per time point",R,1/R.groupby(["ladder","mins"]).ticker.transform("size").to_numpy()); line("  same, each game counts once",R,1/R.groupby("suffix").ticker.transform("size").to_numpy())
    pv=(R.mid*(1-R.mid)).mean()*1e4
    if A and A[3]==A[3]: P(f"  effective sample: {len(R):,} samples carry about as much as {pv/A[3]**2:,.0f} independent bets ({R.ladder.nunique():,} player+stat ladders, {R.suffix.nunique()} games); standard error {A[3]:.1f} points")
    o=D.drop_duplicates("suffix").set_index("suffix").index; o=sorted(o,key=lambda s:-KICK[s]); new=set(o[:32])
    line("  the 32 newest games (where the hint came from)",R[R.suffix.isin(new)]); line("  all other games (fresh test of the hint)",R[~R.suffix.isin(new)])
    P("\nSELECTION: kal/candles holds a line only if a book quoted it at 8-95% at some point in-game, possibly LATER than the sample"); P(head)
    line("0.20-0.80, book had quoted it by then",R[R.before]); line("0.20-0.80, book first quoted it only later",R[~R.before]); line("0.20-0.80, in the last book snapshot (rule-like)",R[R.live])
    line("0.05-0.95, book had quoted it by then",U[U.before]); line("0.05-0.95, book first quoted it only later",U[~U.before])
    e=R[R.mins<=30]; line("0.20-0.80 at 10-30 min, quoted by then",e[e.before]); line("0.20-0.80 at 10-30 min, quoted only later",e[~e.before]); x=bt.diff(e[~e.before],e[e.before]); y=bt.diff(R[~R.before],R[R.before])
    P(f"  only-later minus by-then: {y[0]:+.1f} points ({y[1]:+.1f} to {y[2]:+.1f}); at 10-30 min {x[0]:+.1f} ({x[1]:+.1f} to {x[2]:+.1f})")
    P(f"  share of 0.20-0.80 samples that are in the data only because of a later quote: {100*(~R.before).mean():.0f}%; at 10-30 min {100*(~R[R.mins<=30].before).mean():.0f}%, at 100+ min {100*(~R[R.mins>=100].before).mean():.0f}%")
    P("  the cuts below use only lines a book had already quoted by the sample time (no look-ahead)")
    U,R=U[U.before],R[R.before]
    P("\nBY MID, 10-cent bands"); P(head)
    for a in np.arange(.05,.94,.1): b=a+.1; line(f"{a:.2f}-{b:.2f}",U[(U.mid>=a-EPS)&((U.mid<b-EPS)|(b>.94)&(U.mid<=b+EPS))])
    P("\nWITHIN 0.20-0.80"); P(head)
    for s in("player_pass_yds","player_rush_yds","player_reception_yds","player_receptions"): line(s[7:],R[R.stat==s])
    for n,a,b in(("10-60 min after kickoff",0,60),("70-110 min",70,110),("120+ min",120,999)): line(n,R[(R.mins>=a)&(R.mins<=b)])
    line("spread 1c or less",R[R.spread<=.01+EPS]); line("spread 1-2c",R[(R.spread>.01+EPS)&(R.spread<=.02+EPS)]); line("spread 2-4c",R[R.spread>.02+EPS])
    line("no volume in the last 10 min",R[R.vol10<=0]); line("some volume in the last 10 min",R[R.vol10>0])
    for a,b in((1,4),(5,8),(9,12),(13,18)): line(f"weeks {a}-{b}",R[(R.week>=a)&(R.week<=b)])
    line("weeks 1-8",R[R.week<=8]); line("weeks 9-16",R[R.week>=9])
    line("needs more than half the line still",R[R.short=="lot"]); line("needs half the line or less",R[R.short=="little"]); line("already over per play-by-play (mid lagging)",R[R.short=="over"])
    P("\nWHICH POINT BETWEEN BID AND ASK IS FAIR FOR YES? (0.20-0.80)")
    for n,d in(("all samples",D[(D.mid>=.20-EPS)&(D.mid<=.80+EPS)]),("quoted by then",R)):
        o=[bt.mean(d,100*(d.res-d[c])) for c in("bid","mid","ask")]; br=[bt.mean(d,1e4*((d.res-d[c])**2-(d.res-d.mid)**2)) for c in("bid","ask")]; sp=100*d.spread.mean()
        P(f"  {n}: won minus bid {o[0][0]:+.1f} ({o[0][1]:+.1f} to {o[0][2]:+.1f}), minus mid {o[1][0]:+.1f} ({o[1][1]:+.1f} to {o[1][2]:+.1f}), minus ask {o[2][0]:+.1f} ({o[2][1]:+.1f} to {o[2][2]:+.1f}); average spread {sp:.1f}c, so the break-even point is {.5+o[1][0]/sp:.1f} of the way from bid to ask ({.5+o[1][1]/sp:.1f} to {.5+o[1][2]/sp:.1f})")
        P(f"     squared error against the mid (+ is worse, x10,000): bid {br[0][0]:+.1f} ({br[0][1]:+.1f} to {br[0][2]:+.1f}), ask {br[1][0]:+.1f} ({br[1][1]:+.1f} to {br[1][2]:+.1f})")
    P("\nWHAT IT DOES TO A BET PRICED EXACTLY 10% ABOVE THE MID (0.20-0.80, flat stakes, if the book's price says nothing extra)")
    for n,d in(("all samples",D[(D.mid>=.20-EPS)&(D.mid<=.80+EPS)]),("quoted by then",R)):
        for s,v in(("Overs",d.res/d.mid),("Unders",(1-d.res)/(1-d.mid))):
            m,lo,hi,_=bt.mean(d,100*(1.1*v-1)); P(f"  {n}, {s:<7} true return {m:+.1f}% ({lo:+.1f}% to {hi:+.1f}%) instead of +10%")
    P("\nSPEED 1: a play takes the player over the line -> minutes from the end of the play until Kalshi's yes bid is 95c+ (one-minute stamps, so up to 1 min too long; stamp 0 = first stamp after the play)")
    X=X[X.res.notna()&(X.pre_bid<.95)]; rv=X.reversed|(X.res==0); P(f"  {len(X)} lines crossed in {X.suffix.nunique()} games with the bid under 95c before the play; {int(rv.sum())} dropped because the total fell back or the market paid no"); X=X[~rv]
    for n,d in(("all",X),("bid 80-94c before",X[X.pre_bid>=.8]),("bid 50-79c before",X[(X.pre_bid>=.5)&(X.pre_bid<.8)]),("bid under 50c before",X[X.pre_bid<.5])):
        if not len(d): continue
        q=d.lag.fillna(1e9); c=[bt.mean(d,100*(q<=k))[0] for k in(1,2,3,5,10)]; e=bt.mean(d,100*(q<=2)); P(f"  {n:<22} n {len(d):>5}: median {q.median():.1f}, 90% by {q.quantile(.9):.1f}, 95% by {q.quantile(.95):.1f}, 99% by {q.quantile(.99):.1f} min; within 1/2/3/5/10 min {'/'.join(f'{x:.0f}' for x in c)}% (2 min: {e[1]:.0f} to {e[2]:.0f}); line still looks like a normal 20-80c, 4c-spread quote at stamp 0/1/2/3/5: {'/'.join(f'{100*d[f'v{o}'].mean():.1f}' for o in(0,1,2,3,5))}%")
    P(f"  lag at or below 0 (Kalshi there before the play-by-play says the play ended): {100*(X.lag<=0).mean():.1f}%")
    P("\nSPEED 2: big gain (20+ yards rushing or receiving, 25+ passing) that leaves the player short; yards lines with the mid at 10-90c before; each play counts once")
    g=Gn[Gn.res.notna()&Gn.pre.between(.10-EPS,.90+EPS)].copy(); g["play"]=g.suffix+g.player+g.stat+g.t.astype(str); wt=1/g.groupby("play").ticker.transform("size").to_numpy()
    P(f"  {g.play.nunique()} plays, {len(g)} lines, {g.suffix.nunique()} games. +0 = the first minute stamp after the play ended (0-60 s later); before = the last stamp before the snap"); P(f"  {'minutes after':<16}{'move from before':>17}{'95% range':>16}   {'still to come by +20':>20}{'95% range':>16}   {'won minus mid':>14}{'95% range':>16}")
    for o in(-5,-3,-1,0,1,2,3,4,5,7,10,15,20):
        a=bt.mean(g,100*(g[f"o{o}"]-g.pre),wt); b=bt.mean(g,100*(g.o20-g[f"o{o}"]),wt); c=bt.mean(g,100*(g.res-g[f"o{o}"]),wt); P(f"  {('-' if o<0 else '+')+str(abs(o)):<16}{a[0]:>+17.1f}{f'{a[1]:+.1f} to {a[2]:+.1f}':>16}   {b[0]:>+20.1f}{f'{b[1]:+.1f} to {b[2]:+.1f}':>16}   {c[0]:>+14.1f}{f'{c[1]:+.1f} to {c[2]:+.1f}':>16}")
    s=lambda k:sum(i[k] for i in info.values()); P("\nDATA CHECKS")
    P(f"  markets with quotes {s('markets'):,}; play-by-play total agrees with Kalshi's result {100*s('agree')/s('markets'):.2f}% ({s('markets')-s('agree')} do not); paid yes but player has no plays (name mismatch) {s('yes_without_pbp')}; void {s('void')}")
    P(f"  age of the Kalshi minute used: median {D.k_age.median():.0f}, 95th percentile {D.k_age.quantile(.95):.0f} min; {len(CSV)} cuts of the bias above: about 1 in 20 would look off by chance")
    t="\n".join(Lg); print(t); open(HERE+"results.txt","w").write(t+"\n"); pd.DataFrame(CSV).to_csv(HERE+"results.csv",index=False)
if __name__=="__main__": main()
