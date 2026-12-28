"""Offline test for the Alerted tab (alerted.py; Thomas, 2026-12-28): only plays that fit the Discord alert rules on the day
of their game, stale lines and live plays, with the figures the tab shows. The rules are the alerts' own: a change to the
list or to a switch changes the tab. Temp files, no network."""
import csv, json, os, re, sys, tempfile
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import alerted as T
import clv as C
import stale_lines as S
C._path(C.TENNIS)
import nba_live_alerts as A, nba_live_daily as D, nba_live_fav as F, nba_live_props as N

tmp = tempfile.mkdtemp()
S.TRACK = F.TRACK = N.TRACK = tmp
S.LOG = os.path.join(tmp, "s.log")
S.LOG_CSV, S.OTHER_CSV, S.DISAGREE_CSV, S.OFF_CSV = (os.path.join(tmp, f) for f in ("f.csv", "o.csv", "d.csv", "off.csv"))
F.CSV, N.CSV, C.ALERTS = (os.path.join(tmp, f) for f in ("fav.csv", "props.csv", "alerts.json"))
S.SIDES_OFF = {("NBA Rebounds", "Over"): "2026-12-28"}  # switches of the test's own: Thomas's change over time
A.SIDES_OFF = {(N.TRACKER, None, "Over"): "2026-12-27"}
NOW = S.ts("2026-12-29T01:00:00Z")  # Monday Dec 28, 8 PM Eastern
D25, D26, D27, D28 = (f"2026-12-{d}T00:30:00Z" for d in (26, 27, 28, 29))  # 7:30 PM Eastern on Dec 25 to 28


def listed(**markets):
    with open(C.ALERTS, "w", encoding="utf-8") as f:
        json.dump({"rule": "test", "markets": [{"tracker": t, "market": m, "added": d} for (t, m), d in
                                               {**LIST, **markets.get("more", {})}.items()]}, f)


LIST = {("Stale lines", "NBA Rebounds"): "2026-12-26", ("Stale lines", "NBA Points"): "2026-12-21",
        (N.TRACKER, "In-game points"): "2026-12-22", (F.TRACKER, F.MARKET): "2026-12-26"}
listed()


def flag(i, market, pick, commence, result="", profit="", clv="", **kw):
    prop = market.startswith("player_")
    return dict({c: "" for c in S.COLS}, id=f"{i}|fanduel|{market}|P{i}|{pick}|7.5", sport="NBA", kind="prop" if prop else "game",
                event_id=f"e{i}", game="Utah Jazz @ Miami Heat", commence=commence, market=market, player=f"P{i}" if prop else "",
                pick=pick, point=7.5, book="fanduel", price=110, fair=0.5, ev=5.0, confirm=json.dumps({"pinnacle": 1.2}),
                first_seen=S.iso(S.ts(commence) - 3600), last_seen=S.iso(S.ts(commence) - 3000), polls=1, best_price=110, best_ev=5.0,
                clv=clv, result=result, profit=profit, link="https://sportsbook.fanduel.com/x", **kw)


STALE = [flag(1, "player_rebounds", "Under", D25, "win", 1.1, 4.0),    # the day before rebounds joined the list: not alerted
         flag(2, "player_rebounds", "Under", D26, "win", 1.1, 4.0),
         flag(3, "player_rebounds", "Over", D27, "loss", -1, -2.0),    # Overs still alerted on Dec 27
         flag(4, "player_rebounds", "Over", D28),                      # off since Dec 28
         flag(5, "player_rebounds", "Under", D28, clv=9.0),            # started 30 minutes ago
         flag(6, "player_points", "Under", "2026-12-29T03:00:00Z", clv=50.0),  # not started: its CLV still moves
         flag(7, "player_points", "Under", D27, "void", 0, 30.0),      # sat: no CLV
         flag(8, "player_points", "Under", D27, "push", 0, 1.0),
         flag(9, "player_threes", "Under", D27, "win", 1.1, 9.0),      # its market isn't on the list
         flag(10, "h2h", "Utah Jazz", D27, "win", 1.1, 9.0)]
S.save_log({r["id"]: r for r in STALE})


def prop(i, tip, side="Under", stat="PTS", book="fanduel", result="won", pl=1.1, edge="0.05", up="1", game="26DEC27LACMIA"):
    return dict({c: "" for c in N.COLS}, logged_at=S.iso(S.ts(tip) + 1200), game=game, tip=tip, min_in=20, player=f"L{i}",
                stat=stat, side=side, line="20.5", book=book, american=110, decimal=2.1, kalshi_fair=0.55, edge=0.155,
                still_offered=up, edge_5m=edge, result=result, pl=pl)


N.save_rows([prop(1, D27), prop(2, D27, result="lost", pl=-1, up="0", edge="-0.01"), prop(3, D27, side="Over"),
             prop(4, D27, book="fanatics"), prop(5, D26, side="Over", up="", edge="-"),   # both off from Dec 27, not before
             prop(6, D27, stat="AST"), prop(7, D28, result="", pl="", edge="", up="", game="26DEC28LACMIA")])
N.save_rows([prop(4, D27, book="draftkings", result="lost", pl=-1, up="")], N.second_csv())   # alerted at a second book
fav = dict({c: "" for c in F.COLS}, logged_at=S.iso(S.ts(D27) + 1200), event="KXNBAGAME-26DEC27LACMIA", tip=D27, min_in=20,
           team="MIA", book="draftkings", american=-120, decimal=1.8333, kalshi_fair=0.62, edge=0.137, still_offered="1",
           edge_5m=0.08, result="won", pl=0.8333)
F.save_rows([fav, dict(fav, tip=D25, team="LAC")])                     # the second one: before its market joined

v = T.view(NOW)
json.dumps(v, allow_nan=False)
assert v["errors"] == [] and v["day"] == "2026-12-28" and v["since"] == "2026-12-21", v
who = lambda v, k=None: sorted(r["pick"] for r in v["rows"] if k in (None, r["kind"]))
assert who(v, "pre") == ["P2 Under 7.5 Rebounds", "P3 Over 7.5 Rebounds", "P5 Under 7.5 Rebounds", "P6 Under 7.5 Points",
                         "P7 Under 7.5 Points", "P8 Under 7.5 Points"], who(v, "pre")
assert who(v, "live") == ["L1 Under 20.5 points", "L2 Under 20.5 points", "L4 Under 20.5 points", "L5 Over 20.5 points",
                          "L7 Under 20.5 points", "MIA ML"], who(v, "live")
assert [r["book"] for r in v["rows"] if r["pick"].startswith("L4")] == ["DraftKings"]    # not the Fanatics one
assert [r["at"] for r in v["rows"]] == sorted((r["at"] for r in v["rows"]), reverse=True)

pre, live, both = v["views"]["pre"], v["views"]["live"], v["views"]["all"]
assert (pre["n"], pre["graded"], pre["record"], pre["units"], pre["open"], pre["void"]) == (6, 3, "1-1-1", 0.1, 2, 1), pre
assert pre["with_clv"] == 4 and pre["clv"] == 3.0 and pre["beat"] == 75, pre    # 4, -2, 9 and 1: no void, no game to come
assert (live["n"], live["graded"], live["record"], live["units"], live["open"]) == (6, 5, "3-2", 1.03, 1), live
assert live["clv"] == 4.25 and live["with_clv"] == 4, live                      # 5, -1, 5 and 8
assert (live["up"]["n"], live["up"]["told"], live["up"]["record"], live["up"]["units"]) == (2, 3, "2-0", 1.93), live["up"]
assert pre["up"] is None and both["n"] == v["logged"] == len(v["rows"]) == 12
assert both["graded"] == 8 and both["units"] == 1.13 and both["record"] == "4-3-1" and both["roi"] == 14.2, both
assert both["clv"] is None and both["with_clv"] == 0          # two different measures: never averaged together
assert round(sum(both["curve"]), 2) == both["units"] and len(both["curve"]) == both["graded"]
assert both["roi_lo"] < both["roi"] < both["roi_hi"] and T.band([]) == (None, None)
assert (both["today"]["n"], both["today"]["open"], both["today"]["label"]) == (3, 3, "Mon Dec 28"), both["today"]

# one row a market on the list, with what is off in it
M = {(m["tracker"], m["market"]): m for m in v["markets"]}
assert set(M) == set(LIST) and [m["kind"] for m in v["markets"]] == ["pre", "pre", "live", "live"], v["markets"]
assert M[("Stale lines", "NBA Rebounds")]["since"] == "2026-12-26" and M[("Stale lines", "NBA Rebounds")]["n"] == 3
assert M[("Stale lines", "NBA Rebounds")]["sides_off"] == [{"side": "Over", "since": "2026-12-28"}]
assert M[("Stale lines", "NBA Points")]["sides_off"] == []
assert M[(N.TRACKER, "In-game points")]["sides_off"] == [{"side": "Over", "since": "2026-12-27"}]
assert M[(F.TRACKER, F.MARKET)]["sides_off"] == [] and v["books_off"] == [{"book": "Fanatics", "since": "2026-12-27"}]
assert sum(m["n"] for m in v["markets"]) == both["n"]

# a bet slip link only while the game hasn't started; "playable to" as on the alert
row = lambda pick: next(r for r in v["rows"] if r["pick"].startswith(pick))
assert row("P6")["link"].startswith("https://") and row("P5")["link"] == "" == row("L7")["link"]
assert row("P6")["to"] == S.playable(0.5, "prop") and row("L1")["to"] == A.playable(0.55, N.EDGE) and row("L1")["edge"] == 15.5
assert row("L1")["matchup"] == "LAC @ MIA" == row("MIA")["matchup"] and row("L1")["up"] is True and row("L7")["up"] is None

# the same plays as the live channel's own messages count, and as the stale lines' graphic when it is set to alerted only
assert live["n"] == sum(D.was_alerted(p, C.added()) for p in D.plays() if p["day"])
import results_card as R
from datetime import date
R.STALE_ALERTED_ONLY, R.card, seen = True, lambda name, day, ps, *a: seen.append(ps), []
R.stale({r["id"]: r for r in STALE}, date(2026, 12, 27))
assert len(seen[0]) == 3 == sum(r["day"] == "2026-12-27" and r["kind"] == "pre" for r in v["rows"]), seen

# a change to the rules shows here by itself: a market added to the list, a side turned off
listed(more={("Stale lines", "NBA 3s made"): "2026-12-27"})
assert "P9 Under 7.5 3s made" in who(T.view(NOW)) and T.view(NOW)["views"]["pre"]["n"] == 7
S.SIDES_OFF[("NBA Rebounds", "Under")] = "2026-12-26"
assert not [p for p in who(T.view(NOW)) if "Under 7.5 Rebounds" in p]
del S.SIDES_OFF[("NBA Rebounds", "Under")]
S.SIDES_OFF.update({("NBA Points", s): "2026-12-28" for s in ("Over", "Under")})  # both sides off: the earlier alerts stay
o = T.view(NOW)
m = next(m for m in o["markets"] if m["market"] == "NBA Points")
assert [x["side"] for x in m["sides_off"]] == ["Over", "Under"] and m["n"] == 2
assert [p for p in who(o, "pre") if "Points" in p] == ["P7 Under 7.5 Points", "P8 Under 7.5 Points"], who(o, "pre")
S.SIDES_OFF = {("NBA Rebounds", "Over"): "2026-12-28"}
A.SIDES_OFF[(N.TRACKER, "In-game points", "Under")] = "2026-12-28"  # one live market's other side: its earlier alerts stay too
o = T.view(NOW)
m = next(m for m in o["markets"] if m["market"] == "In-game points")
assert m["sides_off"] == [{"side": "Over", "since": "2026-12-27"}, {"side": "Under", "since": "2026-12-28"}] and m["n"] == 4, m
assert who(o, "live") == [p for p in who(v, "live") if not p.startswith("L7")] and o["sides_off"] == C.sides_off(), who(o, "live")
A.SIDES_OFF = {(N.TRACKER, None, "Over"): "2026-12-27"}
listed()

# the list is cut at ROWS, newest first; the figures still count every play
T.ROWS = 4
c = T.view(NOW)
assert len(c["rows"]) == 4 and c["logged"] == 12 and c["views"] == v["views"] and c["rows"] == v["rows"][:4]
T.ROWS = 3000

# a log that can't be read is named and the rest still shows; an unreadable alert list is an error, never "every play"
keep, D.plays = D.plays, lambda: 1 / 0
b = T.view(NOW)
assert b["errors"] == ["Live plays: ZeroDivisionError: division by zero"] and b["views"]["all"]["n"] == b["views"]["pre"]["n"] == 6
D.plays = keep
os.remove(C.ALERTS)
try:
    T.view(NOW)
    raise SystemExit("an unreadable alert list went unnoticed")
except OSError:
    pass

# the page reads only what is sent
page = open(os.path.join(os.path.dirname(HERE), "nfl-props-tracker", "app.html"), encoding="utf-8").read()
tab = page[page.index("function alerted(){"):page.index("/* Kalshi: helpers for the new-series")]
assert set(re.findall(r"\br\.([a-z_]+)", tab)) <= set(v["rows"][0]), set(re.findall(r"\br\.([a-z_]+)", tab)) - set(v["rows"][0])
assert set(re.findall(r"\bm\.([a-z_]+)", tab)) <= set(v["markets"][0]), set(re.findall(r"\bm\.([a-z_]+)", tab)) - set(v["markets"][0])
assert "scratch" not in page.lower()
print("alerted ok")
