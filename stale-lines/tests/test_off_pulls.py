"""Offline test for not pulling the switched-off markets (Thomas, 2026-12-21: "Stop pulling them"): the game-line pulls
of both loops leave out NFL moneylines (unless the Kalshi paper bot runs: it prices them), each game's alternate-line
pull leaves out its sport's off ladders, and a game with a logged play on a market keeps that market's ladder, so the
close of a main-line play whose number the sharp moved off still comes from the ladder. Fake Odds API, temp files."""
import os, shutil, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.MORE_SPORTS = S.KALSHI_BOT = S.SHADOW_PIN = False
S.LOG_CSV, S.BOARD, S.LOG, S.KELLY, S.OTHER_CSV, S.DISAGREE_CSV, S.OFF_CSV, S.CREDITS = (
    os.path.join(tmp, f) for f in ("f.csv", "b.json", "l.log", "k.json", "o.csv", "d.csv", "off.csv", "c.json"))
S.alert = lambda new: None
NOW = S.ts("2026-12-21T23:00:00Z")
UP = "2026-12-21T22:59:00Z"
START = NOW + 1800  # all four games tip in 30 min: alternate pulls every 60 s
for sk in S.PROPS:
    S.EVENTS[sk] = (NOW, [])
assert S.OFF_MARKETS == {("NCAAB", "alternate_spreads"), ("NCAAB", "alternate_team_totals"),
                         ("NBA", "alternate_spreads"), ("NFL", "h2h"), ("NFL", "alternate_totals"),
                         ("NHL", "alternate_team_totals")}

# ---- pulled(): which markets each pull asks for
assert S.pulled("NFL", S.GAME_MARKETS) == ["spreads", "totals"]
for sport in ("NBA", "NHL", "NCAAB", "NCAAF"):
    assert S.pulled(sport, S.GAME_MARKETS) == ["h2h", "spreads", "totals"], sport
assert S.pulled("EPL", ["h2h"]) == ["h2h"]
want = {"NCAAB": ["alternate_totals", "team_totals"],
        "NBA": ["alternate_totals", "team_totals", "alternate_team_totals"],
        "NFL": ["alternate_spreads", "team_totals", "alternate_team_totals"],
        "NHL": ["alternate_spreads", "alternate_totals", "team_totals"],
        "NCAAF": S.ALT_MARKETS}
for sport, w in want.items():
    assert S.pulled(sport, S.ALT_MARKETS, set(), "g") == w, (sport, S.pulled(sport, S.ALT_MARKETS, set(), "g"))
# a logged play keeps its market's ladder for that game only
assert S.pulled("NCAAB", S.ALT_MARKETS, {("g", "spreads")}, "g") == ["alternate_spreads", "alternate_totals", "team_totals"]
assert S.pulled("NCAAB", S.ALT_MARKETS, {("g", "team_totals")}, "g") == ["alternate_totals", "team_totals",
                                                                          "alternate_team_totals"]
assert S.pulled("NCAAB", S.ALT_MARKETS, {("other", "spreads")}, "g") == ["alternate_totals", "team_totals"]
assert S.pulled("NBA", S.ALT_MARKETS, {("g", "spreads")}, "g") == S.ALT_MARKETS
assert S.pulled("NFL", S.ALT_MARKETS, {("g", "totals")}, "g") == S.ALT_MARKETS
assert S.pulled("NHL", S.ALT_MARKETS, {("g", "team_totals")}, "g") == S.ALT_MARKETS
assert S.pulled("NFL", S.GAME_MARKETS, {("g", "h2h")}, "g") == S.GAME_MARKETS  # (none logged since Dec 20)

# ---- NFL moneylines while the Kalshi paper bot runs (it prices them); not while it's paused or off
os.environ.pop("KALSHI_PAPER_OFF", None)
import kalshi_bot as K
K.KILL = os.path.join(tmp, "KILL")
S.KALSHI_BOT = True
assert S.bot_live() and S.pulled("NFL", S.GAME_MARKETS) == ["h2h", "spreads", "totals"]
assert S.pulled("NFL", S.ALT_MARKETS, set(), "g") == want["NFL"]  # its alternate totals: not for the bot
open(K.KILL, "w").close()  # paused (as since 2026-12-17)
assert not S.bot_live() and S.pulled("NFL", S.GAME_MARKETS) == ["spreads", "totals"]
os.remove(K.KILL)
S.KALSHI_BOT = False
assert not S.bot_live() and S.pulled("NFL", S.GAME_MARKETS) == ["spreads", "totals"]


# ---- the real loops against a fake Odds API
def bk(key, markets):
    return {"key": key, "last_update": UP, "markets": [{"key": m, "last_update": UP, "outcomes": o} for m, o in markets]}


def ou(mkt, pairs, team=None):  # pairs: (point, over, under)
    d = {"description": team} if team else {}
    return (mkt, [o for pt, ov, un in pairs for o in ({"name": "Over", "point": pt, "price": ov, **d},
                                                       {"name": "Under", "point": pt, "price": un, **d})])


def sp(mkt, pairs):  # pairs: (home point, home price, away price)
    return (mkt, [o for pt, h, a in pairs for o in ({"name": "Home", "point": pt, "price": h},
                                                     {"name": "Away", "point": -pt, "price": a})])


def ev(i, sk, books):
    return {"id": i, "sport_key": sk, "commence_time": S.iso(START), "home_team": "Home", "away_team": "Away",
            "bookmakers": books}


SKS = {"n1": "americanfootball_nfl", "c1": "basketball_ncaab", "b1": "basketball_nba", "h1": "icehockey_nhl"}
# main lines, all square (no flags): Pinnacle and FanDuel quote each game
main = {i: ev(i, sk, [bk("pinnacle", [sp("spreads", [(-3.5, -105, -105)]), ou("totals", [(45.5, -105, -105)])]),
                      bk("fanduel", [sp("spreads", [(-3.5, -110, -110)]), ou("totals", [(45.5, -110, -110)])])])
        for i, sk in SKS.items()}
# NFL alternate pull: Pinnacle's alternate totals ladder holds 44.5 (its main line is 45.5)
n1_alt = ev("n1", SKS["n1"], [bk("pinnacle", [ou("alternate_totals", [(44.5, 120, -140)])])])
feeds = {f"{sk}/odds": [main[i]] for i, sk in SKS.items()}
feeds["americanfootball_nfl/events/n1/odds"] = n1_alt
calls = []


def fake_get(path, **p):
    calls.append((path, p.get("markets")))
    return {} if "/events/" in path and path not in feeds else feeds.get(path, [])


S.get = fake_get
rows = {}
S.fast_poll(rows, now=NOW)
game_calls = {c[0]: c[1] for c in calls if c[0].endswith("/odds") and "/events/" not in c[0]}
assert game_calls == {"basketball_nba/odds": "h2h,spreads,totals", "americanfootball_nfl/odds": "spreads,totals",
                      "icehockey_nhl/odds": "h2h,spreads,totals", "basketball_ncaab/odds": "h2h,spreads,totals"}, game_calls

calls.clear()
S.fast_poll(rows, now=NOW + 2)  # game lines not due yet: the alternate pulls
alt = {c[0].split("/")[2]: c[1] for c in calls if "/events/" in c[0]}
assert alt == {i: ",".join(want[S.SPORTS[sk]]) for i, sk in SKS.items()}, alt

# plays get logged on the main lines: those games keep those ladders, the other games don't
S.NEW.clear()
EMPTY = {"_links": {}, "_pages": {}}


def flag(market, pick, point, player=""):
    return {"key": (market, player, pick, point), "book": "fanduel", "price": 110, "fair": 0.5, "ev": 0.05,
            "confirm": {"novig": 4.0}, "book_age": 5, "sharp_age": 5, "market": market, "player": player,
            "pick": pick, "point": point, "link": ""}


S.record(rows, main["n1"], "NFL", "game", [flag("totals", "Under", 44.5)], EMPTY, NOW + 3, SKS["n1"])
S.record(rows, main["c1"], "NCAAB", "game", [flag("spreads", "Away", 3.5)], EMPTY, NOW + 3, SKS["c1"])
S.record(rows, main["h1"], "NHL", "game", [flag("team_totals", "Over", 3.5, "Home")], EMPTY, NOW + 3, SKS["h1"])
r_n = next(r for r in rows.values() if r["event_id"] == "n1")
assert not r_n.get("close_fair")
calls.clear()
S.fast_poll(rows, now=NOW + 2 + 61)
alt = {c[0].split("/")[2]: c[1] for c in calls if "/events/" in c[0]}
assert alt == {"n1": ",".join(S.ALT_MARKETS), "c1": "alternate_spreads,alternate_totals,team_totals",
               "h1": ",".join(S.ALT_MARKETS), "b1": ",".join(want["NBA"])}, alt
# the NFL Under 44.5's close: Pinnacle moved its main total to 45.5, so its ladder at 44.5 prices the close
f = S.devig(S.imp(-140), S.imp(120))
assert abs(float(r_n["close_fair"]) - round(f, 4)) < 1e-9, r_n
assert abs(float(r_n["clv"]) - round(100 * (f * S.dec(110) - 1), 2)) < 1e-9, r_n

# ---- the 5-minute poll's game-line pulls leave out NFL moneylines too
S.FAST_CACHE.clear()
calls.clear()
S.poll(rows, now=NOW + 300)
game_calls = {c[0]: c[1] for c in calls if c[0].endswith("/odds") and "/events/" not in c[0]}
assert game_calls["americanfootball_nfl/odds"] == "spreads,totals", game_calls
assert game_calls["basketball_nba/odds"] == "h2h,spreads,totals", game_calls
shutil.rmtree(tmp, ignore_errors=True)
print("ok")
