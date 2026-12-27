"""Paper test: live NBA prop Unders you could still have bet (Thomas, 2026-12-27: "Set up the unders test, track results
as well"). It follows the Unders that nba_live_props.py logs and counts only those still up at the book's next price
update. Paper only: no bets, no alerts, no extra credits (it reads the scans the log already makes). The log, its rule
and its Jan 8 checkpoint are untouched.

Why: up to Dec 26 the log's Unders made +10.1% on 868 plays, but only 213 of 846 were still up at the book's next update,
and those made +7.1% with a range of -6.3% to +20.5%: not proven. Those plays helped to set the marks below and do not
count here.

RULE (locked 2026-12-27, before the first game it counts; do not tune, the nightly self-audit included):
- Every Under in the live props log from games that tip at SINCE or later.
- The book's next update: the first scan whose reading of that book's prices for the stat is newer than the one the
  play was logged at (over 3 s newer, as in nba_live_props.reread()). A scan that repeats the old reading says nothing.
- "Still up": at that update the book has the same player, stat and line at the logged price or better. Otherwise it is
  "worse" (same line, worse price), "moved" (another line) or "gone" (no Under on that player). No newer reading within
  150 s of the one it was logged at: "none", can't be told.
- Counted: the plays still up, 1 unit at the logged price, settled as in the log. A void is left out, and so is a play
  Kalshi has not settled 3 days after its game, so that one stuck market can't hold up the verdict.
- The test is FanDuel and DraftKings together, the books whose Unders are alerted. Fanatics' live alerts are off since
  2026-12-27 (Thomas: "until they're proven"), so its Unders get the same record on a line of their own and do not
  count toward the marks, whatever happens to its alerts later.

PASS MARKS (locked 2026-12-27):
- Final check: the first 1,500 counted plays, or what has settled from games through 2027-03-14 if that comes first (then
  800 at least). PASS if both hold: the 95% range of the ROI is above zero (one game counts once; about +5% ROI or
  better on 1,500 plays), and the average edge against Kalshi's price 5 minutes later is +3% or more.
- FAIL if the ROI is zero or below at the final check. Anything between is NOT PROVEN, which is not a pass, and more
  plays are not added to rescue it.
- One early look, at the first 750 counted plays: pass early only if the ROI is 3 standard errors above zero (about +11%)
  with the same +3% edge; fail early if the whole 95% range is below zero. Nothing else ends the test.
- What to expect, from the old plays (about 3 counted a game, one play's result swings about 1 unit): a true ROI of +10%
  passes about 97% of the time, +7% about 78%, +5% about half, and no edge at all about 3%.
- A pass means the Unders you can get look like a real edge on paper. Bet size is Thomas's call.

It can't show whether the app would have taken the bet, only that the feed still had the price."""
import csv, os, time
from datetime import date, timedelta

import nba_live_fav as F
import nba_live_props as N
from nba_live_fav import ts, iso, dec

SINCE = "2026-12-27T20:00:00Z"      # games that tip from here on
BOOKS = ("fanduel", "draftkings")   # the test; the log's other books are shown apart
WITHIN = 150                        # seconds between the two readings of the book
NEED, HALF, LEAST, END = 1500, 750, 800, "2027-03-14"
EDGE_5M, Z, Z_EARLY = 3.0, 1.96, 3.0
FOUND = ("up", "worse", "moved", "gone", "none")
COLS = ["logged_at", "game", "player", "stat", "line", "book", "american", "read_at", "next_read_at", "gap_s",
        "next_american", "found"]


def path():
    return os.path.join(N.TRACK, "nba_live_unders.csv")


def key(r):
    return r["game"], N.norm(r["player"]), r["stat"]  # the log has one Under per game, player and stat


def load():
    """{key: what the book's next update found}, one row a play."""
    if not os.path.exists(path()):
        return {}
    with open(path(), encoding="utf-8", newline="") as f:
        return {key(r): r for r in csv.DictReader(f) if r["found"] in FOUND}


def mine(r):
    return r["side"] == "Under" and r["tip"] >= SINCE


def read_at(r):
    """When the feed had read the price a play was logged at."""
    return ts(r["logged_at"]) - float(r["quote_age_s"] or 0)


# ---------------------------------------------------------------- at each scan
def look(r, book, now):
    """What this scan says about a play: a row for the file, or None while the book has not been read again."""
    stat, pk, bk = r["stat"], N.norm(r["player"]), r["book"]
    ages = [q[1] for (s, _, _), v in book.items() if s == stat for q in v["q"].get(bk, {}).values() if q[1] is not None]
    age, first = min(ages) if ages else None, read_at(r)
    row = {"logged_at": r["logged_at"], "game": r["game"], "player": r["player"], "stat": stat, "line": r["line"],
           "book": bk, "american": r["american"], "read_at": iso(first), "next_read_at": "", "gap_s": "",
           "next_american": "", "found": "none"}
    if not N.reread(r, age, now):
        return row if now - first > WITHIN else None
    gap = now - age - first
    if gap > WITHIN:
        return row
    row.update(next_read_at=iso(now - age), gap_s=round(gap))
    under = {ln: v["q"][bk]["Under"][0] for (s, p, ln), v in book.items()
             if s == stat and p == pk and "Under" in v["q"].get(bk, {})}
    px = under.get(float(r["line"]))
    if px is None:
        row["found"] = "moved" if under else "gone"
    else:
        row.update(next_american=int(px), found="up" if dec(px) >= dec(r["american"]) else "worse")
    return row


def check(rows, game, book, now):
    """Called by nba_live_props.poll() at every scan of a game, with the whole log. A failure here never stops the log."""
    try:
        todo = [r for r in rows if r["game"] == game and mine(r)]
        done = load() if todo else {}
        new = [x for x in (look(r, book, now) for r in todo if key(r) not in done) if x]
        if new:
            os.makedirs(N.TRACK, exist_ok=True)
            first = not os.path.exists(path())
            with open(path(), "a", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, COLS)
                if first:
                    w.writeheader()
                w.writerows(new)
    except Exception as e:
        N.log(f"unders test: {type(e).__name__}: {e}")


# ---------------------------------------------------------------- the record and the verdict
def judge(rows, day):
    """The verdict on the counted plays (still up, at BOOKS), by the locked marks. day: today, YYYY-MM-DD. "state" is
    running, passed, failed or unproven; the other figures are those of the check that decided it."""
    stuck = (date.fromisoformat(day) - timedelta(days=3)).isoformat()
    rows = sorted((r for r in rows if r["result"] in ("won", "lost") or r["result"] == "" and F.day_of(r) >= stuck),
                  key=lambda r: r["logged_at"])

    def at(plays):
        m, se = N.roi_se(plays)
        e = N._cut(plays)["avg_edge_5m"]
        return m, se, e is not None and e >= EDGE_5M, {"n": len(plays), "roi": None if m is None else round(m, 1), "edge_5m": e}

    def settled(plays):
        return all(r["result"] in ("won", "lost") for r in plays)

    if len(rows) >= HALF and settled(rows[:HALF]):
        m, se, edge, v = at(rows[:HALF])
        if se is not None and m - Z_EARLY * se > 0 and edge:
            return dict(v, state="passed", early=True)
        if se is not None and m + Z * se < 0:
            return dict(v, state="failed", early=True)
    final = None
    if len(rows) >= NEED and settled(rows[:NEED]):
        final = rows[:NEED]
    elif day > END:
        final = [r for r in rows if r["result"] in ("won", "lost") and F.day_of(r) <= END][:NEED]
    if final is None:
        return {"state": "running", "early": False}
    m, se, edge, v = at(final)
    if len(final) < LEAST or se is None:
        state = "unproven"
    else:
        state = "failed" if m <= 0 else "passed" if m - Z * se > 0 and edge else "unproven"
    return dict(v, state=state, early=False)


def view(now=None):
    """The test for the Live props tab (/api/nba under live_props.unders)."""
    now = time.time() if now is None else now
    seen, rows = load(), [dict(r) for r in N.load_rows() if mine(r)]
    for r in rows:
        s = seen.get(key(r))
        # no scan came after it (the game ended, or the scans stopped): it can't be told
        r["found"] = s["found"] if s else "none" if now - read_at(r) > 2 * WITHIN else "waiting"
        r["next_american"], r["gap_s"] = (s["next_american"], s["gap_s"]) if s else ("", "")
    counted = lambda books: [r for r in rows if r["found"] == "up" and r["book"] in books]

    def part(books):
        up, lo_hi = counted(books), N.roi_band(counted(books))
        n = {k: sum(r["found"] == k and r["book"] in books for r in rows) for k in FOUND + ("waiting",)}
        return dict(N._cut(up), roi_lo=lo_hi[0], roi_hi=lo_hi[1], open=sum(r["result"] == "" for r in up),
                    void=sum(r["result"] == "void" for r in up), logged=sum(n.values()), found=n,
                    told=n["up"] + n["worse"] + n["moved"] + n["gone"])

    test = counted(BOOKS)
    return {"since": SINCE, "end": END, "need": NEED, "half": HALF, "least": LEAST, "edge_5m": EDGE_5M,
            "test": part(BOOKS), "by_book": {b: part((b,)) for b in N.BOOKS}, "in_test": list(BOOKS),
            "verdict": judge(test, F.bet_day(now).isoformat()), "today": F.today(test, now), "curve": F.curve(test),
            "rows": [{k: r[k] for k in ("logged_at", "game", "player", "stat", "line", "book", "american", "next_american",
                                        "gap_s", "edge_5m", "result", "pl")}
                     for r in rows[::-1] if r["found"] == "up"][:100]}
