"""Final player stats from ESPN's public (unofficial, keyless) scoreboard + box score feed.

final_stats(away, home, commence) -> None if the game isn't final yet (or ESPN doesn't have it),
otherwise {normalized player name: {market: value}} for every player in the box score.
Team names are the full names The Odds API uses (e.g. "Buffalo Bills"), which match ESPN's displayName.
"""
import json, time, urllib.error, urllib.request
import pandas as pd
import props as P

# ESPN serves the same feed from two hosts. site.api.espn.com started answering the server with 403
# (Dec 2026) while site.web.api.espn.com kept working, so try each and stick with the first that answers.
HOSTS = ["https://site.web.api.espn.com", "https://site.api.espn.com"]
PATH = "/apis/site/v2/sports/football/nfl"
_cache = {}  # event id -> stats (only final games are cached)

def _get(path):
    err = None
    for h in list(HOSTS):
        req = urllib.request.Request(h + PATH + path, headers={"User-Agent": "Mozilla/5.0 (nfl-props-tracker)"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                d = json.load(r)
        except (urllib.error.URLError, OSError, ValueError) as e:
            err = e
            continue
        if h != HOSTS[0]:  # remember the host that works
            HOSTS.remove(h); HOSTS.insert(0, h)
        return d
    raise err

def _event(away, home, commence):
    day = (pd.Timestamp(commence) - pd.Timedelta(hours=8)).strftime("%Y%m%d")  # US calendar date of the game
    for e in _get(f"/scoreboard?dates={day}").get("events", []):
        teams = {c["homeAway"]: c["team"]["displayName"] for c in e["competitions"][0]["competitors"]}
        if teams.get("home") == home and teams.get("away") == away:
            return e
    return None

def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0

def final_stats(away, home, commence):
    e = _event(away, home, commence)
    if e is None or not e["status"]["type"].get("completed"):
        return None
    if e["id"] in _cache:
        return _cache[e["id"]]
    box = _get(f"/summary?event={e['id']}")["boxscore"]["players"]
    raw = {}  # name -> {espn stat key: value}
    for team in box:
        for cat in team["statistics"]:
            for a in cat.get("athletes", []):
                d = raw.setdefault(a["athlete"]["displayName"], {})
                for k, v in zip(cat["keys"], a["stats"]):
                    if "/" in k:  # e.g. completions/passingAttempts = "23/38"
                        for kk, vv in zip(k.split("/"), str(v).split("/")):
                            d[f"{cat['name']}.{kk}"] = _num(vv)
                    else:
                        d[f"{cat['name']}.{k}"] = _num(v)
    out = {}
    for name, d in raw.items():
        g = lambda k: d.get(k, 0.0)
        rush, rec = g("rushing.rushingYards"), g("receiving.receivingYards")
        out[P.norm(name)] = {
            "pass_yds": g("passing.passingYards"), "pass_att": g("passing.passingAttempts"),
            "pass_cmp": g("passing.completions"), "pass_tds": g("passing.passingTouchdowns"),
            "rush_yds": rush, "rush_att": g("rushing.rushingAttempts"),
            "rec": g("receiving.receptions"), "rec_yds": rec, "rush_rec_yds": rush + rec,
            "anytime_td": g("rushing.rushingTouchdowns") + g("receiving.receivingTouchdowns")
                          + g("kickReturns.kickReturnTouchdowns") + g("puntReturns.puntReturnTouchdowns")
                          + g("interceptions.interceptionTouchdowns") + g("defensive.defensiveTouchdowns"),
        }
    _cache[e["id"]] = out
    return out
