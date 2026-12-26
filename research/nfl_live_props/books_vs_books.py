"""Which books are accurate and which are slow on in-game NFL player props? Odds snapshots + final results only (no Kalshi fair price).
Run:  /home/user/work/nfl/venv/bin/python -I /home/user/work/nfl/cons/run.py      (re-run any time; finished games are cached in cons/cache)
Writes cons/results.txt, cons/accuracy.csv, cons/bets.csv, cons/bet_list.parquet.

Everything below was fixed before any profit number was looked at:
  in-game  = snapshot 10+ minutes after the kickoff time given in that snapshot; pregame = the off=-10 snapshot.
  no-vig   = proportional on a two-sided main line. Novig is a ladder: every two-sided line counts, its "main" line is the one nearest 50/50.
  FD/DK    = mean of FanDuel's and DraftKings' no-vig probability, both on exactly that line in that snapshot ("both", primary).
             "either" = one of the two is enough (what the NBA script did), secondary.
  rule A   = another book's price (main or alternate) x fair(FD/DK) - 1 >= threshold, that book's quote 60 s old or newer. Never Pinnacle.
  rule B   = FanDuel / DraftKings / Fanatics price x mean no-vig of 3+ OTHER two-sided books on the line - 1 >= threshold. Never Pinnacle.
             B = without Novig, B+N = Novig may be one of the 3+.
  one bet per game, player, stat, side, book: first snapshot that qualifies, biggest edge at that snapshot (ties: lower point first). Flat 1 unit.
  range    = whole games resampled 10,000 times, 95%.   control = random eligible quote per game/player/stat/side/book at any edge
             (computed exactly: the mean over all eligible quotes of the group, so it does not depend on a seed)."""
import sys,os,json,gzip,glob,hashlib
sys.path.insert(0,"/home/user/work/nfl/kal")
import numpy as np, pandas as pd
import common as K
W="/home/user/work/nfl/"; O=W+"cons/"; C=O+"cache/"; os.makedirs(C,exist_ok=True)
VER="v4"; DRAWS=10000; NICE={"player_pass_yds":"pass_yds","player_rush_yds":"rush_yds","player_reception_yds":"rec_yds","player_receptions":"receptions"}
SHARP=["fanduel","draftkings"]; BET_B=["fanduel","draftkings","fanatics"]; J=["snap_i","stat","player","point"]
ALIAS=json.load(open(W+"pbp/aliases.json")) if os.path.exists(W+"pbp/aliases.json") else {}
def name(x): n=K.norm(x); return ALIAS.get(n,n)
OUT=[]
def say(*a): s=" ".join(str(x) for x in a); OUT.append(s); print(s,flush=True)

# ---------- one game: raw snapshots -> (quotes, offers) ----------
def load(ev):
    rows=[]; seen=set()
    for l in gzip.open(W+f"snaps/{ev}.jsonl.gz","rt"):
        d=json.loads(l)
        if not d.get("snap") or d["snap"] in seen: continue
        seen.add(d["snap"]); T=K.P(d["snap"]).timestamp(); mins=(T-K.P(d["commence"]).timestamp())/60
        for b in d.get("books") or []:
            for m in b["markets"]:
                alt=m["key"].endswith("_alternate"); st=NICE.get(m["key"].replace("_alternate",""))
                if st is None: continue
                age=T-K.P(m["last_update"]).timestamp()
                for o in m["outcomes"]:
                    if o.get("point") is None or not o.get("price") or o["price"]<=1: continue
                    rows.append((d["off"],round(mins,2),T,b["key"],st,alt,name(o["description"]),float(o["point"]),o["name"],float(o["price"]),age))
    return pd.DataFrame(rows,columns=["off","mins","ts","book","stat","alt","player","point","side","price","age"])
def game(ev):
    r=load(ev)
    if r.empty: return None,None
    offs=sorted(r.off.unique()); r["snap_i"]=r.off.map({o:i for i,o in enumerate(offs)})
    q=r[~r.alt].pivot_table(index=J+["off","mins","ts","book","age"],columns="side",values="price",aggfunc="max").reset_index()
    for s in("Over","Under"):
        if s not in q: q[s]=np.nan
    q=q[q.Over.notna()&q.Under.notna()].copy(); iv=1/q.Over+1/q.Under; q["p"]=1/q.Over/iv; q["hold"]=1-1/iv
    q["d50"]=(q.p-.5).abs(); q["nlines"]=q.groupby(["snap_i","book","stat","player"]).point.transform("size")
    q["main"]=q.sort_values(["d50","point"]).groupby(["snap_i","book","stat","player"]).cumcount().sort_index()==0
    for b,c in(("fanduel","fd"),("draftkings","dk")):
        x=q[q.book==b][J+["p","age"]].rename(columns={"p":"p_"+c,"age":"age_"+c}); q=q.merge(x,on=J,how="left")
    # the same book's main line one snapshot earlier, and before kickoff
    M=q[q.main][["snap_i","off","mins","book","stat","player","point","Over","Under"]]
    pv=M.assign(snap_i=M.snap_i+1).rename(columns={"point":"pv_point","Over":"pv_o","Under":"pv_u","off":"pv_off","mins":"pv_mins"}); q=q.merge(pv,on=["snap_i","book","stat","player"],how="left")
    p0=M[M.off==-10][["book","stat","player","point","Over","Under"]].rename(columns={"point":"p0_point","Over":"p0_o","Under":"p0_u"}); q=q.merge(p0,on=["book","stat","player"],how="left")
    ml=M[M.book.isin(SHARP)].pivot_table(index=["snap_i","stat","player"],columns="book",values="point").reset_index().rename(columns={"fanduel":"l_fd","draftkings":"l_dk"})
    for c in("l_fd","l_dk"):
        if c not in ml: ml[c]=np.nan
    q=q.merge(ml[["snap_i","stat","player","l_fd","l_dk"]],on=["snap_i","stat","player"],how="left")
    # offers: best price per book, line, side over main and alternate markets, with the fair prices attached
    r=r[r.book!="pinnacle"].sort_values(["price","alt"],ascending=[False,True]).drop_duplicates(J+["book","side"])
    x=q[q.book!="pinnacle"]; two=x[x.book!="novig"]
    s1=two.groupby(J).p.agg(["sum","size"]).rename(columns={"sum":"s","size":"n"}).reset_index()
    nv=x[x.book=="novig"][J+["p"]].rename(columns={"p":"p_nv"}); own=x[J+["book","p"]].rename(columns={"p":"own"})
    fd=q[q.book=="fanduel"][J+["p","age"]].rename(columns={"p":"p_fd","age":"age_fd"}); dk=q[q.book=="draftkings"][J+["p","age"]].rename(columns={"p":"p_dk","age":"age_dk"})
    f=r.merge(s1,on=J,how="inner").merge(nv,on=J,how="left").merge(own,on=J+["book"],how="left").merge(fd,on=J,how="left").merge(dk,on=J,how="left")
    has=f.own.notna()&(f.book!="novig"); f["n_oth"]=f.n-has; f["s_oth"]=f.s-np.where(has,f.own.fillna(0),0)
    f["fB"]=np.where(f.n_oth>=3,f.s_oth/f.n_oth.clip(lower=1),np.nan)
    nn=f.n_oth+f.p_nv.notna(); f["fBN"]=np.where(nn>=3,(f.s_oth+f.p_nv.fillna(0))/nn.clip(lower=1),np.nan)
    f["fA"]=(f.p_fd+f.p_dk)/2; f["fAe"]=f[["p_fd","p_dk"]].mean(axis=1)
    f=f[(f.age<=60)&(f.mins>=10)|((f.off==-10)&(f.age<=60))]
    f=f[(~f.book.isin(SHARP)&f.fAe.notna())|(f.book.isin(BET_B)&(f.fB.notna()|f.fBN.notna()))].copy()
    nx=r[J+["book","side","price"]].rename(columns={"price":"nx_price"}); nx["snap_i"]-=1; f=f.merge(nx,on=J+["book","side"],how="left")
    f["last_snap"]=f.snap_i==len(offs)-1
    for c in("fA","fAe","fB","fBN"): f[c]=np.where(f.side=="Over",f[c],1-f[c])
    keep=["off","mins","ts","book","stat","alt","player","point","side","price","age","age_fd","age_dk","fA","fAe","fB","fBN","n_oth","nx_price","last_snap"]
    q=q.drop(columns=["d50"]); q["event"]=ev; f=f[keep]; f.insert(0,"event",ev)
    return q,f
def build():
    Q,F=[],[]
    for fn in sorted(glob.glob(W+"snaps/*.jsonl.gz")):
        ev=os.path.basename(fn)[:-9]; st=os.stat(fn); tag=hashlib.md5(f"{VER}|{st.st_size}|{int(st.st_mtime)}|{sorted(ALIAS.items())}".encode()).hexdigest()[:10]
        a,b=C+f"{ev}.{tag}.q.parquet",C+f"{ev}.{tag}.f.parquet"
        if not(os.path.exists(a) and os.path.exists(b)):
            try: q,f=game(ev)
            except (EOFError,OSError,json.JSONDecodeError) as e: say("skipped unreadable file",ev,type(e).__name__); continue
            if q is None: say("no odds in",ev); continue
            for old in glob.glob(C+ev+".*"): os.remove(old)
            q.to_parquet(a); f.to_parquet(b)
        Q.append(pd.read_parquet(a)); F.append(pd.read_parquet(b))
    return pd.concat(Q,ignore_index=True),pd.concat(F,ignore_index=True)

# ---------- grading ----------
SYN={"pass_yds":["passyds","passingyards","passyards","passingyds"],"rush_yds":["rushyds","rushingyards","rushyards","rushingyds"],"rec_yds":["recyds","receptionyds","receivingyards","receivingyds","recyards","receptionyards"],"receptions":["receptions","rec","recs"]}
def statname(s):
    x=str(s).lower().replace("player_","").replace("_","").replace(" ","")
    return next((k for k,v in SYN.items() if x in v),None)
NOBOX="--no-box" in sys.argv; TAG="_kalshi_only" if NOBOX else ""   # --no-box: test of the fallback, writes separate files
def grades():
    box=None; b=W+"pbp/box.parquet"
    if os.path.exists(b) and not NOBOX:
        x=pd.read_parquet(b); x=x.rename(columns={"event_id":"event","final":"value"}); x["stat"]=x.stat.map(statname); x=x[x.stat.notna()&x.value.notna()].copy(); x["player"]=x.player.map(name)
        dup=x.duplicated(["event","player","stat"],keep=False)
        if dup.any():
            z=x[dup&(x.value!=0)]; say(f"box.parquet: {dup.sum()} rows share event+player+stat (two players with one name); kept the larger value. Non-zero ones:",sorted(set(z.player)))
            x=x.sort_values("value").drop_duplicates(["event","player","stat"],keep="last")
        box=x[["event","player","stat","value"]]
    ev=K.games(); back={g["suffix"]:i for i,g in ev.items()}; ser={v:NICE[k] for k,v in K.SER.items()}; rows=[]
    for t,m in K.markets().items():
        a,s=m["event_ticker"].split("-",1)
        if a in ser and s in back and m.get("floor_strike") is not None: rows.append((back[s],ALIAS.get(K.player(m),K.player(m)),ser[a],float(m["floor_strike"]),m.get("result")))
    k=pd.DataFrame(rows,columns=["event","player","stat","point","kres"]).drop_duplicates(["event","player","stat","point"]); return box,k
def attach(d,box,k):
    d=d.merge(k,on=["event","player","stat","point"],how="left"); d["value"]=np.nan
    if box is not None:
        d=d.drop(columns="value").merge(box,on=["event","player","stat"],how="left"); pl=set(zip(box.event,box.player))
        z=d.value.isna()&pd.Series([t in pl for t in zip(d.event,d.player)],index=d.index); d["zero_fill"]=z; d.loc[z,"value"]=0.0   # he played but has no row for the stat
    ov=pd.Series(np.where(d.value.isna()|(d.value==d.point),np.nan,(d.value>d.point).astype(float)),index=d.index); ko=d.kres.map({"yes":1.0,"no":0.0})
    d["by"]=np.where(d.value.notna(),"box",np.where(ko.notna(),"kalshi","none")); d["over_won"]=np.where(d.value.notna(),ov,ko); d["ko"]=ko
    return d

def timing(f):
    """stat changed between the book's last update and the snapshot / line already passed when the book last updated / game over at the snapshot"""
    f["moved"]=f["passed"]=f["over_end"]=False
    if not(os.path.exists(W+"pbp/events.parquet") and os.path.exists(W+"pbp/kick.parquet")): return f,False
    e=pd.read_parquet(W+"pbp/events.parquet"); e["stat"]=e.stat.map(statname); e["player"]=e.player.map(name); e=e.sort_values("t_utc",kind="stable"); end=pd.read_parquet(W+"pbp/kick.parquet").set_index("event_id").final
    E={k:(d.t_utc.to_numpy(),d.running.to_numpy(float)) for k,d in e.groupby(["event_id","player","stat"])}
    mv=np.zeros(len(f),bool); ps=np.zeros(len(f),bool); no=(np.array([]),np.array([]))
    for i,(ev,pl,st,ts,age,pt) in enumerate(zip(f.event,f.player,f.stat,f.ts,f.age,f.point)):
        t,rn=E.get((ev,pl,st),no); a=np.searchsorted(t,ts-max(age,0),"right"); b=np.searchsorted(t,ts,"right"); mv[i]=b>a; ps[i]=a>0 and rn[a-1]>pt
    f["moved"]=mv; f["passed"]=ps; f["over_end"]=f.ts>=f.event.map(end).fillna(np.inf); return f,True

def played(q):
    """main quotes with a main quote 10 min earlier: did the player's total change after that one and at least 60 s before this snapshot?"""
    q["played"]=np.nan
    if not os.path.exists(W+"pbp/events.parquet"): return q
    e=pd.read_parquet(W+"pbp/events.parquet"); e["stat"]=e.stat.map(statname); e["player"]=e.player.map(name); E={k:np.sort(d.t_utc.to_numpy()) for k,d in e.groupby(["event_id","player","stat"])}; no=np.array([])
    i=q.index[q.main&q.pv_mins.notna()]; z=q.loc[i]; t0=z.ts-60*(z.mins-z.pv_mins)
    q.loc[i,"played"]=[float(np.searchsorted(t,b-60,"right")>np.searchsorted(t,a,"right")) for t,a,b in ((E.get(k,no),a,b) for k,a,b in zip(zip(z.event,z.player,z.stat),t0,z.ts))]; return q

# ---------- statistics ----------
RNG=np.random.default_rng(7); WT={}
def weights(n):
    if n not in WT: WT[n]=RNG.multinomial(n,np.full(n,1/n),DRAWS).astype(np.float32)
    return WT[n]
def ratio_ci(ev,num,den,games):
    g=pd.DataFrame({"e":ev,"a":num,"b":den}).groupby("e")[["a","b"]].sum().reindex(games,fill_value=0).to_numpy(float)
    w=weights(len(games)); b=w@g[:,1]; r=np.where(b>0,(w@g[:,0])/np.where(b>0,b,1),np.nan); return np.nanpercentile(r,[2.5,97.5])

def accuracy(q,games):
    rows=[]
    for ph in("in-game","pregame"):
        d=q[q.phase==ph]; ph_games=games
        for b in sorted(d.book.unique()):
            x=d[d.book==b]; m=x[x.main]; r=dict(phase=ph,book=b,main_lines=len(m),games=m.event.nunique(),per_snap=round(len(m)/max(1,m.groupby(["event","off"]).ngroups),1),
                hold=100*m.hold.mean(),hold_med=100*m.hold.median(),fresh60=100*(m.age<=60).mean(),age_med=m.age.median(),on_fd_or_dk_line=100*m[["p_fd","p_dk"]].notna().any(axis=1).mean() if b not in SHARP else np.nan)
            c=m[m.pv_point.notna()&(m.off-m.pv_off<=10)&((m.pv_mins>=10) if ph=="in-game" else False)]
            if len(c): r.update(chg_line=100*(c.point!=c.pv_point).mean(),chg_any=100*((c.point!=c.pv_point)|(c.Over!=c.pv_o)|(c.Under!=c.pv_u)).mean(),chg_n=len(c))
            c=c[c.played==1]
            if len(c)>=20: v=((c.point==c.pv_point)&(c.Over==c.pv_o)&(c.Under==c.pv_u)); r.update(stuck=100*v.mean(),stuck_fresh=100*v[c.age<=60].mean(),stuck_n=len(c))
            c=m[m.p0_point.notna()]
            if ph=="in-game" and len(c): r["same_as_pregame"]=100*((c.point==c.p0_point)&(c.Over==c.p0_o)&(c.Under==c.p0_u)).mean()
            g=x[x.over_won.notna()]
            for nm,ref,sel in(("both",(g.p_fd+g.p_dk)/2,None),("fresh",(g.p_fd+g.p_dk)/2,(g.age<=60)),("either",g[["p_fd","p_dk"]].mean(axis=1),None),("other",g.p_dk if b=="fanduel" else g.p_fd if b=="draftkings" else pd.Series(np.nan,index=g.index),None)):
                if nm=="either" and b in SHARP: continue
                ok=ref.notna() if sel is None else ref.notna()&sel; h=g[ok]
                if len(h)<20: continue
                e1=(h.p-h.over_won)**2; e2=(ref[ok]-h.over_won)**2; lo,hi=ratio_ci(h.event,e1-e2,np.ones(len(h)),ph_games)
                r.update({f"n_{nm}":len(h),f"brier_{nm}":e1.mean(),f"ref_{nm}":e2.mean(),f"diff_{nm}":(e1-e2).mean(),f"lo_{nm}":lo,f"hi_{nm}":hi})
            # line error: works on every main line, also when the lines differ (needs the box score)
            h=m[m.value.notna()&m.l_fd.notna()&m.l_dk.notna()] if b not in SHARP else m[m.value.notna()&m.l_fd.notna()&m.l_dk.notna()]
            for nm,s in(("yds",h.stat!="receptions"),("rec",h.stat=="receptions")):
                z=h[s]
                if len(z)<20: continue
                e=(z.value-z.point).abs()-(z.value-(z.l_fd+z.l_dk)/2).abs(); lo,hi=ratio_ci(z.event,e,np.ones(len(z)),ph_games); r.update({f"mae_{nm}":e.mean(),f"mae_{nm}_lo":lo,f"mae_{nm}_hi":hi,f"mae_{nm}_n":len(z)})
            rows.append(r)
    return pd.DataFrame(rows)

G5=["event","player","stat","side","book"]
def summarize(name,d,games):
    g=d[d.pl.notna()]; n=len(d)
    r=dict(rule=name,bets=len(g),ungraded=n-len(g),games=g.event.nunique())
    if len(g):
        lo,hi=ratio_ci(g.event,g.pl,np.ones(len(g)),games); r.update(win=100*g.won.mean(),price=g.price.mean(),pred=100*g.edge.mean(),roi=100*g.pl.mean(),lo=100*lo,hi=100*hi,units=g.pl.sum(),by_box=100*(g.by=="box").mean(),
            moved=100*(g.moved|g.passed|g.over_end).mean() if "moved" in g else np.nan,
            still=100*(g.nx_price[~g.last_snap]>=g.price[~g.last_snap]-1e-9).mean())
    return r
def first(d,th): return d[d.edge>=th].sort_values(["off","edge","point"],ascending=[True,False,True]).drop_duplicates(G5)
def control(name,d,games):
    g=d[d.pl.notna()].groupby(G5+["by"],as_index=False).agg(pl=("pl","mean"),won=("won","mean"),price=("price","mean"),edge=("edge","mean")); g["nx_price"]=np.nan; g["last_snap"]=True
    return summarize(name,g,games)
def bets(f,games):
    rows=[]; keep=[]
    for ph in("in-game","pregame"):
        for rule,fair,bk in(("A FD+DK both","fA",None),("A FD or DK","fAe",None),("B 3+ others","fB",BET_B),("B+N Novig may count","fBN",BET_B)):
            d=f[(f.phase==ph)&f[fair].notna()&(f.book.isin(bk) if bk else ~f.book.isin(SHARP))].copy(); d["edge"]=d[fair]*d.price-1; T=f"{ph} | {rule}"
            if d.empty: continue
            rows.append(control(f"{T} | control, any edge | all books",d,games))
            for b in sorted(d.book.unique()): rows.append(control(f"{T} | control, any edge | {b}",d[d.book==b],games))
            for th in(.10,.05):
                x=first(d,th); 
                if len(x): keep.append(x.assign(rule=rule,phase=ph,th=th))
                rows.append(summarize(f"{T} | {int(th*100)}%+ | all books",x,games))
                for b in sorted(d.book.unique()): rows.append(summarize(f"{T} | {int(th*100)}%+ | {b}",x[x.book==b],games))
                if ph=="in-game" and rule in("A FD+DK both","B 3+ others"):    # secondary cuts, listed in BRIEF.md; no others were tried
                    if rule[0]=="A": rows.append(summarize(f"{T} | {int(th*100)}%+ | all books, FD and DK quotes also <=60 s",first(d[(d.age_fd<=60)&(d.age_dk<=60)],th),games))
                    rows.append(summarize(f"{T} | {int(th*100)}%+ | all books, quote <=15 s",first(d[d.age<=15],th),games)); rows.append(summarize(f"{T} | {int(th*100)}%+ | all books, main lines only",first(d[~d.alt],th),games))
                    rows.append(summarize(f"{T} | {int(th*100)}%+ | all books, clean (moved = no)",first(d[~(d.moved|d.passed|d.over_end)],th),games))
                    for s in("Over","Under"): rows.append(summarize(f"{T} | {int(th*100)}%+ | all books, {s}",x[x.side==s],games))
    return pd.DataFrame(rows),(pd.concat(keep,ignore_index=True) if keep else pd.DataFrame())

def main():
    q,f=build(); box,k=grades()
    for d in(q,f): d["phase"]=np.where(d.off==-10,"pregame",np.where(d.mins>=10,"in-game","early"))
    q=q[q.phase!="early"]; f=f[f.phase!="early"]; q=attach(q,box,k); f=attach(f,box,k); f,tm=timing(f); q=played(q)
    f["won"]=np.where(f.side=="Over",f.over_won,1-f.over_won); push=f.value.notna()&(f.value==f.point); f["pl"]=np.where(push,0.0,f.won*f.price-1)
    games=sorted(q.event.unique()); allg=K.games(); n=len(games); wk=sorted({allg[g].get("week") for g in games if g in allg},key=lambda x:(x is None,x))
    say(f"GAMES: {n} of {len(allg)} (weeks {wk}).","PARTIAL - NOT A CONCLUSION." if n<.95*len(allg) else "Full set."); say("box.parquet:","used" if box is not None else "NOT THERE YET, graded on Kalshi results only (only lines Kalshi listed)")
    pre=q[q.phase=="pregame"].groupby("event").mins.first(); say(f"pregame snapshot is {-pre.median():.0f} min before kickoff (median; {-pre.max():.0f} to {-pre.min():.0f})")
    for nm,d in(("two-sided main quotes",q[q.main]),("bet-able offers (60 s or newer, with a fair price)",f)):
        s=d.by.value_counts(normalize=True)*100; say(f"grading, {nm}: {len(d):,} rows: box {s.get('box',0):.1f}%, Kalshi {s.get('kalshi',0):.1f}%, not graded {s.get('none',0):.1f}%; Kalshi listed the exact line for {100*d.kres.notna().mean():.1f}%")
    if tm: z=f[f.phase=="in-game"]; say(f"in-game offers: his stat changed since the book's last update {100*z.moved.mean():.1f}%, line already passed {100*z.passed.mean():.1f}%, game already over {100*z.over_end.mean():.2f}%")
    if box is not None:
        u=q.drop_duplicates(["event","player","stat","point"]); b=u[u.value.notna()&u.ko.notna()]; say(f"box vs Kalshi on the same line: {len(b):,} lines, agree {100*((b.value>b.point)==(b.ko==1)).mean():.2f}%"); bad=b[(b.value>b.point)!=(b.ko==1)]
        if len(bad): say("  disagree:",bad[["event","player","stat","point","value","kres"]].head(15).to_string(index=False))
        say(f"player in the box but no row for that stat, counted as 0: {int(u.zero_fill.sum())} lines"); say(f"box says he played, Kalshi voided: {int((u.kres.eq('scalar')&u.value.notna()).sum())} lines")
        m=u[u.value.isna()]; say("names not in the box:",m.groupby("player").size().sort_values(ascending=False).head(25).to_dict())
    pd.set_option("display.width",260,"display.max_columns",60,"display.max_rows",500,"display.max_colwidth",95)
    A=accuracy(q,games); A.to_csv(O+f"accuracy{TAG}.csv",index=False); fm=lambda c,d:A[c].map(lambda v:"" if pd.isna(v) else f"{v:.{d}f}") if c in A else ""
    rng=lambda s,d:[("" if pd.isna(a) else f"{a:+.{d}f} ({l:+.{d}f} to {h:+.{d}f})") for a,l,h in zip(A.get(s[0],pd.Series(np.nan,A.index)),A.get(s[1],pd.Series(np.nan,A.index)),A.get(s[2],pd.Series(np.nan,A.index)))]
    t=pd.DataFrame({"phase":A.phase,"book":A.book,"main lines":A.main_lines,"lines/snap":A.per_snap,"hold%":fm("hold",1),"hold med":fm("hold_med",1),"<=60s %":fm("fresh60",0),"age med s":fm("age_med",0),"line changed %":fm("chg_line",0),"line/price changed %":fm("chg_any",0),"same as pregame %":fm("same_as_pregame",0),"stuck %":fm("stuck",1),"stuck, <=60s %":fm("stuck_fresh",1),"stuck n":fm("stuck_n",0),"FD/DK on that line %":fm("on_fd_or_dk_line",0)})
    say("\n1a. QUOTES (main line per player; changed = vs the snapshot 10 min earlier, both in-game; stuck = he gained in that stat between the two snapshots, 60+ s before the second, and line and prices are still exactly the same)"); say(t.to_string(index=False))
    t=pd.DataFrame({"phase":A.phase,"book":A.book})
    for nm in("both","fresh","either"): t[f"n {nm}"]=fm(f"n_{nm}",0); t[f"Brier {nm}"]=fm(f"brier_{nm}",4); t[f"diff {nm}"]=rng((f"diff_{nm}",f"lo_{nm}",f"hi_{nm}"),4)
    say("\n1b. ACCURACY: Brier of the book minus Brier of the FD/DK average, same line, same snapshot. Minus = better than FD/DK. both = FD and DK both on the line; fresh = and the book's quote <=60 s; either = one is enough"); say(t.to_string(index=False))
    t=A[A.book.isin(SHARP)]; say("   FanDuel vs DraftKings on the same line:"); [say(f"   {r.phase} {r.book} minus the other: {r.diff_other:+.4f} ({r.lo_other:+.4f} to {r.hi_other:+.4f}), n {int(r.n_other)}") for r in t.itertuples() if "n_other" in A and pd.notna(r.n_other)]
    if "mae_yds" in A: say("\n1c. LINE ERROR (extra): how far the book's main line was from the final total, minus the same for the FD/DK average line. Every main line, also where lines differ. Plus = worse"); say(pd.DataFrame({"phase":A.phase,"book":A.book,"yards n":fm("mae_yds_n",0),"yards":rng(("mae_yds","mae_yds_lo","mae_yds_hi"),2),"receptions n":fm("mae_rec_n",0),"receptions":rng(("mae_rec","mae_rec_lo","mae_rec_hi"),3)}).to_string(index=False))
    B,L=bets(f,games); B.to_csv(O+f"bets{TAG}.csv",index=False); L.to_parquet(O+f"bet_list{TAG}.parquet")
    say("\n2. BETS (pred = return the fair price promised, still = same line at same or better price 10 min later, moved = % where his stat changed since the book's last update, or the line was passed, or the game was over, by_box = % graded on the box score)"); B["rule"]=B.rule.str.ljust(B.rule.str.len().max()); say(B.round(1).to_string(index=False,na_rep="")); say(f"rows in this table (cuts looked at): {len(B)}")
    open(O+f"results{TAG}.txt","w").write("\n".join(OUT)+"\n")
if __name__=="__main__": main()
