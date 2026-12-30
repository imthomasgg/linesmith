"""Offline test for the extra sports in stale_lines (college football, soccer 3-way moneylines, tennis)."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.KALSHI_BOT = S.SHADOW_PIN = False
S.OFF_MARKETS = set()  # how it works, whichever markets Thomas has switched off (those: test_off_markets.py)
S.LOG_CSV, S.BOARD, S.LOG, S.KELLY, S.OTHER_CSV, S.DISAGREE_CSV = (os.path.join(tmp, f) for f in ("f.csv", "b.json", "l.log", "k.json", "o.csv", "d.csv"))
S.alert = lambda new: None
NOW = S.ts("2026-12-19T10:00:00Z")
UP = "2026-12-19T09:58:00Z"


def bk(key, markets):
    return {"key": key, "last_update": UP, "markets": [{"key": m, "last_update": UP, "outcomes": o} for m, o in markets]}


def x3(h, a, d):
    return ("h2h", [{"name": "Brentford", "price": h}, {"name": "Newcastle", "price": a}, {"name": "Draw", "price": d}])


# 3-way devig: the three fair %s add to 1, and the draw is priced, not ignored
q = S.quotes({"bookmakers": [bk("pinnacle", [x3(-105, 274, 297)])]}, "game")["pinnacle"]
fs = [S.fair(q, ("h2h", "", n, None)) for n in ("Brentford", "Newcastle", "Draw")]
assert abs(sum(fs) - 1) < 1e-9 and 0.24 < fs[2] < 0.26, fs

soccer = {"id": "s1", "commence_time": "2026-12-19T12:30:00Z", "home_team": "Brentford", "away_team": "Newcastle",
          "bookmakers": [bk("pinnacle", [x3(-105, 274, 297)]), bk("betfair_ex_eu", [x3(104, 285, 295)]),
                         bk("draftkings", [x3(-105, 330, 280)])]}  # Newcastle +330 vs fair ~+290: flag
ncaaf = {"id": "c1", "commence_time": "2026-12-20T01:00:00Z", "home_team": "Home U", "away_team": "Away St",
         "bookmakers": [bk("pinnacle", [("spreads", [{"name": "Home U", "point": -7.5, "price": -105},
                                                     {"name": "Away St", "point": 7.5, "price": -105}])]),
                        bk("novig", [("spreads", [{"name": "Home U", "point": -7.5, "price": -102},
                                                  {"name": "Away St", "point": 7.5, "price": -102}])]),
                        bk("fanduel", [("spreads", [{"name": "Home U", "point": -7.5, "price": 112},
                                                    {"name": "Away St", "point": 7.5, "price": -135}])])]}
tennis = {"id": "t1", "commence_time": "2026-12-19T23:00:00Z", "home_team": "A Player", "away_team": "B Player",
          "bookmakers": [bk("pinnacle", [("h2h", [{"name": "A Player", "price": -200}, {"name": "B Player", "price": 170}])]),
                         bk("draftkings", [("h2h", [{"name": "A Player", "price": -250}, {"name": "B Player", "price": 205}])])]}  # no 2nd source
far = {"id": "f1", "commence_time": "2026-12-25T12:00:00Z", "home_team": "X", "away_team": "Y"}
calls = []


def fake_get(path, **p):
    calls.append((path, p.get("markets")))
    if path == "":
        return [{"key": "tennis_atp_test", "active": True, "has_outrights": False},
                {"key": "tennis_atp_winner", "active": True, "has_outrights": True}]
    if path in [f"{k}/odds" for k in S.SPORTS] or path.endswith("/events") and path.split("/")[0] in S.PROPS:
        return []
    if path == "soccer_epl/events":
        return [soccer]
    if path == "americanfootball_ncaaf/events":
        return [ncaaf]
    if path == "tennis_atp_test/events":
        return [tennis]
    if path.endswith("/events"):
        return [far]  # a league with nothing within MORE_HOURS: never polled
    return {"soccer_epl/odds": [soccer], "americanfootball_ncaaf/odds": [ncaaf], "tennis_atp_test/odds": [tennis]}[path]


S.get = fake_get
board = S.poll(now=NOW)
polled = {c[0]: c[1] for c in calls if c[0].endswith("/odds") and c[0].split("/")[0] not in S.SPORTS}
assert polled == {"soccer_epl/odds": "h2h", "americanfootball_ncaaf/odds": "h2h,spreads,totals",
                  "tennis_atp_test/odds": "h2h"}, polled
got = {(b["sport"], b["pick"]) for b in board}
assert got == {("EPL", "Newcastle"), ("NCAAF", "Home U")}, got  # tennis: no second sharp source, not flagged
rows = S.load_log()
assert {r["sport_key"] for r in rows.values()} == {"soccer_epl", "americanfootball_ncaaf"}

# a second poll inside MORE_CHECK doesn't re-read the events lists
calls.clear()
S.poll(rows, now=NOW + 300)
assert not [c for c in calls if c[0].endswith("/events") and c[0].split("/")[0] not in S.PROPS], calls

# grading: soccer draw loses a team pick, a Draw pick wins on a draw; tennis needs a set score
base = {"kind": "game", "point": "", "price": "300", "commence": "2026-12-19T12:30:00Z", "market": "h2h"}
g = {"a": dict(base, id="a", sport="EPL", sport_key="soccer_epl", event_id="s1", pick="Newcastle"),
     "b": dict(base, id="b", sport="EPL", sport_key="soccer_epl", event_id="s1", pick="Draw"),
     "c": dict(base, id="c", sport="EPL", sport_key="soccer_epl", event_id="s2", pick="Newcastle"),
     "d": dict(base, id="d", sport="ATP", sport_key="tennis_atp_test", event_id="t1", pick="B Player", price="170"),
     "e": dict(base, id="e", sport="ATP", sport_key="tennis_atp_test", event_id="t2", pick="B Player", price="170"),
     "f": dict(base, id="f", sport="NCAAF", sport_key="americanfootball_ncaaf", event_id="c1", market="spreads",
               pick="Home U", point="-7.5", price="112")}


def scores(path, **p):
    return {"soccer_epl/scores": [
        {"id": "s1", "completed": True, "scores": [{"name": "Brentford", "score": "1"}, {"name": "Newcastle", "score": "1"}]},
        {"id": "s2", "completed": True, "scores": [{"name": "Brentford", "score": "0"}, {"name": "Newcastle", "score": "2"}]}],
        "tennis_atp_test/scores": [
        {"id": "t1", "completed": True, "scores": [{"name": "A Player", "score": "1"}, {"name": "B Player", "score": "2"}]},
        {"id": "t2", "completed": True, "scores": [{"name": "A Player", "score": "13"}, {"name": "B Player", "score": "15"}]}],
        "americanfootball_ncaaf/scores": [
        {"id": "c1", "completed": True, "scores": [{"name": "Home U", "score": "31"}, {"name": "Away St", "score": "20"}]}]}[path]


S.get = scores
assert S.grade(g, now=S.ts("2026-12-20T12:00:00Z")) == 5
assert [g[k].get("result") for k in "abcdef"] == ["loss", "win", "win", "win", None, "win"], g

# a total needs both teams' scores, like every other bet (self-audit 2026-12-30): one team's points would grade every Over
# a loss, for good. The play waits, is graded once both are there, and doesn't wait for ever.
NCAAF = "americanfootball_ncaaf"
two = [{"name": "Home U", "score": "31"}, {"name": "Away St", "score": "20"}]
t = dict(base, sport="NCAAF", sport_key=NCAAF, event_id="c1", player="", point="44.5", price="-110")
tot = lambda: {k: dict(t, id=k, market=m, pick=p) for k, m, p in (("o", "totals", "Over"), ("u", "totals", "Under"),
                                                                 ("a", "alternate_totals", "Under"))}
rows, noon = tot(), S.ts("2026-12-20T12:00:00Z")
for sc in (two[:1], two[1:], [two[0], two[0]], [], None):
    S.get = lambda path, **p: [{"id": "c1", "completed": True, "scores": sc}]
    assert S.grade(rows, now=noon) == 0 and not any(r.get("result") for r in rows.values()), (sc, rows)
S.get = lambda path, **p: [{"id": "c1", "completed": True, "scores": two}]
assert S.grade(rows, now=noon) == 3 and [(rows[k]["result"], rows[k]["actual"]) for k in "oua"] == [
    ("win", 51.0), ("loss", 51.0), ("loss", 51.0)], rows
S.get, rows = lambda path, **p: [{"id": "c1", "completed": True, "scores": two[:1]}], tot()
assert S.grade(rows, now=S.ts(t["commence"]) + S.GIVE_UP + 60) == 3 and {r["result"] for r in rows.values()} == {"no result"}
print("ok")
