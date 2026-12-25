import pandas as pd, numpy as np, importlib.util, json, re, difflib, collections
W="/home/user/work/nfl/"; O=W+"pbp/"
sp=importlib.util.spec_from_file_location("common",W+"kal/common.py"); K=importlib.util.module_from_spec(sp); sp.loader.exec_module(K)
pd.set_option("display.width",250,"display.max_columns",60,"display.max_rows",500,"display.max_colwidth",120)
B=pd.read_parquet(O+"box.parquet"); INV={v:k for k,v in K.SER.items()}; sf={g["suffix"] for g in K.games().values()}
R=[]
for t,m in K.markets().items():
    s,x=m["event_ticker"].split("-",1); R.append((t,INV.get(s),x,K.player(m),m.get("yes_sub_title"),m.get("floor_strike"),m.get("result"),m.get("volume_fp")))
M=pd.DataFrame(R,columns=["ticker","stat","suffix","player","title","strike","result","vol"]); M["strike"]=pd.to_numeric(M.strike)
print(len(M),"in 225 games",M.suffix.isin(sf).sum()); M=M[M.suffix.isin(sf)&M.stat.notna()]
print(M.groupby("stat").agg(n=("ticker","size"),games=("suffix","nunique"))); print(M.result.value_counts(dropna=False).to_dict()); print("strike frac",(M.strike%1).value_counts().to_dict())
B1=B[["suffix","player","stat","final","box_source"]]
AL=json.load(open(O+"aliases.json")); M["kal_name"]=M.player; M["player"]=M.player.replace(AL)
J=M.merge(B1,on=["suffix","player","stat"],how="left")
# names: Kalshi key not in the box of that game -> candidates by last name in the same game
no=J[J.final.isna()][["suffix","player","title"]].drop_duplicates(["suffix","player"]); print("game-player pairs",M.drop_duplicates(["suffix","player"]).shape[0],"without a box row",len(no))
gp=B.groupby("suffix").player.apply(lambda s:sorted(set(s))).to_dict(); cand=collections.defaultdict(collections.Counter)
for r in no.itertuples():
    c=[q for q in gp[r.suffix] if q.split()[-1:]==r.player.split()[-1:]]; cand[r.player][tuple(c)]+=1
for k,v in sorted(cand.items()): print("  ",repr(k),[(list(a),n) for a,n in v.most_common(4)])
J.to_pickle(O+"scripts/kalshi_join.pkl")
D=J[J.final.notna()&J.result.isin(["yes","no"])].copy(); D["pred"]=np.where(D.final>D.strike,"yes","no"); D["ok"]=D.pred==D.result
print(D.groupby("stat").ok.agg(["size","sum","mean"])); print("all",len(D),D.ok.mean()); X=D[~D.ok]
print(X.groupby(["suffix","player","stat"]).agg(n=("ticker","size"),final=("final","first"),src=("box_source","first"),lo=("strike","min"),hi=("strike","max"),res=("result",lambda s:"/".join(sorted(set(s)))),vol=("vol","sum")).to_string())
N=J[J.final.isna()]; print("no-box results",N.result.value_counts(dropna=False).to_dict()); print("no result:",J[~J.result.isin(["yes","no"])].groupby(["suffix","player"]).size().to_string()[:3000])
