"""Parse the text of the NBA's official injury reports (extracted from the PDFs) into tidy rows.

Two text layouts occur: normal ("Miami Heat Butler, Jimmy Questionable ...") and, in some seasons, with the spaces
stripped ("MiamiHeat Butler,Jimmy Questionable ..."). Names are compared as letters only, so both work.
"""
import json, re
import datetime as dt
# pandas is imported inside load_reports only: the alert scanner (stale-lines/late_scratch.py) uses parse_report,
# which is plain text, and importing pandas there held about 74 MB for nothing

STATUSES = ["Out", "Questionable", "Doubtful", "Probable", "Available"]
TEAMS = ["Atlanta Hawks", "Boston Celtics", "Brooklyn Nets", "Charlotte Hornets", "Chicago Bulls", "Cleveland Cavaliers",
         "Dallas Mavericks", "Denver Nuggets", "Detroit Pistons", "Golden State Warriors", "Houston Rockets",
         "Indiana Pacers", "LA Clippers", "Los Angeles Clippers", "Los Angeles Lakers", "Memphis Grizzlies", "Miami Heat",
         "Milwaukee Bucks", "Minnesota Timberwolves", "New Orleans Pelicans", "New York Knicks", "Oklahoma City Thunder",
         "Orlando Magic", "Philadelphia 76ers", "Phoenix Suns", "Portland Trail Blazers", "Sacramento Kings",
         "San Antonio Spurs", "Toronto Raptors", "Utah Jazz", "Washington Wizards"]
CANON = {"Los Angeles Clippers": "LA Clippers"}

def _sp(s):   # regex that matches a phrase with or without its spaces
    return r"\s*".join(re.escape(w) for w in s.split())

TEAM_RE = re.compile(r"(" + "|".join(_sp(t) for t in sorted(TEAMS, key=len, reverse=True)) + r")\s*")
DATE_RE = re.compile(r"^(\d{2}/\d{2}/\d{4})\s*")
TIME_RE = re.compile(r"^(\d{2}:\d{2})\s*\(ET\)\s*")
MATCH_RE = re.compile(r"^([A-Z]{2,3}@[A-Z]{2,3})\s*")
STATUS_RE = re.compile(r"\s(" + "|".join(STATUSES) + r")(\s|$)")
HDR_RE = re.compile(r"Injury\s*Report:\s*(\d{2}/\d{2}/\d{2})\s*(\d{2}:\d{2})\s*(AM|PM)")


def key(name):
    """Letters-only key for a player, from either 'Last, First' or 'First Last'."""
    if "," in name:
        last, first = name.split(",", 1)
        name = first + " " + last
    name = re.sub(r"\b(Jr|Sr|II|III|IV)\b\.?", "", name)
    return re.sub(r"[^a-z]", "", name.lower())


def team_of(txt):
    t = re.sub(r"\s+", "", txt)
    for full in TEAMS:
        if full.replace(" ", "") == t:
            return CANON.get(full, full)
    return None


def parse_report(rec):
    """One report record ({date, slot_et, url, pages}) -> rows: report_time, game_date, matchup, team, pkey, name, status."""
    text = "\n".join(rec["pages"])
    m = HDR_RE.search(text)
    if not m:
        return []
    rt = dt.datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%m/%d/%y %I:%M %p")
    rows, gdate, matchup, team = [], None, None, None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(("Injury", "Game Date", "GameDate", "Page")):
            continue
        x = DATE_RE.match(line)
        if x: gdate = dt.datetime.strptime(x.group(1), "%m/%d/%Y").date(); line = line[x.end():]
        x = TIME_RE.match(line)
        if x: line = line[x.end():]
        x = MATCH_RE.match(line)
        if x: matchup = x.group(1); line = line[x.end():]
        x = TEAM_RE.match(line)
        if x: team = team_of(x.group(1)); line = line[x.end():]
        s = STATUS_RE.search(" " + line)
        if not s or "," not in line[: max(s.start() - 1, 0)]:
            continue                                   # wrapped reason text, NOT YET SUBMITTED, etc.
        name = line[: s.start() - 1].strip()
        rows.append({"report_time": rt, "game_date": gdate, "matchup": matchup, "team": team,
                     "pkey": key(name), "name": name, "status": s.group(1),
                     "reason": line[s.end() - 1:].strip()})
    return rows


def load_reports(path):
    import pandas as pd
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            out += parse_report(json.loads(line))
    df = pd.DataFrame(out)
    df["game_date"] = pd.to_datetime(df.game_date)
    return df.drop_duplicates(["report_time", "game_date", "team", "pkey"])


def status_at(rep, bet_times):
    """Latest status of every listed player before each game's bet time (Eastern, naive).
    bet_times: DataFrame game_date, team, bet_et. Returns game_date, team, pkey, status, report_time."""
    r = rep.merge(bet_times, on=["game_date", "team"])
    r = r[r.report_time <= r.bet_et]
    last = r.groupby(["game_date", "team"]).report_time.transform("max")
    return r[r.report_time == last][["game_date", "team", "pkey", "name", "status", "reason", "report_time"]]
