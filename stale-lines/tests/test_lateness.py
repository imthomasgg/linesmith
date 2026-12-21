"""Offline test for the lateness measure (fake Odds API, fake Discord, temp files)."""
import csv, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S
import lateness as L

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.MORE_SPORTS = S.KALSHI_BOT = S.SHADOW_PIN = S.ALT = False
S.LOG_CSV, S.BOARD, S.LOG, S.KELLY, S.OTHER_CSV, S.DISAGREE_CSV = (os.path.join(tmp, f) for f in ("f.csv", "b.json", "l.log", "k.json", "o.csv", "d.csv"))
import clv as C, json  # the plays below are NBA moneylines: on the alert list here (the list itself: test_alert_markets.py)
C.ALERTS = os.path.join(tmp, "alerts.json")
json.dump({"markets": [{"tracker": "Stale lines", "market": "NBA Moneyline"}]}, open(C.ALERTS, "w"))
NOW = S.ts("2026-12-16T18:00:00Z")
assert L.path() == os.path.join(tmp, "stale_lateness.csv") and L.load() == []


def bk(key, markets, up):
    return {"key": key, "last_update": up, "markets": [{"key": m, "last_update": up, "outcomes": o} for m, o in markets]}


def ml(h, a):
    return ("h2h", [{"name": "Home", "price": h}, {"name": "Away", "price": a}])


def game(i, fan):
    """Pinnacle seen 20 s before NOW, Circa agreeing, Fanatics (seen 50 s before NOW) at `fan` on Away."""
    return {"id": i, "commence_time": "2026-12-17T01:00:00Z", "home_team": "Home " + i, "away_team": "Away " + i,
            "bookmakers": [bk("pinnacle", [ml(-150, 130)], "2026-12-16T17:59:40Z"),
                           bk("circasports", [ml(-148, 128)], "2026-12-16T17:59:40Z"),
                           bk("fanatics", [ml(-180, fan)], "2026-12-16T17:59:10Z")]}


feed = {"e1": 130, "e2": 130}  # event id -> Fanatics' price on Away; +130 is no edge, +150 is a stale line
S.get = lambda path, **p: [game(i, f) for i, f in feed.items()] if path == "basketball_nba/odds" else []
posted, took = [], [True]
S.post = lambda url, m, what="": posted.append(m) or took[0]
os.environ["STALE_WEBHOOK"] = "https://hook.example/alert"
clock = [NOW]
real_time = S.time.time
S.time.time = lambda: clock[0]  # alert() stamps the send with the wall clock
try:
    rows = {}
    # first pull: nothing stale, nothing alerted, nothing measured; it only sets the time of the previous pull
    S.fast_poll(rows, now=NOW)
    assert posted == [] and L.load() == []
    assert S.LAST_PULL[("e1", "game")] == NOW

    # 60 s later Fanatics is stale on e1. Discord answers 2.5 s after the pull.
    feed["e1"] = 150
    S.FAST_LAST.clear()
    clock[0] = NOW + 62.5
    S.fast_poll(rows, now=NOW + 60)
    assert len(posted) == 1 and len(posted[0]["embeds"]) == 1, posted
    got = L.load()
    assert len(got) == 1, got
    r = got[0]
    assert r["id"].startswith("e1|fanatics|h2h") and r["sent"] == "1" and r["feed"] == "game" and r["kind"] == "game"
    assert r["book"] == "fanatics" and r["sport"] == "NBA" and r["loop"] == "main"  # this thread isn't the fast loop's
    # Pinnacle was last seen 80 s before this pull, Fanatics 110 s; the previous pull was 60 s earlier; 2.5 s to send
    assert (float(r["sharp_age_s"]), float(r["book_age_s"]), float(r["gap_s"]), float(r["alert_s"])) == (80.0, 110.0, 60.0, 2.5), r
    assert L.bounds(r) == (82.5, 112.5, 142.5)  # at least / typical / at most: fair price age (+ 0, half, all the gap) + send
    assert r["first_seen"] == S.iso(NOW + 60) and r["alerted_at"] == S.iso(NOW + 62.5)
    assert "late" not in next(iter(rows.values()))  # the measurement never goes into the stale-lines log

    # the same play again a minute later: no second alert, no second row
    S.FAST_LAST.clear()
    clock[0] = NOW + 121
    S.fast_poll(rows, now=NOW + 120)
    assert len(posted) == 1 and len(L.load()) == 1

    # Discord refuses the next alert: the row is kept, marked not sent, and left out of the numbers
    feed["e2"], took[0] = 150, False
    S.FAST_LAST.clear()
    clock[0] = NOW + 181
    S.fast_poll(rows, now=NOW + 180)
    got = L.load()
    assert len(posted) == 2 and [x["sent"] for x in got] == ["1", "0"], got
    v = L.view(list(rows.values()), now=NOW + 200)
    assert v["n"] == 1 and v["since"] == S.iso(NOW + 60), v
    assert v["typical"] == {"n": 1, "median": 112.5, "p90": 112.5} and v["least"]["median"] == 82.5 and v["most"]["median"] == 142.5
    assert v["fair_age"]["median"] == 80.0 and v["book_age"]["median"] == 110.0 and v["gap"]["median"] == 60.0
    assert v["alert"]["median"] == 2.5
    assert [(g["feed"], g["label"], g["n"]) for g in v["by_feed"]] == [("game", "Game lines", 1)]
    assert v["after"] == {"n": 0, "life": None, "once_pct": None}, v["after"]  # too soon to say how long it lasted

    # 15 minutes on: e1 was still there at the next two pulls (60 s apart), so it wasn't gone by the next check
    v = L.view(list(rows.values()), now=NOW + 60 + L.SETTLE)
    assert v["after"]["n"] == 1 and v["after"]["once_pct"] == 0.0 and v["after"]["life"]["median"] == 120.0, v["after"]

    # /api/stale carries it; a crash in the measure is reported there, not raised
    assert S.view(NOW + 200)["lateness"]["n"] == 1
    keep, L.load = L.load, lambda: 1 / 0
    assert "ZeroDivisionError" in S.view(NOW + 200)["lateness"]["error"]
    L.load = keep

    # a crash while logging the measure never costs the alert (and is written to the scanner's log)
    feed["e3"], took[0] = 150, True
    keep, L.sent = L.sent, lambda *a: 1 / 0
    S.FAST_LAST.clear()
    S.fast_poll(rows, now=NOW + 240)
    assert len(posted) == 3 and any(x["id"].startswith("e3|") for x in rows.values())
    assert "lateness crashed" in open(S.LOG, encoding="utf-8").read()
    L.sent = keep
finally:
    S.time.time = real_time
    del os.environ["STALE_WEBHOOK"]

# the first pull after a start has no previous pull: the poll wait is unknown, so only "at least" is given
assert L.bounds({"sharp_age_s": "30.0", "book_age_s": "5.0", "gap_s": "", "alert_s": "1.0"}) == (31.0, None, None)
assert L.bounds({"sharp_age_s": "", "alert_s": "1.0"}) == (None, None, None)
# median and 90th percentile, missing values left out
assert L.dist([None, 5, 1, 3]) == {"n": 3, "median": 3, "p90": 5} and L.dist([]) is None and L.dist([None]) is None
assert L.dist(range(1, 11)) == {"n": 10, "median": 5, "p90": 10}
with open(L.path(), newline="", encoding="utf-8") as f:
    assert next(csv.reader(f)) == L.COLS
print("ok")
