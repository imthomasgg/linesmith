"""Paper log of soccer total corners at FanDuel and BetRivers, before the match (Thomas, 2027-01-01: "Paper log both").
No Discord message, no line on the board, nothing in the main log or its totals; no bets.

Why: two backtests (project folder soccer-corners-backtest/, prices 3 h and 15 min before kickoff). FanDuel priced off
Pinnacle went 75-60 (+18.5% ROI) on the matches it was found in and then 145-137 (+4.2%, range -8 to +17) on 2,069 older
matches with the rule fixed in advance; BetRivers priced off DraftKings went 88-25 and then 153-56 (+8.2%, range -1 to +17).
Neither is proven. What held up is the close: the 3-hour plays of the second test beat the other books' last price by +2.1%
(range +1.6 to +2.6, 179 plays) and +1.2% (+0.7 to +1.8, 113 plays). This log finds out whether that holds live, how often
a play comes up when a match is looked at all afternoon, and how long the price lasts.

The rule is the second test's (locked: a change would start the test over):
- Total corners in 90 minutes plus stoppage time, the match total only. Team corners failed their test and are not logged.
- Fair price: FanDuel's against Pinnacle, BetRivers' against DraftKings, vig-free at the exact same number.
- Play: EV of 2% to 25%. One play per match, book and side, the first time it shows, at the best EV then. FanDuel lists
  most numbers twice (a market of its own and a set of alternates at a worse price): the better price counts.
- Both prices read in the last MAX_AGE seconds (the backtest had no such limit; at most 1 price in 1,000 was older).
- The close ("clv"): the vig-free average of the OTHER books at the same number (CLOSERS, one at least), as last read before
  kickoff, in the last CLOSE_MAX seconds. Not the book the play was priced off: Pinnacle hardly moves its corners, so a play
  that is 2% better than Pinnacle would "beat" Pinnacle's close nearly every time and prove nothing. That one is kept beside
  it (src_*), for the record only.
- Grading: ESPN's count, 1 unit (corners(), below). Corners in extra time don't count.
The bar, for each book by itself: 100 plays with a close and an average CLV whose 95% band is above zero ("beating" on the
CLV tab), Overs and Unders together. Passing changes nothing by itself: alerts are Thomas's call.

Pulls: its own, 1 credit a match (6 books, one region): every 10 min from 6 h before kickoff, every 5 min in the last 30
min, so about 40 credits a match and 7k a month. Paused below CREDIT_FLOOR credits. Not by the measured pace (ALT_CAP), as
the bigger paper logs are: this is a six-hundredth of it.
Runs in its own thread of the scanner (start()). Log: tracking/paper_corners.csv; the CLV tab shows view() under "Paper
log"; `python paper_corners.py` prints it."""
import difflib, json, os, re, threading, time, traceback
from datetime import datetime, timezone
import paper_props
import stale_lines as S

LOG_CSV = os.path.join(S.TRACK, "paper_corners.csv")
MARKET = "alternate_totals_corners"  # the feed has every number here, the main one too
# the leagues of the backtests: where FanDuel has corners. Value: (label, ESPN's league)
LEAGUES = {"soccer_epl": ("EPL", "eng.1"), "soccer_spain_la_liga": ("La Liga", "esp.1"),
           "soccer_italy_serie_a": ("Serie A", "ita.1"), "soccer_uefa_champs_league": ("UCL", "uefa.champions"),
           "soccer_uefa_europa_league": ("UEL", "uefa.europa"), "soccer_usa_mls": ("MLS", "usa.1")}
SOURCE = {"fanduel": "pinnacle", "betrivers": "draftkings"}  # book -> the book its fair price comes from
BOOKS = ["pinnacle", "draftkings", "fanduel", "betrivers", "fanatics", "williamhill_us"]  # at most 10 = 1 region
CLOSERS = {b: [x for x in BOOKS if x not in (b, s)] for b, s in SOURCE.items()}
MAX_AGE, CLOSE_MAX = 600, 600
EV = (0.02, 0.25)
FROM, NEAR = 6 * 3600, 1800   # seconds before kickoff: the first pull, and the faster ones
SLOW, FAST = 600, 300         # seconds between a match's pulls before and after NEAR
LIST_EVERY = 1800             # seconds between looks at a league's list of matches (free), answered or not
TICK, SAVE_EVERY = 10, 60
COLS = S.COLS + ["src_fair", "src_at", "src_clv"]
LAST, LISTED = {}, {}         # event id -> last pull tried; league -> (last look, its matches)
_t = {"grade": 0.0, "save": 0.0, "paused": -1e18}


def best_last(ev):
    """The event with each market's outcomes from the worst price to the best: S.quotes() keeps the last of two prices for
    the same pick, and FanDuel lists most numbers twice."""
    def worth(o):
        try:
            return S.dec(float(o["price"]))
        except (TypeError, ValueError, KeyError, ZeroDivisionError, OverflowError):
            return 0.0  # a broken one: quotes() drops it
    books = [dict(b, markets=[dict(m, outcomes=sorted(S.dicts(m.get("outcomes")), key=worth)) for m in S.dicts(b.get("markets"))])
             for b in S.dicts(ev.get("bookmakers"))]
    return dict(ev, bookmakers=books)


def flags(q, now):
    """{(book, side): the play} for every side that passes the rule in this match's quotes, each at its best number."""
    out = {}
    for book, src in SOURCE.items():
        for k, (price, up) in (q.get(book) or {}).items():
            if now - up > MAX_AGE or k[2] not in ("Over", "Under"):
                continue
            f = S.fair1(q.get(src), k, now, MAX_AGE)
            if f is None:
                continue
            e = f * S.dec(price) - 1
            if EV[0] <= e <= EV[1] and e > out.get((book, k[2]), {"ev": 0})["ev"]:
                out[(book, k[2])] = {"key": k, "price": price, "fair": f, "ev": e}
    return out


def others(q, book, key, now):
    """(the vig-free average of CLOSERS at this number, {book: its own}); None when none of them quotes it both ways."""
    f = {b: S.fair1(q.get(b), key, now, MAX_AGE) for b in CLOSERS[book]}
    f = {b: p for b, p in f.items() if p is not None}
    return (sum(f.values()) / len(f) if f else None), f


def see(rows, ev, sk, q, now):
    """Log this match's new plays and refresh the close of the ones already logged. Returns how many are new."""
    if S.ts(ev["commence_time"]) <= now:
        return 0
    found, new = flags(q, now), 0
    mine = {(r["book"], r["pick"]): r for r in rows.values() if r["event_id"] == ev["id"]}
    for (book, side), fl in found.items():
        r, pct, pt = mine.get((book, side)), round(100 * fl["ev"], 2), fl["key"][3]
        if r is None:
            i = S.fid(ev["id"], book, fl["key"])
            conf = others(q, book, fl["key"], now)[1]
            r = rows[i] = mine[(book, side)] = {
                "id": i, "sport": LEAGUES[sk][0], "sport_key": sk, "kind": "corners", "event_id": ev["id"],
                "game": f"{ev['away_team']} @ {ev['home_team']}", "commence": ev["commence_time"], "market": MARKET,
                "player": "", "pick": side, "point": pt, "book": book, "price": int(fl["price"]),
                "fair": round(fl["fair"], 4), "ev": pct,
                "confirm": json.dumps({b: round(100 * (p * S.dec(fl["price"]) - 1), 1) for b, p in conf.items()}),
                "first_seen": S.iso(now), "polls": 0, "best_price": int(fl["price"]), "best_ev": pct, "link": ""}
            new += 1
        if round(float(r["point"]), 1) != pt:  # another number of the same play
            continue
        r["last_seen"], r["polls"] = S.iso(now), int(r.get("polls") or 0) + 1
        if pct > float(r["best_ev"]):
            r["best_price"], r["best_ev"] = int(fl["price"]), pct
    for (book, side), r in mine.items():
        if r["commence"] != ev["commence_time"] and not r.get("result"):  # moved
            r["commence"] = ev["commence_time"]
        key = (MARKET, "", side, round(float(r["point"]), 1))
        clv = lambda f: round(100 * (f * S.dec(float(r["price"])) - 1), 2)
        f = others(q, book, key, now)[0]
        if f is not None:
            r["close_fair"], r["close_at"], r["close_point"], r["clv"] = round(f, 4), S.iso(now), r["point"], clv(f)
        f = S.fair1(q.get(SOURCE[book]), key, now, MAX_AGE)
        if f is not None:
            r["src_fair"], r["src_at"], r["src_clv"] = round(f, 4), S.iso(now), clv(f)
    return new


def matches(sk, now):
    """A league's list of matches (free), looked at every LIST_EVERY seconds. One that doesn't answer keeps the last list
    and isn't asked again at once."""
    at, evs = LISTED.get(sk, (-1e18, []))
    if now - at >= LIST_EVERY:
        got = S.get(f"{sk}/events")
        LISTED[sk] = (now, evs if got is None else got)
    return S.dicts(LISTED[sk][1])


def due(now):
    """[(league, match)] to pull now, the soonest kickoff first."""
    out = []
    for sk in LEAGUES:
        for e in matches(sk, now):
            left = S.ts(e["commence_time"]) - now
            if 0 < left <= FROM and now - LAST.get(e["id"], -1e18) >= (FAST if left <= NEAR else SLOW) - 1:
                out.append((left, e["id"], sk, e))
    return [(sk, e) for _, _, sk, e in sorted(out, key=lambda x: x[:2])]


def paused(now):
    """True while nothing is pulled: few credits left on the key. Logged hourly."""
    if not S.saver():
        return False
    if now - _t["paused"] >= 3600:
        _t["paused"] = now
        S.log("paper corners: pulls paused to keep credits for the alerts")
    return True


# ---------------------------------------------------------------- results
# Clubs the feed and ESPN name so differently that near() can't tell. With these, all 2,935 league matches of the two
# backtests (Aug 2025 to Dec 2026) find their ESPN match
ALIAS = {"inter milan": "internazionale", "athletic bilbao": "athletic club", "olympiakos piraeus": "olympiacos",
         "los angeles fc": "lafc", "new york red bulls": "red bull new york", "fc kairat": "kairat almaty"}


def club(name):
    import unicodedata
    n = unicodedata.normalize("NFKD", name.replace("ø", "o").replace("Ø", "O")).encode("ascii", "ignore").decode().lower()
    n = " ".join("".join(c if c.isalnum() else "" if c == "." else " " for c in n).split())
    return ALIAS.get(n, n)


def near(a, b):
    """How alike two club names are, 0 to 1: the share of the shorter name's words the two have in common, or the spelling."""
    a, b = club(a), club(b)
    x, y = set(a.split()), set(b.split())
    return max(difflib.SequenceMatcher(None, a, b).ratio(), len(x & y) / max(1, min(len(x), len(y))))


def find(r):
    """The ESPN match of a play, or None: both clubs alike, kickoff within 5 hours."""
    away, home = r["game"].split(" @ ")
    t, best = S.ts(r["commence"]), (0.5, None)
    league = "soccer/" + LEAGUES[r["sport_key"]][1]
    for day in dict.fromkeys(datetime.fromtimestamp(t - h * 3600, timezone.utc).strftime("%Y%m%d") for h in (8, 0)):
        for e in S.dicts((S.espn(f"/scoreboard?dates={day}", league) or {}).get("events")):
            try:
                n = {c["homeAway"]: c["team"]["displayName"] for c in e["competitions"][0]["competitors"]}
                like = min(near(home, n["home"]), near(away, n["away"]))
                if like > best[0] and abs(S.ts(e["date"]) - t) < 5 * 3600:
                    best = (like, e)
            except (KeyError, IndexError, TypeError, AttributeError, ValueError):
                continue  # another match that won't read
        if best[1]:
            break
    return best[1]


def count(status, d):
    """Corners in 90 minutes plus stoppage time from ESPN's summary of a finished match, or None. ESPN counts them twice,
    in the box score and in the play-by-play: when it has both, they have to agree (2,088 of 2,089 matches did). After extra
    time only the play-by-play can tell, by its clock. Only the total: the older play-by-play often names the wrong team."""
    won = [int(float(s["displayValue"])) for t in S.dicts((d.get("boxscore") or {}).get("teams"))
           for s in S.dicts(t.get("statistics")) if s.get("name") == "wonCorners"]
    total = sum(won) if len(won) == 2 else None
    plays = [q for q in S.dicts(d.get("commentary"))
             if (((q.get("play") or {}).get("type") or {}).get("type") == "corner-awarded") or str(q.get("text") or "").startswith("Corner,")]
    if status == "STATUS_FULL_TIME":
        if total and plays:
            return total if total == len(plays) else None
        return total or len(plays) or None  # one of them is missing; no match ends without a corner
    if status in ("STATUS_FINAL_AET", "STATUS_FINAL_PEN"):
        at = [re.match(r"\d+", str((q.get("time") or {}).get("displayValue") or "")) for q in plays]
        return sum(int(m[0]) <= 90 for m in at) if at and all(at) and len(at) == total else None  # "90'+4'" is 90
    return None


def corners(r):
    """The corners of a play's match, or None while ESPN has no final count."""
    e = find(r)
    if not e or not e["status"]["type"].get("completed"):
        return None
    d = S.espn(f"/summary?event={e['id']}", "soccer/" + LEAGUES[r["sport_key"]][1])
    return count(e["status"]["type"].get("name"), d) if d else None


def grade(rows, now):
    """Grade the plays whose match should be over. Returns how many were graded. No count after GIVE_UP: "no result"."""
    seen, n = {}, 0
    for r in rows.values():
        if r.get("result") or now - S.ts(r["commence"]) <= S.GRADE_AFTER:
            continue
        if r["event_id"] not in seen:
            seen[r["event_id"]] = S.safely(f"ESPN's corners of {r['game']}", corners, r)
        c = seen[r["event_id"]]
        if c is None and now - S.ts(r["commence"]) <= S.GIVE_UP:
            continue
        res = "no result" if c is None else S.settle(r, c)
        r["result"], r["graded_at"], r["actual"] = res, S.iso(now), "" if c is None else c
        r["profit"] = {"win": round(S.dec(float(r["price"])) - 1, 4), "loss": -1.0, "push": 0.0}.get(res, "")
        n += 1
    return n


# ---------------------------------------------------------------- the thread
def step(rows, now=None):
    """One pass: the pulls that are due, grading, saving. Returns how many plays are new."""
    fixed, new, touched = now is not None, 0, False
    now = now or time.time()
    todo = due(now)
    for sk, e in [] if todo and paused(now) else todo:
        LAST[e["id"]] = now
        try:  # one match that won't read costs that match
            ev = S.get(f"{sk}/events/{e['id']}/odds", bookmakers=",".join(BOOKS), markets=MARKET, oddsFormat="american")
            if ev:
                new += see(rows, ev, sk, S.quotes(best_last(ev), "game", [MARKET]), now if fixed else time.time())
                touched = True
        except Exception:
            S.log("paper corners: " + traceback.format_exc().replace("\n", " | "))
    for k in [k for k, t in LAST.items() if t < now - 86400]:  # matches long over
        del LAST[k]
    graded = 0
    if now - _t["grade"] >= S.GRADE_EVERY:
        _t["grade"] = now
        graded = grade(rows, now)
    if new or graded or (touched and now - _t["save"] >= SAVE_EVERY):
        _t["save"] = now
        paper_props.save(rows, LOG_CSV, COLS)
    if new:
        S.log(f"paper corners: {new} new")
    return new


def loop():
    S._TL.quick = S._TL.paper = True  # short waits; and its pulls don't stand in for the alerts' feed in the health check
    rows = None
    while True:
        try:
            rows = paper_props.load(LOG_CSV) if rows is None else rows
            step(rows)
        except Exception:
            S.log("paper corners crashed: " + traceback.format_exc().replace("\n", " | "))
            time.sleep(60)
        time.sleep(TICK)


def start():
    threading.Thread(target=loop, daemon=True, name="paper_corners").start()


# ---------------------------------------------------------------- the CLV tab
def closing(r):
    """A play's CLV %, or None: no close read in the last CLOSE_MAX seconds before the start."""
    if not r.get("close_at") or S.ts(r["commence"]) - S.ts(r["close_at"]) > CLOSE_MAX:
        return None
    return S.play_clv(r)


def view(now=None):
    """One row a book, shaped like clv.market(), for matches that have started."""
    import clv
    now = now or time.time()
    done = [r for r in paper_props.load(LOG_CSV).values() if S.ts(r["commence"]) <= now]
    pl = lambda r: clv._f(r.get("profit")) if r.get("result") in ("win", "loss", "push") else None
    name = lambda b: S.NAMES.get(b, b)
    return [dict(clv.market("Paper", f"{name(b)} soccer corners", [(closing(r), pl(r), r["pick"]) for r in done if r["book"] == b],
                            "clv", "other books devigged"),
                 extra=None, note=f"Match total, priced off {name(s)}; the close is the other books'") for b, s in SOURCE.items()]


if __name__ == "__main__":
    for r in view():
        c = r["clv"]
        mean = "" if c["mean"] is None else f"{c['mean']:+.2f}% ({c['lo']} to {c['hi']})"
        print(f"{r['market']} {r['plays']} plays {c['n']} with a close {mean} {r['units']:+.2f}u on {r['graded']} graded, {c['status']}")
