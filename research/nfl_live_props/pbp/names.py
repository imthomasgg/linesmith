# sportsbook names in finished snaps files vs the box table of the same game; and events for quoted players
import pandas as pd, importlib.util, json, gzip, glob, os, collections
W="/home/user/work/nfl/"; O=W+"pbp/"
sp=importlib.util.spec_from_file_location("common",W+"kal/common.py"); K=importlib.util.module_from_spec(sp); sp.loader.exec_module(K)
B=pd.read_parquet(O+"box.parquet"); gp=B.groupby("event_id").player.apply(set).to_dict(); G=K.games()
AL=json.load(open(O+"aliases.json")) if os.path.exists(O+"aliases.json") else {}
tot=0; miss=collections.defaultdict(set); n=0
for f in sorted(glob.glob(W+"snaps/*.jsonl.gz")):
    i=os.path.basename(f)[:-9]; n+=1; seen={}
    for l in gzip.open(f,"rt"):
        d=json.loads(l)
        for b in d.get("books") or []:
            for m in b["markets"]:
                for o in m["outcomes"]: seen.setdefault(o["description"],set()).add((b["key"],d["off"]>0))
    for nm,bk in seen.items():
        tot+=1; k=K.norm(nm); k=AL.get(k,k)
        if k not in gp[i]: miss[(nm,tuple(q for q in gp[i] if q.split()[-1]==k.split()[-1]))].add((G[i]["suffix"],len({x for x,_ in bk}),any(l for _,l in bk)))
print("files",n,"game-names",tot,"unmatched",sum(len(v) for v in miss.values()))
for k,v in sorted(miss.items(),key=str): print("  ",k,sorted(v))
