"""Offline test for the 60 s game-line loop in stale_lines (fake Odds API, temp files)."""
import csv, json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.MORE_SPORTS = S.KALSHI_BOT = S.SHADOW_PIN = False
S.OFF_MARKETS = {("NFL", "h2h")}  # one market off, to see it left out below; the real list: test_off_markets.py
S.LOG_CSV, S.BOARD, S.LOG, S.KELLY, S.OTHER_CSV, S.DISAGREE_CSV = (os.path.join(tmp, f) for f in ("f.csv", "b.json", "l.log", "k.json", "o.csv", "d.csv"))
NOW = S.ts("2026-12-16T18:00:00Z")
UP = "2026-12-16T17:59:00Z"
sent = []
S.alert = lambda new: sent.extend(new)


def bk(key, markets):
    return {"key": key, "last_update": UP, "markets": [{"key": m, "last_update": UP, "outcomes": o} for m, o in markets]}


def ml(h, a):
    return ("h2h", [{"name": "Home", "price": h}, {"name": "Away", "price": a}])


# one region: 9 books, the four recommended books plus Pinnacle, the confirmation sources (Circa included) and the
# watch-only Polymarket check (2026-12-20) (Thomas, 2026-12-16: only FanDuel, DraftKings and Fanatics are recommended,
# in both loops; Caesars added 2026-12-18)
assert S.FAST_TARGETS == S.TARGETS == ["fanduel", "draftkings", "fanatics", "williamhill_us"]
assert S.ALL_TARGETS == S.TARGETS
assert len(S.FAST_BOOKS) == 9 <= 10, S.FAST_BOOKS
assert set(S.FAST_BOOKS) == {"fanduel", "draftkings", "fanatics", "williamhill_us", "pinnacle", "circasports",
                             "betfair_ex_eu", "novig", "polymarket"}
# props: the four books, Pinnacle and Novig, and the two paper books (2026-12-29), 8 books = still 1 region
assert S.PROP_BOOKS == ["fanduel", "draftkings", "fanatics", "williamhill_us", "pinnacle", "novig", "betrivers", "espnbet", "prophetx"]
assert S.FAST_EVERY == 60 and S.FAST

# Fanatics still +150 on Away after Pinnacle moved to -150 / +130; only Circa quotes it as a second source.
# BetMGM is stale too but is not a target: never flagged. A game already started is skipped.
ev = {"id": "e1", "commence_time": "2026-12-17T01:00:00Z", "home_team": "Home", "away_team": "Away",
      "bookmakers": [bk("pinnacle", [ml(-150, 130)]), bk("circasports", [ml(-148, 128)]),
                     bk("fanatics", [ml(-180, 150)]), bk("betmgm", [ml(-185, 160)])]}
live = dict(ev, id="e0", commence_time="2026-12-16T17:00:00Z")
calls = []


def fake_get(path, **p):
    calls.append((path, p))
    return [ev, live] if path == "basketball_nba/odds" else []


S.get = fake_get
rows = {}
board = S.fast_poll(rows, now=NOW)
# the 4 main sports' game lines, first; then the props sports' free events lists (no game within 3 h here: no props)
assert [c[0] for c in calls if c[0].endswith("/odds")] == [f"{k}/odds" for k in S.SPORTS], calls
assert [c[0] for c in calls if not c[0].endswith("/odds")] == [f"{k}/events" for k in S.PROPS], calls
assert all(c[1]["bookmakers"] == ",".join(S.FAST_BOOKS)  # an off market (NFL moneylines) is not pulled
           and c[1]["markets"] == ("spreads,totals" if c[0].startswith("americanfootball_nfl/") else "h2h,spreads,totals")
           for c in calls if c[0].endswith("/odds"))
assert [(b["book"], b["pick"]) for b in board] == [("fanatics", "Away")], board
assert list(board[0]["confirm"]) == ["circasports"] and board[0]["confirm"]["circasports"] > 0
assert [(r["book"], r["pick"]) for r in sent] == [("fanatics", "Away")], sent
assert S.STATUS["last_fast"] == S.iso(NOW)

# logged, and kept when the log is read back
back = S.load_log()
assert [(r["book"], r["sport_key"]) for r in back.values()] == [("fanatics", "basketball_nba")], back

# next minute: same play, no second alert; its polls count goes up
sent.clear()
S.fast_poll(rows, now=NOW + 60)
assert not sent and list(rows.values())[0]["polls"] == 2

# the 5-minute poll reuses the fast loop's pull of the same game lines (Thomas, 2026-12-17: no second pull) ...
main = dict(ev, bookmakers=[bk("pinnacle", [ml(-150, 130)]), bk("novig", [ml(-149, 129)]),
                            bk("fanduel", [ml(-185, 160)])])
calls.clear()
S.get = lambda path, **p: calls.append(path) or ([main] if path == "basketball_nba/odds" else [])
S.poll(rows, now=NOW + 120)
assert not [c for c in calls if c in [f"{k}/odds" for k in S.SPORTS]], calls
# ... and pulls them itself once the fast loop has been quiet for FAST_STALE seconds
T = NOW + 60 + S.FAST_STALE + 1
S.poll(rows, now=T)
assert "basketball_nba/odds" in calls, calls
with open(S.BOARD, encoding="utf-8") as f:
    shown = {(b["book"], b["pick"]) for b in json.load(f)["board"]}
# the FanDuel hit is the same play (Away moneyline), already logged at Fanatics: not logged again, and the board shows
# only the first log (Thomas, 2026-12-23), though FanDuel's price is the better one
assert shown == {("fanatics", "Away")}, shown
assert len(rows) == 1

# plays logged at the old slow books (BetMGM etc.) are moved to OTHER_CSV, not deleted, and hidden everywhere:
# log, results, board. A play first logged at BetMGM no longer blocks the same play at a recommended book.
old = dict(list(rows.values())[0], id="old1", book="betmgm", event_id="e9", first_seen="2026-12-16T15:00:00Z")
old2 = dict(old, id="old2", book="fliff", event_id="e8", result="win", profit="1.5")
S.save_log({**rows, "old1": old, "old2": old2})
got = S.load_log()
assert sorted(r["book"] for r in got.values()) == ["fanatics"], got
with open(S.OTHER_CSV, newline="", encoding="utf-8") as f:
    kept = {r["id"]: r for r in csv.DictReader(f)}
assert set(kept) == {"old1", "old2"} and kept["old2"]["profit"] == "1.5", kept
S.save_log(got)  # what the loop does next: the main log no longer has them, the other-books file still does
S.load_log()
with open(S.OTHER_CSV, newline="", encoding="utf-8") as f:
    assert len(list(csv.DictReader(f))) == 2
with open(S.BOARD, encoding="utf-8") as f:
    b = json.load(f)
b["board"].append(dict(b["board"][0], book="betmgm"))  # a board file written before the change
with open(S.BOARD, "w", encoding="utf-8") as f:
    json.dump(b, f)
v = S.view(now=T + 10)
short = S.view(now=T + 10, recent=False)  # what the Live board asks for: all of it but the list of logged plays
assert v["recent"] and short == {k: x for k, x in v.items() if k != "recent"}, short
assert {x["book"] for x in v["board"]} == {"fanatics"}, v["board"]
assert {r["book"] for r in v["recent"]} == {"fanatics"} and v["logged"] == 1
assert [x["book"] for x in v["by_book"]] in ([], ["Fanatics"]), v["by_book"]

# Circa is a second source for the 5-minute poll too (Thomas, 2026-12-16), never the fair price; still 1 region
assert "circasports" in S.GAME_CONFIRM and S.GAME_SHARP == "pinnacle"
S.FAST_CACHE.clear()  # the 5-minute poll on its own from here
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

# Caesars is a recommended book (Thomas, 2026-12-18): its stale price is flagged, logged, kept when the log is read
# back, shown on the board and named "Caesars" in the alert
czr = dict(ev, id="e4", bookmakers=[bk("pinnacle", [ml(-150, 130)]), bk("novig", [ml(-149, 129)]),
                                    bk("williamhill_us", [ml(-185, 160)])])
sent.clear()
czr_rows = {}
S.get = lambda path, **p: [czr] if path == "basketball_nba/odds" else []
got = S.poll(czr_rows, now=NOW)
assert [(b["book"], b["pick"]) for b in got] == [("williamhill_us", "Away")], got
assert [(r["book"], r["pick"]) for r in sent] == [("williamhill_us", "Away")], sent
assert " at Caesars " in S.alert_text(sent[0]), S.alert_text(sent[0])
assert [r["book"] for r in S.load_log().values()] == ["williamhill_us"]
assert "williamhill_us" in {x["book"] for x in S.view(now=NOW + 10)["board"]}

# the fast loop (live clock) checks the start against the clock after the pull: a game that tipped off while the pull
# ran is in-play, so it is not flagged, alerted or taken as the close (it used the time the pull began)
import types
TIP = NOW + 600
clock = [TIP - 1]
TIME, S.time = S.time, types.SimpleNamespace(time=lambda: clock[0], sleep=lambda s: None)
tip_ev = dict(ev, id="e5", commence_time=S.iso(TIP))


def tip_get(path, **p):
    if path == "basketball_nba/odds":
        clock[0] = TIP + 1  # the pull returns 1 s after tip-off
        return [tip_ev]
    return []


S.get = tip_get
S.FAST_LAST.clear(); S.FAST_CACHE.clear()
sent.clear()
home = dict(list(rows.values())[0], id="h5", event_id="e5", pick="Home", commence=S.iso(TIP), close_fair="0.4",
            clv="-3.0")
tip_rows = {"h5": home}
S.fast_poll(tip_rows)
S.time = TIME
assert list(tip_rows) == ["h5"] and not sent, (list(tip_rows), sent)  # Fanatics Away +150: not a play
assert home["close_fair"] == "0.4" and home["clv"] == "-3.0", home  # the close stays the last pre-game one
print("ok")
