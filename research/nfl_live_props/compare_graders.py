import pandas as pd,sys; sys.path.insert(0,"/home/user/work/nfl/kal"); import common as K
W="/home/user/work/nfl/"
i=pd.read_csv(W+"ind/bets.csv")
for f,th in(("eng/bets.csv",.10),("eng/bets5.csv",.05)):
    e=pd.read_csv(W+f); j=i[(i.threshold-th).abs()<1e-9].copy(); j["player"]=j.player.map(K.norm); e["player"]=e.player.map(K.norm); j["stat"]=j.stat.str.replace("player_",""); e["stat"]=e.stat.str.replace("player_","")
    pc="price" if "price" in e else "decimal_price"
    m=e.merge(j,on=["event_id","player","stat","side"],how="outer",indicator=True,suffixes=("","_i")); print(f,len(e),len(j),m._merge.value_counts().to_dict())
    b=m[m._merge=="both"]; lc="line_i" if "line_i" in b else "line"; print("  same line",(b[lc]==b[[c for c in("line","point") if c in b][0]]).mean(),"same pl",((b.pl-b.pl_i).abs()<1e-6).mean()); print(m[m._merge!="both"][["event_id","player","stat","side","_merge"]].to_string() if (m._merge!="both").sum()<15 else m[m._merge!="both"].player.value_counts().head(10))
