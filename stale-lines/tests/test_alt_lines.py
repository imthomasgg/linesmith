"""Offline test for alternate lines and team totals (Thomas, 2026-12-18): which games get a per-event pull and how often,
pricing against Pinnacle's alternate ladder and team totals (and its main line at the same number), the second-source
rule, one play per side across main and alternate lines, the board, and grading. Fake Odds API, temp files."""
import os, sys, tempfile, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.SHADOW_PIN = False
S.KALSHI_BOT = False
S.LOG_CSV, S.BOARD, S.LOG, S.KELLY, S.OTHER_CSV, S.DISAGREE_CSV, S.CREDITS = (
    os.path.join(tmp, f) for f in ("f.csv", "b.json", "l.log", "k.json", "o.csv", "d.csv", "c.json"))
NOW = S.ts("2026-12-18T23:00:00Z")  # 6 PM ET
UP = "2026-12-18T22:59:00Z"
H = 3600
sent = []
S.alert = lambda new: sent.extend(new)
S.MORE_SPORTS = False
S.OFF_MARKETS = set()  # this tests the alternate-line machinery on NCAAB / NBA fixtures; the off list: test_off_markets.py
for sk in S.PROPS:
    S.EVENTS[sk] = (NOW, [])
DUKE, GRAM = "Duke Blue Devils", "Grambling St Tigers"


def bk(key, markets):
    return {"key": key, "last_update": UP, "markets": [{"key": m, "last_update": UP, "outcomes": o} for m, o in markets]}


def sp(mkt, home, away, pairs):  # pairs: (home point, home price, away price)
    return (mkt, [o for pt, h, a in pairs for o in ({"name": home, "point": pt, "price": h},
                                                     {"name": away, "point": -pt, "price": a})])


def ou(mkt, pairs, team=None):  # pairs: (point, over, under)
    d = {"description": team} if team else {}
    return (mkt, [o for pt, ov, un in pairs for o in ({"name": "Over", "point": pt, "price": ov, **d},
                                                       {"name": "Under", "point": pt, "price": un, **d})])


def ev(i, home, away, start, books):
    return {"id": i, "sport_key": SK[i], "commence_time": S.iso(start), "home_team": home, "away_team": away,
            "bookmakers": books}


SK = {"a1": "basketball_ncaab", "a2": "basketball_nba", "a3": "basketball_ncaab", "a4": "basketball_nba"}
A1, A2, A4 = NOW + 0.5 * H, NOW + 3 * H, NOW + 10 * H
# NCAAB, tips in 30 min. Main lines square at FanDuel (no main-line flag).
a1_main = ev("a1", DUKE, GRAM, A1, [
    bk("pinnacle", [sp("spreads", DUKE, GRAM, [(-20.5, -105, -105)]), ou("totals", [(150.5, -105, -105)])]),
    bk("novig", [sp("spreads", DUKE, GRAM, [(-20.5, -102, -102)])]),
    bk("fanduel", [sp("spreads", DUKE, GRAM, [(-20.5, -110, -110)]), ou("totals", [(150.5, -110, -110)])])])
a1_alt = ev("a1", DUKE, GRAM, A1, [
    # Pinnacle's ladder skips its main number (-20.5): that one is priced from the main line
    bk("pinnacle", [sp("alternate_spreads", DUKE, GRAM, [(-18.5, -135, 115), (-22.5, 120, -140)]),
                    ou("alternate_totals", [(155.5, 130, -150)]),
                    ou("team_totals", [(85.5, -110, -110)], DUKE), ou("team_totals", [(65.5, -110, -110)], GRAM)]),
    bk("novig", [sp("alternate_spreads", DUKE, GRAM, [(-22.5, 125, -130)]),
                 ou("alternate_team_totals", [(85.5, -105, -105)], DUKE)]),
    # FanDuel: Duke -22.5 +145 (fair ~+129) stale; Grambling +20.5 +105 at Pinnacle's main number (fair even);
    # Duke team total Over 85.5 +110 on its alternate ladder (Pinnacle's team total, fair even)
    bk("fanduel", [sp("alternate_spreads", DUKE, GRAM, [(-22.5, 145, -175), (-20.5, -125, 105)]),
                   ou("team_totals", [(84.5, -110, -110)], DUKE),
                   ou("alternate_team_totals", [(85.5, 110, -150)], DUKE)]),
    # DraftKings alt total Over 155.5 +150 (fair ~+139), but no second source quotes 155.5: no flag
    bk("draftkings", [ou("alternate_totals", [(155.5, 150, -200)])])])
# NBA in 3 h: Home -3.5 +110 at FanDuel is a main-line flag; its alternate -4.5 +130 is the same play (not logged again)
a2_main = ev("a2", "Home", "Away", A2, [
    bk("pinnacle", [sp("spreads", "Home", "Away", [(-3.5, -105, -105)])]),
    bk("novig", [sp("spreads", "Home", "Away", [(-3.5, -103, -103)])]),
    bk("fanduel", [sp("spreads", "Home", "Away", [(-3.5, 110, -135)])])])
a2_alt = ev("a2", "Home", "Away", A2, [
    bk("pinnacle", [sp("alternate_spreads", "Home", "Away", [(-4.5, 105, -125)])]),
    bk("novig", [sp("alternate_spreads", "Home", "Away", [(-4.5, 108, -118)])]),
    bk("fanduel", [sp("alternate_spreads", "Home", "Away", [(-4.5, 130, -160)])])])
# NCAAB with no Pinnacle line (no fair, no alternate pull) and NBA 10 h out (outside ALT_HOURS)
a3_main = ev("a3", "Small A", "Small B", A1, [bk("fanduel", [sp("spreads", "Small A", "Small B", [(-2.5, -110, -110)])])])
a4_main = ev("a4", "Late", "Later", A4, [bk("pinnacle", [sp("spreads", "Late", "Later", [(-1.5, -105, -105)])]),
                                         bk("fanduel", [sp("spreads", "Late", "Later", [(-1.5, -110, -110)])])])
feeds = {"basketball_ncaab/odds": [a1_main, a3_main], "basketball_nba/odds": [a2_main, a4_main],
         "basketball_ncaab/events/a1/odds": a1_alt, "basketball_nba/events/a2/odds": a2_alt}
calls = []


def fake_get(path, **p):
    calls.append((path, p.get("markets"), p.get("bookmakers")))
    if path.endswith("/scores"):
        return scores.get(path, [])
    return feeds.get(path, [])


S.get = fake_get
scores = {}

# ------------------------------------------------ pricing
q = S.quotes(a1_alt, "game")
assert ("team_totals", DUKE, "Over", 85.5) in q["pinnacle"], q["pinnacle"].keys()  # the team sits in the player slot
f = S.fair(q["pinnacle"], ("alternate_spreads", "", DUKE, -22.5))
assert 0.42 < f < 0.45, f
assert S.fair(q["pinnacle"], ("alternate_spreads", "", GRAM, 20.5)) is None  # not on its ladder, no main line here
base = S.quotes(a1_main, "game")
flags, qq = S.scan_event(a1_alt, "game", NOW, S.TARGETS, S.GAME_CONFIRM, base=base)
got = {(fl["market"], fl["player"], fl["pick"], fl["point"]): fl for fl in flags}
assert set(got) == {("alternate_spreads", "", DUKE, -22.5), ("alternate_spreads", "", GRAM, 20.5),
                    ("alternate_team_totals", DUKE, "Over", 85.5)}, set(got)  # DK alt total: no second source
assert abs(got[("alternate_spreads", "", GRAM, 20.5)]["fair"] - 0.5) < 1e-9  # Pinnacle's main line at +20.5
assert got[("alternate_team_totals", DUKE, "Over", 85.5)]["confirm"] == {"novig": 5.0}
assert "draftkings" not in {fl["book"] for fl in flags}
# without the main lines the +20.5 has no fair price
assert ("alternate_spreads", "", GRAM, 20.5) not in {(fl["market"], fl["player"], fl["pick"], fl["point"])
                                                      for fl in S.scan_event(a1_alt, "game", NOW)[0]}

# ------------------------------------------------ the fast loop: game lines first, then the alternate pulls
rows = {}
S.fast_poll(rows, now=NOW)
assert not [c for c in calls if "/events/" in c[0]]  # the first pass has no game-line pull to pick games from yet
assert set(S.GAMES) == set(S.SPORTS) and len(S.GAMES["basketball_ncaab"][1]) == 2
jobs = {j[0]: j for j in S.alt_jobs(NOW)}
assert set(jobs) == {("alt", "a1"), ("alt", "a2")}, set(jobs)  # a3: no Pinnacle; a4: 10 h out
assert jobs[("alt", "a1")][3] == 60 and jobs[("alt", "a2")][3] == 300  # last hour every 60 s, else every 5 min
assert jobs[("alt", "a1")][1] == "NCAAB" and jobs[("alt", "a1")][2] == "alt"
main_logged = {(r["event_id"], r["market"], r["pick"]) for r in rows.values()}
assert main_logged == {("a2", "spreads", "Home")}, main_logged
calls.clear()
S.fast_poll(rows, now=NOW + 2)  # game lines not due yet: the two alternate pulls
alt_calls = [c for c in calls if "/events/" in c[0]]
assert [c[0] for c in alt_calls] == ["basketball_ncaab/events/a1/odds", "basketball_nba/events/a2/odds"], alt_calls
assert alt_calls[0][1] == "alternate_spreads,alternate_totals,team_totals,alternate_team_totals"
assert alt_calls[0][2] == ",".join(S.FAST_BOOKS)
logged = {(r["event_id"], r["market"], r["player"], r["pick"], r["point"]) for r in rows.values()}
assert logged == {("a2", "spreads", "", "Home", -3.5), ("a1", "alternate_spreads", "", DUKE, -22.5),
                  ("a1", "alternate_spreads", "", GRAM, 20.5),
                  ("a1", "alternate_team_totals", DUKE, "Over", 85.5)}, logged
r_tt = next(r for r in rows.values() if r["market"] == "alternate_team_totals")
assert r_tt["sport"] == "NCAAB" and r_tt["sport_key"] == "basketball_ncaab" and r_tt["kind"] == "game"
assert S.pick_text(r_tt) == f"{DUKE} Over 85.5 Alt team total"
assert S.pick_text(next(r for r in rows.values() if r["market"] == "alternate_spreads" and r["pick"] == DUKE)) \
    == f"{DUKE} -22.5"
assert len([r for r in sent if r["event_id"] == "a1"]) == 3  # alerted once each
board = S.BOARDS["fast"]
alts = {(b["game"], b["market"], b["pick"]) for b in board if b["market"].startswith("alternate_")}
g1 = f"{GRAM} @ {DUKE}"  # a2's alternate spread is the same side as its main line, logged first: not on the board
assert alts == {(g1, "alternate_spreads", DUKE), (g1, "alternate_spreads", GRAM), (g1, "alternate_team_totals", "Over")}, alts
# the alternate flags stay on the board between 5-minute pulls (not just FAST_STALE)
S.fast_poll(rows, now=NOW + 2 + S.FAST_STALE + 30)
assert any(b["market"] == "alternate_spreads" and b["game"] == g1 for b in S.BOARDS["fast"])
assert S.STATUS["fast_plan"]["alt"] == 2 and S.STATUS["fast_plan"]["alt_hot"] == 1, S.STATUS["fast_plan"]

# the close: Pinnacle's later alternate ladder (and its main line at the same number) refresh it until the start
a1_alt["bookmakers"][0]["markets"][0]["outcomes"][2:4] = [{"name": DUKE, "point": -22.5, "price": 105},
                                                          {"name": GRAM, "point": 22.5, "price": -125}]
S.fast_poll(rows, now=NOW + 2 + S.FAST_STALE + 30 + 61)  # a1's next 60 s pull
r_d = next(r for r in rows.values() if r["market"] == "alternate_spreads" and r["pick"] == DUKE)
assert float(r_d["close_fair"]) > float(r_d["fair"]) and float(r_d["clv"]) > float(r_d["ev"]), r_d
r_g = next(r for r in rows.values() if r["market"] == "alternate_spreads" and r["pick"] == GRAM)
assert abs(float(r_g["close_fair"]) - 0.5) < 1e-9

# the sharp moves its main line off our number (Home -3.5 to -4.5): the close comes from its alternate ladder at -3.5,
# not the last main-line price seen at -3.5
r_h = next(r for r in rows.values() if r["market"] == "spreads")
moved = ev("a2", "Home", "Away", A2, [bk("pinnacle", [sp("alternate_spreads", "Home", "Away", [(-3.5, -125, 105)])])])
q2 = S.quotes(moved, "game")
q2["pinnacle"].update(S.quotes(ev("a2", "Home", "Away", A2, [bk("pinnacle", [sp("spreads", "Home", "Away",
                                                                                [(-4.5, -105, -105)])])]), "game")["pinnacle"])
one = {r_h["id"]: dict(r_h)}
S.record(one, moved, "NBA", "game", [], q2, NOW + 600)
f = S.devig(S.imp(-125), S.imp(105))
assert abs(float(one[r_h["id"]]["close_fair"]) - round(f, 4)) < 1e-9, one[r_h["id"]]
assert abs(float(one[r_h["id"]]["clv"]) - round(100 * (f * S.dec(110) - 1), 2)) < 1e-9

# ------------------------------------------------ budget: capped pace, short of credits
S.STATUS.update(credits_month=S.ALT_CAP + 1, credits_window_h=S.ALT_CAP_HOURS)
assert {j[3] for j in S.alt_jobs(NOW)} == {300}  # every 5 min only
was = S.ALT_UNCAPPED  # the night Thomas asked for every minute whatever the pace: the last hour's 60 s again, then the cap
assert was == ("2026-12-31T17:00:00Z", "2027-01-01T08:00:00Z")  # Dec 31, noon to 3 AM Eastern
S.ALT_UNCAPPED = (S.iso(NOW - 60), S.iso(NOW + 60))
assert {j[3] for j in S.alt_jobs(NOW)} == {60, 300} and S.alt_capped()
S.STATUS["credits_left"] = S.CREDIT_FLOOR - 1
assert not [j for j in S.fast_jobs(NOW) if j[0][0] == "alt"]  # still off when the key runs short
S.STATUS["credits_left"] = None
S.ALT_UNCAPPED = (S.iso(NOW - 60), S.iso(NOW))
assert {j[3] for j in S.alt_jobs(NOW)} == {300}
S.ALT_UNCAPPED = was
S.STATUS.update(credits_month=10_329_943, credits_window_h=4.8)  # a one-off pull in a short window: not a pace yet
assert {j[3] for j in S.alt_jobs(NOW)} == {60, 300}
S.STATUS.update(credits_month=None, credits_window_h=None)
S.STATUS["credits_left"] = S.CREDIT_FLOOR - 1
assert not [j for j in S.fast_jobs(NOW) if j[0][0] == "alt"]  # short of credits: off
S.STATUS["credits_left"] = None
S.ALT = False
assert not [j for j in S.fast_jobs(NOW) if j[0][0] == "alt"]
S.ALT = True

# ------------------------------------------------ grading from the scores feed
scores["basketball_ncaab/scores"] = [{"id": "a1", "completed": True, "scores": [{"name": DUKE, "score": "90"},
                                                                                 {"name": GRAM, "score": "65"}]}]
scores["basketball_nba/scores"] = [{"id": "a2", "completed": True, "scores": [{"name": "Home", "score": "110"},
                                                                               {"name": "Away", "score": "104"}]}]
n = S.grade(rows, now=NOW + 6 * H)
assert n == 4, n
res = {(r["market"], r["pick"]): (r["result"], r["actual"]) for r in rows.values()}
assert res[("alternate_spreads", DUKE)] == ("win", 25.0)  # 90 - 65 = 25 covers -22.5
assert res[("alternate_spreads", GRAM)] == ("loss", -25.0)  # -25 + 20.5 < 0
assert res[("alternate_team_totals", "Over")] == ("win", 90.0)  # Duke's 90 over 85.5
assert res[("spreads", "Home")] == ("win", 6.0)
assert S.settle({"market": "alternate_totals", "pick": "Over", "point": "155.5"}, 150.0) == "loss"
assert S.settle({"market": "team_totals", "pick": "Under", "point": "65.5"}, 65.0) == "win"

# the log reloads with the alternate rows (one play per side) and the page labels them
S.save_log(rows)
back = S.load_log()
assert len(back) == 4 and {r["market"] for r in back.values()} == {"spreads", "alternate_spreads", "alternate_team_totals"}
v = S.view(now=NOW + 6 * H)
assert {m["market"] for m in v["by_market"]} == {"Spread", "Alt spread", "Alt team total"}, v["by_market"]
print("alt lines OK")
