import pandas as pd, numpy as np
O="/home/user/work/nfl/pbp/"; pd.set_option("display.width",250,"display.max_columns",60,"display.max_rows",400,"display.max_colwidth",200)
E=pd.read_parquet(O+"events.parquet"); B=pd.read_parquet(O+"box.parquet"); K=pd.read_parquet(O+"kick.parquet")
L=E.groupby(["game_id","gsis_id","stat"]).running.last().rename("pbp").reset_index()
M=B[B.box_source=="stats"].merge(L,on=["game_id","gsis_id","stat"],how="outer",indicator=True); M["pbp"]=M.pbp.fillna(0)
print("in pbp, not in box:",(M._merge=="right_only").sum()); print(M[M._merge=="right_only"])
A=M[(M.final!=0)|(M.pbp!=0)]; A=A.assign(ok=A.final==A.pbp); print(A.groupby("stat").ok.agg(["size","sum","mean"])); bad=A[~A.ok]
p=pd.read_parquet(O+"raw/play_by_play_2026.parquet",columns=["game_id","play_id","desc"])
print(bad[["game_id","name","gsis_id","stat","final","pbp"]])
print("time source",E.time_source.value_counts().to_dict(),"plays",E.drop_duplicates(["game_id","play_id"]).time_source.value_counts().to_dict())
print("whole-second stamps",(E.t_utc%1==0).mean().round(4),"t_end present",E.t_end_utc.notna().mean().round(4))
K["late"]=(K.kickoff-K.commence)/60; K["half"]=(K.half_end-K.half_start)/60; K["len"]=(K.final-K.kickoff)/60
print(K[["late","half","len"]].describe(percentiles=[.01,.05,.5,.95,.99]).round(1)); print(K[(K.late.abs()>10)|(K.half>16)|(K.half<12)|(K.len>220)][["suffix","late","half","len","overtime"]].round(1)); print("OT",K.overtime.sum())
d=B.drop_duplicates(["game_id","player","gsis_id"]); d=d[d.duplicated(["game_id","player"],keep=False)]; print("same key twice in a game:"); print(d[["game_id","player","name","position","team","gsis_id"]])
