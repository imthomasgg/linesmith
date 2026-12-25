# Builds pbp/events.parquet, kick.parquet, box.parquet from nflverse files. Re-runnable: venv/bin/python -I build.py
import pandas as pd, numpy as np, importlib.util, json
W="/home/user/work/nfl/"; O=W+"pbp/"; R=O+"raw/"
sp=importlib.util.spec_from_file_location("common",W+"kal/common.py"); K=importlib.util.module_from_spec(sp); sp.loader.exec_module(K)
STATS=["player_pass_yds","player_rush_yds","player_reception_yds","player_receptions"]
NV={**{c:c for c in K.CODE.values()},"JAC":"JAX","LAR":"LA"}
def epoch(s): return (pd.to_datetime(s,utc=True,format="ISO8601")-pd.Timestamp(0,tz="UTC")).dt.total_seconds()
p=pd.read_parquet(R+"play_by_play_2026.parquet")
st=pd.read_csv(R+"stats_player_week_2026.csv",low_memory=False)
G=K.games(); gm={}
sched=p.drop_duplicates("game_id").set_index("game_id")
for i,e in G.items():
    d=str((K.P(e["commence_time"])-K.timedelta(hours=5)).date())
    h=sched[(sched.home_team==NV[K.CODE[e["home_team"]]])&(sched.away_team==NV[K.CODE[e["away_team"]]])&((pd.to_datetime(sched.game_date)-pd.Timestamp(d)).abs().dt.days<=1)]
    if len(h)!=1: print("NO MATCH",i,e["suffix"],len(h)); continue
    gm[h.index[0]]=(i,e["suffix"],K.P(e["commence_time"]).timestamp())
    if h.game_date.iloc[0]!=d: print("date differs",e["suffix"],h.game_date.iloc[0],d)
print("games matched",len(gm),"of",len(G))
p=p[p.game_id.isin(gm)].copy()
p["t"]=epoch(p.time_of_day); p["te"]=epoch(p.end_clock_time)
p=p.sort_values(["game_id","order_sequence"],kind="stable").reset_index(drop=True)
p["src"]=np.where(p.t.notna(),"exact","estimated")
miss=p.t.isna(); p["t"]=p.groupby("game_id").t.transform(lambda s:s.interpolate(limit_direction="both"))
p["t"]=p.groupby("game_id").t.cummax()  # five stamps run back by <1 s
bad=~(p.te-p.t).between(0,30); p.loc[bad,"te"]=np.nan
# full names
names=st.dropna(subset=["player_id"]).drop_duplicates("player_id",keep="last").set_index("player_id").player_display_name.to_dict()
ros=pd.read_parquet(R+"roster_weekly_2026.parquet").dropna(subset=["gsis_id"]).drop_duplicates("gsis_id",keep="last").set_index("gsis_id").full_name.to_dict()
def full(i): return names.get(i) or ros.get(i)
base=p[(p.two_point_attempt!=1)&(p.play_type!="no_play")]
def ev(d,idc,val,stat):
    x=d[d[idc].notna()][["game_id","order_sequence","play_id","t","te","src","qtr","time"]].copy(); x["pid"]=d.loc[x.index,idc]; x["delta"]=(d.loc[x.index,val] if isinstance(val,str) else val); x["stat"]=stat
    return x[x.delta.notna()&(x.delta!=0)]
E=[ev(base[base.passing_yards.notna()],"passer_player_id","passing_yards",STATS[0]),
   ev(base[base.rushing_yards.notna()],"rusher_player_id","rushing_yards",STATS[1]),
   ev(base[base.lateral_rushing_yards.notna()],"lateral_rusher_player_id","lateral_rushing_yards",STATS[1]),
   ev(base[base.receiving_yards.notna()],"receiver_player_id","receiving_yards",STATS[2]),
   ev(base[base.lateral_receiving_yards.notna()],"lateral_receiver_player_id","lateral_receiving_yards",STATS[2]),
   ev(base[base.complete_pass==1],"receiver_player_id",1,STATS[3])]
E=pd.concat(E,ignore_index=True)
# hand fixes for plays the play-by-play columns cannot hold (several laterals); see fixes.json
try: FX=json.load(open(O+"scripts/fixes.json"))
except FileNotFoundError: FX=[]
for f in FX:
    r=p[(p.game_id==f["game_id"])&(p.play_id==f["play_id"])].iloc[0]
    E=pd.concat([E,pd.DataFrame([dict(game_id=r.game_id,order_sequence=r.order_sequence,play_id=r.play_id,t=r.t,te=r.te,src=r.src,qtr=r.qtr,time=r.time,pid=f["pid"],delta=f["delta"],stat=f["stat"])])],ignore_index=True)
E=E.groupby(["game_id","order_sequence","play_id","t","src","qtr","time","pid","stat"],as_index=False,dropna=False).agg(delta=("delta","sum"),te=("te","first"))
E=E[E.delta!=0].sort_values(["game_id","order_sequence"],kind="stable")
E["name"]=E.pid.map(full); print("ids without a full name",E[E.name.isna()].pid.unique())
E["player"]=E.name.map(K.norm)
E["running"]=E.groupby(["game_id","pid","stat"]).delta.cumsum()
E["event_id"]=E.game_id.map(lambda g:gm[g][0]); E["suffix"]=E.game_id.map(lambda g:gm[g][1])
E=E.rename(columns={"t":"t_utc","te":"t_end_utc","qtr":"quarter","time":"clock","src":"time_source","pid":"gsis_id"})
for c in("delta","running","quarter","play_id"): E[c]=E[c].astype(int)
E=E[["event_id","suffix","player","stat","t_utc","t_end_utc","delta","running","quarter","clock","time_source","name","gsis_id","game_id","play_id"]].reset_index(drop=True)
E.to_parquet(O+"events.parquet")
# kickoff, halftime, end
rows=[]
for g,d in p.groupby("game_id"):
    i,s,c=gm[g]; pl=d[(d.src=="exact")&~d.play_type_nfl.isin(["TIMEOUT","GAME_START","END_QUARTER","END_GAME","COMMENT"])]
    k=pl[pl.play_type_nfl=="KICK_OFF"].t.iloc[0]
    def last(x):
        r=x.iloc[-1]; return (r.te if pd.notna(r.te) else r.t+6)
    h1=pl[pl.qtr<=2]; h2=pl[pl.qtr>=3]
    rows.append(dict(event_id=i,suffix=s,game_id=g,kickoff=k,half_start=last(h1),half_end=h2.t.iloc[0],final=last(h2),commence=c,overtime=bool(d.qtr.max()>4)))
KK=pd.DataFrame(rows); KK.to_parquet(O+"kick.parquet")
# box: official weekly stats, zeros filled; plus players with an offensive snap and no stat line
q=st[st.game_id.isin(gm)].copy(); q["event_id"]=q.game_id.map(lambda g:gm[g][0]); q["suffix"]=q.game_id.map(lambda g:gm[g][1])
q=q.rename(columns={"passing_yards":STATS[0],"rushing_yards":STATS[1],"receiving_yards":STATS[2],"receptions":STATS[3],"player_id":"gsis_id","player_display_name":"name"})
B=q.melt(["event_id","suffix","game_id","gsis_id","name","position","team"],STATS,"stat","final"); B["final"]=B.final.fillna(0); B["box_source"]="stats"
sn=pd.read_parquet(R+"snap_counts_2026.parquet"); sn=sn[sn.game_id.isin(gm)&((sn.offense_snaps>0)|(sn.st_snaps>0))].copy()
B["player"]=B.name.map(K.norm); sn["player"]=sn.player.map(K.norm)
have=set(zip(B.game_id,B.player)); z=sn[np.array([k not in have for k in zip(sn.game_id,sn.player)])&sn.position.isin(["QB","RB","FB","WR","TE","HB"])]
Z=pd.concat([pd.DataFrame(dict(event_id=z.game_id.map(lambda g:gm[g][0]),suffix=z.game_id.map(lambda g:gm[g][1]),game_id=z.game_id,gsis_id=None,name=None,position=z.position,team=z.team,stat=s,final=0.0,box_source="snaps_only",player=z.player)) for s in STATS])
B=pd.concat([B,Z],ignore_index=True)[["event_id","suffix","player","stat","final","name","gsis_id","position","team","game_id","box_source"]]
B.to_parquet(O+"box.parquet"); print("events",len(E),"box",len(B),"snaps-only players",len(z))
