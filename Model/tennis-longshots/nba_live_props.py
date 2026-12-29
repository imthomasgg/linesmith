"""Paper log: live NBA player props priced 10%+ above Kalshi's fair value at FanDuel / DraftKings / Fanatics
(Thomas, 2026-12-18). Paper only: no bets. Runs as one thread inside the dashboard (start()); view() feeds /api/nba
under "live_props". Since 2026-12-22 (Thomas) a new play in a market on the Discord alert list is also sent to the live
plays' own channel (nba_live_alerts.py); the rule, the log and the pass bar below are unchanged by it.

Research (research/nba_live_props/REPORT.md): Odds API historical in-play prop snapshots vs Kalshi's in-play
prop prices on the same player and exact line, 257 games (Nov 8 to Dec 16, 2026), graded on the box score.
Edge 10%+ with a quote 60 s old or newer: +7.4% ROI (95% +3.3 to +11.4, 2,619 bets); a random in-play quote
lost 6.1%. The predicted edge was 16%, about half of it showed up, the last week of the sample was slightly
negative, and a historical quote may not have been bettable. This log is the real test.

RULE (locked 2026-12-18, do not tune):
- Games come from the Odds API events list (free). Live = 10+ min after its commence_time and Kalshi still has
  open prop markets for the game.
- While a game is live, one Odds API call a minute for that game (every 20 s since 2026-12-27, SCAN SPEED below):
  player_points, player_rebounds, player_assists, player_threes (main lines), us, nine named books = 4 credits a call.
  Every 10 min otherwise.
- Kalshi fair for "player N+" (series KXNBAPTS / KXNBAREB / KXNBAAST / KXNBA3PT) = mid of the best yes bid and
  ask when both exist and the spread is 4c or less. Over the book line L uses the Kalshi market whose strike
  is exactly L (25+ = Over 24.5); Under uses 1 - mid. No Kalshi market on that exact line = skip.
- Only Kalshi fair values from 20% to 80% count.
- A book's quote counts only if its market last_update is 60 s old or newer at the poll.
- Edge = Kalshi fair x the book's decimal price - 1. Qualifies at 10%+.
- One bet per game, player, stat and side: the first poll where it qualifies. If more than one book or line
  qualifies at that poll, the biggest edge is logged (ties go FanDuel, DraftKings, Fanatics). Flat 1 unit at
  that price, settled on the Kalshi market result (a market Kalshi voids is a void, 0 units).
- Recorded for the pass bar, not part of the rule: that book's price on the same line at the next poll (still
  offered = same or better and fresh), Kalshi's fair 5 min after logging (1 or 0 if the market has already
  finished), and the no-vig price of the other books that quote the same line.

PASS BAR (locked 2026-12-18):
- Checkpoint Jan 8 2027 (3 weeks). Pass if all hold: 500+ settled bets, ROI above 0, average edge vs Kalshi
  5 min later still +3% or more, and 50%+ of bets still offered at the next poll.
- A pass means the edge looks real and takeable on paper; real money is Thomas's call after that. ROI below 0
  at the checkpoint means stop.
- Credit guards: stop polling if the key drops under 100,000 credits (since 2026-12-25, Thomas: and start again by
  itself once it is back at 200,000 or more, nba_live_fav.resumed()). Its own cap of 160,000 credits a month is gone
  since 2026-12-27 (Thomas, below).

SCAN SPEED (Thomas, 2026-12-27: "Change it to 20 seconds, line it up with FanDuel updates, and remove the 160k cap"):
- Each live game has its own schedule (next_scan()): about every 20 s on average, never more than 27 s apart, placed so
  that one scan lands just after each expected FanDuel update. In the 59 games saved Dec 18 to 25 the feed re-read
  FanDuel's live props every 66 to 84 s (half of the time 69 to 77, 7% of the updates skipped), DraftKings' about every 40 s
  and Fanatics' about every 76 s, at another moment for every game. So after a FanDuel update a game is scanned 26 and
  50 s later (DraftKings, Fanatics) and then from 75 s on every 6 to 8 s until the next one is seen. Played against
  the 67 games saved by Dec 26, a new FanDuel price is seen 5 s after its time stamp on average, 95% within 10 s (30 s and 17% with
  a scan a minute, 11 s and 49% with one every 20 s at any moment).
- About 1,730 credits a game (581 before), 400,000 a month. There is no monthly cap; the credit guards above still hold.
- Plays logged from SPEED_SINCE on come from these scans, the earlier ones from one scan a minute: view()'s by_speed
  and the page keep the two apart. More scans find more plays, and the Jan 8 checkpoint counts both kinds.
- "The next poll" of a bet is still about a minute later: the first scan 50 s or more after it whose quote of that book
  was re-read since, or the first after 2 minutes. Without the re-read a bet logged right after an update would be
  checked against the same reading.

DEAD BETS (Thomas, 2026-12-26: "is there a way to filter other dead bets like that +30000"), two checks from that day on:
- Live check: Kalshi's market listing comes from a cache up to 15 s old, so a play found with it is priced again on
  Kalshi's order book (not cached) right before it is logged or alerted. It has to clear the whole rule there too and is
  logged at that price; if not, or if the book can't be read, it is left out (SKIPS keeps them, to grade the check).
- A price longer than +900 is never a play.
Tested on the 1,376 plays logged Dec 18 to 26 against Kalshi's trades up to the second of the log: one was already
decided (Caleb Martin Under 14.5 at +30000). 353 (26%) had under a 10% edge, or a fair outside 20% to 80%, at the last
trade: they went 173-169, +0.5 units (+0.1%, 95% +-12.8). The other 1,023 made +10.7% +-6.1; the gap between the two
could still be luck. The last trade stands in for the order book there, and 226 plays with no trade in the 3 minutes
before count as unchanged. A cap on the edge would be the wrong filter: the 101 plays at 30%+ went 63-32, +40.1 units.
Plays logged before the change stay in the record and in the pass bar.

SECOND RECORD (Thomas, 2026-12-21): view() also answers "still", the same figures for only the bets whose book still
showed the same line at the same price or better, 60 s old or newer, at the next poll (still_offered = 1), counted at
the logged price. It is what someone a minute behind the log could have had. "next_check" counts what the next poll
found for every bet (nba_live_fav.next_check); a quote too old to tell is left out of the second record. Reporting
only: the rule, the log and the pass bar above are unchanged and still count every bet.

SECOND LOG (2026-12-27, after Thomas turned the live alerts at Fanatics off): this log keeps one play per game, player,
stat and side, so a play logged at Fanatics hid the same bet at FanDuel or DraftKings: for 19 of the first 64 Fanatics
Unders one of them cleared the rule at that scan (3) or later in the game (16), and it could not alert. Such a play, the
first one at a book whose alerts are on, passes the same rule and live check, is alerted, and is graded in a file of its
own (second_csv()); a side whose alerts are off (nba_live_alerts.SIDES_OFF) has none. It is never in this log, its record, its pass bar or the Unders test: view() has it under "second".

UNDERS TEST (Thomas, 2026-12-27): nba_live_unders.py, a test with a rule and pass marks of its own on this log's Unders.
It reads each scan and writes a file of its own; nothing here depends on it."""
import csv, gzip, json, math, os, re, statistics, sys, threading, time, traceback, unicodedata, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import nba_live_alerts as A
import nba_live_fav as F
from nba_live_fav import ts, iso, nick, dec, et_date, odds_key, MON, CODE

HERE = os.path.dirname(os.path.abspath(__file__))
TRACK = os.path.join(HERE, "tracking")
CSV = os.path.join(TRACK, "nba_live_props.csv")
POLLS = os.path.join(TRACK, "nba_live_props_polls")     # one gzip file a day, every quote seen (for re-analysis)
STATE = os.path.join(TRACK, "nba_live_props_state.json")
SKIPS = os.path.join(TRACK, "nba_live_props_skipped.csv")   # what the live check kept out
SKIP_COLS = ["at", "game", "player", "stat", "side", "line", "market", "book", "american", "listed_fair", "listed_edge",
             "live_bid", "live_ask"]
LOG = os.path.join(TRACK, "nba_live_props.log")
KALSHI = F.KALSHI
EVENTS = "https://api.the-odds-api.com/v4/sports/basketball_nba/events"
STATS = {"player_points": ("KXNBAPTS", "PTS"), "player_rebounds": ("KXNBAREB", "REB"),
         "player_assists": ("KXNBAAST", "AST"), "player_threes": ("KXNBA3PT", "3PM")}
SERIES = {v[1]: v[0] for v in STATS.values()}
STAT_NAMES = {"PTS": "points", "REB": "rebounds", "AST": "assists", "3PM": "threes"}
TRACKER = "NBA live props"          # this log's name on the CLV tab and the Discord alert list
BOOKS = ["fanduel", "draftkings", "fanatics"]          # the books a bet can be logged at; order = tie-break
OTHERS = ["betmgm", "williamhill_us", "espnbet", "hardrockbet", "betrivers", "novig"]   # recorded only
EDGE, MAX_AGE, MAX_SPREAD, LIVE_AFTER = 0.10, 60, 0.04, 600
FAIR_LO, FAIR_HI = 0.20, 0.80
MAX_DEC = 10  # +900: a longer price means the book gives the bet under 10%, so with Kalshi at 20%+ one of them is out of date
FAST, SLOW, MIN_CREDITS = 20, 600, 100000
FD_SCANS, SCAN_GAP = (26, 50, 75, 81, 88, 96), 4   # seconds after a FanDuel update a game is scanned; never closer than the gap
EVENTS_EVERY, KALSHI_EVERY = 60, 5   # the list of games and Kalshi's listing are read again after this long
CHECK_AFTER, CHECK_BY = 50, 120      # "the next poll" of a bet, seconds after it (docstring, SCAN SPEED)
SPEED_SINCE = "2026-12-27T18:00:00Z"  # plays logged before this come from one scan a minute
TRIES, TIMEOUT = 2, 10               # a pull that hangs holds up every game's next scan: asked again at the next one
CHECKPOINT = "2027-01-08"
BAR = {"settled": 500, "roi": 0.0, "edge_5m": 3.0, "still_offered": 50}
COLS = ["logged_at", "game", "tip", "min_in", "player", "stat", "side", "line", "market", "book", "american",
        "decimal", "kalshi_fair", "edge", "quote_age_s", "kalshi_bid", "kalshi_ask", "others_n", "others_fair",
        "next_poll_at", "next_american", "next_age_s", "still_offered", "kalshi_fair_5m", "edge_5m",
        "result", "pl"]


def log(s):
    os.makedirs(TRACK, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {s}\n")


def http(url, want_headers=False):
    for i in range(TRIES):
        if i:
            time.sleep(3)
        try:
            req = urllib.request.Request(url, headers={"Accept": "application/json", "Accept-Encoding": "gzip",
                                                       "User-Agent": "linesmith-paper"})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                raw = r.read()
                if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                body = json.loads(raw)
                return (body, dict(r.headers)) if want_headers else body
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                continue
            log(f"HTTP {e.code} {url.split('?')[0]}"); break
        except Exception as e:
            log(re.sub(r"apiKey=[^&\s'\"]*", "apiKey=***", f"{type(e).__name__}: {e} {url.split('?')[0]}"))  # no key in logs
    else:  # busy or unreachable every time: say so, or a feed that is down leaves no trace (self-audit 2026-12-21)
        log(f"gave up after {TRIES} tries {url.split('?')[0]}")
    return (None, {}) if want_headers else None


def norm(name):
    """Player name as a match key: no accents, punctuation or Jr / III endings, lower case."""
    n = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode().lower()
    n = re.sub(r"[.'’]", "", n).strip()
    n = re.sub(r"\b(jr|sr|ii|iii|iv|v)$", "", n)
    return re.sub(r"[^a-z]+", " ", n).strip()


def game_key(away, home, tip):
    """Kalshi's event suffix for a game, e.g. 26DEC18UTABOS (US Eastern date, away then home)."""
    d = et_date(tip)
    return f"{d:%y}{MON[d.month - 1]}{d:%d}{away}{home}"


def _num(v):
    """A number, or None: also for nan and inf, which would switch off the credit guard and the monthly cap."""
    try:
        v = float(v)
    except (TypeError, ValueError, OverflowError):
        return None
    return v if math.isfinite(v) else None


# ---------------------------------------------------------------- pure rule
def fair_over(q):
    """Kalshi fair for the Over from one market quote {"bid", "ask"}: the mid when two-sided and 4c or tighter."""
    b, a = (q or {}).get("bid"), (q or {}).get("ask")
    if b is None or a is None or b <= 0 or a <= 0 or a >= 1 or a < b or a - b > MAX_SPREAD + 1e-9:
        return None
    return (a + b) / 2


def market_name(stat):
    """A stat's market as the CLV tab and the Discord alert list name it, e.g. "In-game points"."""
    return f"In-game {STAT_NAMES.get(stat, stat)}"


def devig(over_am, under_am):
    """No-vig Over probability from a two-way price, or None."""
    try:
        po, pu = 1 / dec(over_am), 1 / dec(under_am)
        return po / (po + pu)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def candidates(book, kal):
    """book: {(stat, player key, line): {"name": str, "q": {book: {"Over": (american, age), "Under": (...)}}}};
    kal: {(stat, player key, strike): {"ticker", "bid", "ask"}}. Every qualifying quote, best edge first within
    one player, stat and side, as dicts. The caller keeps the first per (player key, stat, side)."""
    out = []
    for (stat, pk, line), v in book.items():
        k = kal.get((stat, pk, line))
        fo = fair_over(k)
        if fo is None:
            continue
        for side, fv in (("Over", fo), ("Under", 1 - fo)):
            if not (FAIR_LO - 1e-9 <= fv <= FAIR_HI + 1e-9):
                continue
            for i, b in enumerate(BOOKS):
                q = (v["q"].get(b) or {}).get(side)
                if not q or q[0] is None or q[1] is None or q[1] > MAX_AGE:
                    continue
                d = dec(q[0]); e = fv * d - 1
                if e < EDGE - 1e-12 or d > MAX_DEC:
                    continue
                fairs = []
                for ob, oq in v["q"].items():
                    if ob == b or "Over" not in oq or "Under" not in oq:
                        continue
                    if oq["Over"][1] is None or oq["Over"][1] > MAX_AGE:
                        continue
                    p = devig(oq["Over"][0], oq["Under"][0])
                    if p is not None:
                        fairs.append(p if side == "Over" else 1 - p)
                out.append({"stat": stat, "pk": pk, "player": v["name"], "side": side, "line": line, "book": b,
                            "american": q[0], "decimal": d, "age": q[1], "fair": fv, "edge": e, "rank": i,
                            "ticker": k["ticker"], "bid": k["bid"], "ask": k["ask"], "others_n": len(fairs),
                            "others_fair": sum(fairs) / len(fairs) if fairs else None,
                            "link": v.get("links", {}).get((b, side), "")})
    out.sort(key=lambda c: (c["pk"], c["stat"], c["side"], -round(c["edge"], 9), c["rank"], c["line"]))
    return out


def parse_book(e, now):
    """One Odds API event answer as {(stat, player key, line): {"name", "q": {book: {side: (american, age)}}, "links":
    {(book, side): bet slip link, else the book's page for the game}}}. What won't read is left out (self-audit
    2026-12-24): one broken entry used to end the poll for every game, each minute it stayed in the feed."""
    out, S = {}, A._stale()
    for b in S.dicts(e.get("bookmakers") if isinstance(e, dict) else None):
        bk = b.get("key")
        if bk not in BOOKS and bk not in OTHERS:
            continue
        for m in S.dicts(b.get("markets")):
            if not S.plain(m.get("key")) or m["key"] not in STATS:
                continue
            stat = STATS[m["key"]][1]
            age = F.quote_age(m, b, now, log)
            for o in S.dicts(m.get("outcomes")):
                side, name, line, px = o.get("name"), o.get("description"), _num(o.get("point")), F.american(o.get("price"))
                if side not in ("Over", "Under") or not name or not S.plain(name) or line is None or px is None \
                        or not abs(line) <= S.MAX_POINT:  # also drops nan and inf
                    continue
                v = out.setdefault((stat, norm(name), line), {"name": name, "q": {}, "links": {}})
                v["q"].setdefault(bk, {})[side] = (px, age)
                v["links"][(bk, side)] = o.get("link") or m.get("link") or b.get("link") or ""
    return out


def live_check(cands, book):
    """(kept, dropped) of candidates(): kept are the ones that still clear the whole rule on Kalshi's order book as it
    stands now, with its prices, biggest edge first; dropped are the rest, with that price under "live" (None when the
    book can't be read: not logged now, looked at again at the next poll). It only takes plays away."""
    ident = lambda c: (c["stat"], c["pk"], c["line"], c["side"], c["book"])
    live = {}
    for c in cands:
        k = ident(c)[:3]
        if k not in live:
            q = live_quote(c["ticker"])
            live[k] = q and dict(q, ticker=c["ticker"])
    asked = {ident(c) for c in cands}
    kept = [c for c in candidates({k: book[k] for k in live}, live) if ident(c) in asked]
    left = {ident(c) for c in kept}
    return kept, [dict(c, live=live[ident(c)[:3]]) for c in cands if ident(c) not in left]


# ---------------------------------------------------------------- state / csv
def second_csv():
    """The second log's file (docstring, SECOND LOG), with the same columns."""
    return os.path.join(TRACK, "nba_live_props_second.csv")


def load_rows(path=None):
    path = path or CSV
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def save_rows(rows, path=None):
    path = path or CSV
    os.makedirs(TRACK, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, COLS); w.writeheader(); w.writerows(rows)
    os.replace(tmp, path)


def save_both(rows, second):
    save_rows(rows)
    if second:
        save_rows(second, second_csv())


def save_skips(now, game, dropped):
    """Keep what the live check dropped, first time per game, player, stat and side, so the check itself can be graded
    later, winners included. A failure here never stops the log."""
    try:
        seen = {(r["game"], norm(r["player"]), r["stat"], r["side"]) for r in load_skips()}
        new = []
        for c in dropped:
            key = (game, c["pk"], c["stat"], c["side"])
            if key in seen or not c["live"]:
                continue
            seen.add(key)
            new.append({"at": iso(now), "game": game, "player": c["player"], "stat": c["stat"], "side": c["side"],
                        "line": c["line"], "market": c["ticker"], "book": c["book"], "american": int(c["american"]),
                        "listed_fair": round(c["fair"], 4), "listed_edge": round(c["edge"], 4),
                        "live_bid": c["live"]["bid"], "live_ask": c["live"]["ask"]})
        if new:
            os.makedirs(TRACK, exist_ok=True)
            first = not os.path.exists(SKIPS)
            with open(SKIPS, "a", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, SKIP_COLS)
                if first:
                    w.writeheader()
                w.writerows(new)
    except Exception as e:
        log(f"skips not saved: {type(e).__name__}: {e}")


def load_skips():
    if not os.path.exists(SKIPS):
        return []
    with open(SKIPS, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def load_state():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except Exception:
        return {"credits": None, "last_poll": 0, "polls": 0, "stopped": "", "month": "", "used_month": 0,
                "used_total": 0, "settle_try": {}}


def save_state(s):
    os.makedirs(TRACK, exist_ok=True)
    tmp = STATE + ".tmp"
    json.dump(s, open(tmp, "w", encoding="utf-8")); os.replace(tmp, STATE)


def archive(now, game, tip, book, kal):
    """Every quote seen at this poll, one compact line, in a gzip file per US Eastern day."""
    rows = []
    for (stat, pk, line), v in sorted(book.items()):
        if not any(b in v["q"] for b in BOOKS):
            continue
        k = kal.get((stat, pk, line)) or {}
        rows.append([stat, v["name"], line, k.get("bid"), k.get("ask"),
                     {b: [(q.get("Over") or (None,))[0], (q.get("Under") or (None,))[0],
                          (q.get("Over") or q.get("Under"))[1]] for b, q in v["q"].items()}])
    os.makedirs(POLLS, exist_ok=True)
    with gzip.open(os.path.join(POLLS, f"{et_date(tip):%Y-%m-%d}.jsonl.gz"), "at", encoding="utf-8") as f:
        f.write(json.dumps({"t": int(now), "g": game, "tip": int(tip), "rows": rows}, separators=(",", ":")) + "\n")


# ---------------------------------------------------------------- Kalshi
def _quote(m):
    def f(k):
        v = _num(m.get(k))
        return v if v is not None and v > 0 else None
    return {"ticker": m.get("ticker"), "bid": f("yes_bid_dollars"), "ask": f("yes_ask_dollars"),
            "status": m.get("status"), "result": m.get("result") or ""}


def kalshi_props():
    """Every open Kalshi NBA prop market: {game: {(stat, player key, strike): quote}}. Four listings, asked side by side.
    None when Kalshi answered none of them."""
    def listing(of):
        series, stat = of
        got, up, cur = [], False, ""
        for _ in range(5):
            d = http(f"{KALSHI}/markets?series_ticker={series}&status=open&limit=1000" + (f"&cursor={cur}" if cur else ""))
            mk = F.listed(d)
            up = up or mk is not None
            for m in mk or []:
                strike = _num(m.get("floor_strike"))
                name = str(m.get("yes_sub_title") or m.get("title") or "").rsplit(":", 1)[0]
                parts = str(m.get("event_ticker") or "").split("-")
                if strike is None or not name or len(parts) < 2 or m.get("strike_type", "greater") != "greater":
                    continue
                got.append((parts[1], (stat, norm(name), strike), _quote(m)))
            cur = d.get("cursor") if isinstance(d, dict) else ""
            if not cur:
                break
        return up, got

    out, up = {}, False
    with ThreadPoolExecutor(4) as ex:
        for answered, got in ex.map(listing, STATS.values()):
            up = up or answered
            for game, key, quote in got:
                out.setdefault(game, {})[key] = quote
    return out if up else None


def kalshi_market(ticker):
    d = http(f"{KALSHI}/markets/{ticker}")
    m = d.get("market") if isinstance(d, dict) else None
    return _quote(m) if m and isinstance(m, dict) else None


def live_quote(ticker):
    """{"bid", "ask"} of a Kalshi market from its order book as it stands now (either is None on an empty side), or None
    when the book can't be read. The listing kalshi_props() reads comes from a cache up to 15 seconds old: on
    2026-12-23 it still had Caleb Martin 15+ points at 54c, 12 seconds after that had traded at 99c."""
    d = http(f"{KALSHI}/markets/{ticker}/orderbook")
    ob = d.get("orderbook_fp") if isinstance(d, dict) else None
    if not isinstance(ob, dict):
        return None
    try:
        yes, no = ([float(x[0]) for x in ob.get(k) or [] if float(x[1]) > 0] for k in ("yes_dollars", "no_dollars"))
    except (TypeError, ValueError, IndexError, KeyError, OverflowError):
        return None
    if not all(0 < x < 1 for x in yes + no):  # also nan
        return None
    return {"bid": max(yes) if yes else None, "ask": round(1 - max(no), 4) if no else None}


def kalshi_event(event):
    """{market ticker: quote} for one Kalshi event, finished markets included (used to settle)."""
    mk = F.listed(http(f"{KALSHI}/markets?event_ticker={event}&limit=1000"))
    return None if mk is None else {m["ticker"]: _quote(m) for m in mk}


def later_fair(q):
    """Over fair from a quote that may have finished: 1 / 0 once Kalshi has a result, else the usual mid."""
    if not q:
        return None
    if q["result"] in ("yes", "no"):
        return 1.0 if q["result"] == "yes" else 0.0
    return fair_over(q) if q.get("status") in ("active", "open") else None


def settle(rows, st, now):
    """Settle on the Kalshi result: one listing per Kalshi event, retried every 10 min until it is final."""
    changed, todo = False, {}
    for r in rows:
        if r["result"] == "" and r["market"] and now > ts(r["tip"]) + 2 * 3600:
            todo.setdefault("-".join(r["market"].split("-")[:2]), []).append(r)
    tried = st.setdefault("settle_try", {})
    for ev, rs in todo.items():
        if now - tried.get(ev, 0) < SLOW:
            continue
        tried[ev] = now
        mk = kalshi_event(ev)
        for r in rs:
            q = (mk or {}).get(r["market"])
            if not q:
                continue
            if q["result"] in ("yes", "no"):
                won = (q["result"] == "yes") == (r["side"] == "Over")
                r["result"] = "won" if won else "lost"
                r["pl"] = round(float(r["decimal"]) - 1 if won else -1.0, 4)
                changed = True
            elif q["status"] in ("finalized", "settled"):
                r["result"], r["pl"] = "void", 0.0
                changed = True
    for ev in [e for e in tried if e not in todo]:
        del tried[ev]
    return changed


# ---------------------------------------------------------------- one poll
def _credits(st, hdr, now):
    hdr = {k.lower(): v for k, v in (hdr or {}).items()}
    rem, last = _num(hdr.get("x-requests-remaining")), _num(hdr.get("x-requests-last"))
    if rem is not None:
        st["credits"] = rem
    month = f"{et_date(now):%Y-%m}"
    if st.get("month") != month:
        st["month"], st["used_month"] = month, 0
    if last:
        st["used_month"] = st.get("used_month", 0) + last
        st["used_total"] = st.get("used_total", 0) + last
    if st.get("credits") is not None and st["credits"] < MIN_CREDITS and not st.get("stopped"):
        st["stopped"] = f"credit guard: {st['credits']:.0f} left"; log(st["stopped"])


MEM = {}   # kept between scans, never saved: a restart scans every live game at once and starts over


def fd_update(book, now):
    """When the feed last read FanDuel's prices in this answer (its newest last_update), or None without one."""
    ages = [q[1] for v in book.values() for q in v["q"].get("fanduel", {}).values() if q[1] is not None]
    return now - min(ages) if ages else None


def next_scan(fd, now):
    """When to scan a game again, from its last FanDuel update: the next of FD_SCANS, every FAST seconds when there is
    none or the next update is long overdue (docstring, SCAN SPEED)."""
    return next((fd + s for s in FD_SCANS if fd + s >= now + SCAN_GAP), now + FAST) if fd is not None else now + FAST


def reread(r, age, now):
    """True when a quote this old at `now` was read by the feed after the one bet r was logged at."""
    return age is not None and (r["quote_age_s"] == "" or now - age > ts(r["logged_at"]) - float(r["quote_age_s"]) + 3)


def bet_row(c, game, tip, now):
    """A candidate as a new row of the log."""
    return {"logged_at": iso(now), "game": game, "tip": iso(tip), "min_in": round((now - tip) / 60),
            "player": c["player"], "stat": c["stat"], "side": c["side"], "line": c["line"],
            "market": c["ticker"], "book": c["book"], "american": int(c["american"]),
            "decimal": round(c["decimal"], 4), "kalshi_fair": round(c["fair"], 4),
            "edge": round(c["edge"], 4), "quote_age_s": c["age"], "kalshi_bid": c["bid"],
            "kalshi_ask": c["ask"], "others_n": c["others_n"],
            "others_fair": "" if c["others_fair"] is None else round(c["others_fair"], 4),
            "next_poll_at": "", "next_american": "", "next_age_s": "", "still_offered": "",
            "kalshi_fair_5m": "", "edge_5m": "", "result": "", "pl": ""}


def to_alert(row, c):
    """The row with what the Discord alert shows on top."""
    return dict(row, pick=f"{c['player']} {c['side']} {c['line']:g} {STAT_NAMES[c['stat']]}",
                matchup=f"{row['game'][7:10]} @ {row['game'][10:13]}", market_name=market_name(c["stat"]), bar=EDGE,
                link=c["link"])


def play_key(r):
    return r["game"], norm(r["player"]), r["stat"], r["side"]


def second_plays(rows, second, book, kg, game):
    """candidates() for the second log (docstring, SECOND LOG): bets the log holds at a book whose alerts are off, at a
    book whose alerts are on, that aren't in the second log yet. One per player, stat and side, live-checked like any play."""
    hidden = {play_key(r) for r in rows if r["game"] == game and r["book"] in A.BOOKS_OFF} - {play_key(r) for r in second}
    found = [c for c in candidates(book, kg) if (game, c["pk"], c["stat"], c["side"]) in hidden
             and not A.alerts_off(TRACKER, market_name(c["stat"]), c["side"], c["book"])] if hidden else []
    first = {}
    for c in live_check(found, book)[0] if found else []:
        first.setdefault((c["pk"], c["stat"], c["side"]), c)
    return list(first.values())


def poll(now=None):
    """The events list (free) + Kalshi prop quotes + one Odds API call per live game whose next scan is due. Returns
    seconds to the next poll. now: the time to use, for the tests."""
    clock = time.time if now is None else lambda at=now: at
    st = load_state()
    if st.get("stopped") and not F.resumed(st, http, log):  # credit guard hit: no paid Odds API calls, open bets still
                                                            # settle (Kalshi, free)
        rows, second = load_rows(), load_rows(second_csv())
        if settle(rows + second, st, clock()):
            save_both(rows, second)
        save_state(st)
        return SLOW
    k = odds_key()
    if not k:
        log("no ODDS_API_KEY"); return SLOW
    ask = not MEM.get("events") or clock() - MEM["events_asked"] >= EVENTS_EVERY
    evs, hdr = http(f"{EVENTS}?{urllib.parse.urlencode({'apiKey': k})}", want_headers=True) if ask else (None, {})
    now = clock()
    st.setdefault("last_ok", st.get("last_poll") or 0)  # a state file from before last_ok: its last poll came through
    st["polls"] = st.get("polls", 0) + 1; st["last_poll"] = now
    _credits(st, hdr, now)
    save_state(st)
    if ask:
        evs = A._stale().usable(evs, "basketball_nba/events")  # without the games that won't read
        MEM["events_asked"] = now
        if evs is not None:
            MEM["events"], MEM["events_at"] = evs, now
        elif now - MEM.get("events_at", 0) > SLOW:  # a miss or two: the games on are still the games on
            MEM["events"] = None
    evs = MEM.get("events")
    if evs is None:
        return FAST
    rows, second = load_rows(), load_rows(second_csv())
    have = {play_key(r) for r in rows}
    changed, next_tip, live = False, None, []
    for e in evs:
        tip = ts(e["commence_time"])
        if now < tip + LIVE_AFTER:
            next_tip = tip if next_tip is None else min(next_tip, tip)
        elif now <= tip + 5 * 3600:
            home, away = CODE.get(nick(e["home_team"])), CODE.get(nick(e["away_team"]))
            if home and away:
                live.append((e["id"], game_key(away, home, tip), tip))
    # plan: {event id: time of its next scan}; got: {event id: did its last paid pull answer}
    plan, got = MEM.setdefault("plan", {}), MEM.setdefault("got", {})
    look = now - MEM.get("looked", 0) >= FAST - 1  # open bets: no need at every scan of every game
    waiting = [r for r in rows + second if look and r["kalshi_fair_5m"] == "" and now >= ts(r["logged_at"]) + 300]
    due = [x for x in live if plan.get(x[0], 0) <= now + 1]
    if (due or waiting) and now - MEM.get("kalshi_at", 0) >= KALSHI_EVERY:
        MEM["kalshi"], MEM["kalshi_at"] = kalshi_props(), clock()
    kal = MEM.get("kalshi") if live or waiting else {}
    missed, kal = kal is None, kal or {}
    on = [x for x in live if kal.get(x[1])]  # Kalshi has closed every prop market of the others: over (or never listed)
    if not missed:
        for of in (plan, got):
            for eid in set(of) - {x[0] for x in on}:
                del of[eid]

    def pull(x):
        q = urllib.parse.urlencode({"apiKey": k, "regions": "us", "markets": ",".join(STATS), "oddsFormat": "american",
                                    "bookmakers": ",".join(BOOKS + OTHERS), "includeLinks": "true"})
        return *http(f"{EVENTS}/{x[0]}/odds?{q}", want_headers=True), clock()

    due = [] if st.get("stopped") else [x for x in on if x in due]
    with ThreadPoolExecutor(4) as ex:
        answers = list(ex.map(pull, due))
    for (eid, _, _), (d, hdr, now) in zip(due, answers):
        _credits(st, hdr, now)
        plan[eid], got[eid] = now + FAST, d is not None
    if due:
        save_state(st)  # credits spent are counted even if something below fails
    for (eid, game, tip), (d, _, now) in zip(due, answers):
        if d is None:
            continue
        kg, book = kal[game], parse_book(d, now)
        plan[eid] = next_scan(fd_update(book, now), now)
        try:
            archive(now, game, tip, book, kg)
        except Exception as e:
            log(f"archive error: {type(e).__name__}: {e}")
        # the next poll after a bet: is the same book still offering the line at the same price or better?
        for r in rows + second:
            if r["game"] != game or r["next_poll_at"] != "" or now < ts(r["logged_at"]) + CHECK_AFTER:
                continue
            v = book.get((r["stat"], norm(r["player"]), float(r["line"])))
            nq = ((v or {}).get("q", {}).get(r["book"]) or {}).get(r["side"])
            if nq and now < ts(r["logged_at"]) + CHECK_BY and not reread(r, nq[1], now):
                continue
            r["next_poll_at"] = iso(now)
            r["next_american"] = "" if not nq else int(nq[0])
            r["next_age_s"] = "" if not nq or nq[1] is None else nq[1]
            r["still_offered"] = "1" if F.next_check(r) == "up" else "0"
            changed = True
        import nba_live_unders  # the Unders test, a log of its own; here because it imports this file
        nba_live_unders.check(rows, game, book, now)
        # the rule
        new = []
        found = [c for c in candidates(book, kg) if (game, c["pk"], c["stat"], c["side"]) not in have]
        found, dropped = live_check(found, book) if found else ([], [])
        if dropped:
            save_skips(now, game, dropped)
        for c in found:
            key = (game, c["pk"], c["stat"], c["side"])
            if key in have:
                continue
            have.add(key)
            rows.append(bet_row(c, game, tip, now))
            changed = True
            new.append(to_alert(rows[-1], c))
            log(f"BET {game} {c['player']} {c['side']} {c['line']} {c['stat']} {c['book']} {int(c['american'])} "
                f"fair {c['fair']:.3f} edge {c['edge']:+.1%}")
        if new:   # saved first, so a play is never sent twice; sent now, before the next game is checked
            save_rows(rows)
            up = A.still_up(rows)
            A.alert(TRACKER, [dict(p, up_pct=up) for p in new], log)
        # the second log, last: nothing in it can hold up or stop a play of the log itself
        try:
            new = []
            for c in second_plays(rows, second, book, kg, game):
                second.append(bet_row(c, game, tip, now))
                new.append(to_alert(second[-1], c))
                log(f"SECOND {game} {c['player']} {c['side']} {c['line']} {c['stat']} {c['book']} {int(c['american'])} "
                    f"fair {c['fair']:.3f} edge {c['edge']:+.1%}")
            if new:
                save_rows(second, second_csv())
                up = A.still_up(rows)
                A.alert(TRACKER, [dict(p, up_pct=up) for p in new], log)
        except Exception as e:
            log(f"second log error: {type(e).__name__}: {e}")
    now = clock()
    # Kalshi's fair 5 min after each bet (kept trying for 10 min, then left as no quote)
    flat = {q["ticker"]: q for g in kal.values() for q in g.values()}
    for r in waiting:
        q = flat.get(r["market"]) or kalshi_market(r["market"])
        fo = later_fair(q)
        if fo is not None:
            f5 = fo if r["side"] == "Over" else 1 - fo
            r["kalshi_fair_5m"] = round(f5, 4); r["edge_5m"] = round(f5 * float(r["decimal"]) - 1, 4)
            changed = True
        elif now >= ts(r["logged_at"]) + 600:
            r["kalshi_fair_5m"] = "-"; changed = True
    if look:
        changed = settle(rows + second, st, now) or changed
        MEM["looked"] = now
    if changed:
        save_both(rows, second)
    if not missed and (len(got) < 2 or any(got.values())):  # one game's 404 is nothing, all of them failing is
        st["last_ok"] = now  # a whole poll came through: the page and deploy/health.py go by it (self-audit 2026-12-24)
    save_state(st)
    if on and not missed:
        return max(0, min(plan.get(x[0], now) for x in on) - now)
    if missed and live:  # Kalshi not answering is no sign the games are over: it used to cost 10 minutes. No credits:
        return FAST      # without Kalshi nothing is pulled
    if next_tip is not None:
        return max(FAST, min(SLOW, next_tip + LIVE_AFTER - now))
    return SLOW


def loop():
    while True:
        try:
            wait = poll()
        except Exception:
            log("poll error: " + traceback.format_exc().strip().splitlines()[-1]); wait = FAST
        time.sleep(max(1, wait))


def start():
    os.makedirs(TRACK, exist_ok=True)
    log("start")
    rows = load_rows(); n = F.fix_flags(rows)
    if n:
        save_rows(rows); log(f"still_offered put right on {n} bets (rounded price)")
    threading.Thread(target=loop, daemon=True, name="nba_live_props").start()


# ---------------------------------------------------------------- dashboard
def _cut(rows):
    s = [r for r in rows if r["result"] in ("won", "lost")]
    pl = sum(_num(r["pl"]) or 0 for r in s)
    e5 = [_num(r["edge_5m"]) for r in rows if _num(r["edge_5m"]) is not None and r["result"] != "void"]
    so = [r for r in rows if r["still_offered"] in ("0", "1")]
    return {"bets": len(rows), "settled": len(s), "w": sum(r["result"] == "won" for r in s), "units": round(pl, 2),
            "roi": round(100 * pl / len(s), 1) if s else None,
            "med_edge": round(100 * statistics.median(_num(r["edge"]) or 0 for r in rows), 1) if rows else None,
            "avg_edge_5m": round(100 * sum(e5) / len(e5), 1) if e5 else None,
            "still_offered_pct": round(100 * sum(r["still_offered"] == "1" for r in so) / len(so)) if so else None}


def roi_se(rows):
    """(ROI, its standard error), both in %, or (None, None) with under two settled games. Bets on one game move
    together, so the standard error counts each game once (clustered by game)."""
    s = [(r["game"], 100 * (_num(r["pl"]) or 0)) for r in rows if r["result"] in ("won", "lost")]
    by, m = {}, sum(x for _, x in s) / len(s) if s else 0
    for g, x in s:
        by[g] = by.get(g, 0) + x - m
    if len(by) < 2:
        return None, None
    return m, (sum(v * v for v in by.values()) * len(by) / (len(by) - 1)) ** 0.5 / len(s)


def roi_band(rows):
    """95% band of the ROI in %, as (low, high), or (None, None) with under two settled games."""
    m, se = roi_se(rows)
    return (None, None) if se is None else (round(m - 1.96 * se, 1), round(m + 1.96 * se, 1))


def record(rows):
    """Everything the page shows of one set of bets. The list holds the newest 300; every figure counts them all."""
    lo, hi = roi_band(rows)
    return dict(_cut(rows), roi_lo=lo, roi_hi=hi, open=sum(r["result"] == "" for r in rows),
                void=sum(r["result"] == "void" for r in rows),
                by_book={b: _cut([r for r in rows if r["book"] == b]) for b in BOOKS},
                by_stat={s: _cut([r for r in rows if r["stat"] == s]) for s in SERIES},
                by_side={s: _cut([r for r in rows if r["side"] == s]) for s in ("Over", "Under")},
                by_speed={k: _cut([r for r in rows if (r["logged_at"] >= SPEED_SINCE) == new])
                          for k, new in (("minute", False), ("20s", True))},
                today=F.today(rows), curve=F.curve(rows),
                rows=[dict(r, day=F.day_of(r)) for r in rows[::-1][:300]])


def view():
    rows = load_rows(); st = load_state()
    v = record(rows)
    v["still"] = record([r for r in rows if r["still_offered"] == "1"])   # the second record (docstring)
    v["second"] = _cut(load_rows(second_csv()))   # the second log: in no other figure here
    found = [F.next_check(r) for r in rows]
    v["next_check"] = {k: found.count(k) for k in ("up", "worse", "gone", "old")}
    v.update({"running": time.time() - (st.get("last_ok", st.get("last_poll")) or 0) < 1200 and not st.get("stopped"),
              "stopped": st.get("stopped", ""), "credits": st.get("credits"), "polls": st.get("polls", 0),
              "used_month": st.get("used_month", 0), "used_total": st.get("used_total", 0),
              "skipped": len(load_skips()),
              "checkpoint": CHECKPOINT, "bar": BAR,
              "passing": {"settled": v["settled"] >= BAR["settled"],
                          "roi": v["roi"] is not None and v["roi"] > BAR["roi"],
                          "edge_5m": v["avg_edge_5m"] is not None and v["avg_edge_5m"] >= BAR["edge_5m"],
                          "still_offered": v["still_offered_pct"] is not None and v["still_offered_pct"] >= BAR["still_offered"]}})
    try:
        import nba_live_unders
        v["unders"] = nba_live_unders.view()
    except Exception as e:  # its own box says so, the rest of the tab still shows
        v["unders"] = {"error": f"{type(e).__name__}: {e}"}
    return v


if __name__ == "__main__":
    if "--poll" in sys.argv:
        print("next poll in", poll()); print(json.dumps(view())[:3000])
    else:
        start()
        while True:
            time.sleep(3600)
