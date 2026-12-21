"""Offline checks for the close of an alternate line, total or team total once Pinnacle has moved its lines past our
number (2026-12-21): its nearest line moved to ours (game_close), never over an exact price, and the one-time repair of
the closes that had frozen (close_fix.json). No network."""
import json, os, sys, tempfile
from statistics import NormalDist
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
for k, n in (("LOG_CSV", "f.csv"), ("LOG", "log"), ("BOARD", "b.json"), ("OTHER_CSV", "o.csv"), ("DISAGREE_CSV", "d.csv"),
             ("OFF_CSV", "off.csv"), ("CREDITS", "c.json"), ("KELLY", "k.json")):
    setattr(S, k, os.path.join(tmp, n))
logged = []
S.log = logged.append
near = lambda a, b, tol=0.004: abs(a - b) < tol
NOW = S.ts("2026-12-19T23:50:00Z")
START = "2026-12-20T00:00:00Z"


def american(p):
    """A price with 2% of margin on this side, so the two sides add up to 104%."""
    p = p + 0.02
    return round(100 / p - 100, 2) if p < 0.5 else round(-100 * p / (1 - p), 2)


def two(mkt, a, b, line, p, team="", flip=False):
    """Both sides of one line: p is the fair chance of a."""
    d = {"description": team} if team else {}
    return mkt, [dict(d, name=a, point=line, price=american(p)), dict(d, name=b, point=-line if flip else line, price=american(1 - p))]


def book(key, lines):
    ms = {}
    for mkt, outs in lines:
        ms.setdefault(mkt, []).extend(outs)
    return {"key": key, "last_update": S.iso(NOW), "markets": [{"key": m, "outcomes": o} for m, o in ms.items()]}


def game(*books):
    return {"id": "g", "commence_time": START, "home_team": "Home", "away_team": "Away", "bookmakers": list(books)}


def q(*books):
    return S.quotes(game(*books), "game")


half = lambda a, b: [a + i / 2 for i in range(int(2 * (b - a)) + 1)]
over = lambda mu, sd: lambda line: 1 - NormalDist(mu, sd).cdf(line)
T = over(226, 14)
tot = lambda line, f=T, mkt="alternate_totals": two(mkt, "Over", "Under", line, f(line))
tt = lambda line, f, team="Home", mkt="alternate_team_totals": two(mkt, "Over", "Under", line, f(line), team)

# ---------------------------------------------------------------- 1. basketball: the slope of Pinnacle's own ladder
nba = q(book("pinnacle", [tot(x) for x in half(223.5, 225.5) + half(226.5, 228.5)] + [tot(226.0, mkt="totals")]))
for line, at in ((220.5, 223.5), (222.0, 223.5), (231.5, 228.5)):
    o, a = S.game_close(nba, ("alternate_totals", "", "Over", line), "NBA")
    u, b = S.game_close(nba, ("alternate_totals", "", "Under", line), "NBA")
    assert near(o, T(line)) and near(o + u, 1) and a == b == at, (line, o, T(line), u, a, b)
assert S.game_close(nba, ("totals", "", "Over", 220.5), "NBA")[0] == S.game_close(nba, ("alternate_totals", "", "Over", 220.5), "NBA")[0]
# a spread on the far side of 0: a basketball game can't end level, so -1 to +1 is worth less than two points
cover = lambda x: NormalDist().cdf((x - 0.6 if x > 0 else x + 0.6) / 12 - 0.1)   # chance of Away at +x
sp = q(book("pinnacle", [two("alternate_spreads", "Away", "Home", x, cover(x), flip=True) for x in (-3.0, -2.5, -2.0, -1.5, -1.0)]))
f, a = S.game_close(sp, ("alternate_spreads", "", "Away", 3.5), "NCAAB")
assert near(f, cover(3.5)) and a == -1.0, (f, cover(3.5), a)
f, a = S.game_close(sp, ("alternate_spreads", "", "Home", -3.5), "NCAAB")
assert near(f, 1 - cover(3.5)) and a == 1.0, (f, a)

# ---------------------------------------------------------------- 2. the rest: the gap the other books show
A = over(112, 10)
pin = book("pinnacle", [tt(114.5, over(114, 10), mkt="team_totals"), tt(110.5, over(110, 10), "Away", "team_totals")])
dk, fd = (book(b, [tt(x, over(113 + m, 10)) for x in (111.5, 112.5, 113.5, 114.5)]) for b, m in (("draftkings", 0), ("fanduel", 1)))
cz = book("williamhill_us", [tt(111.5, over(90, 10))])                                 # no price at 114.5: no say
fa = book("fanatics", [tt(x, over(113, 60)) for x in (111.5, 114.5)])                  # one book far out: the median holds
f, a = S.game_close(q(pin, dk, fd, cz, fa), ("alternate_team_totals", "Home", "Under", 111.5), "NBA")
assert near(f, 1 - over(114, 10)(111.5), 0.006) and a == 114.5, (f, a)
assert S.game_close(q(pin, dk), ("alternate_team_totals", "Away", "Under", 108.5), "NBA") == (None, None)  # nobody quotes it
assert S.game_close(q(pin), ("alternate_team_totals", "Home", "Under", 111.5), "NBA") == (None, None)
assert S.game_close(q(dk, fd), ("alternate_team_totals", "Home", "Under", 111.5), "NBA") == (None, None)  # Pinnacle down
# football: 3 is worth far more than the half points beside it. Pinnacle's own slope above 3 would miss it
nfl = {-6.0: .36, -5.5: .37, -5.0: .38, -4.5: .39, -4.0: .40, -3.5: .42, -3.0: .46, -2.5: .51}
line = lambda x, d=0: two("alternate_spreads", "Home", "Away", x, nfl[x] + d, flip=True)
g = q(book("pinnacle", [line(x, .01) for x in (-6.0, -5.5, -5.0, -4.5, -4.0, -3.5)]), book("draftkings", [line(x) for x in nfl]))
f, a = S.game_close(g, ("alternate_spreads", "", "Home", -2.5), "NFL")
assert near(f, .52, 0.003) and a == -3.5, (f, a)
assert S.game_close(g, ("h2h", "", "Home", None), "NFL") == (None, None)


# ---------------------------------------------------------------- 3. in the log
def row(i, **kw):
    return dict({c: "" for c in S.COLS}, id=i, sport="NBA", kind="game", event_id="g", game="Away @ Home", commence=START,
                market="alternate_totals", pick="Over", point="220.5", book="fanduel", price="-150", fair="0.6",
                close_fair="0.62", close_at="2026-12-19T21:00:00Z", clv="3.33", close_point="220.5", **kw)


rows = {"far": row("far"), "ml": dict(row("ml"), market="h2h", pick="Home", point=""),
        "tt": dict(row("tt"), market="alternate_team_totals", player="Home", pick="Under", point="111.5")}
far = game(book("pinnacle", [tot(x) for x in half(223.5, 228.5)]))
S.record(rows, far, "NBA", "game", [], S.quotes(far, "game"), NOW, feed="game")
assert rows["far"]["close_fair"] == "0.62" and rows["far"]["close_at"] == "2026-12-19T21:00:00Z"   # a main-line pull: no estimate
S.record(rows, far, "NBA", "game", [], S.quotes(far, "game"), NOW, feed="alt")
r = rows["far"]
assert near(r["close_fair"], T(220.5)) and r["close_at"] == S.iso(NOW) and r["close_point"] == 223.5, r
assert r["clv"] == round(100 * (S.game_close(S.quotes(far, "game"), ("alternate_totals", "", "Over", 220.5), "NBA")[0]
                                * S.dec(-150) - 1), 2)
assert rows["ml"]["close_fair"] == rows["tt"]["close_fair"] == "0.62"                       # nothing to read: left as it was
back = game(book("pinnacle", [tot(x) for x in half(220.5, 225.5)]))                         # our number is back: its own price
S.record(rows, back, "NBA", "game", [], S.quotes(back, "game"), NOW + 60, feed="alt")
assert near(r["close_fair"], S.fair(S.quotes(back, "game")["pinnacle"], ("alternate_totals", "", "Over", 220.5)), 1e-4)
assert r["close_point"] == 220.5
S.record(rows, far, "NBA", "game", [], S.quotes(far, "game"), S.ts(START) + 60, feed="alt")  # started: the close stands
assert r["close_point"] == 220.5 and r["close_at"] == S.iso(NOW + 60)

# ---------------------------------------------------------------- 4. the closes that had frozen: put right once
fix = os.path.join(tmp, "fix.json")
json.dump({"a": {"was_at": "2026-12-19T21:00:00Z", "was_fair": 0.62, "close_at": "2026-12-19T23:55:36Z", "close_fair": 0.55, "close_point": 223.5},
           "b": {"was_at": "2026-12-19T20:00:00Z", "was_fair": 0.62, "close_at": "2026-12-19T23:55:36Z", "close_fair": 0.55, "close_point": 223.5},
           "gone": {"was_at": "x", "was_fair": 0.5, "close_at": "x", "close_fair": 0.5, "close_point": 1.0}}, open(fix, "w"))
rows = {"a": row("a", result="win", profit="0.6667"), "b": row("b")}
before = dict(rows["a"])
assert S.fix_closes(rows, fix) == 1 and S.fix_closes(rows, fix) == 0
assert {k for k in before if rows["a"][k] != before[k]} == {"close_fair", "close_at", "close_point", "clv"}
assert rows["a"]["clv"] == round(100 * (0.55 * S.dec(-150) - 1), 2) and rows["b"]["close_fair"] == "0.62"
logged.clear()
assert S.fix_closes(rows, os.path.join(tmp, "none.json")) == 0 and logged                    # a missing file is only logged
with open(S.CLOSE_FIX, encoding="utf-8") as f:
    real = json.load(f)
assert len(real) == 19
for i, c in real.items():
    assert i.split("|")[1] in S.ALL_TARGETS and i.split("|")[2] in S.ALT_MAIN and c["was_at"] < c["close_at"], i
    assert 0.02 < c["close_fair"] < 0.98 and float(i.split("|")[5]) != c["close_point"], i
print("game close OK")
