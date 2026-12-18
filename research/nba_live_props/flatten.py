"""Flatten snaps/*.jsonl.gz (finished games only; .tmp skipped) into quotes.parquet.
One row per (event_id, snap_ts, off_min, book, market, player, line). Rerunnable: python3 flatten.py"""
import glob, gzip, json, os, re, unicodedata
import pandas as pd, numpy as np
HERE=os.path.dirname(os.path.abspath(__file__))
SUF={"jr","sr","ii","iii","iv","v"}
def pkey(n):
    s=unicodedata.normalize("NFKD", n or "").encode("ascii","ignore").decode().lower()
    s=re.sub(r"[^a-z0-9 ]+"," ", s.replace("'","").replace(".",""))
    t=[w for w in s.split() if w not in SUF]
    return " ".join(t)
def main():
    rows=[]
    for f in sorted(glob.glob(os.path.join(HERE,"snaps","*.jsonl.gz"))):
        with gzip.open(f,"rt") as g:
            for l in g:
                r=json.loads(l); e=r["ev"]
                for b in r["books"]:
                    for m in b["markets"]:
                        d={}
                        for o in m["outcomes"]:
                            k=(o.get("description"), o.get("point"))
                            side=(o.get("name") or "").lower()
                            if side in ("over","under"): d.setdefault(k,{})[side]=o.get("price")
                        for (pl,pt),v in d.items():
                            rows.append((e["id"], r["snap"], r["off"], b["key"], m["key"], pl, pkey(pl), pt,
                                         v.get("over",np.nan), v.get("under",np.nan), m.get("last_update") or b.get("last_update"),
                                         e["home_team"], e["away_team"], e["commence_time"]))
    df=pd.DataFrame(rows, columns=["event_id","snap_ts","off_min","book","market","player","pkey","line","over_price","under_price",
                                  "last_update","home_team","away_team","commence_time"])
    for c in ("snap_ts","last_update","commence_time"): df[c]=pd.to_datetime(df[c], utc=True)
    df["quote_age_s"]=(df.snap_ts-df.last_update).dt.total_seconds()
    df["line"]=df.line.astype(float)
    df.to_parquet(os.path.join(HERE,"quotes.parquet"), index=False)
    print(len(df), "rows,", df.event_id.nunique(), "games")
if __name__=="__main__": main()
