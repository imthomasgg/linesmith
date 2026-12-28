"""Offline test for not pulling the switched-off markets (Thomas, 2026-12-21: "Stop pulling them"): the game-line pulls
of both loops leave out NFL moneylines (unless the Kalshi paper bot runs: it prices them), each game's alternate-line
pull leaves out its sport's off ladders, and a game with a logged play on a market keeps that market's ladder, so the
close of a main-line play whose number the sharp moved off still comes from the ladder. Since 2026-12-28 (Thomas: the
markets with a negative ROI) the off props are left out of the prop pulls, and a pull with no market left isn't made: the
NHL's game lines and five soccer leagues; NHL team totals, still on, go by the free events list. Fake Odds API, temp files."""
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

# ---- pulled(): which markets each pull asks for
assert S.pulled("NFL", S.GAME_MARKETS) == ["spreads", "totals"]
assert S.pulled("NCAAF", S.GAME_MARKETS) == ["spreads", "totals"]
for sport in ("NBA", "NCAAB"):
    assert S.pulled(sport, S.GAME_MARKETS) == ["h2h", "spreads", "totals"], sport
assert S.pulled("NHL", S.GAME_MARKETS) == []  # nothing left: no pull at all (below)
OFF_LEAGUES = {"EPL", "EFL Champ", "Serie A", "Bundesliga", "La Liga 2"}
assert {sp for sp, mkts in S.MORE.values() if not S.pulled(sp, mkts)} == OFF_LEAGUES
assert S.pulled("La Liga", ["h2h"]) == S.pulled("ATP", ["h2h"]) == ["h2h"]
want = {"NCAAB": ["alternate_totals", "team_totals"],
        "NBA": ["team_totals", "alternate_team_totals"],
        "NFL": ["team_totals"],
        "NHL": ["team_totals"],
        "NCAAF": ["alternate_spreads", "alternate_totals", "team_totals"]}
want_props = {"NBA": S.PROP_MARKETS,
              "NHL": ["player_points", "player_assists", "player_total_saves", "player_blocked_shots"],
              "NFL": ["player_pass_yds", "player_pass_attempts", "player_pass_completions", "player_rush_reception_yds"]}
for cfg in S.PROPS.values():
    assert S.pulled(cfg["sport"], cfg["markets"]) == want_props[cfg["sport"]], cfg["sport"]
for sport, w in want.items():
    assert S.pulled(sport, S.ALT_MARKETS, set(), "g") == w, (sport, S.pulled(sport, S.ALT_MARKETS, set(), "g"))
# a logged play keeps its market's ladder for that game only
assert S.pulled("NCAAB", S.ALT_MARKETS, {("g", "spreads")}, "g") == ["alternate_spreads", "alternate_totals", "team_totals"]
assert S.pulled("NCAAB", S.ALT_MARKETS, {("g", "team_totals")}, "g") == ["alternate_totals", "team_totals",
                                                                          "alternate_team_totals"]
assert S.pulled("NCAAB", S.ALT_MARKETS, {("other", "spreads")}, "g") == ["alternate_totals", "team_totals"]
assert S.pulled("NBA", S.ALT_MARKETS, {("g", "spreads"), ("g", "totals")}, "g") == S.ALT_MARKETS
assert S.pulled("NFL", S.ALT_MARKETS, {("g", "totals")}, "g") == ["alternate_totals", "team_totals"]
assert S.pulled("NHL", S.ALT_MARKETS, {("g", "team_totals")}, "g") == ["team_totals", "alternate_team_totals"]
assert S.pulled("NFL", S.GAME_MARKETS, {("g", "h2h")}, "g") == S.GAME_MARKETS  # (none logged since Dec 20)

# ---- the main sports' game lines while the Kalshi paper bot runs (it prices them); not while it's paused or off
os.environ.pop("KALSHI_PAPER_OFF", None)
import kalshi_bot as K
K.KILL = os.path.join(tmp, "KILL")
S.KALSHI_BOT = True
assert S.bot_live() and S.pulled("NFL", S.GAME_MARKETS) == ["h2h", "spreads", "totals"]
assert S.pulled("NHL", S.GAME_MARKETS) == ["h2h", "spreads", "totals"]
assert S.pulled("NFL", S.ALT_MARKETS, set(), "g") == want["NFL"]  # its alternate totals: not for the bot
assert S.pulled("EPL", ["h2h"]) == [] and S.pulled("NCAAF", S.GAME_MARKETS) == ["spreads", "totals"]  # the bot pulls these itself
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
MAIN = [i for i in SKS if i != "h1"]  # the games whose main lines are pulled
S.EVENTS["icehockey_nhl"] = (NOW, [{"id": "h1", "commence_time": S.iso(START), "home_team": "Home", "away_team": "Away"},
                                   {"id": "h2", "commence_time": S.iso(NOW + 9 * 3600), "home_team": "H2", "away_team": "A2"}])
# main lines, all square (no flags): Pinnacle and FanDuel quote each game
main = {i: ev(i, sk, [bk("pinnacle", [sp("spreads", [(-3.5, -105, -105)]), ou("totals", [(45.5, -105, -105)])]),
                      bk("fanduel", [sp("spreads", [(-3.5, -110, -110)]), ou("totals", [(45.5, -110, -110)])])])
        for i, sk in SKS.items()}
# NFL alternate pull: Pinnacle's alternate totals ladder holds 44.5 (its main line is 45.5)
n1_alt = ev("n1", SKS["n1"], [bk("pinnacle", [ou("alternate_totals", [(44.5, 120, -140)])])])
feeds = {f"{SKS[i]}/odds": [main[i]] for i in MAIN}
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
                      "basketball_ncaab/odds": "h2h,spreads,totals"}, game_calls  # no NHL: all three are off
assert all(c[1] != "" for c in calls), calls  # a pull is never asked for without a market

S.fast_poll(rows, now=NOW + 2)  # game lines not due yet: the other alternate pulls (the NHL's went out with the first pass)
pulls = {c[0].split("/")[2]: c[1] for c in calls if "/events/" in c[0]}
props = {"h1": ",".join(want_props["NHL"])}  # its props, within 3 h of the start, come from the same address
alt = [(c[0].split("/")[2], c[1]) for c in calls if "/events/" in c[0]]
assert sorted(alt) == sorted([(i, ",".join(want[S.SPORTS[sk]])) for i, sk in SKS.items()] + list(props.items())), alt
assert "h2" not in pulls  # over ALT_HOURS away

# plays get logged on the main lines: those games keep those ladders, the other games don't
S.NEW.clear()
EMPTY = {"_links": {}, "_pages": {}}


def flag(market, pick, point, player=""):
    return {"key": (market, player, pick, point), "book": "fanduel", "price": 110, "fair": 0.5, "ev": 0.05,
            "confirm": {"novig": 4.0}, "book_age": 5, "sharp_age": 5, "market": market, "player": player,
            "pick": pick, "point": point, "link": ""}


S.record(rows, main["n1"], "NFL", "game", [flag("totals", "Under", 44.5)], EMPTY, NOW + 3, SKS["n1"])
S.record(rows, main["c1"], "NCAAB", "game", [flag("spreads", "Away", 3.5)], EMPTY, NOW + 3, SKS["c1"])
S.record(rows, main["h1"], "NHL", "game", [flag("team_totals", "Over", 3.5, "Home")], EMPTY, NOW + 3, SKS["h1"], feed="alt")
r_n = next(r for r in rows.values() if r["event_id"] == "n1")
assert not r_n.get("close_fair")
calls.clear()
S.fast_poll(rows, now=NOW + 2 + 61)
alt = {c[0].split("/")[2]: c[1] for c in calls if "/events/" in c[0] and "player_" not in c[1]}
assert alt == {"n1": "alternate_totals,team_totals", "c1": "alternate_spreads,alternate_totals,team_totals",
               "h1": "team_totals,alternate_team_totals", "b1": ",".join(want["NBA"])}, alt
# the NFL Under 44.5's close: Pinnacle moved its main total to 45.5, so its ladder at 44.5 prices the close
f = S.devig(S.imp(-140), S.imp(120))
assert abs(float(r_n["close_fair"]) - round(f, 4)) < 1e-9, r_n
assert abs(float(r_n["clv"]) - round(100 * (f * S.dec(110) - 1), 2)) < 1e-9, r_n

# an NHL team total is still found without the game's main lines: Pinnacle's own team total, Circa as the second source
h1_alt = ev("h1", SKS["h1"], [bk("pinnacle", [ou("team_totals", [(2.5, -120, 100)], "Away")]),
                              bk("circasports", [ou("team_totals", [(2.5, -122, 102)], "Away")]),
                              bk("draftkings", [ou("team_totals", [(2.5, 115, -140)], "Away")])])
feeds["icehockey_nhl/events/h1/odds"] = h1_alt
S.fast_poll(rows, now=NOW + 2 + 122)
assert [(r["sport"], r["market"], r["player"], r["pick"]) for r in rows.values() if r["event_id"] == "h1" and r["book"] == "draftkings"] \
    == [("NHL", "team_totals", "Away", "Over")], [r["id"] for r in rows.values()]
del feeds["icehockey_nhl/events/h1/odds"]
feeds["icehockey_nhl/events"] = S.EVENTS["icehockey_nhl"][1]

# ---- the 5-minute poll's game-line pulls leave out NFL moneylines and the whole NHL too, its prop pulls the off props
S.FAST_CACHE.clear()
calls.clear()
S.poll(rows, now=NOW + 300)
game_calls = {c[0]: c[1] for c in calls if c[0].endswith("/odds") and "/events/" not in c[0]}
assert game_calls["americanfootball_nfl/odds"] == "spreads,totals", game_calls
assert game_calls["basketball_nba/odds"] == "h2h,spreads,totals", game_calls
assert "icehockey_nhl/odds" not in game_calls, game_calls
assert [c[1] for c in calls if "/events/h1/" in c[0]] == [",".join(want_props["NHL"])], calls

# ---- the extra sports: an off league is neither pulled nor its events list read, in either loop
S.MORE_SPORTS = True
S.TENNIS.update(t=NOW + 600, keys=[])
soon = [{"id": "s", "commence_time": S.iso(NOW + 3600), "home_team": "Home", "away_team": "Away"}]
feeds.update({f"{sk}/events": soon for sk in S.MORE})
S.FAST_CACHE.clear(); S.FAST_LAST.clear()
calls.clear()
S.poll(rows, now=NOW + 600)
on = {sk for sk, (sp, _) in S.MORE.items() if sp not in OFF_LEAGUES}
assert len(on) == len(S.MORE) - 5
assert {c[0].split("/")[0] for c in calls if c[0].endswith("/events")} - set(S.PROPS) == on, calls
assert {c[0].split("/")[0]: c[1] for c in calls if c[0].endswith("/odds") and c[0].split("/")[0] in S.MORE and "/events/" not in c[0]} \
    == {sk: "spreads,totals" if sk == "americanfootball_ncaaf" else "h2h" for sk in on}, calls
S.MORE_EVENTS["soccer_epl"] = (NOW + 600, [NOW + 3600])  # even with its events list read before the switch
assert {key[1] for key, *_ in S.fast_jobs(NOW + 600) if key[0] == "game"} - set(S.SPORTS) == on
shutil.rmtree(tmp, ignore_errors=True)
print("ok")
