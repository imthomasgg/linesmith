"""Offline test for the top plays filter (Thomas, 2026-12-21): plays whose EV at the first flag is TOP_EV (5%) or more
get their own results on the Logged stale lines tab. The paper test counts games on TOP_SINCE (a dashboard day, which
runs to 3 AM Eastern) or later; earlier days are the backtest, apart; the rest of view() is unchanged. Temp files,
no network."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.LOG_CSV, S.BOARD, S.LOG, S.KELLY, S.OTHER_CSV, S.DISAGREE_CSV, S.OFF_CSV = (
    os.path.join(tmp, f) for f in ("f.csv", "b.json", "l.log", "k.json", "o.csv", "d.csv", "off.csv"))
S.get = lambda *a, **k: (_ for _ in ()).throw(AssertionError("no network in this test"))

assert S.TOP_EV == 5.0 and S.TOP_SINCE == "2026-12-21"
assert S.is_top({"ev": "5.0"}) and S.is_top({"ev": 7.25}) and not S.is_top({"ev": "4.99"}) and not S.is_top({"ev": ""})


def row(i, commence, ev, result="", profit="", clv=""):
    return {"id": f"e{i}|fanduel|player_points|P{i}|Over|20.5", "sport": "NBA", "sport_key": "basketball_nba",
            "kind": "prop", "event_id": f"e{i}", "game": "Away @ Home", "commence": commence, "market": "player_points",
            "player": f"P{i}", "pick": "Over", "point": "20.5", "book": "draftkings", "price": "110", "fair": "0.5",
            "ev": str(ev), "confirm": json.dumps({"pinnacle": 1.5}), "first_seen": commence,
            "last_seen": commence, "polls": "2", "best_price": "110", "best_ev": str(ev), "close_fair": "",
            "close_at": "", "clv": str(clv), "result": result, "actual": "", "profit": str(profit), "graded_at": "",
            "link": "", "close_point": ""}


rows = [
    # backtest days (games before Dec 21, Eastern dashboard day)
    row(1, "2026-12-19T00:00:00Z", 6.0, "win", 1.1, 4.0),     # Dec 18 ET, top
    row(2, "2026-12-20T23:00:00Z", 5.0, "loss", -1.0, 2.0),   # Dec 20 ET, top (exactly 5%)
    row(3, "2026-12-21T07:30:00Z", 9.0, "win", 1.1, 6.0),     # 2:30 AM ET Dec 21 = still the Dec 20 dashboard day
    row(4, "2026-12-20T23:00:00Z", 4.9, "win", 1.1, 1.0),     # under 5%: never in the filter
    # paper test (Dec 21 on)
    row(5, "2026-12-21T08:00:00Z", 5.5, "win", 1.1, 3.0),     # 3 AM ET Dec 21: the first test day
    row(6, "2026-12-21T23:00:00Z", 12.0, "loss", -1.0, 5.0),  # Dec 21 evening
    row(7, "2026-12-21T23:30:00Z", 3.0, "win", 1.1, 2.0),     # under 5%
    row(8, "2026-12-22T00:30:00Z", 7.0),                      # Dec 21 ET, not started yet at NOW
]
with open(S.LOG_CSV, "w", newline="", encoding="utf-8") as f:
    import csv
    w = csv.DictWriter(f, fieldnames=S.COLS)
    w.writeheader()
    for r in rows:
        w.writerow(r)

NOW = S.ts("2026-12-22T00:00:00Z")  # 7 PM ET Dec 21
v = S.view(now=NOW)
t = v["top"]
assert t["min_ev"] == 5.0 and t["since"] == "2026-12-21", t
# paper test: plays 5, 6 and 8 (8 not started: logged but open)
assert t["logged_summary"]["n"] == 3 and t["logged_summary"]["record"] == "1-1" and t["logged_summary"]["open"] == 1, t
assert abs(t["logged_summary"]["units"] - 0.1) < 1e-9 and t["logged_summary"]["roi"] == 5.0, t["logged_summary"]
assert t["logged_summary"]["avg_clv"] == 4.0 and t["logged_summary"]["avg_ev"] == round((5.5 + 12 + 7) / 3, 2)
assert t["summary"]["n"] == 2, t["summary"]  # started games only
assert t["today"]["label"] == "Mon Dec 21" and t["today"]["n"] == 3 and t["today"]["record"] == "1-1", t["today"]
# the chart is the whole month, not just the test's days (Thomas, 2026-12-21): graded top plays in start order (1, 2, 3
# from the backtest, 5 and 6 from the test); 4 and 7 are under 5%, 8 isn't graded
assert t["month"] == {"label": "December", "profits": [1.1, -1.0, 1.1, 1.1, -1.0], "units": 1.3, "graded": 5, "backtest": 3}, t["month"]
assert v["month"]["graded"] == 7 and "backtest" not in v["month"], v["month"]  # all plays: 4 and 7 too
# backtest: plays 1, 2 and 3 (3 starts 2:30 AM ET Dec 21, still the Dec 20 day); 4 is under 5%
b = t["backtest"]
assert b["n"] == 3 and b["record"] == "2-1" and abs(b["units"] - 1.2) < 1e-9 and b["avg_clv"] == 4.0, b
assert b["first"] == "2026-12-18" and b["last"] == "2026-12-20" and b["days"] == 2, b
# everything else is unchanged: the all-plays totals still count every play
assert v["logged_summary"]["n"] == 8 and v["summary"]["n"] == 7, (v["logged_summary"], v["summary"])
assert v["today"]["n"] == 4, v["today"]  # 5, 6, 7 and 8 are all on the Dec 21 day
assert len(v["recent"]) == 8 and all("ev" in r for r in v["recent"])  # the page filters these by ev

# before the test starts: nothing in it yet, and the page's empty states have their numbers
v = S.view(now=S.ts("2026-12-21T07:00:00Z"))  # 2 AM ET Dec 21: still Dec 20
t = v["top"]
assert t["logged_summary"]["n"] == 3 and t["summary"]["n"] == 0 and t["today"]["n"] == 0, t
assert t["today"]["label"] == "Sun Dec 20" and t["backtest"]["n"] == 2, t  # play 3 hasn't started yet

# the month turns at 3 AM Eastern on the 1st: December stays on the chart until then, January starts empty
assert S.view(now=S.ts("2027-01-01T07:59:00Z"))["top"]["month"]["graded"] == 5
t = S.view(now=S.ts("2027-01-01T08:00:00Z"))["top"]
assert t["month"] == {"label": "January", "profits": [], "units": 0, "graded": 0, "backtest": 0}, t["month"]
assert t["logged_summary"]["n"] == 3 and t["backtest"]["n"] == 3, t  # the tiles keep every play

# an empty log still answers
os.remove(S.LOG_CSV)
t = S.view(now=NOW)["top"]
assert t["logged_summary"]["n"] == 0 and t["backtest"]["n"] == 0 and t["backtest"]["first"] is None, t
print("ok")
