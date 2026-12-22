"""Offline checks for the age limit on the second sharp price (Thomas, 2026-12-22): a play needs a second source whose
own price is at most CONFIRM_MAX_AGE old; an older one counts as no quote, and the log says so once an hour."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S

logged = []
S.log = logged.append
NOW = S.ts("2026-12-22T23:00:00Z")
MIN = 60
assert S.CONFIRM_MAX_AGE == 10 * MIN < S.SHARP_MAX_AGE


def bk(key, age, outs):
    up = S.iso(NOW - age)
    return {"key": key, "last_update": up, "markets": [{"key": m, "last_update": up, "outcomes": o} for m, o in outs]}


ml = lambda h, a: [("h2h", [{"name": "Home", "price": h}, {"name": "Away", "price": a}])]
pts = lambda o, u: [("player_points", [{"name": n, "description": "A Player", "point": 20.5, "price": p}
                                       for n, p in (("Over", o), ("Under", u))])]
tot = lambda m, line, o, u: [(m, [{"name": "Over", "point": line, "price": o}, {"name": "Under", "point": line, "price": u}])]


def scan(kind, *books, **kw):
    ev = {"id": "g", "commence_time": S.iso(NOW + 3600), "home_team": "Home", "away_team": "Away", "bookmakers": list(books)}
    return S.scan_event(ev, kind, NOW, **kw)[0]


# game lines: Fanatics +150 on Away after Pinnacle moved, Circa agrees
sharp, soft = bk("pinnacle", 10, ml(-150, 130)), bk("fanatics", 10, ml(-180, 150))
circa, novig = (lambda age: bk("circasports", age, ml(-148, 128))), (lambda age: bk("novig", age, ml(-148, 128)))
assert len(scan("game", sharp, soft, circa(10))) == len(scan("game", sharp, soft, circa(9 * MIN))) == 1 and not logged
assert scan("game", sharp, soft, circa(11 * MIN)) == []                                       # the only one, and old
assert len(logged) == 1 and "Circa's prices are over 10 min old" in logged[0], logged
assert scan("game", sharp, soft, circa(3 * 3600)) == [] and len(logged) == 1                  # said once an hour
S.OLD_SOURCE["circasports"] = NOW - 3601
assert scan("game", sharp, soft, circa(3 * 3600)) == [] and len(logged) == 2
f = scan("game", sharp, soft, circa(11 * MIN), novig(20))                                     # a fresh one still backs it
assert len(f) == 1 and list(f[0]["confirm"]) == ["novig"], f
f = scan("game", sharp, soft, novig(20), bk("polymarket", 11 * MIN, ml(-148, 128)))           # the watch-only check too
assert len(f) == 1 and list(f[0]["confirm"]) == ["novig"], f

# props: FanDuel is the sharp, Pinnacle or Novig the second
fd, dk = bk("fanduel", 10, pts(-140, 110)), bk("draftkings", 10, pts(105, -135))
assert len(scan("prop", fd, dk, bk("pinnacle", 30, pts(-138, 108)))) == 1
assert scan("prop", fd, dk, bk("pinnacle", 11 * MIN, pts(-138, 108))) == []

# alternate lines: a second source's main line, from the latest main-line pull, is held to the same limit
alt = (bk("pinnacle", 10, tot("alternate_totals", 220.5, -140, 118)), bk("draftkings", 10, tot("alternate_totals", 220.5, 105, -130)))
base = lambda age: S.quotes({"bookmakers": [bk("circasports", age, tot("totals", 220.5, -138, 116))]}, "game")
assert len(scan("game", *alt, base=base(60))) == 1
assert scan("game", *alt, base=base(11 * MIN)) == []

# the first sharp price keeps its own limit (an hour), and a close has none: it is whatever was last quoted
assert len(scan("game", bk("pinnacle", 50 * MIN, ml(-150, 130)), soft, circa(10))) == 1
assert scan("game", bk("pinnacle", 61 * MIN, ml(-150, 130)), soft, circa(10)) == []
q = S.quotes({"bookmakers": [bk("pinnacle", 3 * 3600, ml(-150, 130))]}, "game")["pinnacle"]
assert S.fair(q, ("h2h", "", "Away", None)) is not None and S.fair(q, ("h2h", "", "Away", None), NOW) is None
print("second source age OK")
