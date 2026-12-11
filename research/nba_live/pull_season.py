"""Pull historical NBA h2h odds (The Odds API, us region) at every timestamp in
season_snapshots.txt (5-min grid over each 2026-27 game night). Includes in-play games.
Sequential, a few MB of RAM, streams to CSV, resumable. Run with nice -n 19.
Usage: python3 pull_season.py <snapshots.txt> <out.csv>   (key from ODDS_API_KEY)"""
import os,sys,json,csv,time,urllib.request,urllib.parse
snaps=[l.strip() for l in open(sys.argv[1]) if l.strip()]
OUT=sys.argv[2]
KEY=os.environ.get("ODDS_API_KEY") or sys.exit("set ODDS_API_KEY")
done=set()
if os.path.exists(OUT): done={r["snapshot_req"] for r in csv.DictReader(open(OUT))}
new=not os.path.exists(OUT)
f=open(OUT,"a",newline=""); w=csv.writer(f)
if new: w.writerow(["snapshot_req","snapshot_ts","event_id","commence_time","home","away","book","last_update","home_price","away_price"])
used=0;k=0
for iso in snaps:
    if iso in done: continue
    q=urllib.parse.urlencode(dict(apiKey=KEY,regions="us",markets="h2h",oddsFormat="american",date=iso))
    for i in range(5):
        try: resp=urllib.request.urlopen("https://api.the-odds-api.com/v4/historical/sports/basketball_nba/odds?"+q,timeout=60); break
        except Exception as e:
            print("retry",iso,type(e).__name__,getattr(e,"code",""),flush=True); time.sleep(5*(i+1))
    else: continue
    d=json.load(resp); used+=int(resp.headers.get("x-requests-last") or 10)
    for ev in d.get("data",[]):
        for b in ev.get("bookmakers",[]):
            for m in b.get("markets",[]):
                if m["key"]!="h2h": continue
                pr={o["name"]:o["price"] for o in m["outcomes"]}
                w.writerow([iso,d.get("timestamp"),ev["id"],ev["commence_time"],ev["home_team"],ev["away_team"],b["key"],m.get("last_update",b.get("last_update")),pr.get(ev["home_team"]),pr.get(ev["away_team"])])
    f.flush(); k+=1
    rem=resp.headers.get("x-requests-remaining")
    if k%100==0: print(iso,"snapshots",k,"used",used,"remaining",rem,flush=True)
    if rem is not None and float(rem)<2000: print("stopping: under 2000 credits left"); break
print("done; snapshots",k,"credits used",used,flush=True)
