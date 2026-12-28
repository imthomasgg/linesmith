"""Offline test for nba_live_replay.py (Thomas, 2026-12-28): what the saved scans say about the live prop Unders. The scans
are written by the log's own archive(), so a change to its format fails here. Temp files, no network."""
import json, os, sys, tempfile
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import nba_live_alerts as A, nba_live_fav as F, nba_live_props as N, nba_live_replay as R, nba_live_unders as U

tmp = tempfile.mkdtemp()
F.TRACK = N.TRACK = tmp
N.CSV, N.LOG, N.POLLS = (os.path.join(tmp, f) for f in ("props.csv", "p.log", "polls"))
A.BOOKS_OFF = {"fanatics": "2026-12-27"}
TIP = F.ts("2026-12-26T00:30:00Z")  # Christmas night
G, T0 = "26DEC25LACMIA", TIP + 1800


def scan(t, quotes, game=G, tip=TIP):
    """quotes: [(player, stat, line, bid, ask, {book: (over, under, age)})]"""
    book, kal = {}, {}
    for name, stat, line, bid, ask, q in quotes:
        k = (stat, N.norm(name), line)
        book[k] = {"name": name, "q": {b: {s: (p, age) for s, p in (("Over", o), ("Under", u)) if p is not None}
                                       for b, (o, u, age) in q.items()}}
        kal[k] = {"ticker": "K", "bid": bid, "ask": ask}
    N.archive(t, game, tip, book, kal)


def bet(player, book="fanduel", at=T0, stat="PTS", line=20.5, am=110, age=5, result="won", side="Under", game=G, tip=TIP):
    d = N.dec(am)
    return dict({c: "" for c in N.COLS}, logged_at=F.iso(at), game=game, tip=F.iso(tip), player=player, stat=stat, side=side, line=line,
                book=book, american=am, decimal=round(d, 4), quote_age_s=age, result=result,
                pl={"won": round(d - 1, 4), "lost": -1.0}.get(result, 0.0 if result else ""))


names = "Up Same", "Up Better", "Worse", "Moved", "Gone", "Late"
N.save_rows([bet(n, stat="REB" if n == "Late" else "PTS") for n in names]
            + [bet("Over", side="Over"), bet("Open", result=""), bet("Nobody", game="26DEC24NYKBOS", tip=TIP - 86400),
               bet("Hid Same", "fanatics"), bet("Hid Higher", "fanatics"), bet("Hid Lower", "fanatics"),
               bet("Hid None", "fanatics"), bet("Hid Off", "fanatics"),
               bet("Hid Now", "fanatics", tip=TIP + 2 * 86400, at=T0 + 2 * 86400, game="26DEC27LACMIA")])
N.save_rows([bet("Second Jr.", "draftkings")], N.second_csv())

fd, both = lambda u, age: {"fanduel": (-120, u, age)}, lambda f, d, age: {"fanduel": (-120, f, age), "draftkings": (-120, d, age)}
# the scan the plays were logged at. FanDuel at +110 with Kalshi's Under at 50%: 5%, no play; +130 is 15%
scan(T0, [(n, "PTS", 20.5, .49, .51, fd(110, 5)) for n in names[:5]] + [("Hid Same", "PTS", 20.5, .49, .51, fd(110, 5))])
# 20 s later the same reading again (25 s old): says nothing, though the price is there
scan(T0 + 20, [(n, "PTS", 20.5, .49, .51, fd(110, 25)) for n in names[:5]] + [("Hid Same", "PTS", 20.5, .49, .51, fd(110, 25))])
# 75 s later FanDuel has been read again
new = [("Up Same", "PTS", 20.5, .49, .51, fd(110, 4)), ("Up Better", "PTS", 20.5, .49, .51, fd(125, 4)),
       ("Worse", "PTS", 20.5, .49, .51, fd(105, 4)), ("Moved", "PTS", 21.5, .49, .51, fd(110, 4)),
       ("Gone", "PTS", 20.5, .49, .51, {"fanduel": (-120, None, 4)}),
       ("Second", "PTS", 20.5, .49, .51, both(110, 110, 4)),
       # FanDuel and DraftKings clear the rule on a bet Fanatics had: the better price goes first, then FanDuel
       ("Hid Same", "PTS", 20.5, .49, .51, both(130, 135, 4)), ("Hid Higher", "PTS", 22.5, .49, .51, both(130, 130, 4)),
       ("Hid Lower", "PTS", 18.5, .49, .51, fd(130, 4)),
       ("Hid None", "PTS", 20.5, .49, .51, {"fanatics": (-120, 150, 4), "fanduel": (-120, 105, 4)}),
       ("Hid Off", "PTS", 20.5, .45, .55, fd(130, 4))]                 # Kalshi 10c wide: no fair price, no play
scan(T0 + 75, new)
# the next reading, 80 s on: Hid Same is still there, Hid Higher worse; and nothing for Late within 150 s
scan(T0 + 155, [("Hid Same", "PTS", 20.5, .49, .51, both(130, 140, 6)), ("Hid Higher", "PTS", 22.5, .49, .51, both(120, 120, 6)),
                ("Late", "REB", 20.5, .49, .51, fd(110, 200))])
scan(T0 + 75 + 290, [("Hid Same", "PTS", 20.5, .89, .91, both(130, 140, 6))])     # not 5 minutes yet
scan(T0 + 75 + 300, [("Hid Same", "PTS", 20.5, .39, .41, both(130, 140, 6)), ("Hid Lower", "PTS", 18.5, .30, .40, fd(130, 6))])
scan(T0 + 75 + 400, [("Hid Same", "PTS", 20.5, .19, .21, both(130, 140, 6)), ("Hid Lower", "PTS", 18.5, .29, .31, fd(130, 6))])
scan(T0 + 80, [(n, "PTS", 20.5, .49, .51, fd(300, 1)) for n in names], game="26DEC25NYKBOS")    # another game of that day

want = {"Up Same": "up", "Up Better": "up", "Worse": "worse", "Moved": "moved", "Gone": "gone", "Late": "none", "Nobody": "none",
        "Hid Same": "none", "Hid Higher": "none", "Hid Lower": "none", "Hid None": "gone", "Hid Off": "none", "Hid Now": "none"}
n = R.fill()
d = R.load()
got = lambda who, log="log": next((v for k, v in d["found"].items() if k.split("|")[0] == log and k.split("|")[2] == N.norm(who)), None)
want.update({k: got(k) for k in want if k.startswith("Hid")})   # a Fanatics play's own answer matters to no one here
assert {k: got(k) for k in want} == want and got("Over") is None and got("Open") is None, d["found"]
assert got("Second Jr.", "second") == "up" and got("Second Jr.") is None, d["found"]

hid = {k.split("|")[2]: v for k, v in d["hidden"].items()}
assert set(hid) == {"hid same", "hid higher", "hid lower", "hid none", "hid off"}, set(hid)   # none for games the second log saw
assert hid["hid none"] is None and hid["hid off"] is None
a, b, c = hid["hid same"], hid["hid higher"], hid["hid lower"]
assert (a["book"], a["american"], a["logged_at"], a["result"], a["pl"], a["found"]) == ("draftkings", 135, F.iso(T0 + 75), "won", 1.35, "up"), a
assert a["edge_5m"] == 0.41 and a["edge"] == 0.175, a                    # 60% x 2.35 - 1, from the first scan 5 minutes on
assert (b["book"], b["line"], b["result"], b["found"], b["edge_5m"]) == ("fanduel", 22.5, "won", "worse", ""), b   # under 20.5 won: so did 22.5
assert (c["line"], c["result"], c["pl"], c["edge_5m"]) == (18.5, "no result", "", 0.61), c   # won at 20.5 says nothing about 18.5
assert R.graded(c, dict(bet("x"), result="lost"))["pl"] == -1.0 and R.graded(b, dict(bet("x"), result="lost"))["result"] == "no result"
assert R.graded(a, dict(bet("x"), result="void"))["pl"] == 0.0
assert set(a) == set(N.COLS) | {"found"}

# once is enough: nothing left but the plays with no result yet
assert n == 13 + 5 + 1 and R.fill() == 0, n
rows = N.load_rows()
next(r for r in rows if r["player"] == "Open").update(result="lost", pl=-1.0)
N.save_rows(rows)
assert R.fill() == 1 and R.fill() == 0
d = R.load()
assert got("Open") == "gone"

# the Unders test's own answers are used as they are, and never looked up again
row = dict({c: "" for c in U.COLS}, game=G, player="New One", stat="AST", found="moved")
with open(U.path(), "w", encoding="utf-8") as f:
    f.write(",".join(U.COLS) + "\n" + ",".join(str(row[c]) for c in U.COLS) + "\n")
N.save_rows(rows + [bet("New One", stat="AST")])
assert R.fill() == 0 and R.looked_at()[f"log|{G}|new one|AST"] == "moved" and R.looked_at()[f"log|{G}|up same|PTS"] == "up"

# a broken line in a file of scans is skipped; a file cut off while the log writes to it is tried again, nothing half saved
os.remove(R.path())
import gzip
file = os.path.join(N.POLLS, "2026-12-25.jsonl.gz")
with gzip.open(file, "at", encoding="utf-8") as f:
    f.write('{"t":1,"g":"%s","tip"\n' % G)
R.fill()
assert R.load() == d
os.remove(R.path())
raw = open(file, "rb").read()
open(file, "wb").write(raw[:-12])
try:
    R.fill()
    raise SystemExit("a cut-off file went unnoticed")
except EOFError:
    assert not [k for k in R.load()["found"] if G in k] and R.load()["hidden"] == {}
open(file, "wb").write(raw)
assert R.fill() and R.load()["hidden"] == d["hidden"]
print("test_nba_live_replay: ok")
