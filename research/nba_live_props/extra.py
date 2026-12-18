import pandas as pd, numpy as np
exec(open("analyze.py").read().split("out=[]")[0])
K=base[(base.spr<=4)&base.kf.notna()&(base.k_age<=120)]; C=K[(~K.moved)&(~K.est_near)]
o=[]
for th in (0.05,0.10):
    for lab,m in (("Dec 10+",C.game_date>="2026-12-10"),("before Dec 10",C.game_date<"2026-12-10")):
        for s in ("PTS","REB","AST","FG3M"): o.append(row(f"{int(th*100)}% {lab} {s}",first(C[m&(C.k_edge>=th)&(C.stat==s)],"k_edge")))
    d=first(C[C.k_edge>=th],"k_edge"); d["wk"]=pd.to_datetime(d.game_date).dt.strftime("%G-W%V")
    for w,x in d.groupby("wk"): o.append(row(f"{int(th*100)}% week {w}",x))
    # exclude any estimated-time games' PTS entirely: only stats unaffected
    o.append(row(f"{int(th*100)}% best price only, one bet per game+player+stat (either side)",d.sort_values("snap_ts").drop_duplicates(["game_id","pkey","stat"])))
    o.append(row(f"{int(th*100)}% starters only",first(C[(C.k_edge>=th)&(C.starter==True)],"k_edge")))
    o.append(row(f"{int(th*100)}% player on court at snapshot",first(C[(C.k_edge>=th)&(C.on_court==True)],"k_edge")))
    o.append(row(f"{int(th*100)}% player on bench at snapshot",first(C[(C.k_edge>=th)&(C.on_court==False)],"k_edge")))
print(pd.DataFrame(o).to_string(index=False))
d=first(C[C.k_edge>=0.05],"k_edge"); print("bets per game median",d.groupby("game_id").size().median(),"per game-night dates",d.game_date.nunique())
d10=first(C[C.k_edge>=0.10],"k_edge"); print("10% bets per game median",d10.groupby("game_id").size().median())
# daily units distribution
u=d10.groupby("game_date").pl.sum(); print("10% daily units: mean",u.mean().round(2),"sd",u.std().round(2),"worst",u.min().round(1),"best",u.max().round(1),"winning days",(u>0).mean().round(2))
