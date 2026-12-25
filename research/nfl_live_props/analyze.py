"""Apply the locked rule (BRIEF.md) and every pre-set secondary look to eng/quotes.parquet.
usage: venv/bin/python -I eng/analyze.py      -> eng/results.txt, eng/results.csv, eng/bets.csv (locked rule), eng/bets5.csv (5%+ look)"""
import os,json,sys,numpy as np,pandas as pd
W="/home/user/work/nfl/"; HERE=W+"eng/"
TH=0.10; EPS=1e-9; MAX_AGE=60; MAX_SPR=0.04; LO,HI=0.20,0.80; DRAWS=10000; SEED=7
RANK={"fanduel":0,"draftkings":1,"fanatics":2}; UNIT=["event_id","player","stat","side"]; BY=["T","_e","_b","_k","line"]
def universe(q):
    """quotes the rule may bet at any edge: 3 books, 10+ min after kickoff, 60 s old or newer, Kalshi two-sided within 4c, mid 20-80%"""
    return q[q.bettable&(q.mins>=10-EPS)&(q.age<=MAX_AGE)&q.yes_bid.notna()&q.yes_ask.notna()&(q.spread<=MAX_SPR+EPS)&(q.mid>=LO-EPS)&(q.mid<=HI+EPS)]
def first(q,col="edge",th=TH):
    """one bet per game, player, stat, side: first snapshot with a quote at or over the threshold, there the biggest edge; ties FanDuel, DraftKings, Fanatics, then main before alternate"""
    d=q[q[col]>=th-EPS]; d=d.assign(_e=-d[col].round(9),_b=d.book.map(RANK).astype(int),_k=(d.kind=="alt").astype(int))
    return d.sort_values(BY,kind="stable").drop_duplicates(UNIT).drop(columns=["_e","_b","_k"])
def rand(q,seed=1):
    """one random quote per game, player, stat, side"""
    d=q.sort_values(["event_id","T","book","kind","stat","player","line","side"],kind="stable"); return d.sample(frac=1,random_state=seed).drop_duplicates(UNIT)
class Boot:
    def __init__(s,games):
        s.g={g:i for i,g in enumerate(sorted(games))}; n=len(s.g); s.w=np.random.default_rng(SEED).multinomial(n,np.ones(n)/n,size=DRAWS) if n else None
    def roi(s,d):
        if d.event_id.nunique()<5: return np.nan,np.nan          # too few games for a range to mean anything
        a=np.zeros((len(s.g),2)); np.add.at(a,d.event_id.map(s.g).to_numpy(),np.c_[d.pl.to_numpy(),np.ones(len(d))])
        x=s.w@a; r=x[:,0]/np.where(x[:,1]>0,x[:,1],np.nan); return tuple(np.nanpercentile(r,[2.5,97.5])*100)
def row(name,b,boot):
    d=b[b.pl.notna()]; lo,hi=boot.roi(d); n=len(d); p=lambda v:100*v.mean() if v.notna().any() else np.nan
    return dict(look=name,bets=n,void=len(b)-n,games=d.event_id.nunique(),win=100*d.win.mean() if n else np.nan,price=d.price.mean() if n else np.nan,edge=p(d.edge),edge1m=p(d.edge_1m),edge5m=p(d.edge_5m),n5m=int(d.edge_5m.notna().sum()),
                ROI=100*d.pl.mean() if n else np.nan,lo=lo,hi=hi,units=d.pl.sum())
AL=json.load(open(W+"pbp/aliases.json")) if os.path.exists(W+"pbp/aliases.json") else {}
def same(p): return p.map(lambda x:AL.get(x,x))      # one spelling for players the play-by-play names differently
def flag_plays(b,ev):
    """True where that player's stat changed after (last_update - 60 s) and up to the snapshot"""
    t=ev.t_utc; t=t.astype(float) if pd.api.types.is_numeric_dtype(t) else (pd.to_datetime(t,utc=True)-pd.Timestamp(0,tz="UTC")).dt.total_seconds()
    e=ev.assign(t_utc=t,player=same(ev.player),stat=ev.stat.astype(str).map(lambda s:s if s.startswith("player_") else "player_"+s))[ev.delta!=0][["event_id","player","stat","t_utc"]]
    x=b.reset_index(drop=True); x["player"]=same(x.player); x["_i"]=x.index; m=x[["_i","event_id","player","stat","lu","T"]].merge(e,on=["event_id","player","stat"])
    hit=m[(m.t_utc>m.lu-60)&(m.t_utc<=m[["T","lu"]].max(axis=1))]._i.unique(); return np.isin(x.index,hit)
def looks(q,boot):
    U=universe(q); R=[]; add=lambda n,b:R.append(row(n,b,boot)); P=first(U)
    add("LOCKED RULE: edge 10%+",P); R.append("secondary looks"); F5=first(U,th=.05); add("edge 5%+",F5); add("control: 1 random quote, any edge",rand(U))
    for a,b in((-9,-.05),(-.05,0),(0,.03),(.03,.05),(.05,.10),(.10,.20),(.20,99)): add("random quote, edge "+(f"below {b:.0%}" if a==-9 else f"{a:.0%}+" if b==99 else f"{a:.0%} to {b:.0%}"),rand(U[(U.edge>=a-EPS)&(U.edge<b-EPS)]))
    R.append("the rule run only on ..."); E=U[U.edge>=TH-EPS]
    add("main lines",first(E[E.kind=="main"])); add("alternate lines",first(E[E.kind=="alt"]))
    for b in RANK: add(b,first(E[E.book==b]))
    for s in("player_pass_yds","player_rush_yds","player_reception_yds","player_receptions"): add(s[7:],first(E[E.stat==s]))
    for s in("Over","Under"): add(s,first(E[E.side==s]))
    m=E.mins; add("10-60 min after kickoff",first(E[m<65])); add("70-110 min",first(E[(m>=65)&(m<115)])); add("120+ min",first(E[m>=115]))
    add("weeks 1-8",first(E[E.week<=8])); add("weeks 9-16",first(E[E.week>=9]))
    add("10%+ vs Kalshi's worse side",first(U,"edge_worse")); add("2+ other books agree (no Novig)",first(E[(E.cons_n>=2)&(E.edge_cons>=.02-EPS)])); add("  same, counting Novig",first(E[(E.consx_n>=2)&(E.edge_consx>=.02-EPS)]))
    add("quote 15 s old or newer",first(E[E.age<=15])); add("also 10%+ at book's last update",first(E[E.edge_lu>=TH-EPS]))
    R.append("the rule's bets split by ..."); add("still offered 10 min later",P[P.still==1]); add("gone or worse 10 min later",P[P.still==0])
    return U,P,F5,R
def table(R):
    c=[("look",36,"s"),("bets",6,"d"),("void",5,"d"),("games",6,"d"),("win",6,".1f"),("price",6,".2f"),("edge",7,"+.1f"),("edge1m",7,"+.1f"),("edge5m",7,"+.1f"),("n5m",6,"d"),("ROI",7,"+.1f"),("range",17,"s"),("units",8,"+.1f")]
    L=["".join(f"{h:<{w}}" if h=="look" else f"{h:>{w}}" for h,w,_ in c)]
    for r in R:
        if isinstance(r,str): L.append("-- "+r); continue
        r=dict(r,range="-" if np.isnan(r["lo"]) else f"{r['lo']:+.1f} to {r['hi']:+.1f}")
        L.append("".join(f"{r[h]:<{w}}" if h=="look" else f"{('-' if isinstance(r[h],float) and np.isnan(r[h]) else format(r[h],f)):>{w}}" for h,w,f in c))
    return L
def main():
    q=pd.read_parquet(HERE+"quotes.parquet",filters=[("bettable","==",True),("age","<=",MAX_AGE)]); gj=json.load(open(HERE+"games.json")); games=q.event_id.unique(); boot=Boot(games)
    U,P,F5,R=looks(q,boot); N=len(games); d=P[P.pl.notna()]; day=d.groupby("day").pl.sum(); ng=sum(isinstance(r,dict) for r in R)
    L=["Live NFL player props vs Kalshi: locked rule and pre-set secondary looks"+("" if N>=gj["games_total"]*.97 else f"   *** PARTIAL DATA, {N} of {gj['games_total']} games: not a conclusion ***"),""]+table(R)
    pf=W+"pbp/events.parquet"
    if os.path.exists(pf):
        ev=pd.read_parquet(pf,columns=["event_id","player","stat","t_utc","delta"]); cov=set(ev.event_id); X=[]
        for n,b in(("edge 10%+",P),("edge 5%+",F5)):
            b=b[b.event_id.isin(cov)].reset_index(drop=True); f=flag_plays(b,ev)
            for t,y in(("all with play data",b),("no play in between",b[~f]),("dropped, stat moved",b[f])): X.append(row(f"{n}: {t}",y,boot))
        R+=["play in between (player's stat changed from 60 s before last_update to the snapshot)"]+X; L+=table(["play in between (player's stat changed from 60 s before last_update to the snapshot)"]+X)[1:]
        seen=set(zip(ev.event_id,same(ev.player))); L.append(f"   play-by-play covers {P.event_id.isin(cov).sum()} of {len(P)} bets; bets on a player with no stat at all in that game's play-by-play (name mismatch or a true zero): {sum(k not in seen for k in zip(P.event_id,same(P.player)))}")
        P["play_between"]=np.where(P.event_id.isin(cov),flag_plays(P,ev),None)
    else: L.append("-- play in between: skipped, pbp/events.parquet is not there yet")
    m=lambda c:f"{100*d[c].mean():+.1f}% ({d[c].notna().sum()} of {len(d)} bets)"
    L+=["","win, edge, ROI in %; edge = vs Kalshi's mid at the bet; edge1m / edge5m = same price vs Kalshi 1 and 5 min later (1/0 if the market closed by then, left out if Kalshi's spread was over 10c); n5m = bets with a 5-min number",
        f"range = 95%, {DRAWS:,} draws of whole games ('-' under 5 games). {ng} rows above besides play-in-between; every row but the first is a cut to read as a lead, not a finding.","",
        "Locked rule in detail",
        f"  games with data {N} of {gj['games_total']} (snapshot files {gj['snap_files']}, Kalshi files {gj['candle_files']}); games with a quote the rule may bet {U.event_id.nunique()}; games with a bet {P.event_id.nunique()}",
        f"  bets {len(d)} + {len(P)-len(d)} void, {len(d)/max(N,1):.1f} a game, units {d.pl.sum():+.1f}, ROI {100*d.pl.mean():+.1f}%",
        f"  average edge at the bet {m('edge')}, vs Kalshi 1 min later {m('edge_1m')}, 5 min later {m('edge_5m')}; still ahead of Kalshi 5 min later: {100*(d.edge_5m.dropna()>0).mean():.0f}%",
        f"  still offered at the next snapshot: {100*P.still.dropna().mean():.0f}% of {P.still.notna().sum()}",
        f"  winning days {(day>0).sum()} of {len(day)}; worst {day.min():+.1f} ({day.idxmin()}), best {day.max():+.1f} ({day.idxmax()})" if len(day) else "  no bets",
        "","Data checks (not looks)"]
    k=U.drop_duplicates(["ticker","T"]); k=k[k.res_over.notna()]; g=k.groupby(pd.cut(k.mid,[.19,.3,.4,.5,.6,.7,.81])); L.append("  Kalshi mid -> how often Over won: "+", ".join(f"{100*a:.0f}% -> {100*b:.0f}%" for a,b in zip(g.mid.mean(),g.res_over.mean()))+f" (n {len(k)})")
    nw=d.lu>(d["T"]-d.k_age); r=lambda x:f"{len(x)} bets, ROI {100*x.pl.mean():+.1f}%" if len(x) else "0 bets"
    L.append(f"  book quote newer than the Kalshi minute used: {r(d[nw])}; same age or older: {r(d[~nw])}"); L.append(f"  Kalshi minute over 5 min old: {r(d[d.k_age>300])}; median age {d.k_age.median():.0f} s")
    kf=W+"pbp/kick.parquet"
    if os.path.exists(kf):
        kk=pd.read_parquet(kf).set_index("event_id"); z=d[d.event_id.isin(kk.index)]; T=z["T"]; L.append(f"  bets before the real kickoff: {(T<z.event_id.map(kk.kickoff)).sum()}, after the final whistle: {(T>z.event_id.map(kk.final)).sum()} (of {len(z)})")
    L.append(f"  duplicate offers {gj['totals'].get('rows_duplicate_offer',0)}, two players one name {gj['totals'].get('rows_two_names',0)+gj['totals'].get('kalshi_two_players_one_name',0)}, Kalshi title/strike mismatches {gj['totals'].get('kalshi_title_vs_strike_bad',0)}; fresh quotes with the same line on Kalshi {100*gj['totals']['fresh_bettable_matched']/gj['totals']['fresh_bettable_rows']:.0f}%")
    t="\n".join(L); print(t); open(HERE+"results.txt","w").write(t+"\n"); pd.DataFrame([r for r in R if isinstance(r,dict)]).to_csv(HERE+"results.csv",index=False)
    o=["suffix","event_id","week","day","mins","T","book","kind","stat","player","line","side","price","lu","age","ticker","yes_bid","yes_ask","k_age","fair","edge","edge_worse","edge_lu","edge_1m","edge_5m","cons_n","edge_cons","consx_n","edge_consx","next_price","still","win","pl"]
    P[o+(["play_between"] if "play_between" in P else [])].sort_values(["T","suffix"]).to_csv(HERE+"bets.csv",index=False); F5[o].sort_values(["T","suffix"]).to_csv(HERE+"bets5.csv",index=False)
if __name__=="__main__": main()
