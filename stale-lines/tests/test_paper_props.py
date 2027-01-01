"""Offline test for the paper log of props at more books and of NBA combos (paper_props.py; fake Odds API, temp files):
what it logs, that the alerts, the board and the main log never see any of it, the close, the grading and the CLV tab."""
import json, os, sys, tempfile
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.MORE_SPORTS = S.KALSHI_BOT = S.SHADOW_PIN = S.ALT = False
S.LOG_CSV, S.BOARD, S.LOG, S.KELLY, S.OTHER_CSV, S.DISAGREE_CSV, S.OFF_CSV, S.CREDITS = (
    os.path.join(tmp, f) for f in ("f.csv", "b.json", "l.log", "k.json", "o.csv", "d.csv", "off.csv", "c.json"))
import clv as C, paper_props as P
P.LOG_CSV = os.path.join(tmp, "paper.csv")
NOW = S.ts("2026-12-27T22:00:00Z")  # in the past: quote_time() reads the real clock
START = "2026-12-28T00:00:00Z"
sent = []
S.alert = lambda new: sent.extend(new)


def bk(key, outs, at=NOW):
    up = S.iso(at - 20)
    return {"key": key, "last_update": up, "markets": [{"key": m, "last_update": up, "outcomes": o} for m, o in outs]}


def ou(mkt, player, pt, o, u):
    side = lambda n, p: {"name": n, "description": player, "point": pt, "price": p,
                         "link": "https://sports.{state}.betrivers.com/x"}
    return (mkt, [side("Over", o), side("Under", u)])


def game(*books, id="e1", start=START):
    return {"id": id, "commence_time": start, "home_team": "Home", "away_team": "Away", "bookmakers": list(books)}


PTS, PA = "player_points", "player_points_assists"
# BetRivers +115 on A Over (fair 50%, Novig agrees); theScore Bet +112 on the same side; DraftKings +110 on B Over
props = game(bk("fanduel", [ou(PTS, "A", 20.5, -110, -110), ou(PTS, "B", 10.5, -110, -110), ou(PTS, "C", 5.5, -110, -110)]),
             bk("novig", [ou(PTS, "A", 20.5, -102, -102), ou(PTS, "B", 10.5, -102, -102)]),
             bk("draftkings", [ou(PTS, "A", 20.5, -115, -105), ou(PTS, "B", 10.5, 110, -140)]),
             bk("betrivers", [ou(PTS, "A", 20.5, 115, -145), ou(PTS, "B", 10.5, 108, -140),
                              ou(PTS, "C", 5.5, 120, -150)]),           # C: no second source, never a play
             bk("espnbet", [ou(PTS, "A", 20.5, 112, -140)]))
combos = game(bk("fanduel", [ou(PA, "A", 25.5, -110, -110), ou("player_double_double", "A", 0.5, -110, -110)]),
              bk("novig", [ou(PA, "A", 25.5, -102, -102)]),
              bk("draftkings", [ou(PA, "A", 25.5, -140, 112)]), bk("betrivers", [ou(PA, "A", 25.5, -145, 115)]))
calls = []


def feed(path, **p):
    calls.append((path, p))
    if path == "basketball_nba/events":
        return [{k: props[k] for k in ("id", "commence_time", "home_team", "away_team")}]
    if path == "basketball_nba/events/e1/odds":
        return combos if PA in p["markets"] else props
    return []


S.get = feed
# ---------------------------------------------------------------- one region in every pull, and not BetMGM (Thomas)
assert S.PAPER_BOOKS == ["betrivers", "espnbet"] and not set(S.PAPER_BOOKS) & set(S.ALL_TARGETS)
assert len(S.PROP_BOOKS) == 9 and set(P.COMBO_NAMES) == {PA, "player_points_rebounds", "player_rebounds_assists"}
assert not set(P.COMBO_NAMES) & set(S.MKT)                                  # the main scan can't read a combo
assert set(P.COMBO_NAMES) <= set(S.PROPS["basketball_nba"]["stat"])         # and grade() can settle one
assert all(("NBA", m) in S.PROP_DISP for m in P.COMBO_NAMES)

# ---------------------------------------------------------------- the 5-minute poll: the main log is what it was
main = {}
S.poll(main, NOW)
assert [(r["book"], r["player"]) for r in main.values()] == [("draftkings", "B")], main
assert [r["player"] for r in sent] == ["B"] and {b["book"] for b in S.BOARDS["main"]} == {"draftkings"}
pull = next(p for path, p in calls if path == "basketball_nba/events/e1/odds")
assert pull["bookmakers"].split(",") == S.PROP_BOOKS and PA not in pull["markets"]
assert len(S.PAPER) == 1

# ---------------------------------------------------------------- the paper pass: a row a book, and the combos in their own pull
rows = {}
calls.clear()
assert P.step(rows, NOW) == 5 and not S.PAPER
got = {(r["book"], r["market"], r["player"], r["pick"]) for r in rows.values()}
assert got == {("betrivers", PTS, "A", "Over"), ("espnbet", PTS, "A", "Over"), ("betrivers", PTS, "B", "Over"),
               ("draftkings", PA, "A", "Under"), ("betrivers", PA, "A", "Under")}, got
assert [c[0] for c in calls] == ["basketball_nba/events/e1/odds"]
assert calls[0][1]["bookmakers"].split(",") == S.PROP_BOOKS and set(calls[0][1]["markets"].split(",")) == set(P.COMBO_NAMES)
a = next(r for r in rows.values() if r["book"] == "betrivers" and r["player"] == "A" and r["market"] == PTS)
assert a["ev"] == 7.5 and a["clv"] == 7.5 and a["link"] == "" and a["sport"] == "NBA"
assert len(sent) == 1 and len(main) == 1 and not S.NEW                      # no alert, nothing in the main log
assert "left off" not in (open(S.LOG).read() if os.path.exists(S.LOG) else "")  # and no line about its links
assert len(P.load()) == 5

# a BetRivers price over 10 minutes old is no play here either (Thomas, 2026-12-30; this log took any age for one day)
old = game(*[b if b["key"] != "betrivers" else bk("betrivers", [ou(PTS, "A", 20.5, 115, -145)], NOW - 620) for b in props["bookmakers"]], id="e7")
assert P.see({}, old, "NBA", S.quotes(old, "prop"), NOW, ["betrivers", "espnbet"]) == 1           # theScore Bet's only
fresh = game(*[b if b["key"] != "betrivers" else bk("betrivers", [ou(PTS, "A", 20.5, 115, -145)], NOW - 560) for b in props["bookmakers"]], id="e7")
assert P.see({}, fresh, "NBA", S.quotes(fresh, "prop"), NOW, ["betrivers", "espnbet"]) == 2
# said in the paper log's own name and hour: it never uses up the hour of the alerts' line for the same sportsbook
said = lambda: [x.split(" ", 2)[2].strip() for x in open(S.LOG) if "over 10 min old" in x]
S.OLD_SOURCE.clear(); open(S.LOG, "w").close()
aged = lambda b: dict(b, last_update=S.iso(NOW - 620), markets=[dict(m, last_update=S.iso(NOW - 620)) for m in b["markets"]])
oldboth = game(*[aged(b) if b["key"] in ("betrivers", "draftkings") else b for b in props["bookmakers"]], id="e8")
S._TL.paper = True                                                           # as in the paper log's own thread (loop)
try:
    S.scan_event(oldboth, "prop", NOW, ["betrivers", "draftkings", "espnbet"], q=S.quotes(oldboth, "prop"))
    S.scan_event(oldboth, "prop", NOW + 60, ["betrivers", "draftkings", "espnbet"], q=S.quotes(oldboth, "prop"))
finally:
    S._TL.paper = False
assert sorted(said()) == ["paper log: BetRivers's own prices are over 10 min old, or carry no time: no play at them until they move",
                          "paper log: DraftKings's own prices are over 10 min old, or carry no time: no play at them until they move"], said()
S.scan_event(oldboth, "prop", NOW + 120, ["draftkings"], q=S.quotes(oldboth, "prop"))   # the alerts' scan, two minutes later
assert said()[-1].startswith("DraftKings's own prices are over 10 min old") and len(said()) == 3, said()
S.OLD_SOURCE.clear()

# ---------------------------------------------------------------- the same prices again: nothing new, and combos wait 60 s
calls.clear()
S.PAPER.append((props, "NBA", S.quotes(props, "prop"), NOW + 30))
assert P.step(rows, NOW + 30) == 0 and not calls and a["polls"] == 2
assert P.step(rows, NOW + 61) == 0 and len(calls) == 1
P.LAST.clear(); calls.clear()
S.EVENTS["basketball_nba"] = (NOW, [dict(props, commence_time=S.iso(NOW + 5 * 3600)),       # over 3 h out: every 5 min
                                    dict(props, id="far", commence_time=S.iso(NOW + 9 * 3600)),   # over 8 h: not yet
                                    dict(props, id="on", commence_time=S.iso(NOW - 60))])         # started: never
assert [e["id"] for _, e in P.combos_due(NOW)] == ["e1"]
P.LAST["e1"] = NOW
assert not P.combos_due(NOW + 290) and P.combos_due(NOW + 299)
# a better price later is noted, the logged one stays; another number at the same book is the same play
props["bookmakers"][3] = bk("betrivers", [ou(PTS, "A", 20.5, 118, -145), ou(PTS, "A", 19.5, 100, -130)], NOW + 90)
props["bookmakers"][0]["markets"][0]["outcomes"] += ou(PTS, "A", 19.5, -130, 105)[1]
props["bookmakers"][1]["markets"][0]["outcomes"] += ou(PTS, "A", 19.5, -125, 115)[1]
S.PAPER.append((props, "NBA", S.quotes(props, "prop"), NOW + 90))
P.LAST["e1"] = NOW + 90
assert P.step(rows, NOW + 90) == 0 and a["price"] == 115 and a["best_price"] == 118

# ---------------------------------------------------------------- the close follows FanDuel, off our number too
props["bookmakers"][0] = bk("fanduel", [ou(PTS, "A", 21.5, -110, -110)], NOW + 600)
S.PAPER.append((props, "NBA", S.quotes(props, "prop"), NOW + 600))
combos["bookmakers"][0] = bk("fanduel", [ou(PA, "A", 24.5, -110, -110)], NOW + 600)
S.EVENTS["basketball_nba"] = (NOW, [props])
P.step(rows, NOW + 600)
assert a["close_point"] == 21.5 and abs(a["close_fair"] - S.shift_fair(0.5, 21.5, 20.5, 2.7)) < 1e-3 and a["clv"] > 7.5
u = next(r for r in rows.values() if r["book"] == "draftkings")
assert u["close_point"] == 24.5 and u["clv"] > u["ev"]                       # the Under got better: FanDuel came down
was = a["close_fair"]
S.PAPER.append((props, "NBA", S.quotes(props, "prop"), S.ts(START) + 5))     # in play: left alone
assert P.step(rows, S.ts(START) + 5) == 0 and a["close_fair"] == was

# ---------------------------------------------------------------- credits: the alerts come first
S.EVENTS["basketball_nba"] = (NOW, [props])
for low in (dict(credits_left=S.CREDIT_FLOOR - 1), dict(credits_month=S.ALT_CAP + 1, credits_window_h=24)):
    old = dict(S.STATUS); S.STATUS.update(low); P.LAST.clear(); calls.clear()
    S.PAPER.append((props, "NBA", S.quotes(props, "prop"), NOW + 700))
    P.step(rows, NOW + 700)
    assert not calls and not S.PAPER, low                                    # the free half carries on
    S.STATUS.update(old)
# but not on the night Thomas lifted that pause (Dec 31), as long as the key isn't running short
was, S.ALT_UNCAPPED = S.ALT_UNCAPPED, (S.iso(NOW + 600), S.iso(NOW + 800))
for left, at, pulls in ((None, 700, 1), (S.CREDIT_FLOOR - 1, 700, 0), (None, 800, 0)):
    old = dict(S.STATUS); S.STATUS.update(credits_month=S.ALT_CAP + 1, credits_window_h=24, credits_left=left)
    P.LAST.clear(); calls.clear()
    P.step(rows, NOW + at)
    assert len(calls) == pulls, (left, at, calls)
    S.STATUS.update(old)
S.ALT_UNCAPPED = was

# ---------------------------------------------------------------- one event that won't read costs only itself
S.PAPER.append(({"id": "bad"}, "NBA", {}, NOW + 800))
S.PAPER.append((dict(props, id="e2"), "NBA", S.quotes(dict(props, bookmakers=[
    bk("fanduel", [ou(PTS, "Z", 20.5, -110, -110)], NOW + 800), bk("novig", [ou(PTS, "Z", 20.5, -102, -102)], NOW + 800),
    bk("espnbet", [ou(PTS, "Z", 20.5, 115, -145)], NOW + 800)]), "prop"), NOW + 800))
P.LAST["e1"] = NOW + 800
assert P.step(rows, NOW + 800) == 1

# ---------------------------------------------------------------- grading: the combo is the two stats added up
box = {"events": [{"id": "9", "status": {"type": {"completed": True}}, "competitions": [{"competitors": [
    {"homeAway": "home", "team": {"displayName": "Home"}}, {"homeAway": "away", "team": {"displayName": "Away"}}]}]}]}
stats = {"boxscore": {"players": [{"statistics": [{"labels": ["MIN", "PTS", "REB", "AST"], "athletes": [
    {"athlete": {"displayName": "A"}, "stats": ["30", "21", "5", "4"]},
    {"athlete": {"displayName": "B"}, "stats": [], "didNotPlay": True}]}]}, {"statistics": [{"labels": ["MIN", "PTS"], "athletes": [
        {"athlete": {"displayName": "Other Team"}, "stats": ["20", "8"]}]}]}]}}
S.espn = lambda path, league="basketball/nba": box if path.startswith("/scoreboard") else stats
P._t["grade"] = 0
P.step(rows, S.ts(START) + 4 * 3600)
res = {(r["book"], r["market"], r["player"]): (r["result"], r["actual"]) for r in rows.values()}
assert res[("betrivers", PTS, "A")] == ("win", 21.0) and res[("draftkings", PA, "A")] == ("win", 25.0), res
assert res[("betrivers", PTS, "B")][0] == "void"                             # he sat
b = S.box("Away", "Home", START)["a"]
assert (b["PTS+AST"], b["PTS+REB"], b["REB+AST"]) == (25.0, 26.0, 9.0)

# ---------------------------------------------------------------- the CLV tab: apart from every market, total and alert
S.save_log(main)
v = {r["market"]: r for r in P.view(S.ts(START) + 5 * 3600)}
assert list(v) == ["BetRivers", "theScore Bet", "NBA Pts+Ast", "NBA Pts+Reb", "NBA Reb+Ast"], list(v)
assert v["BetRivers"]["plays"] == 2 and v["BetRivers"]["extra"] == 1         # B was at DraftKings too, in the main log
assert v["BetRivers"]["clv"]["n"] == 1 and v["BetRivers"]["graded"] == 1     # the void counts in neither
two = {s["side"]: (s["plays"], s["extra"]) for s in v["BetRivers"]["sides"]}  # the page lists each side (2026-12-30)
assert set(two) == {"Over", "Under"} and sum(p for p, _ in two.values()) == 2 and sum(x for _, x in two.values()) == 1, two
assert {s["extra"] for s in v["NBA Pts+Ast"]["sides"]} == {None}
assert all(sum(s["plays"] for s in r["sides"]) == r["plays"] for r in v.values()), v
assert v["NBA Pts+Ast"]["plays"] == 1 and v["NBA Pts+Ast"]["extra"] is None  # two books, one play
full = C.view(S.ts(START) + 5 * 3600)
assert len(full["paper"]) == 11 and not any("Paper log" in e for e in full["errors"]), full["errors"]
assert "Paper" not in {r["tracker"] for r in full["markets"]} | {x["tracker"] for x in full["alerts"]["add"]}
assert "Paper" not in C.ALERT_TRACKERS and all(r["tracker"] != "Paper" for r in full["combined"]["by"])
page = open(os.path.join(os.path.dirname(HERE), "nfl-props-tracker", "app.html"), encoding="utf-8").read()
assert "v.paper" in page and "+list+ppc+pmc}" in page

# ---------------------------------------------------------------- its pulls don't stand in for the alerts' feed (health.py)
src = open(os.path.join(HERE, "stale_lines.py"), encoding="utf-8").read()
assert 'path.endswith("/odds") and not getattr(_TL, "paper", False)' in src
assert "S._TL.quick = S._TL.paper = True" in open(os.path.join(HERE, "paper_props.py"), encoding="utf-8").read()
print("paper_props ok")
