"""Offline test for the paper log of BetRivers NFL alternates (paper_nfl_alts.py; fake Odds API, temp files): the fair price
from two or more sharp books at the exact number, what it logs, its pulls, the close, the grading, and that the alerts, the
board and the main log never see any of it."""
import math, os, sys, tempfile
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.LOG_CSV, S.BOARD, S.LOG, S.KELLY, S.OTHER_CSV, S.DISAGREE_CSV, S.OFF_CSV, S.CREDITS = (
    os.path.join(tmp, f) for f in ("f.csv", "b.json", "l.log", "k.json", "o.csv", "d.csv", "off.csv", "c.json"))
import clv as C, paper_nfl_alts as N, paper_props as P
N.LOG_CSV, P.LOG_CSV = os.path.join(tmp, "nfl.csv"), os.path.join(tmp, "paper.csv")
START = "2026-12-20T18:00:00Z"  # in the past: quote_time() reads the real clock
KICK = S.ts(START)
NOW = KICK - 6 * 3600
REC, YDS = "player_receptions", "player_reception_yds"


def bk(key, at, **markets):
    up = S.iso(at - 20)
    return {"key": key, "last_update": up, "markets": [{"key": m, "last_update": up, "outcomes": o} for m, o in markets.items()]}


def o(player, pt, over=None, under=None):
    return [{"name": n, "description": player, "point": pt, "price": p} for n, p in (("Over", over), ("Under", under)) if p]


def game(at, *books, id="g1", start=START):
    return {"id": id, "commence_time": start, "home_team": "Home", "away_team": "Away", "bookmakers": [b for b in books if b]}


def sharp(at, over=200, under=-210, **more):
    """Kalshi and Novig both ways on A's 6+ catches (5.5), near 33%."""
    return [bk("kalshi", at, **{REC + "_alternate": o("A Receiver Jr.", 5.5, over, under) + o("B Back", 3.5, 100, -104)}),
            bk("novig", at, **{REC: o("A Receiver", 5.5, over, under) + o("A Receiver", 4.5, -110, 105)})]


def rivers(at, price=230, **more):
    return bk("betrivers", at, **{REC: o("A Receiver", 4.5, 150), REC + "_alternate": o("A Receiver", 4.5, 150)
                                  + o("A Receiver", 5.5, price) + o("B Back", 3.5, 150), **more})


# ---------------------------------------------------------------- the rule
q = lambda at, *b: S.quotes(game(at, *b), "prop", N.MARKETS)
got, _ = N.flags(q(NOW, *sharp(NOW), rivers(NOW)), NOW)
fair = S.devig(S.imp(200), S.imp(-210))
assert [(f["key"], f["price"]) for f in got] == [((REC, "a receiver", "Over", 5.5), 230)], got  # not B: one sharp book; not
assert abs(got[0]["fair"] - fair) < 1e-9 and abs(got[0]["ev"] - (fair * 3.3 - 1)) < 1e-9     # 4.5: BetRivers' main number
assert set(got[0]["confirm"]) == {"kalshi", "novig"}
# two sources that differ: averaged in log-odds
s2 = [sharp(NOW)[0], bk("prophetx", NOW, **{REC: o("A Receiver", 5.5, 180, -190)})]
p, z = [fair, S.devig(S.imp(180), S.imp(-190))], lambda x: math.log(x / (1 - x))
got, _ = N.flags(q(NOW, *s2, rivers(NOW)), NOW)
assert abs(z(got[0]["fair"]) - (z(p[0]) + z(p[1])) / 2) < 1e-9
none = lambda *b, at=NOW: N.flags(q(at, *b), at)[0] == []
assert none(sharp(NOW)[0], rivers(NOW))                                    # one sharp book is not enough
assert none(*sharp(NOW), rivers(NOW, 205)) and none(*sharp(NOW), rivers(NOW, 320))  # EV under 3%, over 25%
assert none(sharp(NOW)[0], sharp(NOW - 700)[1], rivers(NOW))               # a sharp price over 10 minutes old
assert none(*sharp(NOW), rivers(NOW - 700))                                # or BetRivers' own
assert none(*sharp(NOW, 200, -330), rivers(NOW))                           # two sides adding up to over 112%
assert none(sharp(NOW)[0], bk("novig", NOW, **{REC: o("A Receiver", 5.5, 200)}), rivers(NOW))  # one side only
assert none(sharp(NOW)[0], bk("draftkings", NOW, **{REC: o("A Receiver", 5.5, 200, -210)}), rivers(NOW))  # not a sharp book
assert S.norm("Zonovan Knight") == S.norm("Bam Knight") and S.norm("Matthew Hibner") == S.norm("Matt Hibner")

# ---------------------------------------------------------------- its pulls: one region, 24 h out, faster in the last 3 h
calls, feed = [], {"g1": None}
S.EVENTS[N.SPORT_KEY] = (9e18, [game(0), game(0, id="far", start=S.iso(KICK + 30 * 3600)), game(0, id="on", start=S.iso(NOW - 60))])


def fake(path, **p):
    calls.append((path, p))
    return feed.get(path.split("/")[2]) if path.endswith("/odds") else None


S.get = fake
rows = {}
feed["g1"] = game(NOW, *sharp(NOW), rivers(NOW))
assert N.step(rows, NOW) == 1 and [c[0] for c in calls] == ["americanfootball_nfl/events/g1/odds"]
assert calls[0][1]["bookmakers"].split(",") == ["betrivers", "kalshi", "novig", "prophetx", "pinnacle"]
assert set(calls[0][1]["markets"].split(",")) == {m + a for m in (REC, YDS, "player_rush_yds") for a in ("", "_alternate")}
r = next(iter(rows.values()))
assert (r["book"], r["market"], r["player"], r["pick"], r["point"], r["price"]) == ("betrivers", REC, "A Receiver", "Over", 5.5, 230)
assert r["sport"] == "NFL" and r["link"] == "" and r["clv"] == r["ev"] and len(P.load(N.LOG_CSV)) == 1 and not P.load()
assert N.step(rows, NOW + 890) == 0 and len(calls) == 1 and N.step(rows, NOW + 900) == 0 and len(calls) == 2  # every 15 min
N.LAST["g1"] = KICK - 7200
assert not N.due(KICK - 7200 + 290) and len(N.due(KICK - 7200 + 300)) == 1  # every 5 min
assert not N.due(KICK + 1)                                                  # never once it has started

# the same play later: a better price and another number are not new plays
at = KICK - 7200 + 300
feed["g1"] = game(at, *[bk("kalshi", at, **{REC + "_alternate": o("A Receiver Jr.", 5.5, 200, -210) + o("A Receiver Jr.", 6.5, 400, -430)}),
                        bk("novig", at, **{REC: o("A Receiver", 5.5, 200, -210) + o("A Receiver", 6.5, 400, -430)})],
                  bk("betrivers", at, **{REC + "_alternate": o("A Receiver", 5.5, 235) + o("A Receiver", 6.5, 480)}))
assert N.step(rows, at) == 0 and len(rows) == 1 and r["price"] == 230 and r["best_price"] == 235 and r["point"] == 5.5

# ---------------------------------------------------------------- the close: the same average, and only one read near the start
at = KICK - 200
feed["g1"] = game(at, *sharp(at, 150, -160), rivers(at))
N.step(rows, at)
f = S.devig(S.imp(150), S.imp(-160))
assert abs(r["close_fair"] - f) < 1e-4 and abs(r["clv"] - 100 * (f * 3.3 - 1)) < 0.02 and N.closing(r) == r["clv"]
assert N.closing(dict(r, close_at=S.iso(KICK - 601))) is None and N.closing(dict(r, result="void")) is None
assert N.closing(dict(r, close_at="")) is None
was = r["close_fair"]
assert N.see(rows, game(KICK + 5, *sharp(KICK + 5, 100, -110), rivers(KICK + 5)),
             q(KICK + 5, *sharp(KICK + 5, 100, -110), rivers(KICK + 5)), KICK + 5) == 0 and r["close_fair"] == was

# ---------------------------------------------------------------- credits: the alerts come first
for low in (dict(credits_left=S.CREDIT_FLOOR - 1), dict(credits_month=S.ALT_CAP + 1, credits_window_h=24)):
    old, _ = dict(S.STATUS), S.STATUS.update(low)
    N.LAST.clear(); calls.clear()
    N.step(rows, NOW)
    assert not calls, low
    S.STATUS.update(old)
# one game that won't read costs only itself
S.EVENTS[N.SPORT_KEY] = (9e18, [game(0, id="bad"), game(0, id="g2")])
feed.update(bad={"id": "bad"}, g2=game(NOW, *sharp(NOW), rivers(NOW), id="g2"))
N.LAST.clear()
assert N.step(rows, NOW) == 1 and len(rows) == 2

# ---------------------------------------------------------------- grading by stale_lines.grade(): 7 catches beat 5.5
S.box = lambda away, home, commence, league="basketball/nba": {"a receiver": {"receiving.receptions": 7.0}}
S.EVENTS[N.SPORT_KEY] = (9e18, [])
N._t["grade"] = 0
N.step(rows, KICK + 4 * 3600)
assert {(x["result"], float(x["actual"]), x["profit"]) for x in rows.values()} == {("win", 7.0, 2.3)}, rows

# ---------------------------------------------------------------- the CLV tab: one row in the paper section, in no total
v = N.view(KICK + 5 * 3600)
assert len(v) == 1 and v[0]["market"] == "BetRivers NFL alts" and v[0]["sides"] == [] and v[0]["note"]
assert v[0]["plays"] == 2 and v[0]["graded"] == 2 and v[0]["clv"]["n"] == 1 and v[0]["units"] == 4.6  # g2 has no close
assert N.view(KICK - 60)[0]["plays"] == 0                                    # only games that have started
full = C.view(KICK + 5 * 3600)
assert "BetRivers NFL alts" in [x["market"] for x in full["paper"]] and not any("Paper log" in e for e in full["errors"]), full["errors"]
assert "Paper" not in {x["tracker"] for x in full["markets"]} and not S.NEW and not S.load_log()
assert all(("NFL", m) in S.OFF_MARKETS for m in N.STATS)                      # the alerts and the main log still leave them out
page = open(os.path.join(os.path.dirname(HERE), "nfl-props-tracker", "app.html"), encoding="utf-8").read()
assert "m.note?m.note" in page
src = open(os.path.join(HERE, "stale_lines.py"), encoding="utf-8").read()
assert "paper_nfl_alts.start()" in src                                       # the scanner runs it
assert "S._TL.quick = S._TL.paper = True" in open(os.path.join(HERE, "paper_nfl_alts.py"), encoding="utf-8").read()
print("paper_nfl_alts ok")
