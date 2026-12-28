"""Offline test for the switched-off markets: the six of 2026-12-20 (Thomas; NCAAB alt spreads and alt team totals, NBA
alt spreads, NFL moneylines and alt totals, NHL alt team totals) and the twenty with a negative ROI on the CLV tab on
2026-12-28 (Thomas) are never logged, alerted or put on the board; every other market of those sports still is; an off alternate line doesn't block its side's main line; plays logged in them
before are moved out of the log into OFF_CSV (kept, not deleted), so no total counts them. Temp files, no network."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.MORE_SPORTS = S.KALSHI_BOT = S.SHADOW_PIN = False
S.LOG_CSV, S.BOARD, S.LOG, S.KELLY, S.OTHER_CSV, S.DISAGREE_CSV, S.OFF_CSV = (
    os.path.join(tmp, f) for f in ("f.csv", "b.json", "l.log", "k.json", "o.csv", "d.csv", "off.csv"))
S.get = lambda *a, **k: (_ for _ in ()).throw(AssertionError("no network in this test"))
NOW = S.ts("2026-12-21T18:00:00Z")
UP = "2026-12-21T17:59:00Z"

FIRST = {("NCAAB", "alternate_spreads"), ("NCAAB", "alternate_team_totals"), ("NBA", "alternate_spreads"),
         ("NFL", "h2h"), ("NFL", "alternate_totals"), ("NHL", "alternate_team_totals")}  # Thomas, 2026-12-20
NEGATIVE = {("NFL", "player_receptions"), ("NFL", "alternate_spreads"), ("NFL", "player_pass_tds"),  # Thomas, 2026-12-28
            ("NFL", "alternate_team_totals"), ("NFL", "player_reception_yds"), ("NFL", "player_rush_yds"),
            ("NHL", "alternate_spreads"), ("NHL", "player_shots_on_goal"), ("NHL", "spreads"), ("NHL", "h2h"),
            ("NHL", "totals"), ("NHL", "alternate_totals"), ("NBA", "alternate_totals"), ("NCAAF", "h2h"),
            ("NCAAF", "alternate_team_totals"), ("EFL Champ", "h2h"), ("EPL", "h2h"), ("Serie A", "h2h"),
            ("Bundesliga", "h2h"), ("La Liga 2", "h2h")}
assert len(NEGATIVE) == 20 and S.OFF_MARKETS == FIRST | NEGATIVE, S.OFF_MARKETS ^ (FIRST | NEGATIVE)
# every name on the list is one the scanner uses (a typo would switch nothing off)
sports = {**{v: S.GAME_MARKETS + S.ALT_MARKETS for v in S.SPORTS.values()}, **{n: m + S.ALT_MARKETS for n, m in S.MORE.values()}}
for c in S.PROPS.values():
    sports[c["sport"]] = sports[c["sport"]] + c["markets"]
assert all(m in sports[sp] for sp, m in S.OFF_MARKETS)
assert S.ALT_MARKETS == ["alternate_spreads", "alternate_totals", "team_totals", "alternate_team_totals"]  # the full
# lists; since 2026-12-21 the off markets are left out of each pull (pulled(); test_off_pulls.py)
assert S.GAME_MARKETS == ["h2h", "spreads", "totals"]


def game(i):
    return {"id": i, "commence_time": S.iso(NOW + 3600), "home_team": "Home", "away_team": "Away"}


def flag(market, pick="Home", point=-3.5, player="", book="fanduel"):
    key = (market, player, pick, point)
    return {"key": key, "book": book, "price": 110, "fair": 0.5, "ev": 0.05, "confirm": {"novig": 4.0},
            "book_age": 5, "sharp_age": 5, "market": market, "player": player, "pick": pick, "point": point, "link": ""}


EMPTY = {"_links": {}, "_pages": {}}

# ---- which (sport, market) pairs log a play
cases = {  # (sport, kind, market, pick, point, player): logged?
    ("NCAAB", "game", "alternate_spreads", "Home", -3.5, ""): False,
    ("NCAAB", "game", "alternate_team_totals", "Over", 70.5, "Home"): False,
    ("NCAAB", "game", "alternate_totals", "Over", 150.5, ""): True,
    ("NCAAB", "game", "team_totals", "Under", 70.5, "Away"): True,
    ("NCAAB", "game", "spreads", "Away", 3.5, ""): True,
    ("NCAAB", "game", "h2h", "Away", None, ""): True,
    ("NBA", "game", "alternate_spreads", "Home", -3.5, ""): False,
    ("NBA", "game", "alternate_team_totals", "Over", 110.5, "Home"): True,
    ("NBA", "game", "alternate_totals", "Over", 220.5, ""): False,
    ("NBA", "game", "totals", "Over", 220.5, ""): True,
    ("NBA", "game", "h2h", "Away", None, ""): True,
    ("NBA", "prop", "player_points", "Over", 20.5, "Some Player"): True,
    ("NFL", "game", "h2h", "Home", None, ""): False,
    ("NFL", "game", "alternate_totals", "Over", 48.5, ""): False,
    ("NFL", "game", "totals", "Under", 44.5, ""): True,
    ("NFL", "game", "spreads", "Away", 3.5, ""): True,
    ("NFL", "game", "alternate_spreads", "Away", 7.5, ""): False,
    ("NFL", "game", "alternate_team_totals", "Under", 21.5, "Away"): False,
    ("NFL", "game", "team_totals", "Under", 21.5, "Away"): True,
    ("NFL", "prop", "player_receptions", "Under", 4.5, "Some Receiver"): False,
    ("NFL", "prop", "player_pass_tds", "Under", 1.5, "Some Passer"): False,
    ("NFL", "prop", "player_reception_yds", "Under", 50.5, "Some Receiver"): False,
    ("NFL", "prop", "player_rush_yds", "Over", 60.5, "Some Runner"): False,
    ("NFL", "prop", "player_pass_yds", "Over", 240.5, "Some Passer"): True,
    ("NHL", "game", "alternate_team_totals", "Under", 3.5, "Home"): False,
    ("NHL", "game", "alternate_spreads", "Home", 1.5, ""): False,
    ("NHL", "game", "alternate_totals", "Under", 6.5, ""): False,
    ("NHL", "game", "h2h", "Away", None, ""): False,
    ("NHL", "game", "spreads", "Home", -1.5, ""): False,
    ("NHL", "game", "totals", "Under", 6.5, ""): False,
    ("NHL", "game", "team_totals", "Under", 3.5, "Home"): True,
    ("NHL", "prop", "player_shots_on_goal", "Under", 2.5, "Some Skater"): False,
    ("NHL", "prop", "player_total_saves", "Under", 27.5, "Some Goalie"): True,
    ("NCAAF", "game", "h2h", "Home", None, ""): False,
    ("NCAAF", "game", "spreads", "Home", -7.5, ""): True,
    ("NCAAF", "game", "alternate_spreads", "Away", 7.5, ""): True,
    ("NCAAF", "game", "alternate_team_totals", "Over", 28.5, "Home"): False,
    ("EPL", "game", "h2h", "Draw", None, ""): False,
    ("EFL Champ", "game", "h2h", "Home", None, ""): False,
    ("Serie A", "game", "h2h", "Home", None, ""): False,
    ("Bundesliga", "game", "h2h", "Home", None, ""): False,
    ("La Liga 2", "game", "h2h", "Home", None, ""): False,
    ("La Liga", "game", "h2h", "Home", None, ""): True,
    ("Eredivisie", "game", "h2h", "Home", None, ""): True,
}
rows = {}
for n, ((sport, kind, mkt, pick, pt, player), want) in enumerate(cases.items()):
    S.NEW.clear()
    board = S.record(rows, game(f"g{n}"), sport, kind, [flag(mkt, pick, pt, player)], EMPTY, NOW)
    logged = [r for r in rows.values() if r["event_id"] == f"g{n}"]
    assert bool(logged) == want, (sport, mkt, logged)
    assert bool(S.NEW) == want, (sport, mkt, "alert")  # an off market is never alerted
    assert bool(board) == want, (sport, mkt, "board")  # ... nor shown on the board
    if want:
        assert logged[0]["sport"] == sport and logged[0]["market"] == mkt

# ---- an off alternate line doesn't take its side's play: the main line logs it later
S.NEW.clear()
rows2 = {}
S.record(rows2, game("nba1"), "NBA", "game", [flag("alternate_spreads", "Home", -5.5)], EMPTY, NOW, feed="alt")
assert not rows2
S.record(rows2, game("nba1"), "NBA", "game", [flag("spreads", "Home", -3.5)], EMPTY, NOW + 20)
assert [(r["market"], r["pick"]) for r in rows2.values()] == [("spreads", "Home")]
assert len(S.NEW) == 1
# the same off market at the same time as an on one in one pull: only the on one
S.NEW.clear()
rows3 = {}
S.record(rows3, game("nfl1"), "NFL", "game", [flag("h2h", "Home", None), flag("spreads", "Away", 3.5)], EMPTY, NOW)
assert [r["market"] for r in rows3.values()] == ["spreads"] and len(S.NEW) == 1

# ---- plays logged before the switch: moved out of the log into OFF_CSV, every other play stays
def logged_before(cases):
    out = {}
    saved, S.OFF_MARKETS = S.OFF_MARKETS, set()
    for n, (sport, kind, mkt, pick, pt, player) in enumerate(cases):
        S.record(out, game(f"old{n}"), sport, kind, [flag(mkt, pick, pt, player)], EMPTY, NOW - 86400 - 3600 + n)
    S.OFF_MARKETS = saved
    return out


old = logged_before([("NFL", "game", "h2h", "Home", None, ""), ("NCAAB", "game", "alternate_spreads", "Home", -3.5, ""),
                     ("NCAAB", "game", "alternate_team_totals", "Over", 70.5, "Home"),
                     ("NBA", "game", "alternate_spreads", "Away", 4.5, ""), ("NFL", "game", "alternate_totals", "Over", 48.5, ""),
                     ("NHL", "game", "alternate_team_totals", "Under", 3.5, "Home"),
                     ("NBA", "game", "alternate_team_totals", "Over", 110.5, "Home"), ("NFL", "game", "spreads", "Away", 3.5, ""),
                     ("NCAAB", "game", "alternate_totals", "Over", 150.5, ""), ("NHL", "prop", "player_total_saves", "Under", 27.5, "G")])
assert len(old) == 10
for r in old.values():  # graded, as they would be by now
    r["result"], r["profit"], r["clv"] = "win", 1.1, 2.0
S.save_log(old)
back = S.load_log()
assert {(r["sport"], r["market"]) for r in back.values()} == {
    ("NBA", "alternate_team_totals"), ("NFL", "spreads"), ("NCAAB", "alternate_totals"), ("NHL", "player_total_saves")}, back
import csv
with open(S.OFF_CSV, newline="", encoding="utf-8") as f:
    moved = list(csv.DictReader(f))
assert {(r["sport"], r["market"]) for r in moved} == FIRST, moved  # kept, not deleted, with their results
assert all(r["result"] == "win" and r["profit"] == "1.1" for r in moved)
assert not {r["id"] for r in moved} & set(back)
S.save_log(back)  # the next save writes the log without them
with open(S.LOG_CSV, newline="", encoding="utf-8") as f:
    assert len(list(csv.DictReader(f))) == 4
assert len(S.load_log()) == 4  # loading again moves nothing twice
with open(S.OFF_CSV, newline="", encoding="utf-8") as f:
    assert len(list(csv.DictReader(f))) == 6
s4 = S.summarise(list(S.load_log().values()))
assert s4["n"] == 4 and s4["record"] == "4-0", s4  # the totals no longer count them

# ---- the twenty of 2026-12-28, logged and graded until then: off the CLV tab, and added to the plays in OFF_CSV
import clv as C
more = logged_before([(sp, "prop" if m.startswith("player_") else "game", m, "Over", 1.5, "P") for sp, m in sorted(NEGATIVE)])
assert len(more) == 20
for n, r in enumerate(more.values()):
    r["id"], r["event_id"], r["result"], r["profit"], r["clv"] = f"neg{n}", f"neg{n}", "loss", -1.0, 1.0
open_play = next(r for r in more.values() if r["sport"] == "EPL")  # one not graded yet goes too
open_play["result"], open_play["profit"] = "", ""
S.save_log({**S.load_log(), **more})
card = {r["market"] for r in C.stale(NOW + 7200)}  # once the games have started
assert card == {"NBA Alt team total", "NFL Spread", "NCAAB Alt total", "NHL Saves"}, card
with open(S.OFF_CSV, newline="", encoding="utf-8") as f:
    moved = {r["id"]: r for r in csv.DictReader(f)}
assert len(moved) == 26 and {(r["sport"], r["market"]) for r in moved.values()} == S.OFF_MARKETS, len(moved)
assert sum(r["result"] == "loss" for r in moved.values()) == 19 and moved[open_play["id"]]["result"] == ""

# ---- the real pipeline: scan_event finds both, record keeps the NFL spread and drops the NFL moneyline
def bk(key, markets):
    return {"key": key, "last_update": UP, "markets": [{"key": m, "last_update": UP, "outcomes": o} for m, o in markets]}


ml = lambda h, a: ("h2h", [{"name": "Home", "price": h}, {"name": "Away", "price": a}])
sp = lambda h, a: ("spreads", [{"name": "Home", "point": -3.5, "price": h}, {"name": "Away", "point": 3.5, "price": a}])
nfl = {**game("nfl3"), "bookmakers": [bk("pinnacle", [ml(-150, 130), sp(-105, -105)]),
                                      bk("novig", [ml(-145, 135), sp(-102, -102)]),
                                      bk("fanduel", [ml(-160, 160), sp(110, -135)])]}
flags, q = S.scan_event(nfl, "game", NOW)
assert {f["market"] for f in flags} == {"h2h", "spreads"}, flags  # the pull and pricing still see both
S.NEW.clear()
rows4 = {}
S.record(rows4, nfl, "NFL", "game", flags, q, NOW)
assert [(r["market"], r["pick"]) for r in rows4.values()] == [("spreads", "Home")], rows4
assert [n["market"] for n in S.NEW] == ["spreads"]
# the same game as college basketball: the moneyline is still on there
S.NEW.clear()
rows5 = {}
S.record(rows5, nfl, "NCAAB", "game", flags, q, NOW)
assert {r["market"] for r in rows5.values()} == {"h2h", "spreads"}
print("ok")
