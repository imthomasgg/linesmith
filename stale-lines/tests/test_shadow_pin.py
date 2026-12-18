"""Offline test for shadow_pin (Pinnacle-fair prop flags plus random controls; temp files, no network)."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S
import shadow_pin as P

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.LOG = os.path.join(tmp, "l.log")
P.LOG_CSV = os.path.join(tmp, "shadow.csv")
NOW = S.ts("2026-12-13T18:00:00Z")
UP = "2026-12-13T17:58:00Z"


def bk(key, outs):
    return {"key": key, "last_update": UP, "markets": [{"key": m, "last_update": UP, "outcomes": o} for m, o in outs]}


def ou(mkt, player, pt, o, u):
    return (mkt, [{"name": "Over", "description": player, "point": pt, "price": o},
                  {"name": "Under", "description": player, "point": pt, "price": u}])


ev = {"id": "e1", "commence_time": "2026-12-13T19:30:00Z", "home_team": "Home", "away_team": "Away",
      "bookmakers": [bk("pinnacle", [ou("player_threes", "A", 2.5, -110, -110), ou("player_threes", "B", 1.5, -105, -115),
                                     ou("player_threes", "C", 1.5, -110, -110), ou("player_assists", "D", 4.5, -110, -110)]),
                     bk("draftkings", [ou("player_threes", "A", 2.5, 115, -145),   # A Over +115 vs fair 50%: +7.5% -> flag
                                       ou("player_threes", "B", 1.5, 110, -140),   # B Over +110: about +2.5%, same book/mkt/side, close price -> control
                                       ou("player_threes", "C", 1.5, -200, 160),   # C Over -200: too far in price
                                       ou("player_assists", "D", 4.5, 100, -120)])]}  # D Over: 0%, other market, never a control
scanned = [(ev, "NBA", "prop", S.quotes(ev, "prop"))]
rows = {}
assert P.run(scanned, NOW, rows) == (1, 1), rows
roles = {r["player"]: r["role"] for r in rows.values()}
assert roles == {"A": "flag", "B": "control"}, roles
f = next(r for r in rows.values() if r["role"] == "flag"); c = rows[f["pair"]]
assert c["pair"] == f["id"] and f["ev"] == 7.5 and f["clv"] == 7.5 and 0 < c["ev"] < 3

# next poll: Pinnacle moves toward DraftKings; nothing is logged twice, and CLV follows Pinnacle's latest price
ev["bookmakers"][0] = bk("pinnacle", [ou("player_threes", "A", 2.5, -120, 100), ou("player_threes", "B", 1.5, -105, -115),
                                      ou("player_threes", "C", 1.5, -110, -110), ou("player_assists", "D", 4.5, -110, -110)])
assert P.run([(ev, "NBA", "prop", S.quotes(ev, "prop"))], NOW + 300, rows) == (0, 0)
assert len(rows) == 2 and float(f["close_fair"]) > 0.5 and f["clv"] > 7.5

# Pinnacle moves A's line off our 2.5 to 3.5: the close is its 3.5 price moved back to 2.5, not frozen at the last reading
frozen = float(f["close_fair"])
ev["bookmakers"][0] = bk("pinnacle", [ou("player_threes", "A", 3.5, 150, -190), ou("player_threes", "B", 1.5, -105, -115),
                                      ou("player_threes", "C", 1.5, -110, -110), ou("player_assists", "D", 4.5, -110, -110)])
assert P.run([(ev, "NBA", "prop", S.quotes(ev, "prop"))], NOW + 600, rows) == (0, 0)
f35 = S.fair(S.quotes(ev, "prop")["pinnacle"], ("player_threes", "A", "Over", 3.5))
assert f["close_point"] == 3.5 and float(f["close_fair"]) != frozen and float(f["close_fair"]) > f35, f
assert abs(float(f["close_fair"]) - S.shift_fair(f35, 3.5, 2.5, S.PROP_DISP[("NBA", "player_threes")])) < 1e-4

# grading goes through stale_lines.grade(): A made 3 (win at +115), B made 1 (loss)
S.box = lambda away, home, commence, league="basketball/nba": {"a": {"3PT": 3.0}, "b": {"3PT": 1.0}}
P._last_grade[0] = 0
P.run([], NOW + 6 * 3600, rows)
assert f["result"] == "win" and abs(float(f["profit"]) - 1.15) < 1e-9 and c["result"] == "loss"
rows2 = P.load()  # saved and read back
assert len(rows2) == 2
s = P.summary(rows2)
assert s["flag"]["wins"] == 1 and s["flag"]["roi"] == 115.0 and s["control"]["roi"] == -100.0, s
# a void (the player sat) keeps its row but leaves CLV
v = dict(c, id="v1", result="void", clv="40.0")
assert P.summary(dict(rows2, v1=v))["control"]["clv"] == s["control"]["clv"]

# a flag with no price-matched control is still logged, without a pair
ev2 = dict(ev, id="e2", bookmakers=[bk("pinnacle", [ou("player_threes", "A", 2.5, -110, -110)]),
                                    bk("fanatics", [ou("player_threes", "A", 2.5, 115, -145)])])
r3 = {}
assert P.run([(ev2, "NBA", "prop", S.quotes(ev2, "prop"))], NOW, r3) == (1, 0)
assert next(iter(r3.values()))["pair"] == ""
# game lines and started games are ignored
assert P.run([(ev2, "NBA", "game", S.quotes(ev2, "prop")), (dict(ev2, id="e3", commence_time="2026-12-13T17:00:00Z"),
              "NBA", "prop", S.quotes(ev2, "prop"))], NOW, {}) == (0, 0)
print("shadow_pin ok")
