"""Tennis retirement logger, READ-ONLY (Thomas, 2026-12-20). It measures one thing: when a tennis match ends
without warning (almost always a retirement), how long do the old prices stay on offer at Kalshi and at
Polymarket US, and would a free score feed have told us in time? It places no orders and makes no signed or write
requests: everything in this file is a public GET. Runs as three threads inside the dashboard (start()); view()
feeds /api/tennis_retire ("Prediction markets / Tennis retirements"). The one login anywhere near it is optional
and lives in pmus_stream.py: if Thomas saves a Polymarket US key from the tab, that module signs in to Polymarket's
market-data stream (and nothing else) and hands the live order books to on_stream() here.

WHY (doc "How Polymarket trader HVAB makes money", 2026-12-20): the account made $523,000 on 98 retirements by
buying the player who advances within seconds, while the order book still showed the old price. Polymarket US and
Kalshi list the same matches and already reprice within seconds. Neither exchange's history can say whether
Linesmith could know about a retirement early enough; a live log can.

WHAT IT WATCHES
- Matches: Kalshi's open tennis match events (ATP, WTA, Challenger, ITF; SERIES), each tied to Kalshi's own
  milestone for the match. The Polymarket US market for the same two players is attached by name (pair()).
- Score feed: Kalshi's public live data for those milestones (GET /live_data/batch), every second while a match
  is in play. It carries the set score, a stoppage flag and, at the end, match_status "retired" and the winner.
- Kalshi order books: GET /markets/orderbooks for both markets of every match in play, every second, full depth.
- Polymarket US prices: the league event lists (GET /v2/leagues/{league}/events), every 2 seconds while one of
  its matches is in play. Those lists are served live and carry each market's best bid and ask and Polymarket's
  own score state. Polymarket US serves its order book endpoint from a 30-second cache and streams the live book
  only to an API key, so without a key depth there is a snapshot every 15 seconds that can be up to 30 seconds old:
  prices on Polymarket US are measured to about 2 seconds, sizes are not. With a key saved (pmus_stream.py) the
  live book arrives as it changes, is kept once a second, and the row gains p_gain_*: what was still on offer there
  0, 1, 2 and 5 seconds after the score feed spoke, and 0, 1 and 2 seconds after Kalshi's price moved (p_gain_k*).

WHAT IT RECORDS, once per finished match (tracking/tennis_retire.csv):
- how it ended (retired / finished / walkover) and who won, from the score feed.
- pre: what the winner cost on Kalshi before it happened (median best offer 4 minutes to 90 seconds before the
  old prices went). A "surprise" ending is one where that was under PRE (90c); a retirement usually is.
- Three clocks, each in seconds after the first of them (t0): when Kalshi's price started its last run (k_move),
  when Polymarket US's did (p_move), and when the score feed said the match was over (feed). Plus when the old
  prices were gone for good on each exchange (k_clear, p_clear: no offer under DONE, 95c, from then on).
- Kalshi, from the full book: the offers under OLD (93c) for the winner just before the move (k_pool_*), and
  what was still on offer 0, 1, 2 and 5 seconds after the score feed spoke (k_gain_*: dollars a buyer of every
  displayed share would have made after Kalshi's taker fee, an upper bound because others race for the same
  shares). From Kalshi's public trade tape: what takers really paid for the winner under 93c in the run
  (k_taken_*), and how much of that came after the score feed had already said so (k_taken_after_feed).
- Polymarket US: seconds its old price outlived the score feed (p_feed_left) and Kalshi's move (p_kmove_left),
  the offers under 93c in the last book snapshot before its move (p_pool_*, with the snapshot's age) and the
  shares traded between the snapshots either side of it.
- For a surprise ending or a retirement the snapshots around it are kept for re-analysis
  (tracking/tennis_retire_windows/<day>/<event>.json.gz, 60 days).

ACCURACY: Kalshi's books are read live once a second and its score feed is cached for a second on Kalshi's side,
so the Kalshi clocks are good to about 2 seconds. The write-up waits 2 minutes after the end so the snapshots
after it are in. A match that was already over when the logger first saw it (a restart) is skipped.

HOW TO READ IT: a positive k_gain_2 on most retirements would mean a bot on this free feed, two seconds slow,
still had old prices to buy. Zeros mean the feed is too late and only a faster (paid) signal could work.
Nothing here is a bet, a paper bet or an alert. Kill switch: the file tracking/tennis_retire_OFF or
TENNIS_RETIRE_OFF=1 stops the polling."""
import array, csv, gzip, json, os, re, statistics, sys, threading, time, traceback, unicodedata
import urllib.error, urllib.parse, urllib.request
from collections import deque
from datetime import datetime, timezone

import pmus_stream

HERE = os.path.dirname(os.path.abspath(__file__))
TRACK = os.path.join(HERE, "tracking")
CSV = os.path.join(TRACK, "tennis_retire.csv")
WINDOWS = os.path.join(TRACK, "tennis_retire_windows")
STATE_FILE = os.path.join(TRACK, "tennis_retire_state.json")
LOG = os.path.join(TRACK, "tennis_retire.log")
KILL = os.path.join(TRACK, "tennis_retire_OFF")
KALSHI = "https://api.elections.kalshi.com/trade-api/v2"
PMUS = "https://gateway.polymarket.us"
UA = "Mozilla/5.0 (paper research; read-only)"  # nothing that names the project goes to outside sites
SERIES = {"KXATPMATCH": "ATP", "KXWTAMATCH": "WTA", "KXATPCHALLENGERMATCH": "ATP Challenger",
          "KXWTACHALLENGERMATCH": "WTA Challenger", "KXITFMATCH": "ITF Men", "KXITFWMATCH": "ITF Women"}
PM_LEAGUES = ("atp", "wta", "itfme", "itfwo")   # Polymarket US files Challengers under atp / wta

OLD, DONE, PRE, MOVE = 0.93, 0.95, 0.90, 0.10   # old-price cut-off, repriced, surprise if under, start of the run
KFEE, PFEE = 0.07, 0.0695                       # taker fee = coefficient x price x (1 - price) a share
LAT = (0, 1, 2, 5)                              # seconds after the score feed at which the Kalshi book is valued
K_EVERY, K_IDLE, DISCOVER = 1.0, 5.0, 60.0      # Kalshi loop while a match is in play / otherwise; match list
LIST_GAP = 1.0                                  # seconds between the match-list calls (50 rate-limit tokens each)
FEED_WARM, FEED_COLD, WARM = 10.0, 60.0, 900.0  # score feed for a match about to start / not yet; "about" = 15 min
PM_TOP, PM_IDLE, PM_BOOK = 2.0, 120.0, 15.0     # Polymarket US league list in play / otherwise; book snapshot
RING, AFTER, AFTER_MAX = 600.0, 120.0, 600.0    # seconds of snapshots kept; wait after the end; at most
WIN_PRE, WIN_AFTER, KEEP_DAYS = 180.0, 180.0, 60
MAX_LIVE_H, START_DIFF = 8.0, 36 * 3600.0
FEED_ENDED = {"ended", "closed", "complete", "completed", "finished", "cancelled", "abandoned"}
MS_ENDED = {"retired", "ended", "walkover", "defaulted", "disqualified", "abandoned", "cancelled"}
COLS = ["ended_at", "key", "match", "tour", "tournament", "round", "how", "surprise", "winner", "loser", "score",
        "pre", "t0", "first", "k_move", "k_clear", "k_done", "feed", "stop_lead", "p_move", "p_clear", "pm_feed",
        "k_pool_sh", "k_pool_usd", "k_pool_gain", "k_feed_left", "k_usd_0", "k_gain_0", "k_gain_1", "k_gain_2",
        "k_gain_5", "k_taken_sh", "k_taken_usd", "k_taken_gain", "k_taken_after_feed", "k_vol",
        "pm_slug", "p_pre", "p_res", "p_feed_left", "p_kmove_left", "p_pool_sh", "p_pool_usd", "p_pool_gain",
        "p_pool_age", "p_src", "p_gain_0", "p_gain_1", "p_gain_2", "p_gain_5", "p_gain_k0", "p_gain_k1", "p_gain_k2",
        "p_traded_sh", "p_traded_usd", "note", "window"]

M, DONE_KEYS, PM = {}, {}, {}        # matches being watched; finished ones (key -> when); Polymarket US markets
PMT, HOLD, ROWS = {}, {}, {}          # league -> last poll; host -> no calls until; the rows file as last read
SLUGS = {}                            # Polymarket US market -> the match it belongs to
STATE = {"started": None, "last_k": None, "last_pm": None, "last_disc": None, "tracked": 0, "live": 0,
         "pm_matched": 0, "pm_listed": 0, "errors": {}, "off": False, "k_ms": None, "pm_ms": None, "k_tokens": None,
         "pm_check": {"n": 0, "ok": 0}, "logged": 0}
LOCK, WLOCK = threading.RLock(), threading.Lock()
ASYNC = True     # write-ups run in their own short thread (the tests run them in line)
clock = time.time


def log(s):
    os.makedirs(TRACK, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {s}\n")


def ts(s):
    try:
        return datetime.fromisoformat((s or "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def iso(u):
    return datetime.fromtimestamp(u, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def num(v, d=None):
    try:
        return float(v) if v not in ("", None) else d
    except (TypeError, ValueError):
        return d


def off():
    return os.environ.get("TENNIS_RETIRE_OFF") == "1" or os.path.exists(KILL)


# ---------------------------------------------------------------- public data (read-only GETs, no retries)
def _err(host, what):
    e = STATE["errors"].setdefault(host, {"n": 0, "last": "", "at": ""})
    e["n"] += 1
    e["last"], e["at"] = what, iso(time.time())
    if e["n"] in (1, 10, 100) or e["n"] % 1000 == 0:
        log(f"{host}: {what} (error {e['n']})")


def http(url, timeout=8):
    """One GET: (JSON or None, response headers in lower case, seconds it took). The loops call again a moment
    later, so nothing is retried here; a server error rests that site for 3 seconds and a 429 for 2 seconds at
    Kalshi (its limit is a bucket of 600 tokens that refills at 200 a second, shared by everything on the server:
    a book call costs 10, a match list or a page of trades 50) and for 30 seconds anywhere else."""
    host = url.split("/")[2]
    if HOLD.get(host, 0) > time.time():
        return None, {}, 0.0
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json", "Accept-Encoding": "gzip",
                                                   "User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
                raw = gzip.decompress(raw)
            return json.loads(raw), {k.lower(): v for k, v in r.headers.items()}, time.time() - t0
    except urllib.error.HTTPError as e:
        if e.code == 429 or e.code >= 500:
            HOLD[host] = time.time() + (3 if e.code != 429 else 2 if host in KALSHI else 30)
        _err(host, f"HTTP {e.code}")
    except Exception as e:
        _err(host, type(e).__name__)
    return None, {}, time.time() - t0


# ---------------------------------------------------------------- names
def norm(name):
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z ]", " ", s).split())


def same_player(a, b):
    x, y = norm(a).split(), norm(b).split()
    if not x or not y:
        return False
    if set(x) <= set(y) or set(y) <= set(x):   # same words, or "Roca Batalla" against "Oriol Roca Batalla"
        return True
    return x[-1] == y[-1] and x[0][0] == y[0][0]   # same surname and first initial


def pair(k_names, p_names):
    """Which of the Kalshi match's two players each Polymarket US side is ([index of its first, of its second]),
    or None when they are not the same two players."""
    for a, b in ((0, 1), (1, 0)):
        if same_player(k_names[a], p_names[0]) and same_player(k_names[b], p_names[1]):
            return [a, b]
    return None


# ---------------------------------------------------------------- order books as "offers to buy a player"
def cents(p):
    return int(round(float(p) * 100))


def ladder(levels):
    """{cents: shares} as a flat ascending array [price, shares, price, shares, ...]."""
    out = array.array("d")
    for c in sorted(levels):
        if 0 < c < 100 and levels[c] > 0:
            out.extend((c / 100.0, round(levels[c], 2)))
    return out


def kalshi_ladders(ob_a, ob_b):
    """Every way to buy player A, and player B, on Kalshi. Kalshi's book lists resting bids only: a NO bid on A at p
    is an offer of A at 1 - p, and so is a YES bid on B at p (taking it is buying NO on B, which pays when A wins)."""
    la, lb = {}, {}
    for ob, mine, other in ((ob_a, la, lb), (ob_b, lb, la)):
        for p, q in (ob or {}).get("no_dollars") or []:
            c = 100 - cents(p)
            mine[c] = mine.get(c, 0.0) + float(q)
        for p, q in (ob or {}).get("yes_dollars") or []:
            c = 100 - cents(p)
            other[c] = other.get(c, 0.0) + float(q)
    return ladder(la), ladder(lb)


def pm_ladders(md):
    """Polymarket US has one instrument a match: its offers sell the long player, its bids are offers of the
    short player at 1 - price."""
    lo, sh = {}, {}
    for e in md.get("offers") or []:
        c = cents((e.get("px") or {}).get("value") or 0)
        lo[c] = lo.get(c, 0.0) + (num(e.get("qty")) or 0.0)
    for e in md.get("bids") or []:
        c = 100 - cents((e.get("px") or {}).get("value") or 0)
        sh[c] = sh.get(c, 0.0) + (num(e.get("qty")) or 0.0)
    return ladder(lo), ladder(sh)


def best(l):
    return l[0] if len(l) else 1.0


def old(l, fee, cut=OLD):
    """(shares, dollars, gain) of every offer under `cut`: the gain is what a buyer of all of them makes when each
    share pays $1, after a taker fee of fee x price x (1 - price) a share."""
    sh = usd = gain = 0.0
    for i in range(0, len(l), 2):
        p, q = l[i], l[i + 1]
        if p >= cut - 1e-9:
            break
        sh += q
        usd += q * p
        gain += q * (1 - p - fee * p * (1 - p))
    return round(sh, 2), round(usd, 2), round(gain, 2)


# ---------------------------------------------------------------- the three clocks, from a price series [(t, price)]
def clear_time(s, done=DONE):
    """The first time from which the price never dips under `done` again; None if it ends under it."""
    t = None
    for x in reversed(s):
        if x[1] < done - 1e-9:
            break
        t = x[0]
    return t


def pre_price(s, t_clear):
    """What the player cost before it happened: the median 4 minutes to 90 seconds before the old prices went
    (the oldest half minute on record when the record is shorter than that)."""
    a = [x[1] for x in s if t_clear - 240 <= x[0] <= t_clear - 90]
    if not a:
        a = [x[1] for x in s if x[0] < t_clear - 20][:30]
    return statistics.median(a) if a else None


def move_time(s, pre, t_clear):
    """When the last run began: the first time from which the price stays MOVE above where it was (or at DONE)."""
    lim, t = min(pre + MOVE, DONE), t_clear
    for x in reversed(s):
        if x[0] > t_clear:
            continue
        if x[1] < lim - 1e-9:
            break
        t = x[0]
    return t


def at(snaps, t):
    """The first snapshot taken at or after t."""
    for x in snaps:
        if x[0] >= t:
            return x
    return None


def before(snaps, t):
    """The last snapshot taken before t."""
    out = None
    for x in snaps:
        if x[0] >= t:
            break
        out = x
    return out


# ---------------------------------------------------------------- Kalshi: matches, score feed, books
def k_events():
    """Kalshi's open tennis match events with their two markets, {event: {...}}; None if a listing can't be read."""
    out = {}
    for s, tour in SERIES.items():
        cur = ""
        for _ in range(5):
            time.sleep(LIST_GAP)
            d, _h, _t = http(f"{KALSHI}/events?series_ticker={s}&status=open&with_nested_markets=true&limit=200"
                             + (f"&cursor={urllib.parse.quote(cur)}" if cur else ""))
            if d is None:
                return None
            for e in d.get("events") or []:
                ms = [m for m in e.get("markets") or [] if (m.get("custom_strike") or {}).get("tennis_competitor")]
                if len(ms) != 2:
                    continue
                out[e["event_ticker"]] = {
                    "title": e.get("title") or "", "tour": tour, "tk": [m["ticker"] for m in ms],
                    "names": [m.get("yes_sub_title") or "" for m in ms],
                    "comp": [m["custom_strike"]["tennis_competitor"] for m in ms],
                    "active": all(m.get("status") == "active" for m in ms),
                    "result": [m.get("result") or "" for m in ms],
                    "vol": round(sum(num(m.get("volume_fp"), 0.0) for m in ms))}
            cur = d.get("cursor")
            if not cur or not d.get("events"):
                break
    return out


def k_milestones(now):
    """Kalshi's milestone of each recent tennis match, {event: {id, start, tournament, round}}; None on failure."""
    out, cur = {}, ""
    for _ in range(12):
        d, _h, _t = http(f"{KALSHI}/milestones?limit=500&type=tennis_tournament_singles&minimum_start_date="
                         f"{iso(now - START_DIFF)}" + (f"&cursor={urllib.parse.quote(cur)}" if cur else ""))
        if d is None:
            return None
        for m in d.get("milestones") or []:
            det = m.get("details") or {}
            ev = det.get("main_game_event_ticker")
            if ev:
                out[ev] = {"id": m["id"], "start": ts(m.get("start_date")), "round": det.get("round") or "",
                           "tournament": det.get("tournament_name") or ""}
        cur = d.get("cursor")
        if not cur or not d.get("milestones"):
            break
    return out


def feed_state(d, comp):
    """The bit of Kalshi's live data this log uses. The set score is turned to read first player - second player
    in the order of the match's two Kalshi markets."""
    r1, r2 = d.get("competitor1_round_scores") or [], d.get("competitor2_round_scores") or []
    if d.get("competitor1_id") and comp and d.get("competitor1_id") == comp[1]:
        r1, r2 = r2, r1
    stop = d.get("stoppage_status")
    return {"status": d.get("status") or "", "ms": d.get("match_status") or "",
            "stop": "" if not stop else stop if isinstance(stop, str) else json.dumps(stop, sort_keys=True)[:80],
            "winner": d.get("winner") or "",
            "score": " ".join(f"{a.get('score', 0)}-{b.get('score', 0)}" for a, b in zip(r1, r2))}


def feed_over(f):
    return f["status"] in FEED_ENDED or bool(f["winner"]) or f["ms"] in MS_ENDED


def how_ended(f):
    if f.get("ms") == "retired":
        return "retired"
    if f.get("ms") == "walkover" or f.get("status") == "cancelled":
        return "walkover"
    if f.get("ms") in ("defaulted", "disqualified"):
        return "default"
    return "finished" if f and feed_over(f) else "unknown"


def discover(now=None):
    """Refresh the list of matches from Kalshi and attach each to its Polymarket US market (its own thread, once a
    minute, so the listing calls never hold up the every-second loop)."""
    now = now or clock()
    if off():
        return False
    evs = k_events()
    if evs is None:
        return False
    miles = k_milestones(now)
    with LOCK:
        for key, e in evs.items():
            if key in DONE_KEYS:
                continue
            m = M.get(key)
            if m is None:
                ms = (miles or {}).get(key)
                if not ms:
                    continue  # no milestone (yet): no score feed and no start time, try again next minute
                m = M[key] = dict(e, key=key, ms=ms["id"], start=ms["start"], tournament=ms["tournament"],
                                  round=ms["round"], feed=None, feed_at=0.0, feed_log=[], sig={}, end=None,
                                  first_live=None, k=deque(), p=deque(), pb=deque(), pb_at=0.0, pm=None)
            m.update(active=e["active"], result=e["result"], vol=e["vol"])
            if miles and key in miles:
                m["start"] = miles[key]["start"]
        for key, m in list(M.items()):
            seen = bool(m["k"]) or m["first_live"] is not None
            gone = key not in evs or not m["active"] or any(m["result"])
            if gone and seen and m["end"] is None and "market_closed" not in m["sig"]:
                m["sig"]["market_closed"] = now   # Kalshi closed the markets of a match we were watching
            elif key not in evs and not seen:
                del M[key]                        # delisted before it was ever in play
        for key in [k for k, v in DONE_KEYS.items() if now - v > 4 * 86400]:
            del DONE_KEYS[key]
        attach()
        STATE.update(last_disc=iso(now), tracked=len(M), pm_matched=sum(1 for m in M.values() if m["pm"]))
    return True


def hot(m, now):
    """In play, or just over and waiting to be written up: its books and feed are read every second. Once a match
    has been in play it stays watched whatever the feed calls a stoppage, because that is when players retire."""
    if m["end"] is not None:
        return True
    f = m["feed"]
    if m["first_live"] is not None:
        return now - m["first_live"] <= MAX_LIVE_H * 3600
    if f and f["status"] == "live":
        return True
    # no word from the feed, but it should have started and the markets are open: watch the books anyway
    return bool((not f or not f["status"]) and m["start"] and m["active"]
                and m["start"] <= now <= m["start"] + MAX_LIVE_H * 3600)


def feed_due(m, now):
    if hot(m, now):
        return True
    gap = FEED_WARM if m["start"] and m["start"] - WARM <= now else FEED_COLD
    return now - m["feed_at"] >= gap


def poll_feed(ms, now):
    ids = [m["ms"] for m in ms]
    for i in range(0, len(ids), 50):
        d, _h, dt = http(f"{KALSHI}/live_data/batch?" + "&".join("milestone_ids=" + x for x in ids[i:i + 50]))
        if d is None:
            continue
        t = clock() - dt / 2
        by = {x.get("milestone_id"): x.get("details") or {} for x in d.get("live_datas") or []}
        with LOCK:
            for m in ms[i:i + 50]:
                if m["ms"] in by:
                    on_feed(m, feed_state(by[m["ms"]], m["comp"]), t)


def on_feed(m, f, t):
    prev = m["feed"]
    m["feed"], m["feed_at"] = f, t
    if prev is None or any(prev[k] != f[k] for k in f):
        m["feed_log"].append([round(t, 2), f["status"], f["ms"], f["stop"], f["score"], f["winner"]])
        del m["feed_log"][:-400]
    if f["status"] == "live" and m["first_live"] is None:
        m["first_live"] = t
    if f["stop"] and not (prev and prev["stop"]) and "feed" not in m["sig"] and not feed_over(f):
        m["sig"]["stop"] = t          # the latest stoppage that began before the end
    if feed_over(f) and "feed" not in m["sig"]:
        m["sig"]["feed"] = t
    if f["ms"] == "retired" and "feed_ret" not in m["sig"]:
        m["sig"]["feed_ret"] = t


def poll_books(ms, now):
    tks = [t for m in ms for t in m["tk"]]
    for i in range(0, len(tks), 50):
        d, _h, dt = http(f"{KALSHI}/markets/orderbooks?" + "&".join("tickers=" + urllib.parse.quote(t)
                                                                      for t in tks[i:i + 50]))
        if d is None:
            continue
        t = clock() - dt / 2
        STATE["k_ms"] = round(dt * 1000)
        STATE["k_tokens"] = num(_h.get("x-ratelimit-remaining"), STATE.get("k_tokens"))
        by = {x.get("ticker"): x.get("orderbook_fp") or x.get("orderbook") or {} for x in d.get("orderbooks") or []}
        with LOCK:
            for m in ms:
                if m["tk"][0] in by and m["tk"][1] in by:
                    la, lb = kalshi_ladders(by[m["tk"][0]], by[m["tk"][1]])
                    if m["k"] and m["k"][-1][1] == la and m["k"][-1][2] == lb:
                        la, lb = m["k"][-1][1], m["k"][-1][2]   # unchanged: share the arrays
                    m["k"].append((t, la, lb))
                    while m["k"] and m["k"][0][0] < t - RING:
                        m["k"].popleft()


def k_cycle(now=None):
    """One pass of the Kalshi loop. True while a match is in play (the loop then runs every second)."""
    now = now or clock()
    if off():
        STATE["off"] = True
        pmus_stream.want(())
        return False
    STATE["off"] = False
    with LOCK:
        ms = list(M.values())
    # the live Polymarket US book (only when a key is saved) for matches in play or about to start
    pmus_stream.want(m["pm"]["slug"] for m in ms if m["pm"] and (hot(m, now) or (m["start"] and m["start"] - WARM <= now)))
    due = [m for m in ms if feed_due(m, now)]
    if due:
        poll_feed(due, now)
    live = [m for m in ms if hot(m, now)]
    if live:
        poll_books(live, now)
    ready, t = [], clock() if live else now
    with LOCK:
        for m in ms:
            if step(m, t):   # hand a frozen copy to the write-up, so the loops never wait for it
                ready.append(dict(m, k=list(m["k"]), p=list(m["p"]), pb=[list(x) for x in m["pb"]],
                                  feed_log=list(m["feed_log"]), sig=dict(m["sig"])))
                drop(m, t)
        STATE.update(last_k=iso(now), live=sum(1 for m in M.values() if hot(m, now) and m["end"] is None),
                     tracked=len(M))
    for m in ready:
        if ASYNC:
            threading.Thread(target=finalize, args=(m,), daemon=True, name="tennis_retire_writeup").start()
        else:
            finalize(m)
    return bool(live)


def step(m, now):
    """Notice the end of a match. True once the snapshots after it are in and it is ready to be written up."""
    if m["key"] not in M:
        return False
    if m["end"] is None:
        seen = [m["sig"][k] for k in ("feed", "market_closed") if k in m["sig"]]
        if seen:
            m["end"] = min(seen)
            if not m["k"] or (m["first_live"] is None and m["k"][0][0] > m["end"] - 30):
                drop(m, now)          # it was already over when the logger first saw it: nothing to measure
        elif m["first_live"] is not None and now - m["first_live"] > MAX_LIVE_H * 3600:
            M.pop(m["key"], None)     # stuck (a match held over to another day): start afresh when it resumes
        return False
    waited = now - m["end"]
    repriced = bool(m["k"]) and max(best(m["k"][-1][1]), best(m["k"][-1][2])) >= DONE
    return waited >= AFTER_MAX or (waited >= AFTER and repriced)


def drop(m, now):
    DONE_KEYS[m["key"]] = now
    M.pop(m["key"], None)
    if m.get("pm"):
        SLUGS.pop(m["pm"]["slug"], None)


# ---------------------------------------------------------------- Polymarket US: live prices, score state, books
def pm_parse(e):
    mk = next((x for x in e.get("markets") or [] if x.get("sportsMarketType") == "tennis_match_winner"
               or x.get("marketType") == "moneyline"), None)
    sides = (mk or {}).get("marketSides") or []
    lg = next((s for s in sides if s.get("long")), None)
    sh = next((s for s in sides if not s.get("long")), None)
    if not mk or not lg or not sh or not mk.get("slug"):
        return None
    st = e.get("eventState") or {}
    return {"slug": mk["slug"], "names": [lg.get("description") or "", sh.get("description") or ""],
            "start": ts(e.get("startTime") or e.get("startDate")),
            "bid": num((mk.get("bestBidQuote") or {}).get("value")),
            "ask": num((mk.get("bestAskQuote") or {}).get("value")),
            "live": bool(e.get("live")), "ended": bool(e.get("ended")), "score": e.get("score") or "",
            "period": e.get("period") or "", "updated": st.get("updatedAt") or "",
            "fee": num(mk.get("feeCoefficient")) or PFEE, "status": mk.get("status") or ""}


def pm_league(lg):
    """The league's open events on Polymarket US, parsed; None if the list can't be read."""
    out = []
    for page in range(5):
        d, _h, dt = http(f"{PMUS}/v2/leagues/{lg}/events?limit=100" + (f"&offset={page * 100}" if page else ""))
        if d is None:
            return None
        STATE["pm_ms"] = round(dt * 1000)
        evs = d.get("events") or []
        out += [p for p in (pm_parse(e) for e in evs) if p]
        if len(evs) < 100:
            break
    return out


def attach():
    """Tie each Kalshi match to the Polymarket US market on the same two players (starts within 36 hours)."""
    used = {m["pm"]["slug"] for m in M.values() if m["pm"]}
    for m in M.values():
        if m["pm"]:
            continue
        for p in PM.values():
            ix = pair(m["names"], p["names"]) if p["slug"] not in used else None
            if ix and (not m["start"] or not p["start"] or abs(m["start"] - p["start"]) <= START_DIFF):
                m["pm"] = {"slug": p["slug"], "league": p["league"], "long": ix[0], "fee": p["fee"]}
                SLUGS[p["slug"]] = m["key"]
                used.add(p["slug"])
                break


def pm_cycle(now=None):
    """One pass of the Polymarket US loop. True while a matched match is in play."""
    now = now or clock()
    if off():
        return False
    with LOCK:
        live = [m for m in M.values() if m["pm"] and hot(m, now)]
    hot_lg = {m["pm"]["league"] for m in live}
    for lg in PM_LEAGUES:
        if now - PMT.get(lg, 0.0) < (PM_TOP if lg in hot_lg else PM_IDLE) - 0.05:
            continue
        PMT[lg] = now
        t0 = clock()
        evs = pm_league(lg)
        if evs is None:
            continue
        t = (t0 + clock()) / 2
        with LOCK:
            for slug in [s for s, p in PM.items() if p["league"] == lg]:
                del PM[slug]
            for p in evs:
                PM[p["slug"]] = dict(p, league=lg, seen=t)
            for m in M.values():
                if not m["pm"] or m["pm"]["league"] != lg:
                    continue
                p = PM.get(m["pm"]["slug"])
                if p:
                    m["p"].append((t, p["bid"], p["ask"]))
                    if p["ended"] and "pm_feed" not in m["sig"]:
                        m["sig"]["pm_feed"] = t
                elif m["p"] and (m["p"][-1][1] is not None or m["p"][-1][2] is not None):
                    m["p"].append((t, None, None))   # taken off the list: nothing left to buy there
                while m["p"] and m["p"][0][0] < t - RING:
                    m["p"].popleft()
            attach()
            STATE.update(last_pm=iso(now), pm_listed=len(PM), pm_matched=sum(1 for m in M.values() if m["pm"]))
    for m in live:
        if now - m["pb_at"] >= PM_BOOK and not pmus_stream.live(m["pm"]["slug"], now):
            m["pb_at"] = now
            pm_book(m)
    return bool(live)


def on_stream(slug, t, md):
    """An order book from Polymarket US's live stream (pmus_stream.py, only when Thomas has saved a key). Its best
    prices go on the match's price record as they arrive; the book itself is kept once a second, marked as live."""
    lo, sh = pm_ladders(md)
    st = md.get("stats") or {}
    with LOCK:
        m = M.get(SLUGS.get(slug))
        if not m or not m["pm"] or m["pm"]["slug"] != slug:
            return
        m["p"].append((t, round(1 - best(sh), 4) if len(sh) else None, best(lo) if len(lo) else None))
        row = [t, t, lo, sh, num(st.get("sharesTraded")), num((st.get("notionalTraded") or {}).get("value")), 1]
        if m["pb"] and len(m["pb"][-1]) > 6 and int(m["pb"][-1][0]) == int(t):
            m["pb"][-1] = row
        else:
            m["pb"].append(row)
        while m["p"] and m["p"][0][0] < t - RING:
            m["p"].popleft()
        while m["pb"] and m["pb"][0][1] < t - RING - 60:
            m["pb"].popleft()


def pm_book(m):
    """One snapshot of the Polymarket US book: [its own time, when it was last known current, offers of the long
    player, offers of the short player, shares traded, dollars traded]. The endpoint is cached for 30 seconds, so
    the same book can come back twice; it is kept once and its "last known current" time moves on."""
    d, h, dt = http(f"{PMUS}/v1/markets/{urllib.parse.quote(m['pm']['slug'])}/book")
    md = (d or {}).get("marketData")
    if not md:
        return
    t = clock() - dt / 2
    age = num(h.get("age"), 0.0)
    td = ts(md.get("transactTime")) or t - age
    lo, sh = pm_ladders(md)
    st = md.get("stats") or {}
    with LOCK:
        if m["pb"] and abs(m["pb"][-1][0] - td) < 0.5:
            m["pb"][-1][1] = max(m["pb"][-1][1], t - age)
            return
        m["pb"].append([td, t - age, lo, sh, num(st.get("sharesTraded")),
                        num((st.get("notionalTraded") or {}).get("value"))])
        while m["pb"] and m["pb"][0][1] < t - RING - 60:
            m["pb"].popleft()
        # a book straight from the exchange (not from the cache) should agree with the league list's price
        if age < 1 and m["p"] and abs(m["p"][-1][0] - t) <= PM_TOP + 1 and len(lo) and m["p"][-1][2] is not None:
            STATE["pm_check"]["n"] += 1
            STATE["pm_check"]["ok"] += abs(best(lo) - m["p"][-1][2]) <= 0.0201


# ---------------------------------------------------------------- write-up of one finished match
def k_trades(ticker, t_from, t_to):
    """Kalshi's public trade tape for one market between two times (newest first, as Kalshi sends it)."""
    out, cur = [], ""
    for _ in range(10):
        d, _h, _t = http(f"{KALSHI}/markets/trades?ticker={urllib.parse.quote(ticker)}&limit=1000"
                         f"&min_ts={int(t_from)}&max_ts={int(t_to) + 1}"
                         + (f"&cursor={urllib.parse.quote(cur)}" if cur else ""), 15)
        if d is None:
            return None
        out += d.get("trades") or []
        cur = d.get("cursor")
        if not cur or not d.get("trades"):
            break
    return out


def winner_of(m):
    f = m["feed"] or {}
    if f.get("winner") in m["comp"]:
        return m["comp"].index(f["winner"])
    if "yes" in m["result"]:
        return m["result"].index("yes")
    if m["k"]:
        a, b = best(m["k"][-1][1]), best(m["k"][-1][2])
        if a >= DONE and b <= 1 - DONE + 0.03:
            return 0
        if b >= DONE and a <= 1 - DONE + 0.03:
            return 1
    return None


def analyse(m, trades=k_trades):
    """The row of one finished match and, for a surprise ending or a retirement, the snapshots around it."""
    f, sig, k = m["feed"] or {}, m["sig"], list(m["k"])
    r = {c: "" for c in COLS}
    r.update(ended_at=iso(m["end"]), key=m["key"], match=" vs ".join(m["names"]), tour=m["tour"],
             tournament=m["tournament"], round=m["round"], how=how_ended(f), score=f.get("score", ""),
             k_vol=m["vol"], pm_slug=(m["pm"] or {}).get("slug", ""))
    w = winner_of(m)
    if w is None or not k:
        r["note"] = "no winner seen" if w is None else "no Kalshi book on record"
        return r, None
    r.update(winner=m["names"][w], loser=m["names"][1 - w])
    lad = lambda x: x[1 + w]
    ks = [(x[0], best(lad(x))) for x in k]
    tf = sig.get("feed")
    k_clear = clear_time(ks)
    if k_clear is None:
        r["note"] = "Kalshi never priced the winner at 95c"
        return r, None
    pre = pre_price(ks, k_clear)
    if pre is None and m["end"] - ks[0][0] >= AFTER:
        pre = statistics.median(x[1] for x in ks[:30])   # at 95c or more for the whole record: no surprise
    if pre is None:
        r["note"] = "the record starts after the price had moved"
        return r, None
    surprise = pre < PRE - 1e-9
    k_move = move_time(ks, pre, k_clear)
    k_done = clear_time(ks, 0.99)
    # Polymarket US: the price of the winner from the league lists
    pm, ps, p_clear, p_move, p_pre = m["pm"], [], None, None, None
    if pm and m["p"]:
        lw = w == pm["long"]
        ps = [(t, (a if a is not None else 1.0) if lw else (1 - b if b is not None else 1.0)) for t, b, a in m["p"]]
        p_clear = clear_time(ps)
        p_pre = pre_price(ps, p_clear) if p_clear is not None else None
        p_move = move_time(ps, p_pre, p_clear) if p_pre is not None else None
    first = {"kalshi price": k_move, "polymarket price": p_move if p_pre is not None and p_pre < PRE else None,
             "score feed": tf}
    if not surprise:   # an ordinary finish: the clocks are the feed and the moment Kalshi's book showed 99c
        first = {"kalshi price": k_done if k_done is not None else k_clear, "score feed": tf}
    first = {a: b for a, b in first.items() if b is not None}
    name, t0 = min(first.items(), key=lambda x: x[1])
    rel = lambda t: "" if t is None else round(t - t0, 1)
    r.update(surprise=int(surprise), pre=round(pre, 2), t0=round(t0, 2), first=name, k_move=rel(k_move),
             k_clear=rel(k_clear), k_done=rel(k_done), feed=rel(tf), p_move=rel(p_move), p_clear=rel(p_clear),
             pm_feed=rel(sig.get("pm_feed")), p_pre="" if p_pre is None else round(p_pre, 2))
    if "stop" in sig and 0 <= t0 - sig["stop"] <= 1800:
        r["stop_lead"] = round(t0 - sig["stop"], 1)
    if not surprise and r["how"] != "retired":
        return r, None
    # Kalshi: what was on offer under 93c before the move, and what was left once the score feed spoke
    b = before(k, k_move)
    if b:
        r["k_pool_sh"], r["k_pool_usd"], r["k_pool_gain"] = old(lad(b), KFEE)
    else:
        r["note"] = "the record starts at the move"
    if tf is not None:
        r["k_feed_left"] = round(k_clear - tf, 1)
        for s in LAT:
            x = at(k, tf + s)
            if x:
                o = old(lad(x), KFEE)
                r[f"k_gain_{s}"] = o[2]
                if s == 0:
                    r["k_usd_0"] = o[1]
    # Kalshi's tape: what takers really bought of the winner under 93c in the run
    tape = []
    for i in (0, 1):
        got = trades(m["tk"][i], t0 - 60, max(k_clear, tf or 0) + 30)
        for x in got or []:
            yp, q, tt = num(x.get("yes_price_dollars")), num(x.get("count_fp")), ts(x.get("created_time"))
            if yp is None or not q:
                continue
            buys_w = (x.get("taker_side") == "yes") == (i == w)
            tape.append([round(tt, 3), round(yp if i == w else 1 - yp, 4), q, int(buys_w)])
    tape.sort()
    run = [x for x in tape if x[3] and x[1] < OLD - 1e-9 and k_move - 2 <= x[0] <= k_clear + 2]
    gain = lambda xs: round(sum(q * (1 - p - KFEE * p * (1 - p)) for _, p, q, _ in xs), 2)
    r.update(k_taken_sh=round(sum(x[2] for x in run), 2), k_taken_usd=round(sum(x[1] * x[2] for x in run), 2),
             k_taken_gain=gain(run))
    if tf is not None:
        r["k_taken_after_feed"] = gain([x for x in run if x[0] >= tf])
    # Polymarket US
    if ps:
        gaps = [b2[0] - a2[0] for a2, b2 in zip(ps, ps[1:]) if t0 - 60 <= a2[0] <= t0 + 60]
        r["p_res"] = round(statistics.median(gaps), 1) if gaps else ""
        if p_clear is not None:
            if tf is not None:
                r["p_feed_left"] = round(p_clear - tf, 1)
            r["p_kmove_left"] = round(p_clear - k_move, 1)
        pb = list(m["pb"])
        ref = p_move if p_move is not None else k_move
        b = before(pb, ref)
        if b:
            sh, usd, g = old(b[2] if w == pm["long"] else b[3], pm["fee"])
            r.update(p_pool_sh=sh, p_pool_usd=usd, p_pool_gain=g, p_src="stream" if len(b) > 6 else "snapshot",
                     p_pool_age=0.0 if len(b) > 6 else round(max(0.0, ref - b[1]), 1))
            a2 = at(pb, p_clear) if p_clear is not None else None
            if a2 and b[4] is not None and a2[4] is not None:
                r["p_traded_sh"] = round(a2[4] - b[4], 2)
                if b[5] is not None and a2[5] is not None:
                    r["p_traded_usd"] = round(a2[5] - b[5], 2)
        sp = [x for x in pb if len(x) > 6]   # live books: what was still on offer there, second by second
        if sp:
            def left(t):
                x = before(sp, t + 1e-6)     # the book as it stood at t (the stream sends one only when it changes)
                return old(x[2] if w == pm["long"] else x[3], pm["fee"])[2] if x and sp[-1][0] > t else ""
            for s in LAT if tf is not None else ():
                r[f"p_gain_{s}"] = left(tf + s)
            for s in (0, 1, 2):
                r[f"p_gain_k{s}"] = left(k_move + s)
    lo, hi = t0 - WIN_PRE, max(t0, k_clear, tf or 0) + WIN_AFTER
    win = {"names": m["names"], "winner": w, "sig": {a: round(b, 3) for a, b in sig.items()},
           "pm": pm, "feed_log": m["feed_log"], "trades": tape,
           "kalshi": [[round(x[0], 3), list(x[1]), list(x[2])] for x in k if lo <= x[0] <= hi],
           "pm_top": [[round(t, 3), b, a] for t, b, a in m["p"] if lo <= t <= hi],
           "pm_books": [[round(x[0], 3), round(x[1], 3), list(x[2]), list(x[3]), x[4], x[5], int(len(x) > 6)]
                        for x in m["pb"] if lo - 60 <= x[0] <= hi]}
    for i in range(len(win["kalshi"]) - 1, 0, -1):   # a snapshot equal to the one before it is stored as its time
        if win["kalshi"][i][1:] == win["kalshi"][i - 1][1:]:
            win["kalshi"][i] = win["kalshi"][i][:1]
    return r, win


def finalize(m):
    """Write up one finished match (a frozen copy of it): its row, and its snapshots when it was a surprise."""
    try:
        r, win = analyse(m)
        with WLOCK:
            if win:
                day = r["ended_at"][:10]
                os.makedirs(os.path.join(WINDOWS, day), exist_ok=True)
                r["window"] = f"{day}/{m['key']}.json.gz"
                win["row"] = r
                with gzip.open(os.path.join(WINDOWS, r["window"]), "wt", encoding="utf-8") as f:
                    json.dump(win, f, separators=(",", ":"))
            append_row(r)
        STATE["logged"] += 1
        if r["how"] == "retired" or r["surprise"] == 1:
            log(f"{r['how']}{' (surprise)' if r['surprise'] == 1 else ''}: {r['match']} | winner {r['winner']} was "
                f"{r['pre']} | first {r['first']} | feed +{r['feed']}s | Kalshi clear +{r['k_clear']}s, left at feed "
                f"${r['k_gain_0']} | Polymarket clear +{r['p_clear']}s")
    except Exception:
        log(f"write-up of {m['key']} failed: " + traceback.format_exc().replace("\n", " | "))
    save_state()


def append_row(r):
    os.makedirs(TRACK, exist_ok=True)
    new = not os.path.exists(CSV)
    with open(CSV, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        if new:
            w.writeheader()
        w.writerow({c: r.get(c, "") for c in COLS})


def migrate():
    """After an update that adds columns: rewrite the rows file under the new header (old rows keep their values)."""
    try:
        with open(CSV, newline="", encoding="utf-8") as f:
            rd = csv.DictReader(f)
            rows, head = list(rd), rd.fieldnames
    except OSError:
        return
    if head == COLS:
        return
    with WLOCK:
        with open(CSV + ".tmp", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=COLS)
            w.writeheader()
            for r in rows:
                w.writerow({c: r.get(c) or "" for c in COLS})
        os.replace(CSV + ".tmp", CSV)


def load_rows():
    """Every row written so far (re-read only when the file has changed: the page asks for it every few seconds)."""
    try:
        st = os.stat(CSV)
    except OSError:
        return []
    sig = (CSV, st.st_mtime_ns, st.st_size)
    if ROWS.get("sig") != sig:
        with open(CSV, newline="", encoding="utf-8") as f:
            ROWS.update(rows=list(csv.DictReader(f)), sig=sig)
    return ROWS["rows"]


def save_state():
    os.makedirs(TRACK, exist_ok=True)
    with LOCK:
        body = json.dumps({"done": DONE_KEYS, "state": STATE})
    with WLOCK:
        with open(STATE_FILE + ".tmp", "w", encoding="utf-8") as f:
            f.write(body)
        os.replace(STATE_FILE + ".tmp", STATE_FILE)


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            DONE_KEYS.update(json.load(f).get("done") or {})
    except (OSError, ValueError):
        pass


def prune(now):
    """Snapshot folders older than KEEP_DAYS go; the rows stay."""
    try:
        for d in os.listdir(WINDOWS):
            if re.fullmatch(r"\d{4}-\d\d-\d\d", d) and ts(d + "T00:00:00Z") < now - KEEP_DAYS * 86400:
                p = os.path.join(WINDOWS, d)
                for f in os.listdir(p):
                    os.remove(os.path.join(p, f))
                os.rmdir(p)
    except OSError:
        pass


# ---------------------------------------------------------------- the threads
def _loop(cycle, fast, idle, name):
    n = 0
    while True:
        t0 = time.time()
        busy = False
        try:
            busy = cycle()
        except Exception:
            log(f"{name} loop error: " + traceback.format_exc().replace("\n", " | "))
        n += 1
        if name == "kalshi" and n % 300 == 0:
            save_state()
            prune(time.time())
        time.sleep(30 if STATE["off"] else max(0.05, (fast if busy else idle) - (time.time() - t0)))


def start():
    os.makedirs(TRACK, exist_ok=True)
    load_state()
    migrate()
    STATE["started"] = iso(time.time())
    log("start (read-only)")
    pmus_stream.start(on_stream)   # listens only when Thomas has saved a Polymarket US key; market data only
    threading.Thread(target=_loop, args=(lambda: discover() and False, DISCOVER, DISCOVER, "match list"),
                     daemon=True, name="tennis_retire_list").start()
    threading.Thread(target=_loop, args=(k_cycle, K_EVERY, K_IDLE, "kalshi"), daemon=True,
                     name="tennis_retire_k").start()
    threading.Thread(target=_loop, args=(pm_cycle, 0.5, 5.0, "polymarket"), daemon=True,
                     name="tennis_retire_pm").start()
    return True


# ---------------------------------------------------------------- dashboard
def _med(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.median(xs), 1) if xs else None


def summarise(rows):
    """Totals over a set of surprise endings."""
    n = lambda r, c: num(r.get(c))
    tot = lambda c: round(sum(n(r, c) or 0.0 for r in rows), 2)
    fed = [r for r in rows if n(r, "feed") is not None and n(r, "k_move") is not None]
    pmr = [r for r in rows if r.get("pm_slug") and n(r, "p_clear") is not None]
    return {"n": len(rows), "with_feed": len(fed),
            "feed_lag": _med([n(r, "feed") - n(r, "k_move") for r in fed]),        # seconds the feed trailed Kalshi's move
            "feed_first": sum(1 for r in fed if n(r, "feed") <= n(r, "k_move")),
            "k_secs": _med([n(r, "k_clear") - n(r, "k_move") for r in rows if n(r, "k_clear") is not None
                            and n(r, "k_move") is not None]),
            "k_left": sum(1 for r in fed if (n(r, "k_gain_0") or 0) >= 1), "k_left_2": sum(1 for r in fed if (n(r, "k_gain_2") or 0) >= 1),
            "k_pool_gain": tot("k_pool_gain"), "k_taken_gain": tot("k_taken_gain"),
            "k_taken_after_feed": tot("k_taken_after_feed"),
            **{f"k_gain_{s}": tot(f"k_gain_{s}") for s in LAT},
            "pm": len(pmr), "p_feed_left": _med([n(r, "p_feed_left") for r in pmr]),
            "p_left": sum(1 for r in pmr if (n(r, "p_feed_left") or 0) > 0),
            "p_kmove_left": _med([n(r, "p_kmove_left") for r in pmr]),
            "p_after_k": sum(1 for r in pmr if (n(r, "p_kmove_left") or 0) > 0),
            "p_pool_gain": tot("p_pool_gain"), "p_stream": sum(1 for r in pmr if r.get("p_src") == "stream"),
            "p_gain_0": tot("p_gain_0"), "p_gain_k1": tot("p_gain_k1")}


def view(now=None):
    now = now or clock()
    rows = load_rows()
    sur = [r for r in rows if r["surprise"] == "1"]
    ret = [r for r in sur if r["how"] == "retired"]
    with LOCK:
        live = []
        for m in M.values():
            if not hot(m, now):
                continue
            f, k, p = m["feed"] or {}, m["k"][-1] if m["k"] else None, m["p"][-1] if m["p"] else None
            pa = None
            if p and m["pm"]:
                asks = [p[2], None if p[1] is None else round(1 - p[1], 2)]
                pa = asks if m["pm"]["long"] == 0 else asks[::-1]
            live.append({"match": " vs ".join(m["names"]), "tour": m["tour"], "tournament": m["tournament"],
                         "status": "ended" if m["end"] is not None else f.get("status") or "no feed",
                         "score": f.get("score", ""), "stop": f.get("stop", ""),
                         "k_ask": [best(k[1]), best(k[2])] if k else None, "k_age": round(now - k[0], 1) if k else None,
                         "p_ask": pa, "p_age": round(now - p[0], 1) if p else None, "pm": bool(m["pm"]),
                         "vol": m["vol"]})
        st = json.loads(json.dumps(STATE))
    fresh = lambda t, s=120: bool(t) and now - ts(t) < s
    return {"read_only": True, "running": fresh(st["last_k"]) and not st["off"], "pm_running": fresh(st["last_pm"], 300),
            "state": st, "since": rows[0]["ended_at"] if rows else None, "stream": pmus_stream.status(),
            "rules": {"old": OLD, "done": DONE, "pre": PRE, "k_every": K_EVERY, "pm_top": PM_TOP, "pm_book": PM_BOOK,
                      "kfee": KFEE, "lat": list(LAT)},
            "counts": {"matches": len(rows), "retired": sum(1 for r in rows if r["how"] == "retired"),
                       "surprise": len(sur), "retired_surprise": len(ret)},
            "retired": summarise(ret), "other": summarise([r for r in sur if r["how"] != "retired"]),
            "live": sorted(live, key=lambda x: -x["vol"]),
            "rows": [r for r in rows if r["surprise"] == "1" or r["how"] == "retired"][::-1][:300]}


if __name__ == "__main__":
    # python tennis_retire_log.py [seconds]: run the loops here for a while and print what the tab would show
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 60
    start()
    t_end = time.time() + secs
    while time.time() < t_end:
        time.sleep(min(10, max(0.1, t_end - time.time())))
        v = view()
        print(json.dumps({"state": v["state"], "live": v["live"][:8], "counts": v["counts"]})[:2500], flush=True)
