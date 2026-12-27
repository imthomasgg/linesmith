"""Offline checks from the 2026-12-26 self-audit: one game, score or name that won't read costs that game, not the rest.
Until then an unreadable score stopped the grading of every play after it and the 9 AM message, one odd game on ESPN's
scoreboard switched the late-scratch check off for every game, and a scratch that failed took the rest of its batch along."""
import os, shutil, sys, tempfile, time
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import stale_lines as S
import late_scratch as L

tmp = tempfile.mkdtemp()
S.TRACK = L.TRACK = tmp
S.LOG_CSV, S.DAILY_STATE = os.path.join(tmp, "f.csv"), os.path.join(tmp, "daily.json")
L.CSV, L.STATE, L.BOXDIR, L.DAILY_STATE = (os.path.join(tmp, f) for f in ("a.csv", "s.json", "box", "d.json"))
for mod in (S, L):                              # half an emoji in a message is written escaped, it used to raise
    mod.LOG = os.path.join(tmp, mod.__name__ + ".log")
    mod.log("half \ud83d here")
    assert "half \\ud83d here" in open(mod.LOG, encoding="utf-8").read(), mod
logged = []
S.log = L.log = logged.append
CHECK = L.check_news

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
    {"athlete": {"displayName": "Star Guard"}, "stats": ["30", "25"]}]}]}]}}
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
for grade in (S.grade, L.grade):                # the Celtics' box score won't read, the Heat's does
    rows = {"a": row("a", "prop", "p1", **prop), "b": row("b", "prop", "p2", **dict(prop, game="New York Knicks @ Miami Heat"))}
    logged.clear()
    assert grade(rows, LATER) == 1 and (rows["a"]["result"], rows["b"]["result"]) == ("", "win"), (grade, rows)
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

# ---------------------------------------------------------------- late scratch: the schedule
NOW, TIP = S.ts("2026-12-20T22:30:00Z"), "2026-12-21T00:30:00Z"
PRE = {"type": {"state": "pre"}}
good = {"id": "900", "date": TIP, "status": PRE, "competitions": teams("Boston Celtics", "New York Knicks")}
odd = ODD + [dict(good, id="n1", date=None), dict(good, id="n2", date="soon"), dict(good, id="n3", status=None),
             dict(good, id="n4", competitions=teams("[Celtics](https://x.example)", "New York Knicks")),
             dict(good, id="n5", competitions=teams("\ud83d", "New York Knicks")),
             dict(good, id="n6", competitions=teams("Boston Celtics", " "))]
def day(*games):                                # today's scoreboard; nothing tomorrow
    S.espn = lambda path, league="basketball/nba": {"events": list(games) if path.endswith("20261220") else []}


def refused(*a):
    try:
        L.scoreboard(*a)
    except L.BROKEN:
        return True


for i, bad in enumerate(odd):                   # without an earlier copy: asked again at the next tick, for half an hour
    if bad == ODD[4] or bad == ODD[5]:
        continue                                # only one side listed: skipped, as before
    L.UNREAD.clear(), logged.clear()
    day(bad, good)
    assert refused(NOW) and refused(NOW + L.BAD_MAX - 1) and len(logged) == 1 and len(logged[0]) < 250, (bad, logged)
    assert [g["espn_id"] for g in L.scoreboard(NOW + L.BAD_MAX)] == ["900"] and len(L.LEFT) == 1, bad  # then the rest go on
    day(bad)
    assert refused(NOW + L.BAD_MAX), bad        # but never on an answer without one readable game
    day(good)
    assert len(L.scoreboard(NOW + L.BAD_MAX)) == 1 and L.LEFT == []
L.UNREAD.clear()
day(dict(good, status=None), good)              # reads again: the half hour starts over the next time
assert refused(NOW)
day(good)
L.scoreboard(NOW + 60)
day(dict(good, status=None), dict(good, id="901"))
assert refused(NOW + L.BAD_MAX + 60)
day(None, good), L.UNREAD.clear()               # an entry without an id too, and two bad ones wait together, not in turn
assert refused(NOW)
day(good)
L.scoreboard(NOW + 60)
day(None, dict(good, id="n9", status=None), good)
assert refused(NOW + L.BAD_MAX + 60) and refused(NOW + 2 * L.BAD_MAX + 59)
assert len(L.scoreboard(NOW + 2 * L.BAD_MAX + 60)) == 1 and L.LEFT == ["None", "n9"]
for shape in ({"events": None}, {"events": []}, {}, None):
    S.espn = lambda path, league="basketball/nba": shape
    assert L.scoreboard(NOW) == []

# a game that read ten minutes ago and doesn't now is still watched, from the copy of then, also when listed on both days
L.UNREAD.clear()
other = dict(good, id="901", competitions=teams("Miami Heat", "Utah Jazz"))
day(other, good)
ctx = {}
L.check_news = lambda state, now, games: []
L.S.get = lambda path, **kw: []
L.tick(L.load_state(), {}, ctx, now=NOW)
S.espn = lambda path, league="basketball/nba": {"events": [other, dict(good, status=None)]}
for i in range(1, 6):
    L.tick(L.load_state(), {}, ctx, now=NOW + i * (L.SCORE_EVERY + 1))
    assert ctx["sb_at"] > NOW + i * L.SCORE_EVERY and [g["home"] for g in ctx["games"]] == ["Miami Heat", "Boston Celtics"] * 2, ctx
assert L.LEFT == []

# warming up: a team whose schedule won't read keeps the history it had, and the other team still gets its own
past = {"id": "g1", "date": "2026-12-01T00:30:00Z", "competitions": [{"status": DONE}]}
L.game_box = lambda eid: {"1": [{"k": "a"}], "2": [{"k": "b"}]}
S.espn = lambda path, league="basketball/nba": {"events": [dict(past, competitions=[{"status": None}]) if "/1/" in path else past]}
ctx = {"games": [{"home_id": "1", "away_id": "2"}], "teams": {"1": ["kept"]}, "warm_at": {}}
logged.clear()
L.prewarm(ctx, NOW)
assert ctx["teams"]["1"] == ["kept"] and len(ctx["teams"]["2"]) == 2 and list(ctx["warm_at"]) == ["2"], ctx
assert len(logged) == 1 and "team 1" in logged[0], logged

# ---------------------------------------------------------------- late scratch: the news
day(good)
news = [{"team": "Boston Celtics", "k": f"p{i}", "name": f"P {i}", "source": "ESPN injury feed", "before": "Questionable"}
        for i in range(3)]
L.check_news = lambda state, now, games: news
L.team_games = lambda tid, now, seasons=None: []


def is_starter(games, k, season):
    if k == "p1":
        raise KeyError("st")
    return False, "bench"


L.is_starter = is_starter
state, ctx = L.load_state(), {}
logged.clear()
L.tick(state, {}, ctx, now=NOW)
assert ctx["lost"] == "scratch lost: P 1 (Boston Celtics)"
assert [t["k"] for t in state["triggers"]] == ["p0", "p2"], state["triggers"]                        # p1 failed, p2 didn't
assert [x for x in logged if x.startswith("scratch lost: P 1 (Boston Celtics)")], logged

# names that would show as a link on the Discord card, or can't be written, make no news. They stay in what was seen: a
# player already out whose name reads oddly once must not look newly ruled out in the next answer
who = [("[free](https://x.example)", "Boston Celtics"), ("\ud83d", "Boston Celtics"), ("Big Man", "see https://x.example"),
       ("Star Guard", "Boston Celtics")]


def feed(status, names):
    return {"injuries": [{"displayName": t, "injuries": [{"status": status, "athlete": {"displayName": n,
                          "team": {"displayName": t}}}]} for n, t in names]}


L.check_news, L.report_urls = CHECK, lambda now: []
state = L.load_state()
S.espn = lambda path, league="basketball/nba": feed("Questionable", who)
assert L.check_news(state, NOW, []) == [] and len(state["espn"]) == 4, state["espn"]
S.espn = lambda path, league="basketball/nba": feed("Out", who)
assert [n["name"] for n in L.check_news(state, NOW, [])] == ["Star Guard"] and logged[-1].startswith("3 scratch(es) left out")
S.espn = lambda path, league="basketball/nba": feed("Out", [("\ud83dStar Guard", "Boston Celtics")])
assert L.check_news(state, NOW, []) == []
S.espn = lambda path, league="basketball/nba": feed("Out", who)
assert [n["name"] for n in L.check_news(state, NOW, [])] == [], "out all along"
S.espn = lambda path, league="basketball/nba": None                                                  # the NBA's own report
L.report_urls, L.fetch_pdf_text = (lambda now: [str(now)]), lambda url: ["x"]
status = ["Questionable"]
L.parse_report = lambda pages: [{"game_date": "2026-12-20", "team": t, "k": L.pkey(n), "name": n, "status": status[0]}
                                for n, t in who]
assert L.check_news(state, NOW, []) == []
status[0] = "Out"
assert [n["name"] for n in L.check_news(state, NOW + 900, [])] == ["Star Guard"]
shutil.rmtree(tmp, ignore_errors=True)
print("one bad answer ok")
