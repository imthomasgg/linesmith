import sys,importlib.util,numpy as np,pandas as pd
W="/home/user/work/nfl/"; sys.path.insert(0,W+"kal")
s=importlib.util.spec_from_file_location("c",W+"cons/run.py"); c=importlib.util.module_from_spec(s); s.loader.exec_module(c)
q,f=c.build(); box,k=c.grades(); f["phase"]=np.where(f.off==-10,"pregame",np.where(f.mins>=10,"in-game","early")); f=f[f.phase=="in-game"]
f=c.attach(f,box,k); f,_=c.timing(f); f["won"]=np.where(f.side=="Over",f.over_won,1-f.over_won); f["pl"]=np.where(f.value==f.point,0.0,f.won*f.price-1)
G=c.K.games(); games=sorted(f.event.unique()); f["week"]=f.event.map(lambda e:G[e]["week"]); f["kick"]=f.event.map(lambda e:G[e]["commence_time"])
d=f[f.fA.notna()&~f.book.isin(c.SHARP)].copy(); d["edge"]=d.fA*d.price-1; fr=d[(d.age_fd<=60)&(d.age_dk<=60)]; st=d[~((d.age_fd<=60)&(d.age_dk<=60))]
newest=set(sorted(games,key=lambda e:G[e]["commence_time"])[-32:])
def ci(g):
    if len(g)<5: return ""
    lo,hi=c.ratio_ci(g.event,g.pl,np.ones(len(g)),games); return f"{100*lo:+.1f} to {100*hi:+.1f}"
def show(n,g): print(f"{n:62s} bets {len(g):5d} games {g.event.nunique():3d} win {100*g.won.mean():5.1f} price {g.price.mean():.2f} pred {100*g.edge.mean():+5.1f} ROI {100*g.pl.mean():+6.1f} ({ci(g)}) units {g.pl.sum():+.1f}")
G4=["event","player","stat","side"]
def one(d,th): return d[d.edge>=th].sort_values(["off","edge"],ascending=[True,False]).drop_duplicates(G4)
for th in(.10,.05):
    x=c.first(fr,th); show(f"{th:.0%} fresh FD+DK, once per book",x); y=one(fr,th); show("  once per player/stat/side (best book)",y)
    nn=one(fr[fr.book!="novig"],th); show("  same, no Novig",nn); show("  same, no Novig, no stat move/passed/over",one(fr[(fr.book!="novig")&~(fr.moved|fr.passed|fr.over_end)],th))
    show("  no Novig, the 32 games first looked at",nn[nn.event.isin(newest)]); show("  no Novig, the other 193 games",nn[~nn.event.isin(newest)])
    show("  no Novig, weeks 1-8",nn[nn.week<=8]); show("  no Novig, weeks 9-16",nn[nn.week>8]); show("  no Novig, Over",nn[nn.side=="Over"]); show("  no Novig, Under",nn[nn.side=="Under"])
    sb=nn[~nn.last_snap]; show("  no Novig, still offered 10 min later",sb[sb.nx_price>=sb.price-1e-9]); show("  no Novig, gone or worse",sb[~(sb.nx_price>=sb.price-1e-9)])
    for b,g in x.groupby("book"): show("   "+b,g)
    show("  STALE FD or DK (older than 60 s), no Novig",one(st[st.book!="novig"],th))
    t=nn.pl.sort_values(ascending=False); print("   five biggest wins",t.head(5).round(2).tolist(),"bets per game day",round(len(nn)/nn.kick.str[:10].nunique(),1))
fr2=fr[fr.book!="novig"]; print("edge buckets, fresh, no Novig, one random quote per key")
r=fr2.sample(frac=1,random_state=1)
for a,b in((-1,-.1),(-.1,-.05),(-.05,0),(0,.03),(.03,.05),(.05,.1),(.1,9)): show(f"   {a:+.2f} to {b:+.2f}",r[(r.edge>=a)&(r.edge<b)].drop_duplicates(G4))
