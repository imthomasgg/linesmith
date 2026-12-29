"""Offline checks from the 2026-12-26 self-audit: one game, score or name that won't read costs that game, not the rest.
Until then an unreadable score stopped the grading of every play after it and the 9 AM message."""
import os, shutil, sys, tempfile
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.LOG_CSV, S.DAILY_STATE = os.path.join(tmp, "f.csv"), os.path.join(tmp, "daily.json")
S.LOG = os.path.join(tmp, "stale_lines.log")    # half an emoji in a message is written escaped, it used to raise
S.log("half \ud83d here")
assert "half \\ud83d here" in open(S.LOG, encoding="utf-8").read()
logged = []
S.log = logged.append

# ---------------------------------------------------------------- grading
START = "2026-12-20T00:00:00Z"
LATER = S.ts(START) + 4 * 3600


def row(i, kind, event, **kw):
    return dict({"id": i, "kind": kind, "event_id": event, "sport": "NBA", "sport_key": "basketball_nba", "commence": START,
                 "game": "Utah Jazz @ Boston Celtics", "market": "h2h", "player": "", "pick": "Utah Jazz", "point": "",
                 "price": "150", "result": "", "ev": "3", "clv": "", "book": "fanduel", "first_seen": START}, **kw)


def final(i, a, b):
    return {"id": i, "completed": True, "scores": [{"name": "Utah Jazz", "score": a}, {"name": "Boston Celtics", "score": b}]}


def teams(home, away):
    return [{"competitors": [{"homeAway": "home", "team": {"id": "1", "displayName": home}},
                             {"homeAway": "away", "team": {"id": "2", "displayName": away}}]}]


for bad in (final("bad", "abc", "90"), final("bad", None, "90"), final("bad", "nan", "90"), final("bad", [1], "90"),
            {"id": "bad", "completed": True, "scores": [None]}, {"id": "bad", "completed": True, "scores": 7}):
    S.get = lambda path, **kw: [bad, final("good", "101", "90")]
    rows = {i: row(i, "game", e) for i, e in (("a", "bad"), ("b", "bad"), ("c", "good"))}
    logged.clear()
    assert S.grade(rows, LATER) == 1 and rows["c"]["result"] == "win", (bad, rows)
    assert rows["a"]["result"] == rows["b"]["result"] == "" and len(logged) == 1, (bad, logged)     # open, one line a game
    assert S.grade(rows, S.ts(START) + S.GIVE_UP + 60) == 2 and rows["a"]["result"] == "no result"  # and not for ever
    assert rows["a"]["profit"] == ""

STATS = {"boxscore": {"players": [{"team": {"id": "1"}, "statistics": [{"labels": ["MIN", "PTS"], "athletes": [
    {"athlete": {"displayName": "Star Guard"}, "stats": ["30", "25"]}]}]},
    {"team": {"id": "2"}, "statistics": [{"labels": ["MIN", "PTS"], "athletes": [
        {"athlete": {"displayName": "Other Team"}, "stats": ["20", "8"]}]}]}]}}
BROKEN = {"boxscore": {"players": [{"team": {"id": "1"}, "statistics": [{"labels": ["MIN"], "athletes": [
    {"athlete": {}, "stats": ["30"]}]}]}]}}
DONE = {"type": {"completed": True}}
ODD = [None, {"id": "x"}, {"id": "x", "competitions": []}, {"id": "x", "competitions": [{"competitors": [None]}]},
       {"id": "x", "competitions": [{"competitors": [{"homeAway": "home", "team": {}}]}]},
       {"id": "x", "competitions": [{"competitors": [{"homeAway": "home", "team": {"displayName": ""}}]}]}]
SB = ODD + [{"id": "1", "status": DONE, "competitions": teams("Boston Celtics", "Utah Jazz")},
            {"id": "2", "status": DONE, "competitions": teams("Miami Heat", "New York Knicks")}]
S.espn = lambda path, league="basketball/nba": {"events": SB} if path.startswith("/score") else BROKEN if "=1" in path else STATS
prop = dict(market="player_points", player="Star Guard", pick="Over", point="20.5", team="", moved="0", news_at=START)
rows = {"a": row("a", "prop", "p1", **prop), "b": row("b", "prop", "p2", **dict(prop, game="New York Knicks @ Miami Heat"))}
logged.clear()                                  # the Celtics' box score won't read, the Heat's does
assert S.grade(rows, LATER) == 1 and (rows["a"]["result"], rows["b"]["result"]) == ("", "win"), rows
assert len(logged) == 1 and "Celtics" in logged[0], logged


# an NFL player who isn't in the box score: ESPN's game roster decides, and one that won't read leaves the play open
nfl = dict(prop, sport="NFL", market="player_reception_yds", player="Wide Receiver")
rows = {"a": row("a", "prop", "p1", **dict(nfl, game="New York Knicks @ Miami Heat")), "b": row("b", "prop", "p2", **prop)}
S.espn_core = lambda url: {"entries": [None]}
S.espn, keep = (lambda path, league="": {"events": SB} if path.startswith("/score") else STATS), S.espn
rows["b"]["game"] = "New York Knicks @ Miami Heat"
logged.clear()
assert S.grade(rows, LATER) == 1 and (rows["a"]["result"], rows["b"]["result"]) == ("", "win"), rows
assert len(logged) == 1 and "roster" in logged[0], logged
S.espn = keep


# the 9 AM message goes out, with its backup warning, even when the grading fails outright
def fails(*a, **kw):
    raise ValueError("x" * 5000)


posted, keep = [], S.grade_save
S.grade_save, S.post, S.backup_problem = fails, lambda url, payload, what="", png=None: posted.append(payload) or True, lambda now: "No backup."
os.environ["STALE_DAILY_WEBHOOK"] = "https://discord.invalid/hook"
logged.clear()
assert S.daily({}, S.ts("2026-12-21T14:05:00Z")) and "No backup." in str(posted[0]), posted
assert logged[0].startswith("yesterday's grading won't read: ValueError") and len(logged[0]) < 300, logged
S.grade_save = keep
shutil.rmtree(tmp, ignore_errors=True)
print("one bad answer ok")
