"""Made-up game, answers worked out by hand. usage: venv/bin/python -I eng/test_engine.py"""
import json,gzip,tempfile,os,importlib.util,datetime as dt,numpy as np,pandas as pd
W="/home/user/work/nfl/eng/"
def load(n):
    s=importlib.util.spec_from_file_location(n,W+n+".py"); m=importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
B,A=load("build"),load("analyze"); K0=1_790_000_040; iso=lambda t:dt.datetime.fromtimestamp(t,dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
S1,S2,S3=K0+600,K0+1200,K0+1800      # snapshots 10, 20, 30 minutes after kickoff
SER=B.K.SER; YDS,REC,RUSH="player_reception_yds","player_receptions","player_rush_yds"
def o(n,side,pt,pr): return {"name":side,"description":n,"point":pt,"price":pr}
def mkt(key,lu,*os_): return {"key":key,"last_update":iso(lu),"outcomes":list(os_)}
def game(snaps,lines,commence=K0):
    """snaps {T:{book:[market..]}}, lines [(stat,player,n_plus,result,close,[candles])] -> quotes frame, through the real file reader"""
    f=tempfile.mktemp(suffix=".gz")
    with gzip.open(f,"wt") as h:
        for T,b in snaps.items(): h.write(json.dumps({"off":0,"snap":iso(T),"commence":iso(commence),"books":[{"key":k,"markets":v} for k,v in b.items()]})+"\n")
    Q,S=B.read_snaps(f); os.unlink(f); mk={};cand={}
    for i,(st,p,n,res,close,c) in enumerate(lines):
        t=f"{SER[st]}-X-{i}"; mk[t]={"event_ticker":f"{SER[st]}-X","floor_strike":n-.5,"yes_sub_title":f"{p}: {n}+","result":res,"close_time":iso(close)}; cand[t]=[[a,b_,k,None,0] for a,b_,k in c]
    d,st,miss=B.build(Q,S,mk,cand,dict(event_id="g1",suffix="X",week=1,day="2026-09-20")); return d,st
END=K0+4*3600; near=lambda a,b:abs(a-b)<1e-9; n=0
def ok(name,c):
    global n; assert c,"FAILED: "+name; n+=1; print("ok  ",name)
flat=lambda b,a:[(K0-600,b,a)]
def bets(d): return A.first(A.universe(d)).sort_values(["player","side"]).reset_index(drop=True)

# 1. first qualifying snapshot: before minute 10 is ignored, 8% at S1 is not enough, S2 is the bet even though S3 is better
sn={T:{"fanduel":[mkt(YDS,T-5,o("Al One","Over",49.5,p),o("Al One","Under",49.5,1.5))]} for T,p in((K0+599,3.0),(S1,2.16),(S2,2.24),(S3,2.6))}
b=bets(game(sn,[(YDS,"Al One",50,"yes",END,flat(.49,.51))])[0]); ok("first qualifying snapshot, one bet",len(b)==1 and b["T"][0]==S2 and near(b.edge[0],.12) and near(b.pl[0],1.24))
b=bets(game({S1:{"fanduel":[mkt(YDS,S1,o("Al One","Over",49.5,2.2))]}},[(YDS,"Al One",50,"no",END,flat(.49,.51))])[0]); ok("exactly 10 min after kickoff and exactly 10% counts",len(b)==1 and near(b.pl[0],-1))
# 2. biggest edge over books and lines at that snapshot; ties FanDuel, DraftKings, Fanatics
L2=[(YDS,"Al One",50,"yes",END,flat(.49,.51)),(YDS,"Al One",60,"no",END,flat(.39,.41))]
d,_=game({S1:{"fanatics":[mkt(YDS+"_alternate",S1,o("Al One","Over",59.5,3.0))],"draftkings":[mkt(YDS,S1,o("Al One","Over",49.5,2.3))],"fanduel":[mkt(YDS,S1,o("Al One","Over",49.5,2.25))]}},L2)
b=bets(d); ok("biggest edge wins (Fanatics alternate, +20%)",len(b)==1 and b.book[0]=="fanatics" and b.line[0]==59.5 and near(b.edge[0],.2) and near(b.pl[0],-1))
d,_=game({S1:{k:[mkt(YDS,S1,o("Al One","Over",49.5,2.3))] for k in("fanatics","draftkings","fanduel")}},L2); ok("tie goes to FanDuel",list(bets(d).book)==["fanduel"]); ok("then DraftKings",list(bets(d[d.book!="fanduel"]).book)==["draftkings"])
d,_=game({S1:{"draftkings":[mkt(YDS,S1,o("Al One","Over",49.5,2.4))],"fanduel":[mkt(YDS,S1,o("Al One","Over",59.5,3.0))]}},L2); ok("tie across two lines (0.5 x 2.4 = 0.4 x 3.0) goes to FanDuel",list(bets(d).book)==["fanduel"])
# 3. Under = 1 - mid, wins when Kalshi says no; Over and Under are separate bets; an alternate Over is never an Under
d,_=game({S1:{"fanduel":[mkt(YDS,S1,o("Al One","Over",49.5,1.5),o("Al One","Under",49.5,1.8))],"draftkings":[mkt(YDS+"_alternate",S1,o("Al One","Over",49.5,1.9))]}},[(YDS,"Al One",50,"no",END,flat(.34,.36))])
b=bets(d); ok("Under priced off 1 - mid and graded on no",len(b)==1 and b.side[0]=="Under" and near(b.fair[0],.65) and near(b.edge[0],.17) and near(b.pl[0],.8) and near(b.edge_worse[0],.64*1.8-1))
x=d[(d.book=="draftkings")]; ok("alternate Over stays an Over",list(x.side)==["Over"] and near(x.fair.iloc[0],.35) and near(x.pl.iloc[0],-1) and near(x.edge_worse.iloc[0],.34*1.9-1))
# 4. spread and 20-80% limits (both ends included)
def one(bid,ask,price=9.0,**k): return len(bets(game({S1:{"fanduel":[mkt(YDS,S1-k.get("age",0),o("Al One","Over",49.5,price))]}},[(YDS,"Al One",50,"yes",k.get("close",END),k.get("c",flat(bid,ask)))])[0]))
ok("spread 4c in, 5c out",one(.48,.52)==1 and one(.47,.52)==0 and one(.56,.60)==1 and one(.29,.33)==1); ok("mid 20 and 80 in, 19.5 and 80.5 out",one(.19,.21)==1 and one(.79,.81)==1 and one(.19,.20)==0 and one(.80,.81)==0)
ok("an empty side is no quote",one(None,.21)==0 and one(0.0,.03)==0 and one(.97,1.0)==0 and one(0.0,1.0)==0)
# 5. quote age
ok("60 s old in, 61 s out, 3 s after the snapshot in",one(.49,.51,age=60)==1 and one(.49,.51,age=61)==0 and one(.49,.51,age=-3)==1)
# 6. candles: no look-ahead, an empty book is carried forward as empty, nothing after close
c=lambda *z:list(z)
ok("candle ending 1 s after the snapshot is not used",one(0,0,2.2,c=c((S1-60,.40,.42),(S1+1,.60,.62)))==0); ok("candle ending exactly at the snapshot is used",one(0,0,2.2,c=c((S1-60,.40,.42),(S1,.60,.62)))==1)
ok("no candle before the snapshot = no quote",one(0,0,c=c((S1+1,.5,.52)))==0); ok("empty book after a good quote = no quote",one(0,0,c=c((S1-120,.5,.52),(S1-60,0.0,1.0)))==0); ok("market closed before the snapshot = no quote",one(.49,.51,close=S1-1)==0)
# 7. Kalshi at last update, 1 and 5 min later; 1/0 once closed; a wide book is left out
def look(c,res="yes",close=END,side="Over",lu=S1-50):
    d,_=game({S1:{"fanduel":[mkt(YDS,lu,o("Al One",side,49.5,2.0))]}},[(YDS,"Al One",50,res,close,c)]); return d.iloc[0]
C=[(S1-60,.40,.42),(S1-20,.50,.52),(S1+60,.60,.62),(S1+61,.90,.92),(S1+300,.70,.72),(S1+301,.10,.12)]
r=look(C); ok("mid at last update, +1 min, +5 min",near(r.fair_lu,.41) and near(r.fair,.51) and near(r.fair_1m,.61) and near(r.fair_5m,.71) and near(r.edge_5m,.42)); r=look(C,side="Under"); ok("same for Under",near(r.fair_lu,.59) and near(r.fair,.49) and near(r.fair_1m,.39) and near(r.fair_5m,.29))
r=look(C,close=S1+200); ok("closed by then: 1 for Over on yes",r.fair_5m==1 and near(r.fair_1m,.61)); ok("closed by then: Under on yes is 0, on no is 1",look(C,close=S1+200,side="Under").fair_5m==0 and look(C,"no",S1+200,"Under").fair_5m==1)
ok("wide or empty book later = left out, one-sided near 0 or 1 kept",np.isnan(look(C[:2]+[(S1+100,.3,.6)]).fair_5m) and np.isnan(look(C[:2]+[(S1+100,0.0,1.0)]).fair_5m) and near(look(C[:2]+[(S1+100,.98,1.0)]).fair_5m,.99))
ok("last update after the snapshot does not reach past the snapshot",near(look([(S1-60,.40,.42),(S1+1,.90,.92)],lu=S1+3).fair_lu,.41))
# 8. void
d,_=game({S1:{"fanduel":[mkt(YDS,S1,o("Al One","Over",49.5,2.5))]},S2:{"fanduel":[mkt(YDS,S2,o("Al One","Over",59.5,3.5))]}},[(YDS,"Al One",50,"scalar",END,flat(.49,.51)),(YDS,"Al One",60,"yes",END,flat(.39,.41))])
b=bets(d); R=A.row("x",b,A.Boot(["g1"])); ok("void: the bet is used up, no win, no loss, not replaced by a later one",len(b)==1 and b["T"][0]==S1 and np.isnan(b.pl[0]) and R["bets"]==0 and R["void"]==1 and R["units"]==0)
# 9. right market: same player and number in another stat, another player, unmatched line, two players with one name, Jr.
Lx=[(REC,"Al One",5,"yes",END,flat(.49,.51)),(YDS,"Al One",5,"no",END,flat(.79,.81)),(YDS,"Bo Two Jr.",5,"no",END,flat(.24,.26)),(RUSH,"Cy Three",5,"no",END,flat(.24,.26)),(RUSH,"Cy Three",5,"yes",END,flat(.74,.76))]
d,st=game({S1:{"fanduel":[mkt(REC,S1,o("Al One","Over",4.5,2.0)),mkt(YDS,S1,o("Al One","Over",4.5,2.0),o("Bo Two","Over",4.5,2.0),o("Al One","Over",5,2.0),o("Al One","Over",6.5,2.0)),mkt(RUSH,S1,o("Cy Three","Over",4.5,2.0))]}},Lx)
g=d.set_index(["stat","player"]).fair; ok("stat, player and exact line all have to match",len(d)==3 and near(g[(REC,"al one")],.5) and near(g[(YDS,"al one")],.8) and near(g[(YDS,"bo two")],.25)); ok("two Kalshi players with one name are left out",st["kalshi_two_players_one_name"]==1)
# 10. other books, next snapshot, Pinnacle
two=lambda k,T,a,b:[mkt(k,T,o("Al One","Over",49.5,a),o("Al One","Under",49.5,b))]
sn={S1:{"fanduel":two(YDS,S1,2.3,1.6),"draftkings":two(YDS,S1,1.9,1.9),"betmgm":two(YDS,S1-60,1.8,2.0),"betrivers":two(YDS,S1-61,1.2,4.0),"novig":two(YDS,S1,1.6,2.6),"pinnacle":two(YDS,S1,1.1,7.0),"espnbet":[mkt(YDS+"_alternate",S1,o("Al One","Over",49.5,1.2))]},
    S2:{"fanduel":[mkt(YDS+"_alternate",S2,o("Al One","Over",49.5,2.3))],"draftkings":two(YDS,S2,1.89,1.95)}}
d,_=game(sn,[(YDS,"Al One",50,"yes",END,flat(.49,.51))]); r=d[(d["T"]==S1)&(d.side=="Over")].set_index("book"); mg=(1/1.8)/(1/1.8+1/2.0); nv=(1/1.6)/(1/1.6+1/2.6)
ok("Pinnacle is never read","pinnacle" not in set(d.book)); ok("other books' no-vig: fresh, two-sided, not itself, median",r.cons_n["fanduel"]==2 and near(r.cons["fanduel"],(.5+mg)/2) and r.consx_n["fanduel"]==3 and near(r.consx["fanduel"],mg)); u=d[(d["T"]==S1)&(d.side=="Under")&(d.book=="fanduel")].iloc[0]; ok("and 1 - that for Under",near(u.cons,1-(.5+mg)/2))
dk=d[(d["T"]==S1)&(d.book=="draftkings")].set_index("side"); ok("still offered: same or better price, main or alternate; worse price or gone is not; last snapshot unknown",r.still["fanduel"]==1 and dk.still["Over"]==0 and dk.still["Under"]==1 and u.still==0 and d[d["T"]==S2].still.isna().all())
# 11. play in between: after (last update - 60 s), up to the snapshot, same player and stat, real change
b=pd.DataFrame(dict(event_id="g1",player="al one",stat=YDS,lu=[1000.],T=[1030.])); e=lambda t,p="al one",s=YDS,dl=7:pd.DataFrame(dict(event_id=["g1"],player=[p],stat=[s],t_utc=[float(t)],delta=[dl])); fl=lambda *a,**k:bool(A.flag_plays(b,e(*a,**k))[0])
ok("play in between window",[fl(t) for t in(940,941,1030,1031)]==[False,True,True,False] and not fl(1000,p="bo two") and not fl(1000,s=REC) and not fl(1000,dl=0) and fl(1000,s=YDS[7:]))
# 12. resampling whole games: 6 games, one bet each at 2.0, half win -> ROI 0, range symmetric; the control is one quote per unit
z=pd.DataFrame(dict(event_id=list("abcdef"),pl=[1,1,1,-1,-1,-1.])); lo,hi=A.Boot(list("abcdef")).roi(z); ok("range from whole games",lo<-50 and hi>50 and abs(lo+hi)<20)
z10=pd.concat([z]*10); ok("ten copies of a bet inside a game add no certainty",A.Boot(list("abcdef")).roi(z10)==(lo,hi)); ok("control takes one quote per game, player, stat, side",len(A.rand(d[d.bettable]))==2)
print(n,"checks passed")
