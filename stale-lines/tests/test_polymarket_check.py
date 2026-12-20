"""Offline test for the watch-only Polymarket check on game-line stale lines (Thomas, 2026-12-20): Polymarket's view
is shown and logged on every game-line flag, but it never decides one (agree() leaves it out), it costs no extra
region, props don't get it, and the CLV tab splits game-line plays by its view."""
import json, os, sys, tempfile
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import stale_lines as S
import clv as C

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.MORE_SPORTS = S.KALSHI_BOT = S.SHADOW_PIN = False
S.LOG_CSV, S.BOARD, S.LOG, S.KELLY, S.OTHER_CSV, S.DISAGREE_CSV = (os.path.join(tmp, f) for f in ("f.csv", "b.json", "l.log", "k.json", "o.csv", "d.csv"))
NOW = S.ts("2026-12-21T18:00:00Z")
UP = "2026-12-21T17:59:00Z"
S.alert = lambda new: None

# ---- set-up: watch only, one region, a name on the alert, read only (nothing here calls Polymarket itself)
assert S.GAME_WATCH == ["polymarket"] and "polymarket" not in S.GAME_CONFIRM
assert "polymarket" in S.FAST_BOOKS and len(S.FAST_BOOKS) <= 10
assert S.NAMES["polymarket"] == "Polymarket"
src = open(os.path.join(HERE, "stale_lines.py"), encoding="utf-8").read().lower()
assert "polymarket.com" not in src and "polymarket.us" not in src and "clob." not in src

# ---- agree(): Polymarket never counts, either way
assert S.agree({"polymarket": 3.0}) == ""
assert S.agree({"polymarket": 3.0, "novig": -1.0}) == "no"
assert S.agree({"polymarket": -3.0, "novig": 1.0}) == "yes"
assert S.agree({}) == "" and S.agree(None) == ""


def bk(key, markets):
    return {"key": key, "last_update": UP, "markets": [{"key": m, "last_update": UP, "outcomes": o} for m, o in markets]}


def ml(h, a):
    return ("h2h", [{"name": "Home", "price": h}, {"name": "Away", "price": a}])


def ev(i, books):
    return {"id": f"e{i}", "commence_time": "2026-12-22T01:00:00Z", "home_team": "Home", "away_team": "Away", "bookmakers": books}


# Fanatics +150 on Away against Pinnacle -150 / +130.
# e1: Novig agrees, Polymarket agrees too -> flagged, both shown
f1, _ = S.scan_event(ev(1, [bk("pinnacle", [ml(-150, 130)]), bk("novig", [ml(-148, 132)]), bk("polymarket", [ml(-145, 135)]),
                            bk("fanatics", [ml(-180, 150)])]), "game", NOW)
assert [(f["book"], f["pick"]) for f in f1] == [("fanatics", "Away")], f1
assert f1[0]["confirm"]["novig"] > 0 and f1[0]["confirm"]["polymarket"] > 0 and list(f1[0]["confirm"]) == ["novig", "polymarket"], f1
# e2: Novig agrees, Polymarket disagrees -> still flagged (watch only), Polymarket shown with a cross
f2, _ = S.scan_event(ev(2, [bk("pinnacle", [ml(-150, 130)]), bk("novig", [ml(-148, 132)]), bk("polymarket", [ml(-220, 180)]),
                            bk("fanatics", [ml(-180, 150)])]), "game", NOW)
assert len(f2) == 1 and f2[0]["confirm"]["polymarket"] < 0 < f2[0]["confirm"]["novig"], f2
# e3: Polymarket is the only other source and agrees -> not flagged: it can't confirm a play on its own
f3, _ = S.scan_event(ev(3, [bk("pinnacle", [ml(-150, 130)]), bk("polymarket", [ml(-145, 135)]),
                            bk("fanatics", [ml(-180, 150)])]), "game", NOW)
assert f3 == [], f3
# e4: Betfair disagrees, Polymarket agrees -> not flagged: it can't overturn a disagreeing source either
f4, _ = S.scan_event(ev(4, [bk("pinnacle", [ml(-150, 130)]), bk("betfair_ex_eu", [ml(-200, 170)]), bk("polymarket", [ml(-145, 135)]),
                            bk("fanatics", [ml(-180, 150)])]), "game", NOW)
assert f4 == [], f4
# the fast loop's explicit confirmation list gets the watch too
f5, _ = S.scan_event(ev(5, [bk("pinnacle", [ml(-150, 130)]), bk("circasports", [ml(-148, 128)]), bk("polymarket", [ml(-145, 135)]),
                            bk("fanatics", [ml(-180, 150)])]), "game", NOW, S.FAST_TARGETS, S.FAST_CONFIRM)
assert len(f5) == 1 and set(f5[0]["confirm"]) == {"circasports", "polymarket"}, f5
# an alternate line at a main number: Polymarket's main line is used like the other sources' (base quotes)
q_main = S.quotes(ev(6, [bk("polymarket", [ml(-145, 135)])]), "game")
f6, _ = S.scan_event(ev(6, [bk("pinnacle", [ml(-150, 130)]), bk("novig", [ml(-148, 132)]), bk("fanatics", [ml(-180, 150)])]),
                     "game", NOW, base={"polymarket": q_main["polymarket"]})
assert len(f6) == 1 and f6[0]["confirm"]["polymarket"] > 0, f6

# ---- the poll pulls Polymarket with the other game-line books, still one region
calls = []
S.get = lambda path, **p: calls.append((path, p)) or []
S.poll({}, now=NOW)
odds = [p["bookmakers"].split(",") for path, p in calls if path.endswith("/odds") and "markets" in p and "h2h" in p["markets"]]
assert odds and all("polymarket" in b and len(b) <= 10 for b in odds), odds

# ---- the CLV tab: game-line plays since WATCH_SINCE split by Polymarket's view; props and older plays left out
def row(i, kind, confirm, clv, first_seen="2026-12-21T12:00:00Z", commence="2026-12-21T15:00:00Z", result="", profit=""):
    return {"id": f"p{i}|fanatics|h2h||Away|", "sport": "NBA", "sport_key": "basketball_nba", "kind": kind,
            "event_id": f"p{i}", "game": "Away @ Home", "commence": commence, "market": "h2h" if kind == "game" else "player_points",
            "player": "" if kind == "game" else "P", "pick": "Away", "point": "", "book": "fanatics", "price": 150,
            "fair": 0.4, "ev": 3.0, "confirm": json.dumps(confirm), "first_seen": first_seen, "last_seen": first_seen,
            "polls": 1, "best_price": 150, "best_ev": 3.0, "close_fair": "", "close_at": "", "clv": clv,
            "result": result, "actual": "", "profit": profit, "graded_at": "", "link": ""}


rows = [row(1, "game", {"novig": 1.0, "polymarket": 2.0}, 3.0, result="win", profit=1.5),
        row(2, "game", {"novig": 1.0, "polymarket": 1.0}, 1.0, result="loss", profit=-1),
        row(3, "game", {"novig": 1.0, "polymarket": -1.0}, -2.0),
        row(4, "game", {"novig": 1.0}, 0.5),
        row(5, "game", {"novig": 1.0, "polymarket": 2.0}, 9.0, first_seen="2026-12-19T12:00:00Z"),   # before the watch
        row(6, "game", {"novig": 1.0, "polymarket": 2.0}, 9.0, commence="2026-12-22T01:00:00Z"),     # not started
        row(7, "prop", {"novig": 1.0, "pinnacle": 1.0}, 9.0)]                                         # props: no check
S.save_log({r["id"]: r for r in rows})
pm = {m["view"]: m for m in C.polymarket(NOW)}
assert list(pm) == ["agrees", "disagrees", "no quote"], pm
assert pm["agrees"]["clv"]["n"] == 2 and pm["agrees"]["clv"]["mean"] == 2.0 and pm["agrees"]["graded"] == 2, pm["agrees"]
assert pm["agrees"]["units"] == 0.5 and pm["agrees"]["clv"]["beat"] == 100.0
assert pm["disagrees"]["clv"]["n"] == 1 and pm["disagrees"]["clv"]["mean"] == -2.0
assert pm["no quote"]["clv"]["n"] == 1 and pm["no quote"]["clv"]["mean"] == 0.5
v = C.view(NOW)
assert [m["view"] for m in v["polymarket"]] == ["agrees", "disagrees", "no quote"] and v["polymarket_since"] == S.WATCH_SINCE
# the split adds no market rows to the scorecard (no double counting)
assert not any("Polymarket" in m["market"] for m in v["markets"]), v["markets"]
print("ok")
