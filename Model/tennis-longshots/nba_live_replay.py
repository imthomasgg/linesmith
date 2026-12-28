"""What the saved scans say about the live prop Unders, for the Alerted tab (stale-lines/alerted.py; Thomas, 2026-12-28:
"Update the “alerted” tab to reflect these results"): two things the logs don't hold. Paper only, no alerts, no credits:
it reads the logs and the scans they saved (nba_live_props.POLLS) and writes one file of its own (path()).

- found: whether an Under was still up at the book's next price update, by the Unders test's own rule
  (nba_live_unders.look()). That test measures it live for the log's Unders of games from its SINCE on, and those answers
  are used as they are (looked_at()). Here: the log's Unders from before it, and the second log's, which it doesn't follow.
  The log's own still_offered is no stand-in: until 2026-12-27 it could read the same prices twice and call that still up.
- hidden: the log keeps one play per game, player, stat and side, so an Under logged at Fanatics hid the same bet at
  FanDuel or DraftKings. Since SECOND_DAY the second log catches those and they alert. For the days before, they are
  rebuilt here: the first saved scan, from the Fanatics play on, where one of them clears the log's rule
  (nba_live_props.candidates()). They were never logged or alerted. Two things can't be redone: the live check on
  Kalshi's order book, and the result on another line than the Fanatics play's when its result doesn't settle it too
  ("no result").

A play is looked up once, after its game is settled, so its scans are all saved. One file of scans a day, a few seconds
each. Overs are left out: none alert in any market. Runs as one thread inside the dashboard (start())."""
import gzip, json, os, sys, threading, time, traceback

import nba_live_alerts as A
import nba_live_fav as F
import nba_live_props as N
import nba_live_unders as U
from nba_live_fav import ts, iso, dec

SECOND_DAY = "2026-12-27"  # the first day of games with the second log
CHECK_EVERY = 1800


def path():
    return os.path.join(N.TRACK, "nba_live_replay.json")


def load():
    """{"found": {ident(): what the next update found}, "hidden": {ident() of the Fanatics play: the rebuilt play as a row
    of the log plus "found", or None when neither other book cleared the rule}}."""
    try:
        with open(path(), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"found": {}, "hidden": {}}


def save(d):
    tmp = path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, separators=(",", ":"))
    os.replace(tmp, path())


def ident(r, second=False):
    return "|".join(("second" if second else "log",) + U.key(r))


def as_book(rows):
    """The rows of a saved scan (nba_live_props.archive()) as parse_book() had them, and Kalshi's quotes beside them."""
    book, kal = {}, {}
    for stat, name, line, bid, ask, q in rows:
        k = (stat, N.norm(name), line)
        book[k] = {"name": name, "q": {b: {s: (p, age) for s, p in (("Over", o), ("Under", u)) if p is not None}
                                       for b, (o, u, age) in q.items()}}
        kal[k] = {"ticker": "", "bid": bid, "ask": ask}
    return book, kal


def other(r, book, kal, game, tip, now):
    """The bet a Fanatics Under hid, as a row of the log, if FanDuel or DraftKings clears the rule at this scan."""
    pk = N.norm(r["player"])
    mine = {k: v for k, v in book.items() if k[:2] == (r["stat"], pk)}
    c = next((c for c in N.candidates(mine, kal) if c["side"] == "Under" and c["book"] not in A.BOOKS_OFF), None)
    return c and dict(N.bet_row(c, game, tip, now), found="")


def graded(x, r):
    """The rebuilt play x with its result, from the Fanatics Under r on the same player and stat."""
    a, b, res = float(x["line"]), float(r["line"]), r["result"]
    if a != b and not (res == "won" and a > b or res == "lost" and a < b):
        res = "no result"
    pl = {"won": round(x["decimal"] - 1, 4), "lost": -1.0, "void": 0.0}.get(res, "")
    return dict(x, result=res, pl=pl)


def scan(o, looks, hides):
    """One saved scan of a game against what is still open there. looks: [[row, found or None]]; hides: [[the Fanatics
    row, the rebuilt row or None]]. Both are filled in place."""
    t = o["t"]
    due = [x for x in looks if x[1] is None and t > ts(x[0]["logged_at"])]
    hid = [x for x in hides if t >= ts(x[0]["logged_at"]) and not (x[1] and x[1]["found"] and x[1]["edge_5m"] != "")]
    if not due and not hid:
        return
    book, kal = as_book(o["rows"])
    for x in due:
        x[1] = (U.look(x[0], book, t) or {}).get("found")
    for x in hid:
        if x[1] is None:
            x[1] = other(x[0], book, kal, o["g"], o["tip"], t)
            continue
        y, at = x[1], ts(x[1]["logged_at"])
        if not y["found"] and t > at:
            y["found"] = (U.look(y, book, t) or {}).get("found", "")
        fair = N.fair_over(kal.get((y["stat"], N.norm(y["player"]), y["line"]))) if t >= at + 300 else None
        if y["edge_5m"] == "" and fair is not None:
            y["kalshi_fair_5m"], y["edge_5m"] = round(1 - fair, 4), round((1 - fair) * dec(y["american"]) - 1, 4)


def fill():
    """Look up what isn't in the file yet. Returns how many plays that was."""
    d, live = load(), U.load()
    over = lambda r: r["side"] == "Under" and r["result"] != "" and r["tip"]
    rows = [r for r in N.load_rows() if over(r)]
    looks = [(ident(r), r) for r in rows if U.key(r) not in live] + \
            [(ident(r, True), r) for r in N.load_rows(N.second_csv()) if over(r)]
    hides = [(ident(r), r) for r in rows if r["book"] in A.BOOKS_OFF and F.day_of(r) < SECOND_DAY]
    days, n = {}, 0
    for kind, xs in (("found", looks), ("hidden", hides)):
        for k, r in xs:
            if k not in d[kind]:
                days.setdefault(f"{F.et_date(ts(r['tip'])):%Y-%m-%d}", {"found": {}, "hidden": {}})[kind][k] = [r, None]
    for day, new in sorted(days.items()):
        games = {}
        for kind in new:
            for x in new[kind].values():
                games.setdefault(x[0]["game"], {"found": [], "hidden": []})[kind].append(x)
        file = os.path.join(N.POLLS, f"{day}.jsonl.gz")
        if os.path.exists(file):
            with gzip.open(file, "rt", encoding="utf-8") as f:
                for line in f:
                    if not any(g in line[:60] for g in games):  # the game comes right after the time: no need to read it all
                        continue
                    try:
                        o = json.loads(line)
                    except ValueError:
                        continue
                    if o["g"] in games:
                        scan(o, games[o["g"]]["found"], games[o["g"]]["hidden"])
        d["found"].update({k: x or "none" for k, (_, x) in new["found"].items()})
        d["hidden"].update({k: x and graded(dict(x, found=x["found"] or "none"), r) for k, (r, x) in new["hidden"].items()})
        save(d)
        n += len(new["found"]) + len(new["hidden"])
    return n


# ---------------------------------------------------------------- for the Alerted tab
def looked_at(d=None):
    """{ident(): "up", "worse", "moved", "gone" or "none" (can't be told)} of every Under looked up so far, live or here."""
    return {**(d or load())["found"], **{"|".join(("log",) + k): r["found"] for k, r in U.load().items()}}


def loop():
    while True:
        try:
            t, n = time.time(), fill()
            if n:
                N.log(f"replay: {n} plays looked up in {time.time() - t:.0f} s")
        except Exception:
            N.log("replay error: " + traceback.format_exc().strip().splitlines()[-1])
        time.sleep(CHECK_EVERY)


def start():
    threading.Thread(target=loop, daemon=True, name="nba_live_replay").start()


if __name__ == "__main__":
    if "--fill" in sys.argv:
        print(fill(), "plays looked up")
    print({k: len(v) for k, v in load().items()})
