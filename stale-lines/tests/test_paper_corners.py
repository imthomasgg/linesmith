"""Offline test for the paper log of soccer total corners (paper_corners.py; fake Odds API and ESPN, temp files): which book
prices which, FanDuel's two prices for one number, what it logs, its pulls, the close at the other books, the count of
corners without extra time, and that the alerts, the board and the main log never see any of it."""
import json, os, sys, tempfile
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.LOG_CSV, S.BOARD, S.LOG, S.KELLY, S.OTHER_CSV, S.DISAGREE_CSV, S.OFF_CSV, S.CREDITS = (
    os.path.join(tmp, f) for f in ("f.csv", "b.json", "l.log", "k.json", "o.csv", "d.csv", "off.csv", "c.json"))
import clv as C, paper_corners as N, paper_nfl_alts as A, paper_props as P
N.LOG_CSV, A.LOG_CSV, P.LOG_CSV = (os.path.join(tmp, f) for f in ("corners.csv", "nfl.csv", "paper.csv"))
START = "2026-12-20T15:00:00Z"  # in the past: quote_time() reads the real clock
KICK = S.ts(START)
NOW = KICK - 3 * 3600
EPL = "soccer_epl"


def bk(key, at, *lines):
    """One book: lines are (number, Over, Under)."""
    up = S.iso(at - 20)
    return {"key": key, "last_update": up, "markets": [{"key": N.MARKET, "last_update": up, "outcomes": [
        {"name": n, "point": pt, "price": p} for pt, o, u in lines for n, p in (("Over", o), ("Under", u)) if p]}]}


def game(at, *books, id="g1", start=START, home="Arsenal", away="Brighton and Hove Albion"):
    return {"id": id, "commence_time": start, "home_team": home, "away_team": away, "bookmakers": [b for b in books if b]}


q = lambda at, *b: S.quotes(N.best_last(game(at, *b)), "game", [N.MARKET])
pin = lambda at, o=100, u=-120, pt=10.5: bk("pinnacle", at, (pt, o, u))
fair_o = S.devig(S.imp(100), S.imp(-120))

# ---------------------------------------------------------------- the rule
got = N.flags(q(NOW, pin(NOW), bk("fanduel", NOW, (10.5, 120, -150), (11.5, 300, -400))), NOW)
assert list(got) == [("fanduel", "Over")] and got[("fanduel", "Over")]["price"] == 120  # 11.5: Pinnacle has no price there
assert abs(got[("fanduel", "Over")]["ev"] - (fair_o * 2.2 - 1)) < 1e-9
none = lambda *b, at=NOW: N.flags(q(at, *b), at) == {}
assert none(pin(NOW), bk("fanduel", NOW, (10.5, 110, -140)))                    # under 2%
assert none(pin(NOW), bk("fanduel", NOW, (10.5, 190, -250)))                    # over 25%
assert none(pin(NOW - 700), bk("fanduel", NOW, (10.5, 120, -150)))              # a fair price over 10 minutes old
assert none(pin(NOW), bk("fanduel", NOW - 700, (10.5, 120, -150)))              # or FanDuel's own
assert none(pin(NOW), bk("betrivers", NOW, (10.5, 120, -150)))                  # BetRivers is priced off DraftKings only
assert none(bk("draftkings", NOW, (10.5, 100, -120)), bk("fanduel", NOW, (10.5, 120, -150)))  # FanDuel off Pinnacle only
assert none(pin(NOW), bk("fanatics", NOW, (10.5, 120, -150)))                   # no other book is judged
assert none(bk("pinnacle", NOW, (10.5, 100, None)), bk("fanduel", NOW, (10.5, 120, -150)))    # one side only
assert set(N.flags(q(NOW, bk("draftkings", NOW, (9.5, -150, 120)), bk("betrivers", NOW, (9.5, -125, 105))), NOW)) == {("betrivers", "Over")}
# FanDuel's two prices for one number: the better one, whichever comes first
for two in ([(10.5, 105, -150), (10.5, 120, -170)], [(10.5, 120, -170), (10.5, 105, -150)]):
    got = N.flags(q(NOW, pin(NOW), bk("fanduel", NOW, *two)), NOW)
    assert got[("fanduel", "Over")]["price"] == 120, two
# two numbers on one side: the better EV
got = N.flags(q(NOW, bk("pinnacle", NOW, (9.5, -150, 130), (10.5, 100, -120)), bk("fanduel", NOW, (9.5, -125, 105), (10.5, 115, -150))), NOW)
assert [k[1] for k in got] == ["Over"] and got[("fanduel", "Over")]["key"][3] == 9.5
broken = game(NOW, pin(NOW))
broken["bookmakers"] += [None, {"key": "fanduel", "markets": [None, {"key": N.MARKET, "outcomes": [{"name": "Over"}, None, {"name": "Over", "point": 10.5, "price": "x"}]}]}]
assert N.flags(S.quotes(N.best_last(broken), "game", [N.MARKET]), NOW) == {}

# ---------------------------------------------------------------- its pulls
calls, feed = [], {"g1": None}
lists = {EPL: [game(0), game(0, id="far", start=S.iso(KICK + 9 * 3600)), game(0, id="on", start=S.iso(NOW - 60))], "soccer_usa_mls": None}


def fake(path, **p):
    calls.append((path, p))
    if path.endswith("/events"):
        return lists.get(path.split("/")[0], [])
    return feed.get(path.split("/")[2])


S.get = fake
pulls = lambda: [c for c in calls if c[0].endswith("/odds")]
rows = {}
feed["g1"] = game(NOW, pin(NOW), bk("fanduel", NOW, (10.5, 120, -150)), bk("draftkings", NOW, (10.5, 105, -130)),
                  bk("betrivers", NOW, (10.5, 104, -132)))
assert N.step(rows, NOW) == 1 and [c[0] for c in pulls()] == ["soccer_epl/events/g1/odds"]
assert pulls()[0][1]["markets"] == N.MARKET and len(pulls()[0][1]["bookmakers"].split(",")) <= 10  # 1 credit
assert len(calls) == 1 + len(N.LEAGUES)  # every league's list once, free; the one that didn't answer isn't asked again at once
r = next(iter(rows.values()))
assert (r["sport"], r["book"], r["pick"], r["point"], r["price"], r["market"]) == ("EPL", "fanduel", "Over", 10.5, 120, N.MARKET)
assert r["game"] == "Brighton and Hove Albion @ Arsenal" and set(json.loads(r["confirm"])) == {"draftkings", "betrivers"}
assert r["src_clv"] == r["ev"] and len(P.load(N.LOG_CSV)) == 1 and not P.load()
assert next(iter(P.load(N.LOG_CSV).values()))["src_clv"] == str(r["src_clv"])  # its own columns are saved
assert N.step(rows, NOW + 590) == 0 and len(pulls()) == 1 and N.step(rows, NOW + 600) == 0 and len(pulls()) == 2  # every 10 min
assert len(calls) == len(pulls()) + len(N.LEAGUES)
N.step(rows, NOW + 1800)
assert len([c for c in calls if c[0] == "soccer_usa_mls/events"]) == 2         # a league's list again after half an hour
N.LAST["g1"] = KICK - 1500
assert not N.due(KICK - 1500 + 290) and len(N.due(KICK - 1500 + 300)) == 1 and not [e for _, e in N.due(KICK + 1) if e["id"] == "g1"]

# the same play later: a better price, another number and a moved start are not new plays; the other side is
at = NOW + 3600
feed["g1"] = game(at, bk("pinnacle", at, (10.5, 100, -120), (9.5, -150, 130)), bk("fanduel", at, (10.5, 125, -160), (9.5, -110, 150)))
N.LAST.clear()
assert N.step(rows, at) == 1 and len(rows) == 2 and r["price"] == 120 and r["point"] == 10.5
assert {(x["pick"], x["point"]) for x in rows.values()} == {("Over", 10.5), ("Under", 9.5)}

# ---------------------------------------------------------------- the close: the other books, near the start, never Pinnacle's
at = KICK - 200
feed["g1"] = game(at, pin(at, 100, -120), bk("draftkings", at, (10.5, -110, -110)), bk("betrivers", at, (10.5, 100, -130)),
                  bk("fanduel", at, (10.5, 100, -130)))
N.LAST.clear()
N.step(rows, at)
f = (0.5 + S.devig(S.imp(100), S.imp(-130))) / 2
assert abs(r["close_fair"] - f) < 1e-4 and abs(r["clv"] - 100 * (f * 2.2 - 1)) < 0.02 and N.closing(r) == r["clv"]
assert abs(r["src_fair"] - fair_o) < 1e-4 and r["src_clv"] != r["clv"]
u = next(x for x in rows.values() if x["pick"] == "Under")
assert not u.get("close_at") and N.closing(u) is None                          # no other book had 9.5
assert N.closing(dict(r, close_at=S.iso(KICK - 601))) is None and N.closing(dict(r, close_at="")) is None
was = r["close_fair"]
assert N.see(rows, game(KICK + 5, pin(KICK + 5)), EPL, q(KICK + 5, pin(KICK + 5), bk("draftkings", KICK + 5, (10.5, 300, -400))), KICK + 5) == 0
assert r["close_fair"] == was
assert set(N.CLOSERS["fanduel"]).isdisjoint({"fanduel", "pinnacle"}) and set(N.CLOSERS["betrivers"]).isdisjoint({"betrivers", "draftkings"})

# ---------------------------------------------------------------- credits: the alerts come first
old, _ = dict(S.STATUS), S.STATUS.update(credits_left=S.CREDIT_FLOOR - 1)
N.LAST.clear(); calls.clear()
N.step(rows, NOW)
assert not pulls()
S.STATUS.update(old); S.STATUS["credits_left"] = old.get("credits_left")
# one match that won't read costs only itself
N.LISTED.clear()
lists[EPL] = [game(0, id="bad"), game(0, id="g2")]
feed.update(bad={"id": "bad"}, g2=game(NOW, pin(NOW), bk("fanduel", NOW, (10.5, 120, -150)), id="g2"))
N.LAST.clear()
assert N.step(rows, NOW) == 1 and len(rows) == 3

# ---------------------------------------------------------------- ESPN's count
def summary(a, b, *at):
    return {"boxscore": {"teams": [{"statistics": [{"name": "fouls", "displayValue": "9"}, {"name": "wonCorners", "displayValue": str(n)}]} for n in (a, b)]},
            "commentary": [{"text": "Corner, Arsenal. Conceded by X.", "time": {"displayValue": t}} for t in at] + [{"text": "Goal!", "time": {"displayValue": "3'"}}]}


FT, AET = "STATUS_FULL_TIME", "STATUS_FINAL_AET"
assert N.count(FT, summary(2, 1, "3'", "45'+2'", "90'+4'")) == 3
assert N.count(FT, summary(2, 2, "3'", "45'+2'", "90'+4'")) is None           # its two counts disagree
assert N.count(FT, summary(0, 0, "3'", "9'")) == 2 and N.count(FT, summary(5, 3)) == 8 and N.count(FT, {}) is None  # one is missing
assert N.count(AET, summary(3, 1, "3'", "90'+4'", "91'", "105'+1'")) == 2     # extra time doesn't count
assert N.count(AET, summary(3, 2, "3'", "90'+4'", "91'", "105'+1'")) is None and N.count(AET, summary(3, 1)) is None
assert N.count("STATUS_ABANDONED", summary(2, 1, "3'", "4'", "5'")) is None
assert N.near("Inter Milan", "Internazionale") == 1 and N.near("Bodø/Glimt", "Bodo/Glimt") == 1 and N.near("FC Kairat", "Kairat Almaty") == 1
assert N.near("Wolverhampton Wanderers", "Brighton & Hove Albion") < 0.5

board = {"events": [None, {"id": "7", "date": "2026-12-20T15:00Z", "status": {"type": {"completed": True, "name": FT}}, "competitions": [{"competitors": [
    {"homeAway": "home", "team": {"displayName": "Arsenal"}}, {"homeAway": "away", "team": {"displayName": "Brighton & Hove Albion"}}]}]}]}
asked = []


def espn(path, league):
    asked.append((path, league))
    return board if "scoreboard" in path else summary(8, 3, *["9'"] * 11)


S.espn = espn
lists[EPL] = []
N.LISTED.clear(); N._t["grade"] = 0
N.step(rows, KICK + 2 * 3600)
assert not any(x.get("result") for x in rows.values()) and not asked           # not before it can be over
N._t["grade"] = 0
N.step(rows, KICK + 3 * 3600)
res = {(x["event_id"], x["pick"]): (x["result"], x["actual"], x["profit"]) for x in rows.values()}
assert res == {("g1", "Over"): ("win", 11, 1.2), ("g1", "Under"): ("loss", 11, -1.0), ("g2", "Over"): ("win", 11, 1.2)}, res
assert asked[:2] == [("/scoreboard?dates=20261220", "soccer/eng.1"), ("/summary?event=7", "soccer/eng.1")] and len(asked) == 4  # once a match
board["events"][1]["status"]["type"]["completed"] = False                      # never finished: open, then "no result"
x = {"p": dict(r, result="", actual="", profit="")}
assert N.grade(x, KICK + 3 * 3600) == 0 and N.grade(x, KICK + 5 * 86400) == 1 and (x["p"]["result"], x["p"]["profit"]) == ("no result", "")

# ---------------------------------------------------------------- the CLV tab: two rows in the paper section, in no total
v = {m["market"]: m for m in N.view(KICK + 5 * 3600)}
assert list(v) == ["FanDuel soccer corners", "BetRivers soccer corners"] and all(m["note"] for m in v.values())
fd = v["FanDuel soccer corners"]
assert (fd["plays"], fd["graded"], fd["clv"]["n"], fd["units"]) == (3, 3, 1, 1.4) and [s["side"] for s in fd["sides"]] == ["Over", "Under"]
assert all(m["plays"] == 0 for m in N.view(KICK - 60))                         # only matches that have started
full = C.view(KICK + 5 * 3600)
assert set(v) <= {m["market"] for m in full["paper"]} and not any("Paper log" in e for e in full["errors"]), full["errors"]
assert "Paper" not in {m["tracker"] for m in full["markets"]} and not S.NEW and not S.load_log()
src = open(os.path.join(HERE, "stale_lines.py"), encoding="utf-8").read()
assert "paper_corners.start()" in src                                          # the scanner runs it
assert "S._TL.quick = S._TL.paper = True" in open(os.path.join(HERE, "paper_corners.py"), encoding="utf-8").read()
print("paper_corners ok")
