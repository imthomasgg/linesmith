import json,re,unicodedata,glob,gzip,os
from datetime import datetime,timedelta,timezone
W="/home/user/work/nfl/"
ALIAS={"matt hibner":"matthew hibner","greg desrosiers":"gregory desrosiers","zonovan knight":"bam knight","hollywood brown":"marquise brown","joshua palmer":"josh palmer","drew ogletree":"andrew ogletree"}
def norm(n):
    n=_norm(n); return ALIAS.get(n,n)
def _norm(n):
    n=unicodedata.normalize("NFKD",str(n or "")).encode("ascii","ignore").decode().lower(); n=re.sub(r"[.'’]","",n).strip(); n=re.sub(r"\b(jr|sr|ii|iii|iv|v)$","",n); return re.sub(r"[^a-z]+"," ",n).strip()
CODE={"Arizona Cardinals":"ARI","Atlanta Falcons":"ATL","Baltimore Ravens":"BAL","Buffalo Bills":"BUF","Carolina Panthers":"CAR","Chicago Bears":"CHI","Cincinnati Bengals":"CIN","Cleveland Browns":"CLE","Dallas Cowboys":"DAL","Denver Broncos":"DEN","Detroit Lions":"DET","Green Bay Packers":"GB","Houston Texans":"HOU","Indianapolis Colts":"IND","Jacksonville Jaguars":"JAC","Kansas City Chiefs":"KC","Las Vegas Raiders":"LV","Los Angeles Chargers":"LAC","Los Angeles Rams":"LAR","Miami Dolphins":"MIA","Minnesota Vikings":"MIN","New England Patriots":"NE","New Orleans Saints":"NO","New York Giants":"NYG","New York Jets":"NYJ","Philadelphia Eagles":"PHI","Pittsburgh Steelers":"PIT","San Francisco 49ers":"SF","Seattle Seahawks":"SEA","Tampa Bay Buccaneers":"TB","Tennessee Titans":"TEN","Washington Commanders":"WAS"}
SER={"player_reception_yds":"KXNFLRECYDS","player_receptions":"KXNFLREC","player_rush_yds":"KXNFLRSHYDS","player_pass_yds":"KXNFLPASSYDS"}
P=lambda s:datetime.fromisoformat(s.replace("Z","+00:00"))
def suffix(e):
    d=P(e["commence_time"])-timedelta(hours=5); return f"{d:%y}{d:%b}".upper()+f"{d:%d}"+CODE[e["away_team"]]+CODE[e["home_team"]]
def games(): return {i:dict(e,suffix=suffix(e)) for i,e in json.load(open(W+"snaps/events.json")).items()}
def markets(): return json.load(open(W+"kal/markets_all.json"))
def player(m): return norm(re.sub(r":\s*[\d.]+\+?\s*$","",m.get("yes_sub_title") or ""))
