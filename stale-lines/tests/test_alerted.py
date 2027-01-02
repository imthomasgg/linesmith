"""Offline test for the Alerted tab (alerted.py; Thomas, 2026-12-28): every past play that fits today's Discord alert rules,
stale lines and live plays, with the figures the tab shows. The rules are the alerts' own: a change to the list or to a
switch changes the tab, whenever a play was logged. Temp files, no network."""
import csv, json, os, re, sys, tempfile
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import alerted as T
import clv as C
import stale_lines as S
C._path(C.TENNIS)
import nba_live_alerts as A, nba_live_daily as D, nba_live_fav as F, nba_live_props as N, nba_live_replay as R, nba_live_unders as U

tmp = tempfile.mkdtemp()
S.TRACK = F.TRACK = N.TRACK = tmp
S.LOG = os.path.join(tmp, "s.log")
S.LOG_CSV, S.OTHER_CSV, S.DISAGREE_CSV, S.OFF_CSV = (os.path.join(tmp, f) for f in ("f.csv", "o.csv", "d.csv", "off.csv"))
F.CSV, N.CSV, C.ALERTS = (os.path.join(tmp, f) for f in ("fav.csv", "props.csv", "alerts.json"))
S.SIDES_OFF = {("NBA Rebounds", "Over"): "2026-12-28"}  # switches of the test's own: Thomas's change over time
A.SIDES_OFF, A.BOOKS_OFF = {(N.TRACKER, None, "Over"): "2026-12-27"}, {"fanatics": "2026-12-27"}
NOW = S.ts("2026-12-29T01:00:00Z")  # Monday Dec 28, 8 PM Eastern
D12, D25, D26, D27, D28 = (f"2026-12-{d}T00:30:00Z" for d in (13, 26, 27, 28, 29))  # 7:30 PM Eastern on Dec 12 and 25 to 28


def listed(only=None, **markets):
    with open(C.ALERTS, "w", encoding="utf-8") as f:
        json.dump({"rule": "test", "markets": [dict(tracker=t, market=m, added=d, **({"side": side[0]} if side else {})) for (t, m, *side), d in
                                               (only or {**LIST, **markets.get("more", {})}).items()]}, f)
    listed.n = getattr(listed, "n", 0) + 1  # a time of its own for every rewrite, even two in one clock tick
    st = os.stat(C.ALERTS)
    os.utime(C.ALERTS, ns=(st.st_atime_ns, st.st_mtime_ns + listed.n * 1_000_000_000))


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


STALE = [flag(1, "player_rebounds", "Under", D25, "win", 1.1, 4.0),    # the day before rebounds joined the list: fits now
         flag(2, "player_rebounds", "Under", D26, "win", 1.1, 4.0),
         flag(3, "player_rebounds", "Over", D27, "loss", -1, -2.0),    # sent on Dec 27, off since: not any more
         flag(4, "player_rebounds", "Over", D28),
         flag(5, "player_rebounds", "Under", D28, clv=9.0),            # started 30 minutes ago
         flag(6, "player_points", "Under", "2026-12-29T03:00:00Z", clv=50.0),  # not started: its CLV still moves
         flag(7, "player_points", "Under", D27, "void", 0, 30.0),      # sat: no CLV
         flag(8, "player_points", "Under", D27, "push", 0, 1.0),
         flag(9, "player_threes", "Under", D27, "win", 1.1, 9.0),      # its market isn't on the list
         flag(10, "h2h", "Utah Jazz", D27, "win", 1.1, 9.0),
         flag(11, "player_rebounds", "Under", D12, "win", 1.1, 4.0)]   # before the first day the tab counts
STALE[9]["point"] = ""  # a moneyline has no number
S.save_log({r["id"]: r for r in STALE})


def prop(i, tip, side="Under", stat="PTS", book="fanduel", result="won", pl=1.1, edge="0.05", up="1", game="26DEC27LACMIA", am=110):
    return dict({c: "" for c in N.COLS}, logged_at=S.iso(S.ts(tip) + 1200), game=game, tip=tip, min_in=20, player=f"L{i}",
                stat=stat, side=side, line="20.5", book=book, american=am, decimal=2.1, kalshi_fair=0.55, edge=0.155,
                still_offered=up, edge_5m=edge, result=result, pl=pl)


N.save_rows([prop("a", D27), prop("b", D27, result="lost", pl=-1, up="1", edge="-0.01"), prop("c", D27, side="Over"),
             prop("d", D27, book="fanatics"), prop("e", D26, side="Over", up="", edge="-"),   # both sent before Dec 27
             prop("f", D27, stat="AST"), prop("g", D28, result="", pl="", edge="", up="", game="26DEC28LACMIA"),
             prop("h", D25, am=30000, pl=300), prop("i", D25, book="fanatics", game="26DEC25LACMIA")])  # h: dead, over +900
N.save_rows([prop("d", D27, book="draftkings", result="lost", pl=-1, up="")], N.second_csv())   # alerted at a second book
fav = dict({c: "" for c in F.COLS}, logged_at=S.iso(S.ts(D27) + 1200), event="KXNBAGAME-26DEC27LACMIA", tip=D27, min_in=20,
           team="MIA", book="draftkings", american=-120, decimal=1.8333, kalshi_fair=0.62, edge=0.137, still_offered="1",
           edge_5m=0.08, result="won", pl=0.8333)
F.save_rows([fav, dict(fav, tip=D25, team="LAC", still_offered="0"), dict(fav, book="fanatics", team="UTA")])
# what the next price update said, and the bet that the Fanatics play of Dec 25 hid (nba_live_replay.py); the Unders test's own
# answer, for the plays it follows, goes first
K = lambda who, log="log", game="26DEC27LACMIA": f"{log}|{game}|{N.norm('L' + who)}|PTS"
R.save({"found": {K("a"): "gone", K("b"): "worse", K("d", "second"): "none"},
        "hidden": {K("i", game="26DEC25LACMIA"): dict(prop("i", D25, game="26DEC25LACMIA", am=120, pl=1.2), found="up"),
                   K("j", game="26DEC25LACMIA"): None}})
with open(U.path(), "w", encoding="utf-8", newline="") as f:
    w = csv.DictWriter(f, U.COLS)
    w.writeheader()
    w.writerow(dict({c: "" for c in U.COLS}, game="26DEC27LACMIA", player="La", stat="PTS", found="up"))

v = T.view(NOW)
json.dumps(v, allow_nan=False)
assert v["errors"] == [] and v["day"] == "2026-12-28", v
assert v["starts"] == ["2026-12-13", "2026-12-20", "2026-12-28"] and v["rules"] == "2026-12-28", v["starts"]
who = lambda v, k=None: sorted(r["pick"] for r in v["rows"] if k in (None, r["kind"]))
W = lambda v, start="2026-12-13": v["by"][start]["views"]
assert who(v, "pre") == ["P1 Under 7.5 Rebounds", "P2 Under 7.5 Rebounds", "P5 Under 7.5 Rebounds", "P6 Under 7.5 Points",
                         "P7 Under 7.5 Points", "P8 Under 7.5 Points"], who(v, "pre")
assert who(v, "props") == [f"L{x} Under 20.5 points" for x in "abdgi"] and who(v, "fav") == ["LAC ML", "MIA ML"], who(v)
row = lambda pick, v=v: next(r for r in v["rows"] if r["pick"].startswith(pick))
assert (row("Ld")["book"], row("Li")["book"], row("Li")["price"]) == ("DraftKings", "FanDuel", 120)    # not the Fanatics ones
assert [r["at"] for r in v["rows"]] == sorted((r["at"] for r in v["rows"]), reverse=True)

pre, props, favs, every = (W(v)[k] for k in ("pre", "props", "fav", "all"))
assert (pre["n"], pre["graded"], pre["record"], pre["units"], pre["open"], pre["void"]) == (6, 3, "2-0-1", 2.2, 2, 1), pre
assert pre["with_clv"] == 4 and pre["clv"] == 4.5 and pre["beat"] == 100, pre    # 4, 4, 9 and 1: no void, no game to come
assert (props["n"], props["graded"], props["record"], props["units"], props["open"]) == (5, 4, "2-2", 0.3, 1), props
assert props["clv"] == 3.5 and props["with_clv"] == 4, props                     # 5, -1, 5 and 5
assert (favs["n"], favs["record"], favs["units"], favs["clv"]) == (2, "2-0", 1.67, 8.0), favs
assert every["n"] == v["logged"] == len(v["rows"]) == 13 and every["graded"] == 9 and every["record"] == "6-2-1", every
assert every["units"] == 4.17 and every["roi"] == 46.3, every
assert every["clv"] is None and every["with_clv"] == 0 and every["up"] is None   # different measures: never put together
assert round(sum(every["curve"]), 2) == every["units"] and len(every["curve"]) == every["graded"]
assert every["roi_lo"] < every["roi"] < every["roi_hi"] and T.band([]) == (None, None)
assert (every["today"]["n"], every["today"]["open"], every["today"]["label"]) == (3, 3, "Mon Dec 28"), every["today"]

# still up: a prop at the book's next price update (the log's own flag is no help), a favourite at the next check
assert (props["up"]["n"], props["up"]["told"], props["up"]["record"], props["up"]["units"]) == (2, 3, "2-0", 2.3), props["up"]
assert (favs["up"]["n"], favs["up"]["told"], favs["up"]["units"]) == (1, 2, 0.83) and pre["up"] is None, favs["up"]
assert [row(f"L{x}")["up"] for x in "abdgi"] == [True, False, None, None, True] and row("LAC")["up"] is False

# what was really sent, by the rules of the day: not before its market joined the list, never a bet nothing logged
assert sorted(r["pick"][:2] for r in v["rows"] if not r["sent"]) == ["LA", "Li", "P1"] and every["sent"] == 10, every["sent"]

# the later starts: the same plays, fewer days. "2026-12-28", the last change of a rule, is what tests them
assert W(v, "2026-12-20") == W(v) and [W(v, "2026-12-28")[k]["n"] for k in ("all", "pre", "props", "fav")] == [3, 2, 1, 0]
assert W(v, "2026-12-28")["fav"]["roi"] is None and W(v, "2026-12-28")["fav"]["up"] is None

# one row a market that alerts, with the side that is off in it
M = {m["market"]: m for m in v["by"]["2026-12-13"]["markets"]}
assert [(m["kind"], m["market"], m["n"]) for m in v["by"]["2026-12-13"]["markets"]] == [
    ("pre", "NBA Points", 3), ("pre", "NBA Rebounds", 3), ("props", "In-game points", 5), ("fav", F.MARKET, 2)], M
assert {k: m["sides"] for k, m in M.items()} == {"NBA Points": [], "NBA Rebounds": ["Under"], "In-game points": ["Under"], F.MARKET: []}
assert v["books_off"] == [{"book": "Fanatics", "since": "2026-12-27"}] and v["sides_off"] == C.sides_off()

# a bet slip link only while the game hasn't started; "playable to" as on the alert
assert row("P6")["link"].startswith("https://") and row("P5")["link"] == "" == row("Lg")["link"]
assert row("P6")["to"] == S.playable(0.5, "prop") and row("La")["to"] == A.playable(0.55, N.EDGE) and row("La")["edge"] == 15.5
assert row("La")["matchup"] == "LAC @ MIA" == row("MIA")["matchup"]

# the rule is the alerts' own: what the tab leaves out is what the live channel would not send today
sent, A.webhook = [], lambda: "x"
S.post = lambda url, p, *a, **k: sent.append(p) or True
for r in N.load_rows():
    A.send(N.TRACKER, [dict(r, pick=r["player"], matchup="", market_name=N.market_name(r["stat"]), bar=N.EDGE, link="")], lambda *a: None)
assert len(sent) == 4 and {r["player"] for r in N.load_rows() if A.alerts_now(
    N.TRACKER, N.market_name(r["stat"]), r["side"], r["book"], C.alerting())} == {"La", "Lb", "Lg", "Lh"}, len(sent)

# a change to the rules shows here by itself, for every past play: a market added to the list, a side turned off
listed(more={("Stale lines", "NBA 3s made"): "2026-12-28"})
o = T.view(NOW)
assert "P9 Under 7.5 3s made" in who(o) and W(o)["pre"]["n"] == 7 and row("P9", o)["sent"] is False
S.SIDES_OFF.update({("NBA Points", s): "2026-12-29" for s in ("Over", "Under")})  # both sides: the market has no row left
o = T.view(NOW)
assert not [p for p in who(o, "pre") if "Points" in p] and "NBA Points" not in {m["market"] for m in o["by"]["2026-12-20"]["markets"]}
assert o["rules"] == "2026-12-29" and o["starts"] == ["2026-12-13", "2026-12-20", "2026-12-29"], o["starts"]
S.SIDES_OFF = {("NBA Rebounds", "Over"): "2026-12-28"}
A.SIDES_OFF[(N.TRACKER, "In-game points", "Under")] = "2026-12-28"
assert who(T.view(NOW), "props") == []
del A.SIDES_OFF[(N.TRACKER, "In-game points", "Under")]
A.SIDES_OFF[(F.TRACKER, F.MARKET, None)] = "2026-12-28"  # a whole market, as the favourites since 2026-12-28: no play, no row
listed()
o = T.view(NOW)
json.dumps(o, allow_nan=False)
assert o["errors"] == [] and who(o, "fav") == [] and who(o, "props") == who(v, "props") and o["logged"] == 11, o["errors"]
assert all("fav" not in {m["kind"] for m in b["markets"]} and b["views"]["fav"]["n"] == 0 for b in o["by"].values())
assert W(o)["all"]["units"] == round(every["units"] - favs["units"], 2)
assert {"tracker": F.TRACKER, "market": F.MARKET, "side": None, "since": "2026-12-28"} in o["sides_off"]
# a side on the list by itself (Thomas, 2027-01-02): its plays and a row that says so; the other side only once it's there too
off, S.SIDES_OFF = S.SIDES_OFF, {}
reb, ml = ("Stale lines", "NBA Rebounds"), ("Stale lines", "NBA Moneyline")
def shown(only):
    listed(only)
    o = T.view(NOW)
    assert o["errors"] == [], o["errors"]
    return sorted(p[:2] for p in who(o, "pre")), [(m["market"], m["sides"], m["n"]) for m in o["by"]["2026-12-13"]["markets"]], o
unders, overs = ["P1", "P2", "P5"], ["P3", "P4"]
p, m, o = shown({(*reb, "Under"): "2026-12-26"})
assert p == unders and m == [("NBA Rebounds", ["Under"], 3)] and not row("P1", o)["sent"] and row("P2", o)["sent"], (p, m)
p, m, o = shown({(*reb, "Under"): "2026-12-26", (*reb, "Over"): "2026-12-28"})
assert p == sorted(unders + overs) and m == [("NBA Rebounds", ["Over", "Under"], 5)], (p, m)
assert not row("P3", o)["sent"] and row("P4", o)["sent"]                  # each since its own day
assert shown({(*ml, "Underdog"): "2026-12-20"})[:2] == ([], [("NBA Moneyline", ["Underdog"], 0)])
p, m, o = shown({(*ml, "Favourite"): "2026-12-20"})                      # the fair 50% of a pick'em is the favourite's
assert p == ["Ut"] and m == [("NBA Moneyline", ["Favourite"], 1)], (p, m)
S.SIDES_OFF = {("NBA Moneyline", "Favourite"): "2026-12-28"}              # the switch goes by the same sides, and comes first
assert shown({(*ml, "Favourite"): "2026-12-20"})[:2] == ([], [])
S.SIDES_OFF = off
# a side that joins the list changes the rules too: its plays until then are what got it there, so they can't test them
listed(more={(*ml, "Favourite"): "2026-12-29"})
o = T.view(NOW)
assert o["rules"] == "2026-12-29" == o["starts"][-1] and W(o, "2026-12-29")["all"]["n"] == 0 and "Ut" in {p[:2] for p in who(o, "pre")}, o["starts"]
listed()
A.SIDES_OFF, A.BOOKS_OFF = {(N.TRACKER, None, "Over"): "2026-12-27"}, {}  # Fanatics back on: its plays, not the same bets twice
o = T.view(NOW)
assert who(o, "props") == who(v, "props") and {row(x, o)["book"] for x in ("Ld", "Li")} == {"Fanatics"}, who(o, "props")
A.BOOKS_OFF = {"fanatics": "2026-12-27"}
listed()
assert T.view(NOW) == v

# before anything was looked up (the first minute after a start): the plays are there, the rest can't be told yet
os.rename(R.path(), R.path() + ".x"), os.rename(U.path(), U.path() + ".x")
o = T.view(NOW)
assert o["errors"] == [] and who(o, "props") == [p for p in who(v, "props") if not p.startswith("Li")] and W(o)["props"]["up"] is None
os.rename(R.path() + ".x", R.path()), os.rename(U.path() + ".x", U.path())

# the list is cut at ROWS, newest first; the figures still count every play
T.ROWS = 4
c = T.view(NOW)
assert len(c["rows"]) == 4 and c["logged"] == 13 and c["by"] == v["by"] and c["rows"] == v["rows"][:4]
T.ROWS = 3000

# a log that can't be read is named and the rest still shows; an unreadable alert list is an error, never "every play"
keep, D.plays = D.plays, lambda: 1 / 0
b = T.view(NOW)
assert b["errors"] == ["Live plays: ZeroDivisionError: division by zero"] and W(b)["all"]["n"] == W(b)["pre"]["n"] == 6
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
one = set(v["by"]["2026-12-13"]["markets"][0]) | {"name", "sub"}   # those two are the page's own
assert set(re.findall(r"\bm\.([a-z_]+)", tab)) <= one, set(re.findall(r"\bm\.([a-z_]+)", tab)) - one
assert "scratch" not in page.lower()
print("alerted ok")
