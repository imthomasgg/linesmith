"""Offline test for the CLV scorecard (clv.py): every tracker's plays by market, losing markets flagged at 100 plays."""
import csv, json, os, sys, tempfile
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import clv as C
import stale_lines as S
import late_scratch as L
C._path(C.NBA_PROPS); C._path(C.TENNIS)
import paper_view as P, nba_live_fav as F, nba_live_props as LP

tmp = tempfile.mkdtemp()
S.TRACK = L.TRACK = F.TRACK = LP.TRACK = tmp
LP.CSV = os.path.join(tmp, "lp.csv")
S.LOG_CSV, S.BOARD, S.LOG, S.OTHER_CSV, S.DISAGREE_CSV = (os.path.join(tmp, f) for f in ("f.csv", "b.json", "l.log", "o.csv", "d.csv"))
L.CSV, F.CSV = (os.path.join(tmp, f) for f in ("a.csv", "lf.csv"))
P.PAPER = tmp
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

# ---- late scratch: two points overs (one with no FanDuel line at the close), one not started
with open(L.CSV, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=L.COLS); w.writeheader()
    for j, (clv, com, res, pr) in enumerate([(3.0, PAST, "win", 0.9), ("", PAST, "loss", -1), (5.0, LATER, "", ""),
                                             (40.0, PAST, "void", 0.0)]):  # the last one sat: no CLV
        w.writerow({"id": f"s{j}", "market": "player_points", "commence": com, "clv": clv, "result": res, "profit": pr,
                    "edge": 2.0, "first_seen": PAST})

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
sc = M[("Late scratch", "NBA Points overs")]
assert sc["plays"] == 3 and sc["clv"]["n"] == 1 and sc["clv"]["mean"] == 3.0 and sc["units"] == -0.1, sc
th = M[("NBA 3PT model", "3s, 25% model blend")]
assert th["clv"]["n"] == 2 and th["clv"]["mean"] == 1.5 and th["units"] == 0.2 and th["tab"] == "nba/threes", th
assert not any(m["market"].startswith("3s, calibration") for m in v["markets"])
lf = M[("NBA live favourites", "In-game moneyline")]
assert lf["plays"] == 2 and lf["clv"]["n"] == 1 and lf["clv"]["mean"] == 6.0 and lf["graded"] == 1, lf
lp = M[("NBA live props", "In-game points")]
assert lp["plays"] == 2 and lp["clv"]["n"] == 1 and lp["clv"]["mean"] == 5.0 and lp["graded"] == 2 and lp["units"] == 0.1, lp
assert lp["tab"] == "nba/lprops" and M[("NBA live props", "In-game rebounds")]["clv"]["n"] == 0
assert not any(m["tracker"] == "NBA spread fade" for m in v["markets"])  # removed (Thomas, 2026-12-18)
assert v["count"] == {"losing": 1, "ahead": 0, "beating": 1, "early": len(v["markets"]) - 2}, v["count"]
assert v["with_close"] == 120 + 110 + 30 + 1 + 2 + 1 + 1 and v["flag_n"] == 100

# combined P/L (Thomas, 2026-12-21): stale lines + live favourites + live props, 1u a play, so ROI = units / graded;
# late scratch (-0.1u) and the 3s model (+0.2u) stay out, and so do voids and open bets
cb = v["combined"]
assert cb["units"] == 6.4 and cb["graded"] == 123 and cb["roi"] == 5.2 and cb["missing"] == [], cb
assert [(b["tracker"], b["units"], b["graded"], b["roi"]) for b in cb["by"]] == [
    ("Stale lines", 6.0, 120, 5.0), ("NBA live favourites", 0.3, 1, 30.0), ("NBA live props", 0.1, 2, 5.0)], cb["by"]
assert cb["by"][0]["units"] == S.view(now=NOW)["logged_summary"]["units"]  # the same total as the Stale lines tab
assert C.combined([])["roi"] is None and C.combined([])["units"] == 0
# units keep their precision, so many markets of 10/11ths add up to the tab's total and not to a sum of roundings
odd = [C.market("Stale lines", f"m{k}", [(None, 10 / 11)], "stale/log", "") for k in range(7)]
assert C.combined(odd)["units"] == round(70 / 11, 2) == 6.36, C.combined(odd)

# the stale-lines and late-scratch tabs carry the same CLV status per market
sv = S.view(now=NOW)
bm = {(x["sport"], x["market"]): x for x in sv["by_market"]}
assert sv["by_market"][0]["market"] == "Moneyline" and bm[("NHL", "Moneyline")]["clv"]["status"] == "losing", sv["by_market"]
assert bm[("NBA", "Points")]["clv"]["n"] == 30 and sv["flag_n"] == 100
lv = L.view(now=NOW)
assert lv["by_market"][0]["clv"]["n"] == 1 and lv["by_market"][0]["n"] == 4, lv["by_market"]
# voids leave every CLV average: the stale-lines summary and signal, late scratch's summary (CLV and line CLV)
vd = [flag(900, "NBA", "player_points", "prop", 50.0, result="void", profit=0.0), flag(901, "NBA", "h2h", "game", 2.0),
      flag(902, "NBA", "h2h", "game", 4.0)]
assert S.summarise(vd)["with_close"] == 2 and S.summarise(vd)["avg_clv"] == 3.0 and S.summarise(vd)["void"] == 1
assert S.signal(vd)["clv"]["n"] == 2
ls = L.summary([{"result": "void", "clv": "40", "line_clv": "2", "edge": "2"}, {"result": "", "clv": "3", "line_clv": "1", "edge": "2"}])
assert ls["with_clv"] == 1 and ls["avg_clv"] == 3.0 and ls["with_close"] == 1 and ls["avg_line_clv"] == 1.0, ls

# one broken tracker doesn't hide the others
F.load_rows = lambda: 1 / 0
v = C.view(now=NOW)
assert len(v["errors"]) == 1 and v["errors"][0].startswith("NBA live favourites") and len(v["markets"]) == len(M) - 1, v["errors"]
assert v["combined"]["missing"] == ["NBA live favourites"] and v["combined"]["units"] == 6.1, v["combined"]  # named, not hidden
print("ALL OK")
