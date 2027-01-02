"""Offline test for the CLV scorecard (clv.py): every tracker's plays by market, losing markets flagged at 100 plays."""
import csv, json, os, sys, tempfile
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import clv as C
import stale_lines as S
C._path(C.NBA_PROPS); C._path(C.TENNIS)
import paper_view as P, nba_live_fav as F, nba_live_props as LP

tmp = tempfile.mkdtemp()
S.TRACK = F.TRACK = LP.TRACK = tmp
LP.CSV = os.path.join(tmp, "lp.csv")
S.LOG_CSV, S.BOARD, S.LOG, S.OTHER_CSV, S.DISAGREE_CSV = (os.path.join(tmp, f) for f in ("f.csv", "b.json", "l.log", "o.csv", "d.csv"))
F.CSV = os.path.join(tmp, "lf.csv")
P.PAPER = tmp
S.OFF_MARKETS = set()  # how it works, whichever markets Thomas has switched off (those: test_off_markets.py)
NOW = S.ts("2026-12-17T20:00:00Z")
PAST, LATER = "2026-12-16T00:00:00Z", "2026-12-18T00:00:00Z"

# ---- stats: the flag needs FLAG_N plays with a close and an average below 0
assert C.FLAG_N == 100
st = C.stats([-1.0] * 99 + ["", None, "x"])
assert st["n"] == 99 and st["status"] == "early" and st["need"] == 1 and st["mean"] == -1.0 and st["beat"] == 0, st
assert C.stats([-1.0, 1.0] * 49 + [-1.0, -1.0])["status"] == "losing"           # 100 plays, mean -0.02
assert C.stats([-3.0, 3.2] * 50)["status"] == "ahead"                             # mean +0.1, band includes 0
st = C.stats([1.0, 2.0] * 50)
assert st["status"] == "beating" and st["lo"] > 0 and st["beat"] == 100 and st["need"] == 0, st
assert C.stats([])["mean"] is None and C.stats([2.0])["lo"] is None and C.stats([2.0])["status"] == "early"


# ---- stale lines: NHL moneylines lose to the close over 120 plays; NBA spreads beat it over 110; NBA points have
# 30 plays; a game not started yet doesn't count (its CLV is still moving)
def flag(i, sport, market, kind, clv, commence=PAST, result="", profit=""):
    return {"id": f"e{i}|fanduel|{market}||Home|", "sport": sport, "sport_key": "", "kind": kind, "event_id": f"e{i}",
            "game": "Away @ Home", "commence": commence, "market": market, "player": "P" if kind == "prop" else "",
            "pick": "Home", "point": "", "book": "fanduel", "price": 110, "fair": 0.5, "ev": 3.0,
            "confirm": json.dumps({"pinnacle": 1.2}), "first_seen": f"2026-12-15T{i % 24:02d}:00:00Z",
            "last_seen": "2026-12-15T23:00:00Z", "polls": 1, "best_price": 110, "best_ev": 3.0, "close_fair": "",
            "close_at": "", "clv": clv, "result": result, "actual": "", "profit": profit, "graded_at": "", "link": ""}


rows, i = {}, 0
for k in range(120):
    i += 1; r = flag(i, "NHL", "h2h", "game", -0.8 + (k % 4) * 0.2, result="win" if k % 2 else "loss", profit=1.1 if k % 2 else -1)
    rows[r["id"]] = r
for k in range(110):
    i += 1; r = flag(i, "NBA", "spreads", "game", 1.5 + (k % 3) * 0.5); rows[r["id"]] = r
for k in range(30):
    i += 1; r = flag(i, "NBA", "player_points", "prop", 2.0); rows[r["id"]] = r
i += 1; r = flag(i, "NBA", "player_points", "prop", -9.0, commence=LATER); rows[r["id"]] = r
i += 1; r = flag(i, "NBA", "player_points", "prop", 50.0, result="void", profit=0.0); rows[r["id"]] = r  # sat: no CLV
S.save_log(rows)
first = rows

# ---- NBA 3s: CLV stored as a fraction; the calibration version has no file yet
with open(os.path.join(tmp, P.VARIANTS[0][3]), "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=["date", "clv", "pnl_best"]); w.writeheader()
    w.writerows([{"date": "2026-12-12", "clv": 0.04, "pnl_best": 1.2}, {"date": "2026-12-13", "clv": -0.01, "pnl_best": -1}])

# ---- live favourites: Kalshi's fair 5 min later stands in for the close
with open(F.CSV, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=F.COLS); w.writeheader()
    w.writerows([{"edge_5m": 0.06, "result": "won", "pl": 0.3}, {"edge_5m": "", "result": "", "pl": ""}])

# ---- live props: by stat, Kalshi's fair 5 min later; "-" (no quote) and a void have no CLV
with open(LP.CSV, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=LP.COLS); w.writeheader()
    w.writerows([{"stat": "PTS", "edge_5m": 0.05, "result": "won", "pl": 1.1}, {"stat": "PTS", "edge_5m": "-", "result": "lost", "pl": -1.0},
                 {"stat": "REB", "edge_5m": 0.5, "result": "void", "pl": 0.0}])

v = C.view(now=NOW)
json.dumps(v)
assert not v["errors"], v["errors"]
M = {(m["tracker"], m["market"]): m for m in v["markets"]}
assert v["markets"][0]["market"] == "NHL Moneyline", [m["market"] for m in v["markets"]]  # the flagged market leads
nhl = M[("Stale lines", "NHL Moneyline")]
assert nhl["clv"]["status"] == "losing" and nhl["clv"]["n"] == 120 and nhl["clv"]["mean"] == -0.5, nhl
assert nhl["graded"] == 120 and nhl["units"] == 6.0 and nhl["roi"] == 5.0 and nhl["tab"] == "stale/log", nhl
assert nhl["close"] == "Pinnacle devigged"
nba = M[("Stale lines", "NBA Spread")]
assert nba["clv"]["status"] == "beating" and nba["clv"]["n"] == 110 and nba["graded"] == 0 and nba["roi"] is None, nba
pts = M[("Stale lines", "NBA Points")]
assert pts["clv"]["status"] == "early" and pts["plays"] == 31 and pts["clv"]["need"] == 70, pts
assert pts["clv"]["n"] == 30 and pts["clv"]["mean"] == 2.0, pts  # the void's +50% is left out
assert pts["close"] == "FanDuel devigged"
assert "Late scratch" not in {m["tracker"] for m in v["markets"]} | set(C.ALERT_TRACKERS)  # removed (Thomas, 2026-12-28)
th = M[("NBA 3PT model", "3s, 25% model blend")]
assert th["clv"]["n"] == 2 and th["clv"]["mean"] == 1.5 and th["units"] == 0.2 and th["tab"] == "nba/threes", th
assert not any(m["market"].startswith("3s, calibration") for m in v["markets"])
lf = M[("NBA live favourites", "In-game moneyline")]
assert lf["plays"] == 2 and lf["clv"]["n"] == 1 and lf["clv"]["mean"] == 6.0 and lf["graded"] == 1, lf
lp = M[("NBA live props", "In-game points")]
assert lp["plays"] == 2 and lp["clv"]["n"] == 1 and lp["clv"]["mean"] == 5.0 and lp["graded"] == 2 and lp["units"] == 0.1, lp
assert lp["tab"] == "nba/lprops" and M[("NBA live props", "In-game rebounds")]["clv"]["n"] == 0
assert not any(m["tracker"] == "NBA spread fade" for m in v["markets"])  # removed (Thomas, 2026-12-18)
assert v["count"] == {"losing": 1, "ahead": 0, "beating": 1, "early": sum(len(C.by_side(m)) for m in v["markets"]) - 2}, v["count"]
assert v["with_close"] == 120 + 110 + 30 + 2 + 1 + 1 and v["flag_n"] == 100

# combined P/L (Thomas, 2026-12-21): stale lines + live favourites + live props, 1u a play, so ROI = units / graded;
# the 3s model (+0.2u) stays out, and so do voids and open bets
cb = v["combined"]
assert cb["units"] == 6.4 and cb["graded"] == 123 and cb["roi"] == 5.2 and cb["missing"] == [], cb
assert [(b["tracker"], b["units"], b["graded"], b["roi"]) for b in cb["by"]] == [
    ("Stale lines", 6.0, 120, 5.0), ("NBA live favourites", 0.3, 1, 30.0), ("NBA live props", 0.1, 2, 5.0)], cb["by"]
assert cb["by"][0]["units"] == S.view(now=NOW)["logged_summary"]["units"]  # the same total as the Stale lines tab
assert C.combined([])["roi"] is None and C.combined([])["units"] == 0
# units keep their precision, so many markets of 10/11ths add up to the tab's total and not to a sum of roundings
odd = [C.market("Stale lines", f"m{k}", [(None, 10 / 11)], "stale/log", "") for k in range(7)]
assert C.combined(odd)["units"] == round(70 / 11, 2) == 6.36, C.combined(odd)

# ---- by side (Thomas, 2026-12-30): a market with Overs and Unders is listed as two rows, each on its own plays
def mk(name, plays):
    return C.market("Stale lines", name, plays, "stale/log", "")


m = mk("NBA Points", [(2.0, 1.0, "Over")] * 120 + [(-1.0, -1.0, "Under")] * 100 + [(None, None, "Under")])
o, u = C.by_side(m)
assert (o["side"], o["plays"], o["graded"], o["units"], o["roi"], o["clv"]["mean"], o["clv"]["status"]) == (
    "Over", 120, 120, 120.0, 100.0, 2.0, "beating"), o
assert (u["side"], u["plays"], u["graded"], u["units"], u["clv"]["n"], u["clv"]["status"]) == ("Under", 101, 100, -100.0, 100, "losing"), u
assert o["market"] == u["market"] == "NBA Points" and o["tab"] == "stale/log" and o["sides"] == []
assert m["plays"] == 221 and m["units"] == 20.0 and m["clv"]["status"] == "beating"  # the whole market, for the alert rules
assert [x["side"] for x in C.losing([m])] == ["Under"]                    # a losing side is flagged in a market that isn't
one = mk("NHL Saves", [(1.0, None, "Under")])                             # no Over yet: both sides are listed all the same
assert [(x["side"], x["plays"], x["clv"]["mean"], x["roi"]) for x in C.by_side(one)] == [("Over", 0, None, None), ("Under", 1, 1.0, None)]
ml = mk("In-game moneyline", [(-1.0, 1.0, "Home")] * 60 + [(-1.0, 1.0)] * 60)  # no sides (the live favourites): one row
assert ml["sides"] == [] and C.by_side(ml) == [ml] == C.losing([ml])
both = mk("NBA Total", [(-1.0, None, "Over")] * 60 + [(-1.0, None, "Under")] * 60)  # losing only when put together
assert [x["clv"]["status"] for x in C.by_side(both)] == ["early", "early"] and C.losing([both]) == [both]
odd = mk("NBA Assists", [(1.0, 1.0, "Over"), (1.0, 1.0, "")])              # a play with no side on it isn't lost
assert [(x["side"], x["plays"]) for x in C.by_side(odd)] == [("Over", 1), ("Under", 0), (None, 1)]

# moneylines and spreads: favourites and underdogs (Thomas, 2026-12-30)
def ts(market="h2h", kind="game", **k):
    return C.team_side(dict(flag(1, "NBA", market, kind, 1.0), **k))


assert [ts("spreads", point=p, fair=f) for p, f in (("-3.5", 0.4), ("3.5", 0.6), (-1.5, ""), (7, ""))] == [
    "Favourite", "Underdog", "Favourite", "Underdog"]                      # by the number, whatever the price
assert [ts("alternate_spreads", point=p, fair=0.5) for p in ("-10.5", "2.5")] == ["Favourite", "Underdog"]
assert [ts("spreads", point=p, fair=f) for p, f in (("0.0", 0.52), (0, 0.48))] == ["Favourite", "Underdog"]  # pick'em
assert [ts(fair=f) for f in ("0.5", 0.62, 0.499, "")] == ["Favourite", "Favourite", "Underdog", None]
soccer = {"sport": "Eredivisie", "sport_key": "soccer_netherlands_eredivisie"}
assert [ts(fair=f, **soccer) for f in (0.45, 0.37, 0.36)] == ["Favourite", "Favourite", "Underdog"]
assert ts(fair=0.28, pick="Draw", **soccer) == "Draw"
assert ts("totals", pick="Over") is None and ts("player_points", "prop") is None  # not on a team
m = mk("NBA Moneyline", [(1.0, 1.0, "Underdog")] * 3)
assert [(x["side"], x["plays"]) for x in C.by_side(m)] == [("Favourite", 0), ("Underdog", 3)]  # no draw row where none is
m = mk("Eredivisie Moneyline", [(1.0, 1.0, "Draw"), (1.0, 1.0, "Favourite")])
assert [(x["side"], x["plays"]) for x in C.by_side(m)] == [("Favourite", 1), ("Underdog", 0), ("Draw", 1)]

# view(): the sides come from each log's own column, add up to their market, and a side that is off alerts nothing
rows, i = {}, 2000
for pick, n, c, res, pl in (("Over", 100, 1.0, "win", 0.9), ("Under", 105, -0.5, "loss", -1)):
    for k in range(n):
        i += 1; r = dict(flag(i, "NBA", "player_points", "prop", c, result=res, profit=pl), pick=pick); rows[r["id"]] = r
i += 1; r = dict(flag(i, "NBA", "h2h", "game", 1.0), fair=0.3); rows[r["id"]] = r
S.save_log(rows)
with open(LP.CSV, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=LP.COLS); w.writeheader()
    w.writerows([{"stat": "PTS", "side": "Over", "edge_5m": 0.05, "result": "won", "pl": 1.1},
                 {"stat": "PTS", "side": "Under", "edge_5m": 0.02, "result": "lost", "pl": -1.0}])
with open(os.path.join(tmp, P.VARIANTS[0][3]), "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=["date", "side", "clv", "pnl_best"]); w.writeheader()
    w.writerows([{"date": "2026-12-12", "side": "Over", "clv": 0.04, "pnl_best": 1.2}])
C.ALERTS = os.path.join(tmp, "alerts.json")
with open(C.ALERTS, "w") as f:
    json.dump({"markets": [{"tracker": "Stale lines", "market": "NBA Points", "added": "2026-12-15"}]}, f)
S.SIDES_OFF = {("NBA Points", "Over"): "2026-12-16"}
v = C.view(now=NOW)
json.dumps(v)
assert not v["errors"], v["errors"]
T = {(r["market"], x.get("side")): x for r in v["markets"] for x in C.by_side(r)}
assert set(T) == {("NBA Points", "Over"), ("NBA Points", "Under"), ("NBA Moneyline", "Favourite"),
                  ("NBA Moneyline", "Underdog"), ("In-game moneyline", None),
                  ("In-game points", "Over"), ("In-game points", "Under"), ("3s, 25% model blend", "Over"),
                  ("3s, 25% model blend", "Under")}, set(T)
assert (T["NBA Points", "Over"]["clv"]["mean"], T["NBA Points", "Under"]["clv"]["mean"]) == (1.0, -0.5)
assert (T["In-game points", "Over"]["units"], T["In-game points", "Under"]["units"]) == (1.1, -1.0)
assert T["3s, 25% model blend", "Over"]["clv"]["mean"] == 4.0 and T["3s, 25% model blend", "Under"]["plays"] == 0
for r in v["markets"]:
    x = C.by_side(r)
    assert sum(s["plays"] for s in x) == r["plays"] and sum(s["clv"]["n"] for s in x) == r["clv"]["n"], r
    assert round(sum(s["units"] for s in x), 6) == r["units"], r
whole = v["markets"][0]
assert whole["market"] == "NBA Points" and whole["clv"]["n"] == 205 and whole["alerts"] == "on", whole  # a losing side leads
assert (T["NBA Points", "Over"]["alerts"], T["NBA Points", "Under"]["alerts"]) == ("off", "on")
assert T["In-game points", "Over"]["alerts"] == "off" and T["3s, 25% model blend", "Over"]["alerts"] is None
assert [(x["market"], x["side"]) for x in v["losing"]] == [("NBA Points", "Under")]
assert [(x["market"], x["side"]) for x in v["alerts"]["losing"]] == [("NBA Points", "Under")]  # listed with both: a side is asked about by itself
assert v["count"] == {"losing": 1, "ahead": 0, "beating": 1, "early": 7}, v["count"]
assert T["NBA Moneyline", "Underdog"]["plays"] == 1 and T["NBA Moneyline", "Favourite"]["plays"] == 0
assert v["with_close"] == 205 + 1 + 1 + 2 + 1
page = open(os.path.join(os.path.dirname(HERE), "nfl-props-tracker", "app.html"), encoding="utf-8").read()
assert "M=W.flatMap(bySide)" in page and "(v.paper||[]).flatMap(bySide)" in page and "L=v.losing||[]" in page

# the stale-lines tab carries the same CLV status per market
S.save_log(first)
sv = S.view(now=NOW)
bm = {(x["sport"], x["market"]): x for x in sv["by_market"]}
assert sv["by_market"][0]["market"] == "Moneyline" and bm[("NHL", "Moneyline")]["clv"]["status"] == "losing", sv["by_market"]
assert bm[("NBA", "Points")]["clv"]["n"] == 30 and sv["flag_n"] == 100
# voids leave every CLV average: the stale-lines summary and signal
vd = [flag(900, "NBA", "player_points", "prop", 50.0, result="void", profit=0.0), flag(901, "NBA", "h2h", "game", 2.0),
      flag(902, "NBA", "h2h", "game", 4.0)]
assert S.summarise(vd)["with_close"] == 2 and S.summarise(vd)["avg_clv"] == 3.0 and S.summarise(vd)["void"] == 1
assert S.signal(vd)["clv"]["n"] == 2

# one broken tracker doesn't hide the others
F.load_rows = lambda: 1 / 0
v = C.view(now=NOW)
assert len(v["errors"]) == 1 and v["errors"][0].startswith("NBA live favourites") and len(v["markets"]) == 5, v["errors"]
assert v["combined"]["missing"] == ["NBA live favourites"] and v["combined"]["units"] == 6.1, v["combined"]  # named, not hidden
print("ALL OK")
