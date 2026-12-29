"""Offline test for stale_lines (fake Odds API, temp files)."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.MORE_SPORTS = False  # more sports: test_more_sports.py
S.KALSHI_BOT = False  # the Kalshi paper bot has its own test (test_kalshi_bot.py)
S.LOG_CSV, S.BOARD, S.LOG, S.KELLY, S.OTHER_CSV, S.DISAGREE_CSV = (os.path.join(tmp, f) for f in ("f.csv", "b.json", "l.log", "k.json", "o.csv", "d.csv"))
import clv as C, json  # the alerts below are NBA moneylines: on the alert list here (the list itself: test_alert_markets.py)
C.ALERTS = os.path.join(tmp, "alerts.json")
json.dump({"markets": [{"tracker": "Stale lines", "market": "NBA Moneyline"}]}, open(C.ALERTS, "w"))
NOW = S.ts("2026-12-13T18:00:00Z")
UP = "2026-12-13T17:58:00Z"

# devig: even market splits 50/50; power devig takes more vig off the longshot than a proportional split
assert abs(S.devig(S.imp(-110), S.imp(-110)) - 0.5) < 1e-9
a, b = S.imp(-461), S.imp(364)
assert S.devig(b, a) < b / (a + b) and abs(S.devig(a, b) + S.devig(b, a) - 1) < 1e-9
assert S.amer(0.5) == 100 and S.amer(0.2) == 400 and S.amer(0.8) == -400


def bk(key, markets, up=UP):
    return {"key": key, "last_update": up, "markets": [{"key": m, "last_update": up, "outcomes": o} for m, o in markets]}


def ml(h, a):
    return ("h2h", [{"name": "Home", "price": h}, {"name": "Away", "price": a}])


def sp(pt, h, a):
    return ("spreads", [{"name": "Home", "point": pt, "price": h}, {"name": "Away", "point": -pt, "price": a}])


def tot(pt, o, u):
    return ("totals", [{"name": "Over", "point": pt, "price": o}, {"name": "Under", "point": pt, "price": u}])


game = {"id": "g1", "commence_time": "2026-12-13T21:00:00Z", "home_team": "Home", "away_team": "Away",
        "bookmakers": [bk("pinnacle", [ml(-150, 135), sp(-3.5, -105, -105), tot(220.5, -110, -100)]),
                       bk("betfair_ex_eu", [ml(-145, 145), sp(-3.5, -102, -108)]),
                       bk("draftkings", [ml(-160, 150),            # Away +150 vs fair ~+142: +3.5% -> flag
                                         sp(-3.5, 110, -130),      # Home -3.5 +110 vs fair +100: +5% -> flag
                                         tot(221.5, -105, -115)]),  # different total: never compared
                       bk("fanduel", [ml(-140, 120), sp(-2.5, -200, 160)]),  # nothing; -2.5 has no Pinnacle match
                       bk("betmgm", [ml(-150, 400)]),              # +400 = +60% EV: bad quote, over MAX_EV
                       bk("bovada", [ml(-150, 200)])]}             # not a target book
live = dict(game, id="g0", commence_time="2026-12-13T17:00:00Z")  # started: skipped
old_pin = dict(game, id="g2", bookmakers=[bk("pinnacle", [ml(-150, 135)], up="2026-12-13T15:00:00Z"),
                                          bk("draftkings", [ml(-160, 150)])])  # Pinnacle quote 3h old: skipped
prop_ev = {"id": "e1", "commence_time": "2026-12-13T19:30:00Z", "home_team": "Home", "away_team": "Away",
           "bookmakers": [bk("fanduel", [("player_threes", [{"name": "Over", "description": "A Player", "point": 2.5, "price": -120},
                                                            {"name": "Under", "description": "A Player", "point": 2.5, "price": -110}])]),
                          bk("draftkings", [("player_threes", [{"name": "Over", "description": "A Player", "point": 2.5, "price": 110},
                                                               {"name": "Under", "description": "A Player", "point": 2.5, "price": -140}])]),
                          bk("novig", [("player_threes", [{"name": "Over", "description": "A Player", "point": 2.5, "price": -105},
                                                          {"name": "Under", "description": "A Player", "point": 2.5, "price": -105}])])]}
late = {"id": "e2", "commence_time": "2026-12-14T02:30:00Z", "home_team": "X", "away_team": "Y"}  # 8.5h out: no props pull
calls = []


def fake_get(path, **p):
    calls.append(path)
    if path == "basketball_nba/odds":
        return [game, live, old_pin]
    if path.endswith("/odds") and "events" not in path:
        return []
    if path in ("icehockey_nhl/events", "americanfootball_nfl/events"):
        return []
    if path == "basketball_nba/events":
        return [{k: prop_ev[k] for k in ("id", "commence_time", "home_team", "away_team")}, late]
    if path == "basketball_nba/events/e1/odds":
        return prop_ev if len(calls) < 8 else dict(prop_ev, bookmakers=[])
    raise AssertionError(path)


S.get = fake_get
sent = []
ALERT = S.alert
S.alert = lambda new: sent.append(new)
game["bookmakers"][2]["markets"][0]["outcomes"][1]["link"] = "https://sportsbook.draftkings.com/slip?a=1"  # DK Away ML bet slip
game["bookmakers"][2]["link"] = "https://sportsbook.draftkings.com/event/1"
board = S.poll(now=NOW)
assert sorted(len(x) for x in sent) == [0, 3] or [len(x) for x in sent] == [3], sent  # one alert batch, 3 new plays
links = {r["market"]: r["link"] for r in sent[0]}
assert links == {"h2h": "https://sportsbook.draftkings.com/slip?a=1", "spreads": "https://sportsbook.draftkings.com/event/1", "player_threes": ""}, links
sent_first = next(r for r in sent[0] if r["market"] == "h2h")
assert sent_first["playable_to"] == S.playable(float(sent_first["fair"]), "game"), sent_first
txt, emb = S.alert_text(sent_first), S.alert_embed(sent_first)
assert "Away ML +150" in txt and "DraftKings" in txt, txt
assert emb["title"].startswith("Away ML") and emb["title"].endswith("+150") and emb["url"] == "https://sportsbook.draftkings.com/slip?a=1", emb
assert "DraftKings" in emb["description"] and "[Open bet slip ↗](https://sportsbook.draftkings.com/slip?a=1)" in emb["description"], emb
assert emb["color"] == S.AMBER and {f["name"] for f in emb["fields"]} >= {"EV", "Playable to", "Fair", "Second sharp source"}, emb
sent.clear()
assert "basketball_nba/events/e2/odds" not in calls, calls
got = {(b["book"], b["market"], b["pick"], b["point"]) for b in board}
assert got == {("draftkings", "h2h", "Away", None), ("draftkings", "spreads", "Home", -3.5),
               ("draftkings", "player_threes", "Over", 2.5)}, got
dk_ml = next(b for b in board if b["market"] == "h2h")
assert 2 < dk_ml["ev"] < 6 and dk_ml["confirm"]["betfair_ex_eu"] > 0 and "novig" not in dk_ml["confirm"], dk_ml
pr = next(b for b in board if b["kind"] == "prop")
assert pr["player"] == "A Player" and pr["confirm"]["novig"] > 0 and pr["ev"] >= 3, pr

# second poll 5 min later: Pinnacle moves to Home -125 and DraftKings still hasn't moved. The flag keeps its first
# price; best EV, close fair and CLV follow Pinnacle. The prop disappears from the feed: it stays logged.
game["bookmakers"][0] = bk("pinnacle", [ml(-150, 135), sp(-3.5, -125, 105), tot(220.5, -110, -100)])
game["bookmakers"][3] = bk("fanduel", [ml(-140, 155), sp(-2.5, -200, 160)])  # FanDuel now stale on Away too
board = S.poll(now=NOW + 300)
rows = S.load_log()
assert len(rows) == 3, rows.keys()  # Away ML at FanDuel is the same play as DraftKings': not logged again ...
got = {(b["book"], b["market"], b["pick"]) for b in board}  # ... and not on the board: only the first log (2026-12-23)
assert got == {("draftkings", "h2h", "Away"), ("draftkings", "spreads", "Home")}, got
assert sent == [[]], sent  # second poll: nothing new, no alert (repeats never alert)
spr = next(r for r in rows.values() if r["market"] == "spreads")
assert spr["price"] == "110" and spr["polls"] == "2" and float(spr["clv"]) > float(spr["ev"]) > 0, spr
assert float(spr["best_ev"]) == float(spr["clv"]), spr
mlr = next(r for r in rows.values() if r["market"] == "h2h")
assert mlr["polls"] == "2", mlr

v = S.view(now=NOW + 300)
assert v["running"] and v["open"] == 3 and len(v["board"]) == 2, v["board"]
v = S.view(now=S.ts("2026-12-13T22:00:00Z"))  # after both starts: all three graded on CLV
assert not v["running"] and v["summary"]["n"] == 3 and v["summary"]["with_close"] == 3, v["summary"]
assert "by_agree" not in v, v.keys()  # every logged play has a second source that agrees: no breakdown by it

# grading: game lines from the Odds API scores feed, props from the ESPN box score
assert S.settle({"market": "spreads", "point": "-3.5", "pick": "Home"}, 4) == "win"
assert S.settle({"market": "spreads", "point": "3", "pick": "Away"}, -3) == "push"
assert S.settle({"market": "totals", "point": "220.5", "pick": "Under"}, 221) == "loss"
assert S.norm("Nikola Jokić Jr.") == "nikola jokic"


def fake_get2(path, **p):
    assert path == "basketball_nba/scores", path
    return [{"id": "g1", "completed": True, "scores": [{"name": "Home", "score": "110"}, {"name": "Away", "score": "112"}]},
            {"id": "zz", "completed": False, "scores": None}]


SB = {"events": [{"id": "401", "status": {"type": {"completed": True}},
                  "competitions": [{"competitors": [{"homeAway": "home", "team": {"displayName": "Home"}},
                                                    {"homeAway": "away", "team": {"displayName": "Away"}}]}]}]}
SUM = {"boxscore": {"players": [{"statistics": [{"labels": ["MIN", "PTS", "REB", "AST", "3PT"], "athletes": [
    {"athlete": {"displayName": "A Player"}, "stats": ["33", "21", "4", "6", "3-8"]},
    {"athlete": {"displayName": "B Bench"}, "stats": [], "didNotPlay": True}]}]},
    {"statistics": [{"labels": ["MIN", "PTS"], "athletes": [{"athlete": {"displayName": "Other Team"}, "stats": ["20", "8"]}]}]}]}}
espn_calls = []


def fake_espn(path, league="basketball/nba"):
    espn_calls.append(path)
    return SB if path.startswith("/scoreboard?dates=20261213") else SUM if path == "/summary?event=401" else None


S.get, S.espn = fake_get2, fake_espn
rows = S.load_log()
assert S.grade(rows, now=S.ts("2026-12-13T20:00:00Z")) == 0  # nothing 2.5 h past its start yet
assert S.grade(rows, now=S.ts("2026-12-14T02:00:00Z")) == 3
S.save_log(rows)
rows = S.load_log()
g = {r["market"]: r for r in rows.values()}
assert g["h2h"]["result"] == "win" and abs(float(g["h2h"]["profit"]) - 1.5) < 1e-9, g["h2h"]  # Away +150 won by 2
assert g["spreads"]["result"] == "loss" and float(g["spreads"]["profit"]) == -1, g["spreads"]  # Home -3.5 lost
assert g["player_threes"]["result"] == "win" and g["player_threes"]["actual"] == "3.0", g["player_threes"]  # 3 > 2.5
assert S.grade(rows, now=S.ts("2026-12-14T03:00:00Z")) == 0  # graded once only
v = S.view(now=S.ts("2026-12-14T03:00:00Z"))
assert v["summary"]["graded"] == 3 and v["summary"]["record"] == "2-1" and v["summary"]["units"] == 1.6, v["summary"]
assert v["logged_summary"]["record"] == "2-1" and v["logged_summary"]["avg_clv"] is not None, v["logged_summary"]
# the log tile splits ungraded plays into open (not settled) and void (player sat / no result)
t = S.summarise([{"result": x, "profit": p, "ev": "1", "clv": ""} for x, p in
                 [("win", "1"), ("loss", "-1"), ("push", "0"), ("", ""), ("", ""), ("void", "0"), ("no result", "")]])
assert (t["graded"], t["open"], t["void"]) == (3, 2, 2), t
# the sparkline covers the current Eastern month only; the tile stays all time
assert v["month"]["label"] == "December" and v["month"]["graded"] == 3 and v["month"]["units"] == 1.6, v["month"]
assert len(v["month"]["profits"]) == 3, v["month"]
# today's tile: plays whose game starts today, Eastern (Dec 14 03:00Z is still Dec 13 ET)
assert v["today"]["record"] == "2-1" and v["today"]["units"] == 1.6 and v["today"]["label"] == "Sun Dec 13", v["today"]
# the day runs to 3 AM Eastern, so games that finish after midnight stay on their day (Thomas, 2026-12-19)
v = S.view(now=S.ts("2026-12-14T07:59:00Z"))  # Mon Dec 14, 2:59 AM ET: still Sunday's plays
assert v["today"]["record"] == "2-1" and v["today"]["units"] == 1.6 and v["today"]["label"] == "Sun Dec 13", v["today"]
v = S.view(now=S.ts("2026-12-14T08:00:00Z"))  # 3 AM ET: a new day
assert v["today"]["n"] == 0 and v["today"]["label"] == "Mon Dec 14", v["today"]
from datetime import date
assert S.bet_day(S.ts("2026-12-19T05:30:00Z")) == date(2026, 12, 18)  # a 12:30 AM ET start is the night before's play
assert S.bet_day(S.ts("2026-12-19T08:00:00Z")) == date(2026, 12, 19)
assert S.bet_day(S.ts("2027-03-14T07:00:00Z")) == date(2027, 3, 14)  # clocks spring forward: still 3 AM local
assert S.bet_day(S.ts("2027-11-07T07:59:00Z")) == date(2027, 11, 6)  # clocks fall back: 2:59 AM EST is the day before
v = S.view(now=S.ts("2027-01-01T06:00:00Z"))  # Jan 1, 1 AM ET: still New Year's Eve, and December
assert v["month"]["label"] == "December" and v["today"]["label"] == "Thu Dec 31", (v["month"], v["today"])
v = S.view(now=S.ts("2027-01-01T08:00:00Z"))  # Jan 1, 3 AM ET: a new month
assert v["month"]["label"] == "January" and v["month"]["profits"] == [] and v["logged_summary"]["units"] == 1.6, v["month"]
assert v["today"]["graded"] == 0 and v["today"]["n"] == 0, v["today"]

# an old log with repeats keeps only the first hit of each play
old = {"x1": dict(rows[next(iter(rows))], id="x1", first_seen="2026-12-13T17:00:00Z", book="betmgm")}
merged = S.dedupe({**rows, **old})
assert len(merged) == 3 and "x1" in merged, merged.keys()
# the 5-minute poll flags only FanDuel, DraftKings and Fanatics (the 60 s loop adds the slow books, test_fast_loop.py);
# a book neither loop flags is dropped from an old log
r0 = rows[next(iter(rows))]
S.save_log({**rows, "y": dict(r0, id="y", book="betrivers", event_id="other")})
assert len(S.load_log()) == 3
game["bookmakers"].append(bk("betrivers", [ml(-150, 160)]))
assert not any(f["book"] == "betrivers" for f in S.scan_event(game, "game", NOW)[0])

c = S.ci95([1.0, 3.0] * 50)
assert c["n"] == 100 and c["mean"] == 2.0 and 1.79 < c["lo"] < 1.81 and 2.19 < c["hi"] < 2.21, c
assert S.ci95([1.0]) is None
fake = [{"clv": "2", "result": "win", "profit": "1"}, {"clv": "4", "result": "loss", "profit": "-1"}] * 150
sig = S.signal(fake)
assert sig["clv_verdict"] == "positive" and sig["clv"]["lo"] > 0 and sig["pl_verdict"] == "not_yet", sig
assert S.signal(fake[:20])["clv_verdict"] == "positive_early"
assert S.signal([])["clv_verdict"] == "waiting"

S.WEBHOOK_FILE = os.path.join(tmp, "hook")
assert S.webhook_file() is None
open(S.WEBHOOK_FILE, "w").write("https://hook.example/x\n")
assert S.webhook_file() == "https://hook.example/x"

# playable to: worst price still clearing the bar. fair 50% game (2%): decimal 2.04 -> +104; prop fair 60% (3%): -139.5 -> -139
assert S.playable(0.5, "game") == 104 and S.playable(0.6, "prop") == -139
for f, k in ((0.3, "game"), (0.55, "prop"), (0.7, "game")):
    p = S.playable(f, k)
    assert f * S.dec(p) - 1 >= S.MIN_EV[k] - 1e-9 and f * S.dec(p - 1 if p > 0 else p - 1) - 1 < S.MIN_EV[k] + 1e-9, (f, k, p)
assert any(f["value"] == "`+104`" for f in S.alert_embed(dict(sent_first, playable_to=104))["fields"])
hook = []
S.post, POST = (lambda url, m, what="": hook.append(m)), S.post
os.environ["STALE_WEBHOOK"] = "https://hook.example/alert"
ALERT([dict(sent_first, ev=e) for e in range(3, 15)])  # 12 plays: two messages, best EV first
assert [len(m["embeds"]) for m in hook] == [10, 2] and hook[0]["content"].startswith("12 new stale lines") and "EV +14.0%" in hook[0]["content"], hook
hook.clear()  # only plays a second sharp source agrees with are sent; the rest stay in the log only
ALERT([dict(sent_first, ev=5, confirm={"novig": 1.2}), dict(sent_first, ev=6, confirm={"novig": -0.8}),
       dict(sent_first, ev=7, confirm={"novig": -0.5, "betfair_ex_eu": 0.4}), dict(sent_first, ev=8, confirm={})])
assert [len(m["embeds"]) for m in hook] == [2] and hook[0]["content"].startswith("2 new stale lines") and "EV +7.0%" in hook[0]["content"], hook
hook.clear(); ALERT([dict(sent_first, confirm={"novig": -2.0})]); assert hook == [], hook  # all disagree: no message
del os.environ["STALE_WEBHOOK"]; S.post = POST
assert S.band_bar({"lo": 0.3, "hi": 1.9, "mean": 1.1}).index("┃") < S.band_bar({"lo": 0.3, "hi": 1.9, "mean": 1.1}).index("●")

ks = S.kelly_summary(S.load_log())
assert ks["graded"] == 3 and ks["sizing"]["flat_1u"]["pl"] == 1.6, ks
assert ks["sizing"]["half_kelly"]["staked"] * 2 == ks["sizing"]["full_kelly"]["staked"], ks
S.save_kelly(S.load_log()); assert os.path.exists(S.KELLY)

# daily results message: once a day from 9 AM Eastern to noon, on the daily webhook, else in the alerts channel
S.DAILY_STATE, S.DAILY_FILE = os.path.join(tmp, "daily.json"), os.path.join(tmp, "daily_hook")
S.BACKUPS = os.path.join(tmp, "backups")  # not the server's own folder: this test runs there too (test_backup_check.py)
posted = []
took = [True]  # whether Discord takes the post
S.post = lambda url, m, what="", png=None: posted.append((url, m)) or took[0]
GRADE = S.grade
S.grade = lambda rows, now=None: 0
rows = S.load_log()
hook, dw = S.WEBHOOK_FILE, os.environ.pop("DISCORD_WEBHOOK", None)
S.WEBHOOK_FILE = os.path.join(tmp, "none")
assert not S.daily(rows, now=S.ts("2026-12-14T15:00:00Z")) and not posted  # 10 AM ET but no webhook at all: nothing
S.WEBHOOK_FILE = hook
assert S.daily(rows, now=S.ts("2026-12-14T14:00:00Z")) and posted[0][0] == "https://hook.example/x"  # the alerts channel
os.remove(S.DAILY_STATE); posted.clear()
open(S.DAILY_FILE, "w").write("https://hook.example/daily\n")
assert not S.daily(rows, now=S.ts("2026-12-14T13:00:00Z"))  # 8 AM ET: too early
took[0] = False
assert not S.daily(rows, now=S.ts("2026-12-14T14:05:00Z"))  # Discord didn't take it: not marked sent
assert not os.path.exists(S.DAILY_STATE) and len(posted) == 1
took[0] = True
posted.clear()
assert S.daily(rows, now=S.ts("2026-12-14T15:00:00Z"))      # 10 AM ET Dec 14: reports Dec 13
assert not S.daily(rows, now=S.ts("2026-12-14T16:00:00Z"))  # once a day
assert len(posted) == 1 and posted[0][0] == "https://hook.example/daily", posted
assert not S.daily(rows, now=S.ts("2026-12-15T17:00:00Z"))  # noon: too late for the morning's message, tomorrow then
assert len(posted) == 1
m = posted[0][1]
day_e, all_e = m["embeds"]
assert "Sun Dec 13" in m["content"] and "2-1, +1.60u" in m["content"] and day_e["color"] == S.GREEN, m
assert "**Away ML** `+150` DraftKings" in day_e["description"] and {"name": "Units", "value": "`+1.60u`", "inline": True} in day_e["fields"], day_e
assert all_e["title"] == "All time" and all_e["fields"][0]["value"] == "`2-1`", all_e

# NHL props: graded from ESPN's hockey box score ("S" = shots on goal, points = G + A, goalie saves = SV)
NHLSUM = {"boxscore": {"players": [{"statistics": [
    {"labels": ["BS", "HT", "+/-", "TOI", "G", "YTDG", "A", "S", "SM", "SOG"], "athletes": [
        {"athlete": {"displayName": "Morgan Skater"}, "stats": ["2", "1", "-1", "17:43", "1", "11", "1", "4", "2", "0"]}]},
    {"labels": ["GA", "SA", "SV", "SV%", "TOI"], "athletes": [
        {"athlete": {"displayName": "Mike Goalie"}, "stats": ["4", "36", "32", ".889", "59:43"]}]}]},
    {"statistics": [{"labels": ["G", "A", "S"], "athletes": [{"athlete": {"displayName": "Other Team"}, "stats": ["0", "1", "2"]}]}]}]}}
NHLSB = {"events": [{"id": "77", "status": {"type": {"completed": True}},
                     "competitions": [{"competitors": [{"homeAway": "home", "team": {"displayName": "Carolina Hurricanes"}},
                                                       {"homeAway": "away", "team": {"displayName": "Boston Bruins"}}]}]}]}
S.espn = lambda path, league="basketball/nba": (NHLSB if path.startswith("/scoreboard") else NHLSUM) if league == "hockey/nhl" else None
b = S.box("Boston Bruins", "Carolina Hurricanes", "2026-12-14T00:10:00Z", "hockey/nhl")
assert b["morgan skater"]["S"] == 4 and b["morgan skater"]["PTS"] == 2 and b["mike goalie"]["SV"] == 32, b
base = dict(r0, sport="NHL", kind="prop", event_id="n1", game="Boston Bruins @ Carolina Hurricanes", result="", profit="",
            commence="2026-12-14T00:10:00Z", price="-110")
nrows = {"a": dict(base, id="a", market="player_shots_on_goal", player="Morgan Skater", pick="Over", point="3.5"),
         "b": dict(base, id="b", market="player_total_saves", player="Mike Goalie", pick="Over", point="27.5"),
         "c": dict(base, id="c", market="player_points", player="Morgan Skater", pick="Under", point="1.5")}
S.grade = GRADE
assert S.grade(nrows, now=S.ts("2026-12-14T06:00:00Z")) == 3
assert [nrows[k]["result"] for k in "abc"] == ["win", "win", "loss"], nrows

# NFL props: ESPN keys per group; a player missing from a group had 0 of it
NFLSUM = {"boxscore": {"players": [{"statistics": [
    {"name": "passing", "labels": ["C/ATT", "YDS", "TD"], "keys": ["completions/passingAttempts", "passingYards", "passingTouchdowns"],
     "athletes": [{"athlete": {"displayName": "Joe Passer"}, "stats": ["23/38", "281", "2"]}]},
    {"name": "rushing", "labels": ["CAR", "YDS"], "keys": ["rushingAttempts", "rushingYards"],
     "athletes": [{"athlete": {"displayName": "Joe Passer"}, "stats": ["3", "12"]},
                  {"athlete": {"displayName": "Rb Runner"}, "stats": ["18", "77"]}]},
    {"name": "receiving", "labels": ["REC", "YDS"], "keys": ["receptions", "receivingYards"],
     "athletes": [{"athlete": {"displayName": "Rb Runner"}, "stats": ["3", "21"]}]}]},
    {"statistics": [{"name": "rushing", "labels": ["CAR"], "keys": ["rushingAttempts"], "athletes": [
        {"athlete": {"displayName": "Other Team"}, "stats": ["5"]}]}]}]}}
NFLSB = {"events": [{"id": "88", "status": {"type": {"completed": True}},
                     "competitions": [{"competitors": [{"homeAway": "home", "team": {"displayName": "Los Angeles Chargers"}},
                                                       {"homeAway": "away", "team": {"displayName": "Denver Broncos"}}]}]}]}
S.espn = lambda path, league="basketball/nba": (NFLSB if path.startswith("/scoreboard") else NFLSUM) if league == "football/nfl" else None
b = S.box("Denver Broncos", "Los Angeles Chargers", "2026-12-18T01:15:00Z", "football/nfl")
assert b["joe passer"]["passing.passingYards"] == 281 and b["joe passer"]["passing.passingAttempts"] == 38, b
assert b["rb runner"]["RUSHREC"] == 98 and b["joe passer"]["RUSHREC"] == 12, b
base = dict(base, sport="NFL", event_id="f1", game="Denver Broncos @ Los Angeles Chargers", commence="2026-12-18T01:15:00Z")
frows = {"a": dict(base, id="a", market="player_pass_yds", player="Joe Passer", pick="Over", point="265.5"),
         "b": dict(base, id="b", market="player_receptions", player="Joe Passer", pick="Under", point="0.5"),
         "c": dict(base, id="c", market="player_rush_reception_yds", player="Rb Runner", pick="Over", point="99.5"),
         "d": dict(base, id="d", market="player_rush_yds", player="Not Playing", pick="Over", point="9.5")}
# not in the box score: ESPN's game roster decides (took_field, test_quiet_failures.py); here he never got on the field
NFLSB["events"][0]["competitions"][0]["competitors"][0]["team"]["id"], NFLSB["events"][0]["competitions"][0]["competitors"][1]["team"]["id"] = "24", "7"
S.espn_core = lambda url: ({"entries": [{"valid": False, "displayName": "Playing", "athlete": {"$ref": S.NFL_CORE + "seasons/2026/athletes/9"}}]}
                           if url.endswith("/roster") else {"fullName": "Not Playing"})
assert S.grade(frows, now=S.ts("2026-12-18T07:00:00Z")) == 4
assert [frows[k]["result"] for k in "abcd"] == ["win", "win", "loss", "void"], frows

# a play with no second sharp source quoting the line is never flagged, and is dropped from an old log
lone = {"id": "g9", "commence_time": "2026-12-13T21:00:00Z", "home_team": "Home", "away_team": "Away",
        "bookmakers": [bk("pinnacle", [tot(220.5, -110, -100)]), bk("draftkings", [tot(220.5, 110, -130)])]}
assert S.scan_event(lone, "game", NOW)[0] == []
lone["bookmakers"].append(bk("novig", [tot(220.5, -104, -104)]))
assert len(S.scan_event(lone, "game", NOW)[0]) == 1
S.save_log({"k": dict(r0, id="k", confirm='{"novig": 1.0}'), "n": dict(r0, id="n", event_id="zz", confirm="{}")})
assert list(S.load_log()) == ["k"]

# a play where every second sharp source quoting the line sees no edge at this price is never flagged (2026-12-17)
lone["bookmakers"][-1] = bk("novig", [tot(220.5, 105, -125)])  # Novig fair on Over ~46%: DK +110 is -EV there
fl, _ = S.scan_event(lone, "game", NOW)
assert fl == [], fl
lone["bookmakers"].append(bk("circasports", [tot(220.5, -104, -104)]))  # Circa agrees: one agreeing source is enough
fl, _ = S.scan_event(lone, "game", NOW)
assert len(fl) == 1 and fl[0]["confirm"]["novig"] < 0 < fl[0]["confirm"]["circasports"], fl
# disagree plays already logged move out of the log into DISAGREE_CSV, kept with their results, never deleted
S.save_log({"k": dict(r0, id="k", confirm='{"novig": 1.0, "betfair_ex_eu": -2.0}'),
            "d": dict(r0, id="d", event_id="dd", confirm='{"novig": -1.0, "betfair_ex_eu": -0.5}', result="loss", profit="-1")})
assert list(S.load_log()) == ["k"]
import csv
with open(S.DISAGREE_CSV, newline="", encoding="utf-8") as f:
    kept = {r["id"]: r for r in csv.DictReader(f)}
assert set(kept) == {"d"} and kept["d"]["profit"] == "-1", kept
S.save_log(S.load_log())
S.load_log()
with open(S.DISAGREE_CSV, newline="", encoding="utf-8") as f:
    assert len(list(csv.DictReader(f))) == 1

# a pull that comes back after the start holds in-play prices: the 5-minute poll (live clock) doesn't scan it, log
# it, alert it or take it as the close (it used to check the start against the time the poll began)
import types
TIP = NOW + 600
clock = [TIP - 5]
TIME, S.time = S.time, types.SimpleNamespace(time=lambda: clock[0], sleep=lambda s: None)
tipoff = dict(prop_ev, id="e9", commence_time=S.iso(TIP))


def late_get(path, **p):
    if path == "basketball_nba/events":
        return [{k: tipoff[k] for k in ("id", "commence_time", "home_team", "away_team")}]
    if path == "basketball_nba/events/e9/odds":
        clock[0] = TIP + 2  # the pull returns 2 s after tip-off
        return tipoff
    return []


S.get, sent[:] = late_get, []
under = dict(r0, id="u9", event_id="e9", kind="prop", market="player_threes", player="A Player", pick="Under",
             point="2.5", price="-140", commence=S.iso(TIP), close_fair="0.4", clv="-3.0", result="", profit="")
late_rows = {"u9": under}
S.poll(late_rows)
S.time = TIME
assert list(late_rows) == ["u9"] and not any(sent), (list(late_rows), sent)  # the DK Over +110: not a play
assert under["close_fair"] == "0.4" and under["clv"] == "-3.0", under  # the close stays the last pre-game one

# Discord rate limit (429: nothing was posted): wait as Discord asks and send again, so a new play's alert isn't lost
# (it is logged, so it would never be alerted again). Other errors may have been delivered: not sent twice.
import io, json, socket, urllib.error, urllib.request
tries, waits, fail = [], [], []


def fake_open(req, timeout=None):
    tries.append(json.loads(req.data))
    if fail:
        raise fail.pop(0)
    return io.BytesIO(b"")


def rate_limited(after):
    return urllib.error.HTTPError("https://hook.example/alert", 429, "Too Many Requests", {},
                                  io.BytesIO(json.dumps({"retry_after": after}).encode()))


OPEN, urllib.request.urlopen = urllib.request.urlopen, fake_open
S.time = types.SimpleNamespace(time=TIME.time, sleep=waits.append)
fail[:] = [rate_limited(0.4)]
POST("https://hook.example/alert", {"content": "New stale line"})
assert len(tries) == 2 and tries[1] == {"content": "New stale line", "allowed_mentions": {"parse": []}} and waits == [0.4], (tries, waits)
tries.clear(); waits.clear()
fail[:] = [rate_limited(45), rate_limited(1), rate_limited(1)]  # still limited after two waits: given up, logged
POST("https://hook.example/alert", "x")
assert len(tries) == 3 and waits == [10.0, 1.0], (tries, waits)
tries.clear(); waits.clear()
fail[:] = [socket.timeout("timed out")]
POST("https://hook.example/alert", "x")
assert len(tries) == 1 and waits == [], (tries, waits)
S.time, urllib.request.urlopen = TIME, OPEN

# prop close once FanDuel moves its line off our number (2.5 threes to 3.5): its new line moved back to 2.5 with the
# count model, not the last FanDuel price seen at 2.5
assert S.shift_fair(0.4, 3.5, 2.5, 1.1) > 0.4 > S.shift_fair(0.4, 3.5, 4.5, 1.1)  # an easier line, a likelier over
assert abs(S.shift_fair(S.shift_fair(0.4, 265.5, 255.5, 24.0), 255.5, 265.5, 24.0) - 0.4) < 1e-6  # yards: above 150
ov = dict(r0, id="pc1", event_id="pc", kind="prop", sport="NBA", market="player_threes", player="A Player", pick="Over",
          point="2.5", price="110", commence="2026-12-20T00:00:00Z", close_fair="0.55", close_at="2026-12-19T20:00:00Z",
          clv="15.5", close_point="")
un = dict(ov, id="pc2", pick="Under", price="-105")
gl = dict(ov, id="pc3", kind="game", market="spreads", player="", pick="Home", point="-3.5")  # a game line, same event
moved = {"id": "pc", "commence_time": "2026-12-20T00:00:00Z", "home_team": "Home", "away_team": "Away",
         "bookmakers": [bk("fanduel", [("player_threes", [
             {"name": "Over", "description": "A Player", "point": 3.5, "price": 150},
             {"name": "Under", "description": "A Player", "point": 3.5, "price": -190},
             {"name": "Over", "description": "B Player", "point": 2.5, "price": -110},
             {"name": "Under", "description": "B Player", "point": 2.5, "price": -110}])])]}
pc = {r["id"]: dict(r) for r in (ov, un, gl)}
S.record(pc, moved, "NBA", "prop", [], S.quotes(moved, "prop"), S.ts("2026-12-19T23:50:00Z"))
f35 = S.devig(S.imp(150), S.imp(-190))
f25 = S.shift_fair(f35, 3.5, 2.5, S.PROP_DISP[("NBA", "player_threes")])
assert f25 > f35 and abs(float(pc["pc1"]["close_fair"]) - round(f25, 4)) < 1e-9, pc["pc1"]
assert pc["pc1"]["close_point"] == 3.5 and pc["pc1"]["close_at"] == "2026-12-19T23:50:00Z"
assert abs(float(pc["pc1"]["clv"]) - round(100 * (f25 * S.dec(110) - 1), 2)) < 1e-9
assert abs(float(pc["pc2"]["close_fair"]) - round(1 - f25, 4)) < 1e-9 and pc["pc2"]["close_point"] == 3.5, pc["pc2"]
assert pc["pc3"]["close_fair"] == "0.55" and pc["pc3"]["clv"] == "15.5"  # a props pull never touches a game line
# FanDuel back at our number: its own price again, no shift
back = dict(moved, bookmakers=[bk("fanduel", [("player_threes", [
    {"name": "Over", "description": "A Player", "point": 2.5, "price": -130},
    {"name": "Under", "description": "A Player", "point": 2.5, "price": 100}])])])
S.record(pc, back, "NBA", "prop", [], S.quotes(back, "prop"), S.ts("2026-12-19T23:55:00Z"))
assert abs(float(pc["pc1"]["close_fair"]) - round(S.devig(S.imp(-130), S.imp(100)), 4)) < 1e-9
assert pc["pc1"]["close_point"] == 2.5
# a stat with no count model, or no FanDuel line for the player: the close stays as it was
assert S.prop_close(S.quotes(moved, "prop")["fanduel"], ("player_threes", "C Player", "Over", 2.5), "NBA") == (None, None)
assert S.prop_close(S.quotes(moved, "prop")["fanduel"], ("player_threes", "A Player", "Over", 2.5), "WNBA") == (None, None)
print("ok")
