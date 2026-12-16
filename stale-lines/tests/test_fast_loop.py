"""Offline test for the 60 s slow-book loop in stale_lines (fake Odds API, temp files)."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.MORE_SPORTS = S.KALSHI_BOT = S.SHADOW_PIN = False
S.LOG_CSV, S.BOARD, S.LOG, S.KELLY = (os.path.join(tmp, f) for f in ("f.csv", "b.json", "l.log", "k.json"))
NOW = S.ts("2026-12-16T18:00:00Z")
UP = "2026-12-16T17:59:00Z"
sent = []
S.alert = lambda new: sent.extend(new)


def bk(key, markets):
    return {"key": key, "last_update": UP, "markets": [{"key": m, "last_update": UP, "outcomes": o} for m, o in markets]}


def ml(h, a):
    return ("h2h", [{"name": "Home", "price": h}, {"name": "Away", "price": a}])


# one region: 9 books, the slow books plus Pinnacle and the confirmation sources (Circa included)
assert len(S.FAST_BOOKS) == 9 and len(S.FAST_BOOKS) <= 10, S.FAST_BOOKS
assert set(S.FAST_BOOKS) == {"fanatics", "williamhill_us", "betmgm", "fliff", "espnbet", "pinnacle", "circasports",
                             "betfair_ex_eu", "novig"}
assert S.FAST_EVERY == 60 and S.FAST

# Caesars still +150 on Away after Pinnacle moved to -150 / +130; only Circa quotes it as a second source.
# FanDuel is in the feed too but isn't a fast-loop target. A game already started is skipped.
ev = {"id": "e1", "commence_time": "2026-12-17T01:00:00Z", "home_team": "Home", "away_team": "Away",
      "bookmakers": [bk("pinnacle", [ml(-150, 130)]), bk("circasports", [ml(-148, 128)]),
                     bk("williamhill_us", [ml(-180, 150)]), bk("fanduel", [ml(-185, 160)])]}
live = dict(ev, id="e0", commence_time="2026-12-16T17:00:00Z")
calls = []


def fake_get(path, **p):
    calls.append((path, p))
    return [ev, live] if path == "basketball_nba/odds" else []


S.get = fake_get
rows = {}
board = S.fast_poll(rows, now=NOW)
assert [c[0] for c in calls] == [f"{k}/odds" for k in S.SPORTS], calls  # the 4 main sports only, game lines only
assert all(c[1]["bookmakers"] == ",".join(S.FAST_BOOKS) and c[1]["markets"] == "h2h,spreads,totals" for c in calls)
assert [(b["book"], b["pick"]) for b in board] == [("williamhill_us", "Away")], board
assert list(board[0]["confirm"]) == ["circasports"] and board[0]["confirm"]["circasports"] > 0
assert [(r["book"], r["pick"]) for r in sent] == [("williamhill_us", "Away")], sent
assert S.STATUS["last_fast"] == S.iso(NOW)

# logged, and kept when the log is read back (Caesars isn't one of the 5-minute poll's targets)
back = S.load_log()
assert [(r["book"], r["sport_key"]) for r in back.values()] == [("williamhill_us", "basketball_nba")], back

# next minute: same play, no second alert; its polls count goes up
sent.clear()
S.fast_poll(rows, now=NOW + 60)
assert not sent and list(rows.values())[0]["polls"] == 2

# the 5-minute poll and the fast loop share the board file: a FanDuel flag from the main poll shows beside Caesars
main = dict(ev, bookmakers=[bk("pinnacle", [ml(-150, 130)]), bk("novig", [ml(-149, 129)]),
                            bk("fanduel", [ml(-185, 160)])])
S.get = lambda path, **p: [main] if path == "basketball_nba/odds" else []
S.poll(rows, now=NOW + 120)
with open(S.BOARD, encoding="utf-8") as f:
    shown = {(b["book"], b["pick"]) for b in json.load(f)["board"]}
assert shown == {("williamhill_us", "Away"), ("fanduel", "Away")}, shown
# the FanDuel hit is the same play (Away moneyline), already logged at Caesars: shown, not logged again
assert len(rows) == 1

# Circa is a second source for the 5-minute poll too (Thomas, 2026-12-16), never the fair price; still 1 region
assert "circasports" in S.GAME_CONFIRM and S.GAME_SHARP == "pinnacle"
seen = []
only_circa = dict(ev, id="e2", bookmakers=[bk("pinnacle", [ml(-150, 130)]), bk("circasports", [ml(-148, 128)]),
                                           bk("draftkings", [ml(-185, 160)])])
S.get = lambda path, **p: seen.append(p.get("bookmakers")) or ([only_circa] if path == "basketball_nba/odds" else [])
got = S.poll({}, now=NOW)
assert [(b["book"], list(b["confirm"])) for b in got] == [("draftkings", ["circasports"])], got
assert all(len(x.split(",")) <= 10 for x in seen if x), seen
# without Pinnacle there is no fair price, whatever Circa says
no_pin = dict(only_circa, id="e3", bookmakers=only_circa["bookmakers"][1:])
assert S.scan_event(no_pin, "game", NOW)[0] == []
print("ok")
