"""Skeptic checks on the locked live NFL props rule: were the bets really there, is the feed live, does Kalshi's late minute make the edge.
usage: venv/bin/python -I skeptic/run.py        -> prints and writes skeptic/results.txt, skeptic/groups.csv, skeptic/bets.csv.  Reads raw files only, one process,
one cache file per game (skeptic/cache), ~3 s a new game: 225 games take ~11 min the first time, and a stopped run picks up where it was. Uses eng/build.py's join and eng/analyze.py's rule read-only, so the bets are the engine's bets. Re-run any time.
Time words: T = snapshot; lu = book's last_update; K0 = Kalshi minute that ended ~36 s before T (the one the rule uses); K1 = the minute that ends ~24 s after T."""
import sys; sys.dont_write_bytecode=True
import os,json,gzip,hashlib,collections,importlib.util,time,inspect
import numpy as np, pandas as pd
W="/home/user/work/nfl/"; H=W+"skeptic/"; CA=H+"cache/"; os.makedirs(CA,exist_ok=True)
def load(n,p):
    s=importlib.util.spec_from_file_location(n,p); m=importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
B=load("eb",W+"eng/build.py"); A=load("ea",W+"eng/analyze.py"); K=B.K; B.SKIP=()
BET=B.BET; SHOW=("fanduel","draftkings","fanatics","novig","pinnacle"); BREAK=75; PATH=(-5,-3,-1,0,1,2,3,5,10); NONPLAY={"TIMEOUT","GAME_START","END_QUARTER","END_GAME","COMMENT"}
same=lambda p:A.AL.get(p,p)

# ---------- plays ----------
def plays():
    c=["game_id","play_id","order_sequence","qtr","play_type","play_type_nfl","posteam","fixed_drive","time_of_day","end_clock_time","passer_player_id","rusher_player_id","receiver_player_id","lateral_receiver_player_id","lateral_rusher_player_id"]
    p=pd.read_parquet(W+"pbp/raw/play_by_play_2026.parquet",columns=c); ep=lambda s:(pd.to_datetime(s,utc=True,format="ISO8601")-pd.Timestamp(0,tz="UTC")).dt.total_seconds()
    p["t"]=ep(p.time_of_day); p["te"]=ep(p.end_clock_time); p=p[p.t.notna()&~p.play_type_nfl.isin(NONPLAY)&p.posteam.notna()]
    p["te"]=np.where((p.te-p.t).between(0,30),p.te,p.t+6); return p.sort_values(["game_id","order_sequence"],kind="stable")
class Game:
    """play clock of one game, times in epoch seconds"""
    def __init__(s,p,kick):
        p=p.sort_values("t",kind="stable"); s.t=p.t.to_numpy(); s.te=np.maximum.accumulate(p.te.to_numpy()); s.team=p.posteam.to_numpy(); s.drive=p.fixed_drive.to_numpy(); s.kick=kick
        s.byteam={k:(d.t.to_numpy(),d.te.to_numpy()) for k,d in p.groupby("posteam")}; s.by={}
        for c in("passer_player_id","rusher_player_id","receiver_player_id","lateral_receiver_player_id","lateral_rusher_player_id"):
            for i,a,b in zip(p[c],p.t,p.te):
                if isinstance(i,str): s.by.setdefault(i,set()).add((a,b))
        s.by={k:tuple(np.array(x) for x in zip(*sorted(v))) for k,v in s.by.items()}
    def phase(s,x,team):
        k=s.kick
        if k.half_start<=x<k.half_end: return "halftime"
        i=np.searchsorted(s.t,x,side="right")-1
        if i<0 or i+1>=len(s.t): return "outside"
        inplay=x<=s.te[i]; gap=s.t[i+1]-s.te[i]; own=lambda j:s.team[j]==team
        if inplay: return "own play running" if own(i) else "other team's drive"
        if gap>=BREAK: return "break"
        if s.drive[i]==s.drive[i+1]: return "own drive" if own(i) else "other team's drive"
        return "change of ball"
    @staticmethod
    def since(z,x):      # seconds since the last play ended (0 while it runs) and until the next one starts
        if z is None: return np.inf,np.inf
        t,te=z; i=np.searchsorted(t,x,side="right")-1; a=max(0.,x-te[i]) if i>=0 else np.inf; b=t[i+1]-x if i+1<len(t) else np.inf; return a,b
    @staticmethod
    def overlap(z,a,b):  # any play touching [a,b]
        return z is not None and bool(((z[0]<=b)&(z[1]>=a)).any())
    def any(s): return s.t,s.te

# ---------- one game ----------
def game(eid,g,mk,G,who,ev):
    Q,S=B.read_snaps(W+f"snaps/{eid}.jsonl.gz"); cand={r["t"]:r["c"] for r in map(json.loads,gzip.open(W+f"kal/candles/{g['suffix']}.jsonl.gz","rt"))}
    meta=dict(event_id=eid,suffix=g["suffix"],week=int(g["week"]),day=str((K.P(g["commence_time"])-K.timedelta(hours=5)).date()))
    d,_,_=B.build([q for q in Q if q[2]!="pinnacle"],S,mk,cand,meta); C=collections.Counter()
    raw=pd.DataFrame(Q,columns=["T","commence","book","kind","stat","lu","name","side","line","price"]); nm={n:same(K.norm(n)) for n in raw.name.unique()}
    raw["player"]=raw.name.map(nm); raw["fresh"]=raw["T"]-raw.lu<=60; raw["ingame"]=raw["T"]-raw.commence>=600; raw=raw[raw.book.isin(SHOW)]
    team=lambda p:who.get((eid,p),(None,None))[0]; gid=lambda p:who.get((eid,p),(None,None))[1]
    st={k:(x.t_utc.to_numpy(),x.te.to_numpy(),x.running.to_numpy()) for k,x in ev.groupby(["player","stat"])}
    # -- is the feed live? the same player's price list in two snapshots 10 minutes apart, both stamped 60 s old or newer
    L={}; 
    for k,x in raw.groupby(["T","book","kind","stat","player"],sort=True): L[k]=(frozenset(zip(x.side,x.line,x.price)),x.lu.iloc[0],bool(x.fresh.iloc[0]),bool(x.ingame.iloc[0]))
    ts_=[a for a,_ in S]; prev=dict(zip(ts_[1:],ts_)); froz={}
    for k,(sig,lu,fr,ing) in L.items():
        T,bk,kd,s_,pl=k; o=L.get((prev.get(T),bk,kd,s_,pl))
        if not(fr and ing) or o is None or not o[2] or T-prev[T]>900: continue
        z=st.get((pl,s_)); moved=z is not None and bool(((z[1]>o[1])&(z[1]<=lu-30)).any()); q=G.byteam.get(team(pl)); np_=int(((q[1]>o[1])&(q[1]<=lu-30)).sum()) if q else 0
        e="his stat moved" if moved else "his team ran 3+ plays" if np_>=3 else "few or no plays"; un=sig==o[0]; C["frozen",bk,e,"n"]+=1; C["frozen",bk,e,"same"]+=un
        froz[k]=(un,e)
    # -- lines a player has already passed: how long does the book keep showing them, by its own clock (lu)
    for (bk,s_,pl),x in raw[raw.ingame&raw.fresh&(raw.side=="Over")].groupby(["book","stat","player"]):
        z=st.get((pl,s_))
        if z is None: continue
        seen=x.groupby("T").line.agg(set).to_dict(); lus=x.groupby("T").lu.max().to_dict(); T_=sorted(seen)
        for a,b in zip(T_,T_[1:]):
            for ln in seen[a]:
                w=np.flatnonzero(z[2]>ln)
                if len(w)==0 or z[2][-1]<=ln or (z[2][w[0]:]<=ln).any(): continue
                te=z[1][w[0]]
                if not a<te<lus[b]: continue
                lag=lus[b]-te; bn="0-15" if lag<=15 else "15-30" if lag<=30 else "30-60" if lag<=60 else "60-120" if lag<=120 else "120+"
                C["passed",bk,bn,"n"]+=1; C["passed",bk,bn,"still"]+=ln in seen[b]
    # -- do prices vanish while the ball is live? a price list shown (fresh) in the snapshots before and after: is it there now, by what is happening at T
    F={k for k,v in L.items() if v[2] and k[1] in BET}; keys=collections.defaultdict(set)
    for T,*r in F: keys[T].add(tuple(r))
    for a,b,c in zip(ts_,ts_[1:],ts_[2:]):
        if b-dict(S)[b]<600 or c-a>1500: continue
        for r in keys[a]&keys[c]:
            tm=team(r[3])
            if tm is None: continue
            ph=G.phase(b,tm); C["there",r[0],ph,"n"]+=1; C["there",r[0],ph,"yes"]+=r in keys[b]
    # -- does the book's stamp avoid running plays? share of stamps inside a play, against the same minute at random
    for T,bk,kd,s_,lu in raw[raw.ingame&raw.fresh&raw.book.isin(BET)][["T","book","kind","stat","lu"]].drop_duplicates().itertuples(index=False):
        i=np.searchsorted(G.t,lu,side="right")-1; C["stamp",bk,"n",""]+=1; C["stamp",bk,"in",""]+=i>=0 and lu<=G.te[i]
        r=np.arange(T-45,T,5.); j=np.searchsorted(G.t,r,side="right")-1; C["stamp",bk,"exp",""]+=float(((j>=0)&(r<=G.te[j])).mean())
    # -- odd price lists: Over price must not fall as the line rises (each list and main+alternate together); same line in both lists
    odd=set()
    for (T,bk,pl,s_),x in raw[raw.ingame&raw.fresh&(raw.side=="Over")&raw.book.isin(BET)].groupby(["T","book","player","stat"]):
        x=x.sort_values(["line","price"]); C["ladder",bk,"n",""]+=1; l=x.line.to_numpy(); p=x.price.to_numpy(); bad=set()
        for i in range(len(l)):
            if ((l<l[i])&(p>p[i]*1.0001)).any() or ((l>l[i])&(p<p[i]*0.9999)).any(): bad.add((l[i]))
        C["ladder",bk,"bad",""]+=bool(bad); odd|={(T,bk,s_,pl,v) for v in bad}; two=x.groupby("line").price.agg(["size","min","max"]); two=two[two["size"]>1]; C["both",bk,"n",""]+=len(two); C["both",bk,"differ",""]+=int((two["max"]>two["min"]*1.0001).sum())
    C["lines","half point","",""]+=int((raw.line%1==.5).sum()); C["lines","all","",""]+=len(raw)
    if d.empty: return d,C
    # -- features of every quote the rule may bet
    U=A.universe(d).reset_index(drop=True); tick=sorted(U.ticker.unique())
    if U.empty: return U,C
    kal=B.Kal(cand,tick,mk,S[-1][1]+B.WIN_END); tid=U.ticker.map(kal.id).to_numpy(); T=U["T"].to_numpy(float); ov=(U.side=="Over").to_numpy()
    b1,a1,_,cl1=kal.at(tid,T+60); U["K0"]=T-U.k_age; ok=~np.isnan(b1)&~np.isnan(a1)&(a1-b1<=A.MAX_SPR+1e-9); m=(a1+b1)/2; f=np.where(ov,m,1-m)
    U["fair_k1"]=np.where(ok,f,np.nan); U["edge_k1"]=U.fair_k1*U.price-1; U["k1_state"]=np.where(ok,"tight","wide, one-sided or closed")
    for h in PATH:
        b_,a_,_,_=kal.at(tid,T+60*h); m=np.where(a_-b_<=A.MAX_SPR+1e-9,(a_+b_)/2,np.nan); U[f"path{h}"]=np.where(ov,m,1-m)*U.price-1
    vol={t:(np.array([x[0] for x in cand[t]]),np.array([x[4] for x in cand[t]],float),[(x[1],x[2]) for x in cand[t]]) for t in tick}; v10=[];still_=[]
    for t,x in zip(U.ticker,T):
        e,v,qa=vol[t]; w=(e<=x)&(e>x-600); v10.append(v[w].sum()); i=np.searchsorted(e,x,side="right")-1; j=i
        while j>0 and qa[j-1]==qa[i]: j-=1
        still_.append(x-e[j])
    U["vol10"]=v10; U["k_same_for"]=still_
    pl=U.player.map(same); tm=[team(p) for p in pl]; U["team"]=tm; R=[]
    for p,t_,x,lu,k0,k in zip(pl,tm,T,U.lu,U.K0,zip(U["T"],U.book,U.kind,U.stat,pl)):
        me=G.by.get(gid(p)); tmz=G.byteam.get(t_); a,b=G.since(me,x); c,e=G.since(tmz,x); w0=min(lu,k0)-30; fz=froz.get(k,(None,None)); z=st.get((p,k[3])); 
        R.append((G.phase(x,t_) if t_ else None,a,b,c,e,G.overlap(tmz,w0,x),G.overlap(G.any(),w0,x),G.overlap(me,min(k0,lu)-15,x+24),G.overlap(tmz,k0-15,x+24),fz[0],fz[1],bool(me is None or not (me[0]>x).any()),z is not None and bool((z[1]>x).any())))
    U[["phase","since_his","to_his","since_team","to_team","team_play_near","any_play_near","his_play_k0_k1","team_play_k0_k1","list_same","list_ev","never_again","stat_again"]]=pd.DataFrame(R,index=U.index)
    U["odd_ladder"]=[(a,b,c,p,l) in odd for a,b,c,p,l in zip(U["T"],U.book,U.stat,pl,U.line)]&ov
    # best price of the other bettable books and sharpest look at whether this price stands alone
    o=d[d.bettable&(d.age<=60)].groupby(["T","stat","player","line","side","book"]).price.max().reset_index(); x=U.reset_index()[["index","T","stat","player","line","side","book"]].merge(o,on=["T","stat","player","line","side"],suffixes=("","_o")); x=x[x.book!=x.book_o]
    U["other_best"]=U.index.map(x.groupby("index").price.max()); return U,C

def main():
    t0=time.time(); ev=pd.read_parquet(W+"pbp/events.parquet"); ev["te"]=ev.t_end_utc.fillna(ev.t_utc+6); ev=ev[ev.stat.isin(K.SER)]; evg=dict(tuple(ev.assign(player=ev.player.map(same)).sort_values("t_utc",kind="stable").groupby("event_id")))
    box=pd.read_parquet(W+"pbp/box.parquet"); who={}; fin={}
    for e,p,t,i,s,f in zip(box.event_id,box.player.map(same),box.team,box.gsis_id,box.stat,box.final): fin[(e,p,s)]=f; who[(e,p)]=(t,i) if (e,p) not in who or i is not None else who[(e,p)]
    kick=pd.read_parquet(W+"pbp/kick.parquet").set_index("event_id"); P=dict(tuple(plays().groupby("game_id"))); E=K.games(); M=collections.defaultdict(dict)
    for t,m in K.markets().items(): M[m["event_ticker"].split("-")[1]][t]=m
    sig0=hashlib.md5((inspect.getsource(plays)+inspect.getsource(Game)+inspect.getsource(game)+str(PATH)+inspect.getsource(A.universe)).encode()+open(W+"eng/build.py","rb").read()+open(W+"pbp/events.parquet","rb").read()).hexdigest()[:10]; US=[]; C=collections.Counter(); names=[]; new=0
    for i,g in sorted(E.items(),key=lambda x:x[1]["commence_time"]):
        sp=W+f"snaps/{i}.jsonl.gz"; cp=W+f"kal/candles/{g['suffix']}.jsonl.gz"
        if not(os.path.exists(sp) and os.path.exists(cp) and i in kick.index): continue
        f=CA+f"{i}.pkl"; sig=f"{sig0}_{os.path.getmtime(sp):.0f}_{os.path.getmtime(cp):.0f}"; r=pd.read_pickle(f) if os.path.exists(f) else None      # own files only
        if r is None or r[0]!=sig:
            k=kick.loc[i]; r=(sig,*game(i,g,M[g["suffix"]],Game(P[k.game_id],k),who,evg.get(i,ev[:0]))); pd.to_pickle(r,f); new+=1
        if len(r[1]): US.append(r[1]); names.append(i)
        C.update(r[2])
    U=pd.concat(US,ignore_index=True); report(U,C,names,len(E),fin,ev); print(f"\n{len(names)} games ({new} new), {time.time()-t0:.0f} s")

def report(U,C,names,total,fin,ev):
    N=len(names); boot=A.Boot(names); F=A.first(U); F=F[F.pl.notna()].reset_index(drop=True); F["own_stat_moved"]=A.flag_plays(F,ev[["event_id","player","stat","t_utc","delta"]]); out=[]; rows=[]
    pr=lambda s="":out.append(s)
    pr(f"Skeptic checks, locked rule (10%+ over Kalshi)."+("" if N>=.97*total else f"   *** PARTIAL DATA: {N} of {total} games, not a conclusion ***")); pr()
    def grp(n,d):
        d=d[d.pl.notna()]; lo,hi=boot.roi(d) if len(d) else (np.nan,)*2; m=lambda c:100*d[c].mean() if len(d) and d[c].notna().any() else np.nan
        rows.append(dict(group=n,bets=len(d),games=d.event_id.nunique(),win=m("win"),kalshi_says=m("fair"),price=d.price.mean() if len(d) else np.nan,edge=m("edge"),edge_after=m("edge_k1"),edge_5m=m("edge_5m"),ROI=m("pl"),lo=lo,hi=hi,units=d.pl.sum()))
    head=lambda s:rows.append(s)
    clean=F[~F.own_stat_moved]; dead=F.phase.isin(["halftime","break","other team's drive"])
    grp("Locked rule, as is",F); grp("Locked rule, no play in between (verdict)",clean)
    head("1. what is happening on the field at the snapshot")
    for p,n in(("own play running","a play by his team is running"),("own drive","his team's drive, between plays"),("change of ball","ball changing hands, short gap"),("other team's drive","other team has the ball"),("break",f"break of {BREAK}+ s between plays"),("halftime","halftime")): grp("  "+n,F[F.phase==p])
    grp("  DEAD TIME (last three)",F[dead]); grp("  LIVE (first three)",F[~dead]); grp("  dead time, no play in between",F[dead&~F.own_stat_moved])
    grp("  his team ran a play near the quotes",F[F.team_play_near]); grp("  his team ran none (both prices settled)",F[~F.team_play_near]); grp("  nobody ran a play",F[~F.any_play_near])
    grp("  rule run only on dead-time quotes",A.first(U[U.phase.isin(["halftime","break","other team's drive"])])); grp("  rule run only on settled quotes",A.first(U[~U.team_play_near]))
    head("2. is the book's price live"); un=F.list_same==True
    grp("  price list identical 10 min ago",F[un]); grp("    and his team ran 3+ plays since",F[un&(F.list_ev!="few or no plays")]); grp("  price list changed",F[F.list_same==False]); grp("  no fresh list 10 min ago",F[F.list_same.isna()])
    head("3. against the Kalshi minute that ends 24 s AFTER the snapshot"); s=F.edge_k1>=.10-1e-9
    grp("  still 10%+",F[s]); grp("    no play in between",F[s&~F.own_stat_moved]); grp("    dead time",F[s&dead]); grp("  0% to 10%",F[~s&(F.edge_k1>=0)]); grp("  below 0%",F[F.edge_k1<0]); grp("  Kalshi wide, one-sided or closed by then",F[F.edge_k1.isna()])
    both=U[(U.edge_k1>=.10-1e-9)]; grp("  rule needing 10%+ in both minutes",A.first(both)); grp("    in dead time",A.first(both[both.phase.isin(["halftime","break","other team's drive"])])); grp("  rule on the later minute only",A.first(U,"edge_k1"))
    grp("  book stamp newer than Kalshi minute",F[F.lu>F.K0]); grp("  book stamp same age or older",F[F.lu<=F.K0])
    head("4. alternate Over prices"); al=(F.kind=="alt")&(F.side=="Over"); alone=F.price>1.25*F.other_best
    grp("  alternate Overs",F[al]); grp("    out of order with the book's other lines",F[al&F.odd_ladder]); grp("    in order",F[al&~F.odd_ladder]); grp("    25%+ above the next best of the 3 books",F[al&alone]); grp("    within 25% of another book",F[al&F.other_best.notna()&~alone]); grp("    no other of the 3 books has the line",F[al&F.other_best.isna()])
    head("5. other"); grp("  Kalshi line had no trade in 10 min",F[F.vol10==0]); grp("  Kalshi line traded",F[F.vol10>0]); grp("  Kalshi quote unchanged 3+ min",F[F.k_same_for>=180]); grp("  Kalshi quote changed since",F[F.k_same_for<180])
    grp("  Overs, 10%+",F[F.side=="Over"]); grp("  Unders, 10%+",F[F.side=="Under"]); c=A.rand(U); grp("  control: random Over, any edge",c[c.side=="Over"]); grp("  control: random Under, any edge",c[c.side=="Under"])
    one=F.sort_values(["T","edge"],ascending=[True,False],kind="stable").drop_duplicates(["event_id","player"]); grp("  one bet per player and game",one)
    # ---- table
    pr(f"{'group':<46}{'bets':>6}{'games':>6}{'win%':>7}{'Kalshi%':>8}{'price':>7}{'edge':>7}{'+24s':>7}{'+5min':>7}{'ROI%':>8}{'95% range':>18}{'units':>8}")
    nn=lambda v,f:"-" if v is None or (isinstance(v,float) and np.isnan(v)) else format(v,f)
    for r in rows:
        if isinstance(r,str): pr("-- "+r); continue
        rg="-" if np.isnan(r["lo"]) else f"{r['lo']:+.1f} to {r['hi']:+.1f}"
        pr(f"{r['group']:<46}{r['bets']:>6}{r['games']:>6}{nn(r['win'],'.1f'):>7}{nn(r['kalshi_says'],'.1f'):>8}{nn(r['price'],'.2f'):>7}{nn(r['edge'],'+.1f'):>7}{nn(r['edge_after'],'+.1f'):>7}{nn(r['edge_5m'],'+.1f'):>7}{nn(r['ROI'],'+.1f'):>8}{rg:>18}{r['units']:>+8.1f}")
    pr(f"Kalshi% = Kalshi's chance at the bet; edge = vs that; +24s, +5min = same price vs Kalshi's later minutes. Range: whole games resampled 10,000 times. {sum(isinstance(r,dict) for r in rows)} groups: all but the first two are leads, not findings.")
    # ---- counts
    n=len(F); q=lambda m:f"{int(m.sum())} ({100*m.mean():.0f}%)"; pr(); pr(f"TIMELINE of the {n} bets (player's team known for {F.team.notna().sum()})")
    for lab,a,b in(("a play involving HIM (pass, run, target)","since_his","to_his"),("any play by HIS TEAM","since_team","to_team")): pr(f"  {lab}: ended 0-60 s before {q(F[a]<=60)}, 0-90 s before {q(F[a]<=90)}; next one starts within 60 s {q(F[b]<=60)}, within 90 s {q(F[b]<=90)}; either within 60 s {q((F[a]<=60)|(F[b]<=60))}, within 90 s {q((F[a]<=90)|(F[b]<=90))}")
    pr(f"  between the Kalshi minute used and the next one: his team ran a play {q(F.team_play_k0_k1)}, he was in one {q(F.his_play_k0_k1)}"); pr(f"  seconds, median: Kalshi minute {(F['T']-F.K0).median():.0f} before the snapshot, book stamp {F.age.median():.0f} before; book stamp newer than Kalshi's on {q(F.lu>F.K0)}")
    pr("  phase of the bets vs all quotes the rule may bet: "+", ".join(f"{p} {100*(F.phase==p).mean():.0f}%/{100*(U.phase==p).mean():.0f}%" for p in F.phase.value_counts().index))
    pr("  10%+ quotes per 100 quotes, by phase: "+", ".join(f"{p} {100*(g.edge>=.1).mean():.1f}" for p,g in U.groupby("phase"))); v=F[F.edge_k1.notna()]
    pr(f"  Kalshi's move from the used minute to the next: average edge {100*v.edge.mean():+.1f}% -> {100*v.edge_k1.mean():+.1f}% ({len(v)} bets with a tight price then); all quotes {100*U.edge[U.edge_k1.notna()].mean():+.1f}% -> {100*U.edge_k1.mean():+.1f}%")
    for t_,m in(("his team ran a play between",v.team_play_k0_k1.astype(bool)),("it did not",~v.team_play_k0_k1.astype(bool))): pr(f"    {t_}: {int(m.sum())} bets, edge {100*v.edge[m].mean():+.1f}% -> {100*v.edge_k1[m].mean():+.1f}%, still 10%+ {100*(v.edge_k1[m]>=.1).mean():.0f}%")
    c_=[f"path{h}" for h in PATH]; z=F[F[c_].notna().all(axis=1)]; pr("  the same price against Kalshi's other minutes (0 = the one used, +1 = ends 24 s after the snapshot): "+", ".join(f"{h:+d} min {100*F[c].mean():+.1f}%" for h,c in zip(PATH,c_)))
    pr(f"    only the {len(z)} bets with a tight Kalshi price in all of them: "+", ".join(f"{h:+d} {100*z[c].mean():+.1f}%" for h,c in zip(PATH,c_)))
    pr(f"  book stamp later than the snapshot itself: {q(F.lu>F['T'])}, at most {max(0,(F.lu-F['T']).max()):.0f} s")
    pr(); pr("FEED: price list exactly the same 10 minutes later although stamped fresh both times (share same / lists)")
    for b in SHOW: pr(f"  {b:<11}"+"; ".join(f"{e} {100*C['frozen',b,e,'same']/max(1,C['frozen',b,e,'n']):.1f}% of {C['frozen',b,e,'n']}" for e in("his stat moved","his team ran 3+ plays","few or no plays")))
    pr("FEED: lines the player had already passed, still shown by the book's own stamp (share / cases), by seconds since the play ended")
    for b in SHOW: pr(f"  {b:<11}"+"; ".join(f"{e} s {100*C['passed',b,e,'still']/max(1,C['passed',b,e,'n']):.0f}% of {C['passed',b,e,'n']}" for e in("0-15","15-30","30-60","60-120","120+")))
    pr("FEED: price list there 10 min before and 10 min after: is it there (fresh) now?")
    for b in BET: pr(f"  {b:<11}"+"; ".join(f"{e} {100*C['there',b,e,'yes']/max(1,C['there',b,e,'n']):.0f}% of {C['there',b,e,'n']}" for e in("own play running","own drive","change of ball","other team's drive","break","halftime")))
    pr("FEED: book stamps that fall inside a running play vs what random times would give: "+"; ".join(f"{b} {100*C['stamp',b,'in','']/C['stamp',b,'n','']:.1f}% vs {100*C['stamp',b,'exp','']/C['stamp',b,'n','']:.1f}%" for b in BET))
    pr("LISTS: Over prices out of order: "+"; ".join(f"{b} {C['ladder',b,'bad','']} of {C['ladder',b,'n','']}" for b in BET)+". Same line in main and alternate: "+"; ".join(f"{b} {C['both',b,'differ','']} of {C['both',b,'n','']} differ in price" for b in BET)+f". Lines on a half point {100*C['lines','half point','','']/C['lines','all','','']:.2f}%")
    g=[(fin.get((e,same(p),s)),l,r,t) for e,p,s,l,r,t in zip(F.event_id,F.player,F.stat,F.line,F.res_over,F.ticker)]; kn=[x for x in g if x[0] is not None]; bad=[x for x in kn if (x[0]>x[1])!=bool(x[2])]
    pr(f"GRADING: Kalshi result vs official box score: {len(bad)} of {len(kn)} bets disagree, {n-len(kn)} without a box line"+(f" {[(x[3],x[0]) for x in bad[:6]]}" if bad else ""))
    u=U.drop_duplicates(["ticker","T"]); u=u[u.res_over.notna()].assign(gap=lambda x:x.res_over-x.mid); a=u.groupby("event_id").gap.agg(["sum","size"]).reindex(sorted(names)).fillna(0).to_numpy(); w=boot.w@a; r=100*w[:,0]/w[:,1]
    pr(f"KALSHI AS THE TRUTH: Overs won {100*u.gap.mean():+.1f} points more often than Kalshi's price, 95% {np.percentile(r,2.5):+.1f} to {np.percentile(r,97.5):+.1f} ({len(u)} line-snapshots)")
    lo,hi=boot.roi(F); pr(f"HOW MUCH THIS CAN SHOW: the locked rule's range is +-{(hi-lo)/2:.0f} points at {N} games, about +-{(hi-lo)/2*(N/total)**.5:.0f} at {total}")
    for nm_,fl,cf in(("eng",W+"eng/bets.csv",None),("ind",W+"ind/bets.csv","threshold")):
        if not os.path.exists(fl): continue
        y=pd.read_csv(fl); y=y[y[cf]==.1] if cf else y; y=y[y.event_id.isin(F.event_id)]; me=F[F.event_id.isin(y.event_id)]; kk=lambda d:set(zip(d.ticker,d.side,d.book,d["price" if "price" in d else "decimal_price"].round(4))); pr(f"SAME BETS as {nm_}/bets.csv on {y.event_id.nunique()} shared games: {len(kk(y)&kk(me))} of {len(me)} here, {len(y)} there")
    x=lambda d:f"{100*d[d.side=='Over'].never_again.mean():.0f}%"; pr(f"INJURY / BENCHED: Over bets where he was never in another play: 10%+ bets {x(F)}, random quotes {x(c)}")
    t="\n".join(out); print(t); open(H+"results.txt","w").write(t+"\n"); pd.DataFrame([r for r in rows if isinstance(r,dict)]).to_csv(H+"groups.csv",index=False)
    F["dead_time"]=dead; F.drop(columns=["bettable","commence"],errors="ignore").sort_values(["T","suffix"]).to_csv(H+"bets.csv",index=False)
if __name__=="__main__": main()
