"""Kalshi paper tracker (maker bids + one taker rule), PAPER ONLY (Thomas, 2026-12-17). It records the orders it would
place; it places none. It holds no Kalshi credentials and makes no signed or write requests: only public GETs to Kalshi's
market data (and, for ndx_hourly, Yahoo's public chart API).
OFF BY DEFAULT: Thomas has stopped all Kalshi trading, paper included, until he picks a direction. Nothing runs unless
the environment has KALSHI_MAKER_ON=1 or the file tracking/kalshi_maker_ON exists (the switch the server's own user can
flip without root; the auto-updater's restart or a dashboard restart picks it up): start() returns without starting any thread, run() / ndx_run() do nothing, and
view() says "on": false. The kill switch (below) still applies on top of that.
It forward-tests the rules that survived the wave-2 Kalshi research (kalshi-avenues/favourites, leads and finance
REPORT.md). Each order is tagged with its strategy, so results split:
- fav_maker_no: the NO-longshot maker bid (favourites REPORT, the one rule that survived 28 pre-registered tests:
  +2.5% [1.8, 3.2] per fill, decaying to about +1-2% lately). Every EVERY (10 min) it reads the open markets that close
  within CLOSE_CAP (Kalshi's listing filtered by max_close_ts; see scan()). Where the YES mid is NO_MID_MAX (10c) or less: a QTY-contract NO bid at the best NO
  bid (1 - YES ask). As in the research (favourites/lib.py): no lower bound on the mid and no spread filter; the book
  only has to be real (YES bid >= 0 < YES ask, NO bid between 0.5c and 99.5c, i.e. a YES ask of 1-99c).
  Universe as in the research: one-off series (frequency "one_off" or "custom"; daily / weekly / monthly / ... series
  are recurring and left out), series volume SERIES_MIN_VOL+ (1,000) and market volume MIN_VOL+ (1,000; the research
  used lifetime volume, here the volume so far), binary markets only, no multivariate combos.
  Skipped: Sports and Elections (SKIP_CATS; Elections was about 0 in the research, +0.2%), and any market with a live
  liquidity-reward program (LIP; +0.7% in the research), from the public GET /incentive_programs (status=active,
  type liquidity), cached in memory and refreshed every LIP_EVERY (1 h). Until that list has been read once, no new
  fav_maker_no bids are placed.
  Today and tomorrow only (Thomas, 2026-12-18: "I care about today and tomorrow", fast turnarounds; was 365 days, which
  locked the $1,000 paper bankroll until 2027): the market's scheduled close_time must be within CLOSE_CAP (48 h), and
  a resting bid whose market closes later than that is cancelled (its fills, if any, are kept and graded). To have
  enough markets that close that soon, recurring series (daily, weekly, monthly...) count too, except hourly /
  15-minute ones; the Crypto, Financials and Commodities categories are skipped altogether (one-off "custom" price
  ladders included), since within 48 h they are price-vs-strike bets where the research found fast professional makers
  and no edge. The research's edge was measured on one-off markets at any horizon, not on this version.
  BACKTEST of this rule (2026-12-18, kalshi-avenues/short-dated/REPORT.md: a year of settled markets replayed on
  hourly candles, fills = a later trade through our price, Crypto / Financials / Commodities left out): +4.4%
  [3.1, 5.5] per fill from 2025-12-18 to 2026-03, then about break-even: +0.2% [-0.9, 1.3] since April 2026 and
  -0.6% [-1.5, 0.2] over 2026-10-17..12-15 (every market, 2,950 fills; +0.5% with optimistic fills). Since April
  5.6% of fills lost (6.2% in the last two months) against a break-even of 5.6-5.8%, so the 5% stop below will
  probably trip. It does not beat the longer-dated version (+1.2% since July 2026). No variant (tomorrow-only
  bids, no 99c bids) held up across the months.
  Cancel: when the YES mid rises above NO_CANCEL (12c). The research's cancel test (tape subset) was neutral (+2.50% ->
  +2.57% hourly, +2.57% minute-checked): it neither helps nor hurts much; kept to cap stale exposure.
  At most EVENT_MAX orders per event. Candidates are taken in Kalshi's own listing order.
  Pre-set stop (as the report asks): once 300 (STOP_N) fav_maker_no orders with conservative fills have settled, if
  more than 5% (STOP_RATE) of them lost, view() flags "STOP" and no new fav_maker_no bids are placed (resting ones
  carry on to their normal end).
  The YES >= 90c favourite rule (fav_maker) is gone: on 10x more data it made +1.3% [-0.1, +2.5].
- gas_weekly: the weekly AAA gas ladder (KXAAAGASW; leads REPORT, +8.6% [4.8, 12.1] over 65 events). 24-48 h before
  its close (a fixed weekly schedule, known in advance), the side whose best bid is 80-95c (80 <= bid < 95) gets a
  QTY-contract bid at that best bid. No price-based cancel: it rests until the market closes.
Fills, maker strategies: only from Kalshi's public trades printed after the bid was placed; the bid never moves.
- Conservative (filled, cost, profit): contracts that printed strictly through our price (YES bid at b: a YES print
  below b; NO bid: a NO print below it), whichever side was the taker, since such a print means every bid at our price
  was used up first. Capped at the order size. Fill price = our bid.
- Optimistic (opt_filled, opt_cost, opt_profit; opt flag): also counts prints at exactly our price (queue ignored).
- A resting order's trades are only fetched when its market's traded volume changed since the last look (saves calls).
- The unfilled rest is cancelled when the market closes. Filled contracts are held to settlement and graded from
  Kalshi's own result (yes / no; a settled market with another result is a void at its settlement value).
Fees: the series' own fee_type and fee_multiplier (GET /series/{S}). Makers pay 0.0175 x multiplier x contracts x
P (1-P), rounded up to the cent per fill, only on "quadratic_with_maker_fees" series; nothing otherwise.
Risk, maker strategies, on a paper bankroll (BANKROLL + settled conservative P/L). Exposure of an order = cost of its
unsettled filled contracts + its resting contracts at the bid (plus maker fee). Per market (all strategies together)
at most MARKET_CAP of the bankroll, in total at most TOTAL_CAP. One order per market per strategy, always QTY
contracts: an order that doesn't fit is not placed, logged once as a block, and may be placed later when there is room.
When the caps bind: gas_weekly first, then fav_maker_no.
- ndx_hourly: taker on the Nasdaq-100 hourly ladder (KXNASDAQ100U), the finance agent's rule as re-tested by leads
  (+3.8c [1.6, 6.1] per contract on 39 unseen days). Its own thread, every NDX_EVERY (60 s) during US cash hours
  (Mon-Fri 9:30-16:00 ET). Underlying: Yahoo 1-minute bars of ^NDX and ^VXN (query1.finance.yahoo.com chart API,
  range=1d). S = the close of the latest completed ^NDX bar; if that bar closed more than NDX_MAX_AGE (2 min) ago, the
  cycle is skipped. VXN may be up to 16 min old (as in the research). Fair value, exactly as leads/scripts/ndx_rows.py:
  P(above K) = Phi(ln(S/K) / (sigma sqrt(tau))), sigma = VXN / 100 / sqrt(252 x 390) per minute, tau = minutes from the
  NDX bar's close to the market's close; "greater"/"greater_or_equal" use floor_strike, "less"/"less_or_equal" 1 - P(cap),
  "between" P(floor) - P(cap + 0.01). Signal, exactly as finance/scripts/evalrows.py (taker): buy YES at the ask when
  fair - ask > NDX_EDGE (5c), else buy NO at 1 - YES bid when YES bid - fair > 5c. As in the research the 5c is the
  model edge before the fee; the fee is then paid in the P/L (net_edge, the edge after the fee, is logged and broken
  out in view(); set NDX_EDGE_AFTER_FEE = True to require it instead). Taker fee ceil(0.07 x C x P (1-P)) to the cent.
  Entries only 5 min (NDX_LEFT) to 240 min before close (the research's horizons; its 5-min horizon lost).
  Open markets come from one listing read; those that signal on the listing quote (best edge first, at most NDX_BOOKS a
  cycle) get GET /markets/{ticker}/orderbook, the signal is checked again on the book, and the paper fill is at the
  book's ask for min(100, displayed ask size) contracts (shown is logged). One order per market, ever. No volume
  filter (the research's >= 500 lifetime contracts can't be known live); the market's final volume is logged at grading
  and view() shows that research-comparable subset (final_volume_500). Graded from Kalshi's settlement. Day
  direction (up / down) = the last NDX bar seen that day vs Yahoo's previous close. view() splits by side and by day.
  Not in the maker bankroll / caps: at most NDX_QTY (= QTY) contracts a market.
Kill switch (file KILL, env KALSHI_MAKER_OFF=1, or the dashboard's /api/kalshi_maker/kill): no new orders (any
strategy) and every resting order cancelled.
Load: Kalshi calls are paced per thread (maker one at least PACE s after its last, ndx NDX_PACE); per maker cycle at
most PAGES listing pages (the scan carries on where the last cycle stopped: a full sweep of Kalshi's ~90 pages takes a
few cycles), SERIES_LOOKUPS new series (cached on disk for SERIES_TTL) and TRADE_CHECKS trade pulls, and nothing new
starts after BUDGET seconds.
Two daemon threads inside the dashboard (start()): kalshi_maker (10 min) and kalshi_ndx (60 s). Files:
tracking/kalshi_maker_orders.csv (one row per maker order), tracking/kalshi_maker_actions.jsonl (place, fill, opt_fill,
cancel, block, grade, ndx_take, ndx_grade), tracking/kalshi_maker_series.json (series cache),
tracking/kalshi_ndx_orders.csv (one row per ndx_hourly entry), tracking/kalshi_ndx_days.json (NDX day direction).
view() feeds /api/kalshi_maker."""
import csv, gzip, json, math, os, sys, threading, time, traceback, urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import stale_lines as S

KB = "https://api.elections.kalshi.com/trade-api/v2"
YH = "https://query1.finance.yahoo.com/v8/finance/chart/"
ORDERS = os.path.join(S.TRACK, "kalshi_maker_orders.csv")
ACTIONS = os.path.join(S.TRACK, "kalshi_maker_actions.jsonl")
KILL = os.path.join(S.TRACK, "kalshi_maker_KILL")
ON_FILE = os.path.join(S.TRACK, "kalshi_maker_ON")
SERIES_FILE = os.path.join(S.TRACK, "kalshi_maker_series.json")
NDX_ORDERS = os.path.join(S.TRACK, "kalshi_ndx_orders.csv")
NDX_DAYS = os.path.join(S.TRACK, "kalshi_ndx_days.json")
STRATS = ["gas_weekly", "fav_maker_no"]  # placement priority when the caps bind
SKIP_CATS = {"Sports", "Elections"}
ONE_OFF = {"one_off", "custom"}
SERIES_MIN_VOL, MIN_VOL = 1000, 1000
NO_MID_MAX, NO_CANCEL = 0.10, 0.12
CLOSE_CAP = 48 * 3600
RECUR_SKIP, FAST = {"Crypto", "Financials", "Commodities"}, {"hourly", "fifteen_min"}
LIP_EVERY, LIP_PAGES = 3600, 20
STOP_N, STOP_RATE = 300, 0.05
EVENT_MAX = 3
GAS, GAS_BID, GAS_HOURS = "KXAAAGASW", (0.80, 0.95), (24, 48)
MAKER, TAKER = 0.0175, 0.07
# Paper bankroll: $1,000 (Thomas, 2026-12-17; was $30,000). Order sizes scale with it from the research's 100 contracts
# per $30,000: 3 contracts at $1,000 (sizes()). The caps are already shares of the bankroll, so they scale by themselves.
BANKROLL = float(os.environ.get("KALSHI_MAKER_BANKROLL") or 1000)


def sizes(bank):
    """Contracts per order for a paper bankroll: 100 per $30,000, at least 1."""
    return max(1, round(100 * bank / 30000))


QTY = sizes(BANKROLL)
MARKET_CAP, TOTAL_CAP = 0.01, 1.0
EVERY, PACE, PAGES, SERIES_LOOKUPS, TRADE_CHECKS, BUDGET = 600, 1.0, 30, 60, 150, 300
SERIES_TTL, GRADE_EVERY = 7 * 86400, 3600
NDX = "KXNASDAQ100U"
NDX_EVERY, NDX_PACE, NDX_BOOKS, NDX_QTY, NDX_EDGE, NDX_EDGE_AFTER_FEE = 60, 0.25, 15, QTY, 0.05, False
NDX_LEFT, NDX_MAX_AGE, VXN_MAX_AGE, NDX_GRADE_EVERY = (300, 240 * 60), 120, 960, 300
CLOSED = {"closed", "determined", "disputed", "amended", "finalized", "settled"}
COLS = ["id", "strategy", "placed_at", "category", "series", "event", "ticker", "title", "side", "price", "qty",
        "yes_bid", "yes_ask", "mid", "spread", "volume", "close_time", "fee_type", "fee_mult", "status", "filled", "cost",
        "fees", "opt", "opt_filled", "opt_cost", "last_check", "last_vol", "last_mid", "closed_at", "note", "result",
        "payout", "profit", "opt_profit", "graded_at"]
NDX_COLS = ["id", "strategy", "placed_at", "day", "event", "ticker", "strike_type", "floor", "cap", "close_time",
            "minutes_left", "side", "price", "qty", "shown", "fair", "edge", "net_edge", "fees", "cost", "yes_bid",
            "yes_ask", "volume", "ndx", "ndx_bar", "ndx_age", "vxn", "tau_min", "final_volume", "result", "payout", "profit", "graded_at"]
STATE = {"last_run": None, "error": None, "cursor": "", "pages": 0, "sweeps": 0, "calls": 0, "candidates": 0,
         "seconds": None, "lip": None, "fav_stop": False}
NDX_STATE = {"last_run": None, "error": None, "skip": None, "ndx": None, "ndx_bar": None, "vxn": None, "markets": 0,
             "signals": 0, "taken": 0}
SERIES, BLOCKED = {}, {}  # series ticker -> info; order id -> block reason already logged (this process)
CATS = {"t": 0.0, "map": None}  # series -> (category, frequency), from one GET /series a day
LIP = {"t": 0.0, "tickers": None}  # market tickers with a live liquidity-reward program (None: not read yet)
clock = time.time


def on():
    """Off unless KALSHI_MAKER_ON=1 or the ON_FILE exists. Thomas started the 4-week paper test on 2026-12-17."""
    return os.environ.get("KALSHI_MAKER_ON") == "1" or os.path.exists(ON_FILE)


# ---------------------------------------------------------------- public data (read-only GETs)
def kget(path):
    lane = "ndx" if threading.current_thread().name == "kalshi_ndx" else "maker"  # each thread paces its own calls
    for i in range(4):
        wait = (NDX_PACE if lane == "ndx" else PACE) - (time.time() - kget.last.get(lane, 0))
        if wait > 0:
            time.sleep(wait)
        kget.last[lane] = time.time()
        STATE["calls"] += 1
        try:
            req = urllib.request.Request(KB + path, headers={"Accept": "application/json", "Accept-Encoding": "gzip",
                                                             "User-Agent": "linesmith paper tracker (read-only)"})
            with urllib.request.urlopen(req, timeout=30) as r:
                b = r.read()
                return json.loads(gzip.decompress(b) if r.headers.get("Content-Encoding") == "gzip" else b)
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                time.sleep(3 * (i + 1)); continue
            if e.code != 404:
                S.log(f"kalshi maker HTTP {e.code} {path.split('?')[0]}")
            return None
        except Exception as e:
            S.log(f"kalshi maker {type(e).__name__}: {e} {path.split('?')[0]}"); time.sleep(3)
    return None
kget.last = {}


def yget(sym):
    """Yahoo 1-minute bars for today: ([(bar start, close)], meta), or ([], {})."""
    for i in range(2):
        try:
            req = urllib.request.Request(YH + urllib.parse.quote(sym) + "?interval=1m&range=1d",
                                         headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=15) as r:
                x = json.loads(r.read())["chart"]["result"][0]
            c = ((x.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
            return sorted((t, v) for t, v in zip(x.get("timestamp") or [], c) if v is not None), x.get("meta") or {}
        except Exception as e:
            if i:
                S.log(f"kalshi ndx yahoo {sym} {type(e).__name__}: {e}")
            time.sleep(2)
    return [], {}


def markets(tickers):
    """{ticker: market} for these tickers, open or settled, 50 a call."""
    out, tk = {}, sorted(set(tickers))
    for i in range(0, len(tk), 50):
        d = kget("/markets?limit=100&tickers=" + ",".join(urllib.parse.quote(t) for t in tk[i:i + 50]))
        for m in (d or {}).get("markets") or []:
            out[m["ticker"]] = m
    return out


def trades_since(ticker, t_from, t_to):
    out, cur = [], ""
    for _ in range(20):
        d = kget(f"/markets/trades?ticker={urllib.parse.quote(ticker)}&limit=1000&min_ts={int(t_from)}"
                 f"&max_ts={int(t_to) + 1}" + (f"&cursor={urllib.parse.quote(cur)}" if cur else ""))
        if d is None:
            return None
        out += d.get("trades") or []
        cur = d.get("cursor")
        if not cur or not d.get("trades"):
            break
    return out


def series_cats(now):
    """{series ticker: (category, frequency)} for every Kalshi series, one GET /series, re-read daily. Lets the scan skip
    Sports / Elections / fast series before any per-series lookup. A failed read keeps the last good map."""
    if CATS["map"] is not None and now - CATS["t"] < 86400:
        return CATS["map"]
    d = kget("/series")
    if d and d.get("series"):
        CATS.update(t=now, map={x["ticker"]: (x.get("category") or "", x.get("frequency") or "") for x in d["series"]})
    return CATS["map"] or {}


def scan(budget):
    """Open markets whose scheduled close is within CLOSE_CAP (Kalshi filters by max_close_ts, so only today's and
    tomorrow's markets come back: about 17 pages of 1,000), up to PAGES pages a cycle, carrying on from where the last
    cycle stopped. Grouped by event as {event_ticker, series_ticker (the event ticker's prefix), category, markets}:
    yields (time read, events)."""
    cats = series_cats(budget["t0"])
    for _ in range(PAGES):
        if clock() - budget["t0"] > BUDGET:
            break
        cur = STATE["cursor"]
        d = kget(f"/markets?status=open&limit=1000&mve_filter=exclude&max_close_ts={int(budget['t0'] + CLOSE_CAP)}"
                 + (f"&cursor={urllib.parse.quote(cur)}" if cur else ""))
        if d is None:
            STATE["cursor"] = ""  # a bad cursor would stall the sweep: start over
            break
        STATE["pages"] += 1
        STATE["cursor"] = d.get("cursor") or ""
        evs = {}
        for m in d.get("markets") or []:
            et = m.get("event_ticker") or ""
            if et not in evs:
                st = et.split("-")[0]
                cat, freq = cats.get(st, ("", ""))
                evs[et] = {"event_ticker": et, "series_ticker": st, "category": cat, "frequency": freq, "markets": []}
            evs[et]["markets"].append(m)
        yield clock(), list(evs.values())
        if not STATE["cursor"] or not d.get("markets"):
            STATE["sweeps"] += 1
            STATE["cursor"] = ""
            break


def lip_tickers(now):
    """Markets with a live liquidity-reward program (GET /incentive_programs), re-read every LIP_EVERY. A failed read
    keeps the last good set; None until one read has worked."""
    if LIP["tickers"] is not None and now - LIP["t"] < LIP_EVERY:
        return LIP["tickers"]
    out, cur = set(), ""
    for _ in range(LIP_PAGES):
        d = kget("/incentive_programs?status=active&limit=1000" + (f"&cursor={urllib.parse.quote(cur)}" if cur else ""))
        if d is None:
            return LIP["tickers"]
        ps = d.get("incentive_programs") or []
        for p in ps:
            try:
                live = S.ts(p["start_date"]) <= now < S.ts(p["end_date"])
            except (KeyError, TypeError, ValueError):
                live = True  # listed as active without usable dates: treat as live
            if p.get("incentive_type") == "liquidity" and p.get("market_ticker") and live:
                out.add(p["market_ticker"])
        cur = d.get("next_cursor") or d.get("cursor")
        if not cur or not ps:
            break
    LIP.update(t=now, tickers=out)
    return out


def load_series():
    if not SERIES and os.path.exists(SERIES_FILE):
        try:
            with open(SERIES_FILE, encoding="utf-8") as f:
                SERIES.update(json.load(f))
        except (OSError, ValueError):
            pass


def save_series():
    os.makedirs(S.TRACK, exist_ok=True)
    with open(SERIES_FILE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(SERIES, f)
    os.replace(SERIES_FILE + ".tmp", SERIES_FILE)


def series(tk, now, budget):
    """Frequency, fees and volume of a series (cached SERIES_TTL; at most budget['series'] new lookups a cycle)."""
    s = SERIES.get(tk)
    if (s and now - s["t"] < SERIES_TTL) or budget["series"] <= 0:
        return s
    budget["series"] -= 1
    x = (kget(f"/series/{urllib.parse.quote(tk)}?include_volume=true") or {}).get("series")
    if not x:
        return s
    s = {"t": now, "frequency": x.get("frequency") or "", "category": x.get("category") or "",
         "fee_type": x.get("fee_type") or "quadratic", "fee_mult": num(x.get("fee_multiplier"), 1.0),
         "volume": num(x.get("volume_fp"))}
    SERIES[tk] = s
    return s


# ---------------------------------------------------------------- prices, selection, fees
def num(v, d=0.0):
    try:
        return float(v) if v not in ("", None) else d
    except (TypeError, ValueError):
        return d


def quote(m):
    """(YES bid, YES ask, mid, spread) from a market listing; a missing bid is 0, a missing ask 1."""
    b, a = num(m.get("yes_bid_dollars")), num(m.get("yes_ask_dollars")) or 1.0
    return b, a, round((a + b) / 2, 4), round(a - b, 2)


def bid(m, side):
    """Best bid to buy `side`: the YES bid, or the NO bid (= 1 - YES ask)."""
    if side == "yes":
        return num(m.get("yes_bid_dollars"))
    a = num(m.get("yes_ask_dollars"))
    return num(m.get("no_bid_dollars"), round(1 - a, 2) if a else 0.0)


def fav_side(e, m, now):
    """'fav_maker_no' or None from the listing alone (cheap: run before any series lookup). The research's rule: YES mid
    <= 10c on a real book (0 <= YES bid < YES ask, NO bid 0.5-99.5c), no spread filter; plus the 1-year close cap."""
    if e.get("category") in SKIP_CATS or (e.get("frequency") in FAST) \
            or e.get("category") in RECUR_SKIP \
            or m.get("status") not in ("active", "open") \
            or m.get("market_type", "binary") != "binary" or m.get("mve_collection_ticker"):
        return None
    b, a, mid, sp = quote(m)
    p = bid(m, "no")
    if not (0 <= b < a <= 1) or not (0.005 < p < 0.995) or mid > NO_MID_MAX + 1e-9:
        return None
    ct = m.get("close_time")
    if not ct or S.ts(ct) - now > CLOSE_CAP:
        return None
    return "fav_maker_no"


def one_off(m, s):
    """The universe: non-sports, non-election series with volume and a market with volume; one-off series, or recurring
    ones that aren't hourly / 15-minute or in RECUR_SKIP (since 2026-12-18, for today-and-tomorrow markets)."""
    return (bool(s) and s.get("category") not in SKIP_CATS and s["volume"] >= SERIES_MIN_VOL
            and num(m.get("volume_fp")) >= MIN_VOL
            and s.get("category") not in RECUR_SKIP and (s["frequency"] in ONE_OFF or s["frequency"] not in FAST))


def gas_side(m, now):
    """Side to bid on a weekly gas strike, or None: 24-48 h before its scheduled close, best bid 80-95c."""
    left = S.ts(m["close_time"]) - now
    if m.get("status") not in ("active", "open") or not (GAS_HOURS[0] * 3600 <= left <= GAS_HOURS[1] * 3600):
        return None
    for side in ("yes", "no"):
        if GAS_BID[0] - 1e-9 <= bid(m, side) < GAS_BID[1] - 1e-9:
            return side
    return None


def rate(fee_type, mult):
    return MAKER * num(mult, 1.0) if fee_type == "quadratic_with_maker_fees" else 0.0


def fee(p, n, r):
    return math.ceil(round(100 * r * n * p * (1 - p), 6)) / 100 if n > 0 and r > 0 else 0.0


# ---------------------------------------------------------------- order logs
def load(path=None):
    path = path or ORDERS
    if not os.path.exists(path):
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        return {r["id"]: r for r in csv.DictReader(f)}


def save(rows, path=None, cols=None):
    path, cols = path or ORDERS, cols or COLS
    os.makedirs(S.TRACK, exist_ok=True)
    with open(path + ".tmp", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in sorted(rows.values(), key=lambda r: (r["placed_at"], r["id"])):
            w.writerow({c: r.get(c, "") for c in cols})
    os.replace(path + ".tmp", path)


ALOCK = threading.Lock()


def act(now, rid, action, **kw):
    os.makedirs(S.TRACK, exist_ok=True)
    with ALOCK, open(ACTIONS, "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": S.iso(now), "id": rid, "action": action, **kw}) + "\n")


def killed():
    return os.environ.get("KALSHI_MAKER_OFF") == "1" or os.path.exists(KILL)


def set_kill(on):
    os.makedirs(S.TRACK, exist_ok=True)
    if on:
        with open(KILL, "w") as f:
            f.write(S.iso(time.time()))
    elif os.path.exists(KILL):
        os.remove(KILL)
    return killed()


def expo(r):
    """Money an order ties up: its unsettled filled contracts at cost, plus its resting contracts at the bid + fee."""
    if r.get("result"):
        return 0.0
    p, left = num(r["price"]), num(r["qty"]) - num(r["filled"]) if r["status"] == "resting" else 0.0
    return num(r["cost"]) + left * p * (1 + rate(r["fee_type"], r["fee_mult"]) * (1 - p))


def risk(rows):
    pl = sum(num(r["profit"]) for r in rows.values() if r.get("result") in ("win", "loss", "void"))
    bank, by = BANKROLL + pl, {}
    for r in rows.values():
        by[r["ticker"]] = by.get(r["ticker"], 0.0) + expo(r)
    return {"bankroll": round(bank, 2), "start": BANKROLL, "pl": round(pl, 2), "market_cap": round(MARKET_CAP * bank, 2),
            "total_cap": round(TOTAL_CAP * bank, 2), "exposure": by, "open_exposure": round(sum(by.values()), 2),
            "killed": killed()}


def stop_check(rows):
    """The report's pre-set stop for fav_maker_no: STOP once STOP_N settled conservative fills lose more than STOP_RATE."""
    g = [r for r in rows if r["strategy"] == "fav_maker_no" and num(r["filled"]) > 0
         and r.get("result") in ("win", "loss", "void")]
    lost = sum(r["result"] == "loss" for r in g)
    bad = len(g) >= STOP_N and lost / len(g) > STOP_RATE
    return {"flag": "STOP" if bad else "ok", "settled_fills": len(g), "losses": lost,
            "loss_rate": round(100 * lost / len(g), 2) if g else None,
            "rule": f"STOP when the loss rate is above {100 * STOP_RATE:g}% after {STOP_N} settled fills"}


def place(rows, c, rk, now):
    """Record one paper bid after the risk checks; None (and one logged block) if it doesn't fit."""
    m, side, strat, s = c["m"], c["side"], c["strategy"], c["s"] or {}
    rid, p = f"{strat}|{m['ticker']}", bid(m, side)
    need = QTY * p * (1 + rate(s.get("fee_type"), s.get("fee_mult")) * (1 - p))
    why = ("kill switch" if rk["killed"] else
           "per-market cap" if rk["exposure"].get(m["ticker"], 0) + need > rk["market_cap"] + 1e-9 else
           "total cap" if rk["open_exposure"] + need > rk["total_cap"] + 1e-9 else None)
    if why:
        if BLOCKED.get(rid) != why:
            BLOCKED[rid] = why
            act(now, rid, "block", reason=why, strategy=strat, ticker=m["ticker"], side=side, price=p)
        return None
    BLOCKED.pop(rid, None)
    b, a, mid, sp = quote(m)
    t = S.iso(math.ceil(c["t"]))  # fills count only from trades after this second
    e = c["e"]
    r = {"id": rid, "strategy": strat, "placed_at": t, "category": e.get("category") or s.get("category") or "",
         "series": e.get("series_ticker", ""), "event": e.get("event_ticker", m.get("event_ticker", "")),
         "ticker": m["ticker"], "title": (m.get("title") or e.get("title") or "")[:200], "side": side, "price": p,
         "qty": QTY, "yes_bid": b, "yes_ask": a, "mid": mid, "spread": sp, "volume": num(m.get("volume_fp")),
         "close_time": m.get("close_time", ""), "fee_type": s.get("fee_type", ""), "fee_mult": s.get("fee_mult", ""),
         "status": "resting", "filled": 0.0, "cost": 0.0, "fees": 0.0, "opt": 0, "opt_filled": 0.0, "opt_cost": 0.0,
         "last_check": t, "last_vol": num(m.get("volume_fp")), "last_mid": mid}
    rows[rid] = r
    rk["exposure"][m["ticker"]] = rk["exposure"].get(m["ticker"], 0) + need
    rk["open_exposure"] += need
    act(now, rid, "place", strategy=strat, ticker=m["ticker"], side=side, price=p, qty=QTY, mid=mid, spread=sp,
        bankroll=rk["bankroll"])
    return r


def fill(r, trades, upto, now):
    """Fill a resting bid from public trades printed after the last look, up to `upto`: conservative from prints
    strictly through our price, optimistic from those plus prints at our price."""
    t0, p, side = S.ts(r["last_check"]), num(r["price"]), r["side"]
    fr = rate(r["fee_type"], r["fee_mult"])
    left, oleft = num(r["qty"]) - num(r["filled"]), num(r["qty"]) - num(r["opt_filled"])
    for t in sorted(trades, key=lambda t: t["created_time"]):
        if not (t0 < S.ts(t["created_time"]) <= upto):
            continue
        y = num(t.get("yes_price_dollars"))
        px = y if side == "yes" else num(t.get("no_price_dollars"), round(1 - y, 4))
        n = num(t.get("count_fp", t.get("count")))
        if n <= 0:
            continue
        through, at = px < p - 1e-9, abs(px - p) < 1e-9
        if through and left > 0:
            k = round(min(left, n), 2)
            f = fee(p, k, fr)
            r["filled"], r["cost"] = round(num(r["filled"]) + k, 2), round(num(r["cost"]) + k * p + f, 2)
            r["fees"] = round(num(r["fees"]) + f, 2)
            left -= k
            act(now, r["id"], "fill", qty=k, price=p, print_price=px, at=t["created_time"])
        if (through or at) and oleft > 0:
            k = round(min(oleft, n), 2)
            r["opt_filled"] = round(num(r["opt_filled"]) + k, 2)
            r["opt_cost"] = round(num(r["opt_cost"]) + k * p + fee(p, k, fr), 2)
            r["opt"] = 1
            oleft -= k
            if at:
                act(now, r["id"], "opt_fill", qty=k, price=p, at=t["created_time"])
    r["last_check"] = S.iso(upto)
    if left <= 1e-9:
        r["status"], r["closed_at"] = "filled", S.iso(now)


def cancel(r, now, why):
    r["status"], r["note"], r["closed_at"] = "cancelled", why, S.iso(now)
    act(now, r["id"], "cancel", reason=why, filled=num(r["filled"]), opt_filled=num(r["opt_filled"]), mid=r["last_mid"])


def manage(rows, mk, now, kill, budget, t_mk, upto):
    """Resting bids, oldest look first: fill from trades since the last look (only if the market traded since), then
    cancel on the kill switch, a closed market, or the mid rule. An order not looked at this cycle waits."""
    t_mk, upto = int(t_mk), int(upto)
    for r in sorted([r for r in rows.values() if r["status"] == "resting"], key=lambda r: r["last_check"]):
        m = mk.get(r["ticker"])
        if m is None:
            continue
        vol = num(m.get("volume_fp"))
        if vol == num(r["last_vol"], -1):  # nothing traded since the last look
            r["last_check"] = S.iso(max(t_mk, S.ts(r["last_check"])))
        elif budget["trades"] > 0 and clock() - budget["t0"] <= BUDGET:
            budget["trades"] -= 1
            tr = trades_since(r["ticker"], S.ts(r["last_check"]), upto)
            if tr is None:
                continue
            fill(r, tr, upto, now)
            r["last_vol"] = vol
        else:
            continue
        r["last_mid"] = quote(m)[2]
        if r["status"] != "resting":
            continue
        if kill:
            cancel(r, now, "kill switch")
        elif m.get("status") in CLOSED:
            cancel(r, now, "market closed")
        elif r["strategy"] == "fav_maker_no" and r["last_mid"] > NO_CANCEL + 1e-9:
            cancel(r, now, f"mid above {round(100 * NO_CANCEL)}c")
        elif r["strategy"] == "fav_maker_no" and r.get("close_time") and S.ts(r["close_time"]) - now > CLOSE_CAP:
            cancel(r, now, f"closes after {round(CLOSE_CAP / 3600)} h")


def grade_due(r, now):
    return (not r.get("result") and r["status"] != "resting" and (num(r["filled"]) or num(r["opt_filled"]))
            and (not r.get("graded_at") or now - S.ts(r["graded_at"]) >= GRADE_EVERY))


def settle_value(m, side):
    """What one contract of `side` paid: (value, 'win'/'loss'/'void'), or None if the market hasn't settled."""
    res = m.get("result")
    if res in ("yes", "no"):
        return (1.0, "win") if res == side else (0.0, "loss")
    if m.get("status") in ("settled", "finalized") and res:
        sv = num(m.get("settlement_value_dollars"), 0.5)
        return (sv if side == "yes" else 1 - sv), "void"
    return None


def grade(rows, mk, now):
    """Unfilled closed orders: 'unfilled'. Filled ones: Kalshi's result once settled (checked every GRADE_EVERY)."""
    n = 0
    for r in rows.values():
        if r.get("result") or r["status"] == "resting":
            continue
        if not num(r["filled"]) and not num(r["opt_filled"]):
            r.update(result="unfilled", payout=0.0, profit=0.0, opt_profit=0.0, graded_at=S.iso(now))
            act(now, r["id"], "grade", result="unfilled", profit=0.0)
            n += 1
            continue
        m = mk.get(r["ticker"])
        if not m or not grade_due(r, now):
            continue
        sv = settle_value(m, r["side"])
        if not sv:
            r["graded_at"] = S.iso(now)  # looked, not settled yet: again in GRADE_EVERY
            continue
        v, r["result"] = sv
        r["payout"] = round(num(r["filled"]) * v, 2)
        r["profit"] = round(r["payout"] - num(r["cost"]), 2)
        r["opt_profit"] = round(num(r["opt_filled"]) * v - num(r["opt_cost"]), 2)
        r["graded_at"] = S.iso(now)
        act(now, r["id"], "grade", result=r["result"], profit=r["profit"], opt_profit=r["opt_profit"])
        n += 1
    return n


# ---------------------------------------------------------------- one maker cycle
def rescale(rows, now):
    """Orders placed at a bigger size (the $30,000 bankroll) shrink to QTY: unfilled resting ones to QTY, partly filled
    ones to what has filled if that is more. Filled, cancelled and settled orders keep their history."""
    n = 0
    for r in rows.values():
        if r["status"] == "resting" and num(r["qty"]) > QTY:
            q = max(QTY, math.ceil(num(r["filled"]) - 1e-9))
            if q < num(r["qty"]):
                act(now, r["id"], "resize", qty_from=r["qty"], qty_to=q, why=f"bankroll ${BANKROLL:,.0f}")
                r["qty"], n = q, n + 1
    return n


def run():
    if not on():
        STATE["skip"] = "off (KALSHI_MAKER_ON is not 1)"
        return []
    now = clock()
    rows, kill = load(), killed()
    if rescale(rows, now):
        save(rows)
    load_series()
    budget = {"series": SERIES_LOOKUPS, "trades": TRADE_CHECKS, "t0": now}
    # 1. orders already on the book (and filled ones due a settlement check): one batched market read
    t_mk = clock()
    mk = markets([r["ticker"] for r in rows.values() if r["status"] == "resting" or grade_due(r, now)])
    manage(rows, mk, now, kill, budget, t_mk, clock())
    g = grade(rows, mk, now)
    # 2. new bids: the gas ladder, then NO longshots from this cycle's listing pages
    rk = risk(rows)
    rk["killed"] = kill
    stop = stop_check(rows.values())["flag"] == "STOP"
    lip = None if kill or stop else lip_tickers(now)
    STATE.update(fav_stop=stop, lip=None if lip is None else len(lip), skip=None)
    per_event = {}
    for r in rows.values():
        per_event[(r["strategy"], r["event"])] = per_event.get((r["strategy"], r["event"]), 0) + 1
    cands = []
    d = kget(f"/events?status=open&limit=200&series_ticker={GAS}&with_nested_markets=true")
    t_gas = clock()
    for e in (d or {}).get("events") or []:
        for m in e.get("markets") or []:
            side = gas_side(m, now)
            if side:
                cands.append({"strategy": "gas_weekly", "e": e, "m": m, "side": side, "t": t_gas,
                              "s": series(GAS, now, budget)})
    for t, evs in scan(budget):
        for e in evs:
            for m in e.get("markets") or []:
                strat = fav_side(e, m, now)
                if not strat or f"{strat}|{m['ticker']}" in rows:
                    continue
                if not kill and (stop or lip is None or m["ticker"] in lip):  # pre-set stop / LIP unknown / LIP market
                    continue
                s = series(e.get("series_ticker", ""), now, budget)
                if one_off(m, s):
                    cands.append({"strategy": strat, "e": e, "m": m, "side": "no", "t": t, "s": s})
    STATE["candidates"] = len(cands)
    placed = []
    for c in sorted(cands, key=lambda c: STRATS.index(c["strategy"])):
        rid, ek = f"{c['strategy']}|{c['m']['ticker']}", (c["strategy"], c["e"].get("event_ticker", ""))
        if rid in rows or (c["strategy"] != "gas_weekly" and per_event.get(ek, 0) >= EVENT_MAX):
            continue
        r = place(rows, c, rk, now)
        if r:
            per_event[ek] = per_event.get(ek, 0) + 1
            placed.append(r)
    save(rows)
    save_series()
    STATE.update(last_run=S.iso(now), error=None, seconds=round(clock() - now, 1))
    if placed or g:
        S.log(f"kalshi maker paper: {len(placed)} bids, {g} graded, {len(cands)} candidates")
    return placed


# ---------------------------------------------------------------- ndx_hourly (taker, own 60 s thread)
def cash_hours(now):
    t = S.et(now)
    return t.weekday() < 5 and (9, 30) <= (t.hour, t.minute) < (16, 0)


def last_bar(bars, now):
    """(close time, close) of the latest 1-minute bar that has completed by `now`, or None."""
    done = [(t + 60, c) for t, c in bars if t + 60 <= now]
    return done[-1] if done else None


def level(now):
    """({S, t (its bar's close time), vxn, prev}, None) from Yahoo, or (None, why it can't be used)."""
    nb, meta = yget("^NDX")
    s = last_bar(nb, now)
    if not s:
        return None, "no NDX bar"
    if now - s[0] > NDX_MAX_AGE:
        return None, f"NDX bar {int(now - s[0])} s old"
    v = last_bar(yget("^VXN")[0], now)
    if not v or now - v[0] > VXN_MAX_AGE or v[1] <= 0:
        return None, "no fresh VXN"
    return {"S": s[1], "t": s[0], "vxn": v[1], "prev": num(meta.get("chartPreviousClose") or meta.get("previousClose"))}, None


def p_above(S_, K, sig, tau):
    if tau <= 0:
        return float(S_ >= K)
    return 0.5 * (1 + math.erf(math.log(S_ / K) / (sig * math.sqrt(tau)) / math.sqrt(2)))


def ndx_fair(m, S_, sig, tau):
    """Driftless digital fair price of YES (leads/scripts/ndx_rows.py), or None for a strike it can't price."""
    st, k1, k2 = m.get("strike_type"), m.get("floor_strike"), m.get("cap_strike")
    if st in ("greater", "greater_or_equal") and k1 is not None:
        return p_above(S_, float(k1), sig, tau)
    if st in ("less", "less_or_equal") and k2 is not None:
        return 1 - p_above(S_, float(k2), sig, tau)
    if st == "between" and k1 is not None and k2 is not None:
        return p_above(S_, float(k1), sig, tau) - p_above(S_, float(k2) + 0.01, sig, tau)
    return None


def ndx_signal(b, a, f):
    """(side, price, edge) or None: YES at the ask when fair - ask > 5c, else NO at 1 - bid when bid - fair > 5c
    (finance/scripts/evalrows.py 'taker'). The edge is before the fee unless NDX_EDGE_AFTER_FEE."""
    for side, p, e, ok in (("yes", a, f - a, a < 1), ("no", round(1 - b, 4), b - f, b > 0)):
        if ok and (e - (fee(p, 100, TAKER) / 100 if NDX_EDGE_AFTER_FEE else 0)) > NDX_EDGE:
            return side, p, e
    return None


def book(tk):
    """(best YES bid, its size, best NO bid, its size) from the public order book, or None."""
    d = kget(f"/markets/{urllib.parse.quote(tk)}/orderbook")
    if d is None:
        return None
    ob = d.get("orderbook_fp") or d.get("orderbook") or {}

    def best(levels):
        lv = [(num(p), num(q)) for p, q in (levels or []) if num(q) > 0]
        return max(lv) if lv else (0.0, 0.0)
    return best(ob.get("yes_dollars")) + best(ob.get("no_dollars"))


def ndx_markets(now):
    """Open KXNASDAQ100U markets closing inside the entry window (None if the listing can't be read)."""
    out, cur = [], ""
    for _ in range(5):
        d = kget(f"/markets?series_ticker={NDX}&status=open&limit=1000&min_close_ts={int(now + NDX_LEFT[0])}"
                 f"&max_close_ts={int(now + NDX_LEFT[1]) + 1}" + (f"&cursor={urllib.parse.quote(cur)}" if cur else ""))
        if d is None:
            return None if not out else out
        out += d.get("markets") or []
        cur = d.get("cursor")
        if not cur or not d.get("markets"):
            break
    return out


def load_days():
    try:
        with open(NDX_DAYS, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def note_day(day, lv, now):
    d = load_days()
    if lv["prev"] > 0:
        d[day] = {"prev": lv["prev"], "last": lv["S"], "t": S.iso(now)}
        os.makedirs(S.TRACK, exist_ok=True)
        with open(NDX_DAYS + ".tmp", "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(NDX_DAYS + ".tmp", NDX_DAYS)


def ndx_grade(rows, now):
    """Entries whose market has closed: Kalshi's result once settled (looked at every NDX_GRADE_EVERY)."""
    due = [r for r in rows.values() if not r.get("result") and now >= S.ts(r["close_time"])
           and (not r.get("graded_at") or now - S.ts(r["graded_at"]) >= NDX_GRADE_EVERY)]
    if not due:
        return 0
    mk, n = markets([r["ticker"] for r in due]), 0
    for r in due:
        m = mk.get(r["ticker"])
        sv = settle_value(m, r["side"]) if m else None
        r["graded_at"] = S.iso(now)
        if not sv:
            continue
        v, r["result"] = sv
        r["final_volume"] = num(m.get("volume_fp"))  # the research only kept strikes that ended with 500+ traded
        r["payout"] = round(num(r["qty"]) * v, 2)
        r["profit"] = round(r["payout"] - num(r["cost"]), 2)
        act(now, r["id"], "ndx_grade", result=r["result"], profit=r["profit"])
        n += 1
    return n


def ndx_run():
    """One ndx_hourly cycle: grade, then (cash hours, fresh NDX, no kill switch) take the ask where the model is 5c+ off."""
    if not on():
        NDX_STATE["skip"] = "off (KALSHI_MAKER_ON is not 1)"
        return []
    now = clock()
    rows = load(NDX_ORDERS)
    g = ndx_grade(rows, now)
    placed, lv, n_m, n_sig = [], None, 0, 0
    why = "kill switch" if killed() else None if cash_hours(now) else "outside US cash hours"
    if not why:
        lv, why = level(now)
    if not why:
        day = S.et(now).strftime("%Y-%m-%d")
        note_day(day, lv, now)
        ms = ndx_markets(now)
        why = "no Kalshi listing" if ms is None else None
        sig = lv["vxn"] / 100 / math.sqrt(252 * 390)
        cands = []
        for m in ms or []:
            if f"ndx_hourly|{m['ticker']}" in rows or m.get("status") not in ("active", "open") or not m.get("close_time"):
                continue
            ct = S.ts(m["close_time"])
            if not (NDX_LEFT[0] <= ct - now <= NDX_LEFT[1]):
                continue
            n_m += 1
            f = ndx_fair(m, lv["S"], sig, (ct - lv["t"]) / 60)
            s = None if f is None else ndx_signal(*quote(m)[:2], f)
            if s:
                cands.append((s[2], m, f, ct))
        n_sig = len(cands)
        for _, m, f, ct in sorted(cands, key=lambda c: -c[0])[:NDX_BOOKS]:
            bk = book(m["ticker"])
            if bk is None:
                continue
            yb, ys, nb, ns = bk
            b, a = yb, (round(1 - nb, 4) if nb > 0 else 1.0)
            s = ndx_signal(b, a, f)  # checked again on the book
            if not s:
                continue
            side, p, e = s
            shown = ns if side == "yes" else ys  # YES ask = the best NO bid's size, NO ask = the best YES bid's
            q = math.floor(min(NDX_QTY, shown) + 1e-9)
            if q < 1:
                continue
            fe = fee(p, q, TAKER)
            rid = f"ndx_hourly|{m['ticker']}"
            r = {"id": rid, "strategy": "ndx_hourly", "placed_at": S.iso(now), "day": day,
                 "event": m.get("event_ticker", ""), "ticker": m["ticker"], "strike_type": m.get("strike_type", ""),
                 "floor": m.get("floor_strike", ""), "cap": m.get("cap_strike", ""), "close_time": m["close_time"],
                 "minutes_left": round((ct - now) / 60, 1), "side": side, "price": p, "qty": q, "shown": shown,
                 "fair": round(f, 4), "edge": round(e, 4), "net_edge": round(e - fe / q, 4), "fees": fe,
                 "cost": round(q * p + fe, 2), "yes_bid": b, "yes_ask": a, "volume": num(m.get("volume_fp")), "ndx": lv["S"], "ndx_bar": S.iso(lv["t"]),
                 "ndx_age": int(now - lv["t"]), "vxn": lv["vxn"], "tau_min": round((ct - lv["t"]) / 60, 2)}
            rows[rid] = r
            placed.append(r)
            act(now, rid, "ndx_take", ticker=m["ticker"], side=side, price=p, qty=q, shown=shown, fair=r["fair"],
                edge=r["edge"], ndx=lv["S"])
    if rows:
        save(rows, NDX_ORDERS, NDX_COLS)
    if placed or g:
        S.log(f"kalshi ndx paper: {len(placed)} entries, {g} graded")
    NDX_STATE.update(last_run=S.iso(now), error=None, skip=why, markets=n_m, signals=n_sig,
                     taken=NDX_STATE["taken"] + len(placed), ndx=lv and lv["S"],
                     ndx_bar=lv and S.iso(lv["t"]), vxn=lv and lv["vxn"])
    return placed


# ---------------------------------------------------------------- threads
def loop():
    time.sleep(60)  # let the dashboard start first
    while True:
        t0 = time.time()
        try:
            run()
        except Exception as e:
            STATE["error"] = f"{type(e).__name__}: {e}"
            S.log("kalshi maker crashed: " + traceback.format_exc().replace("\n", " | "))
        time.sleep(max(60, EVERY - (time.time() - t0)))


def ndx_loop():
    time.sleep(90)
    while True:
        t0 = time.time()
        try:
            ndx_run()
        except Exception as e:
            NDX_STATE["error"] = f"{type(e).__name__}: {e}"
            S.log("kalshi ndx crashed: " + traceback.format_exc().replace("\n", " | "))
        time.sleep(max(5, NDX_EVERY - (time.time() - t0)))


SCALED = os.path.join(S.TRACK, "kalshi_maker_scaled.json")
CUTOVER = "2026-12-17T18:53"  # orders placed before this were sized for the $30,000 bankroll (100 contracts)
MAKER_SIZE = ("filled", "cost", "fees", "opt_filled", "opt_cost", "payout", "profit", "opt_profit")
NDX_SIZE = ("qty", "fees", "cost", "payout", "profit")


def migrate_scale(now=None):
    """Once (marker file SCALED): every order placed before CUTOVER at the old 100-contract size is scaled by QTY / 100
    (3/100 at $1,000), fills, cost, fees and P/L alike, so the whole paper record reads at the $1,000 bankroll (Thomas,
    2026-12-17: "scale everything on the paper track to match"). ROI and win rates don't change. Resting orders end
    at QTY contracts. Runs before the threads start, so nothing else writes the files meanwhile."""
    if QTY >= 100 or os.path.exists(SCALED):
        return None
    f, now, fx = QTY / 100, now or clock(), lambda v: round(num(v) * QTY / 100, 4) if v not in ("", None) else v
    rows, nrows, n, nn = load(), load(NDX_ORDERS), 0, 0
    for r in rows.values():
        if r["placed_at"] >= CUTOVER:
            continue
        for c in MAKER_SIZE:
            r[c] = fx(r.get(c))
        r["qty"] = QTY if r["status"] == "resting" else fx(r["qty"])
        n += 1
    for r in nrows.values():
        if r["placed_at"] >= CUTOVER:
            continue
        for c in NDX_SIZE:
            r[c] = fx(r.get(c))
        nn += 1
    if rows:
        save(rows)
    if nrows:
        save(nrows, NDX_ORDERS, NDX_COLS)
    act(now, "all", "scale", factor=f, maker_orders=n, ndx_entries=nn, why=f"bankroll ${BANKROLL:,.0f}")
    with open(SCALED, "w", encoding="utf-8") as fo:
        json.dump({"t": S.iso(now), "factor": f, "maker_orders": n, "ndx_entries": nn}, fo)
    return n, nn


def start():
    """Starts both threads, only when KALSHI_MAKER_ON=1. Returns whether it started them."""
    if not on():
        S.log("kalshi maker paper: off (KALSHI_MAKER_ON is not 1), not started")
        return False
    try:
        m = migrate_scale()
        if m:
            S.log(f"kalshi maker paper: scaled {m[0]} orders and {m[1]} Nasdaq entries to the ${BANKROLL:,.0f} bankroll")
    except Exception as e:
        S.log(f"kalshi maker paper: scale migration failed: {e}")
    S.log("kalshi maker paper: start")
    threading.Thread(target=loop, daemon=True, name="kalshi_maker").start()
    threading.Thread(target=ndx_loop, daemon=True, name="kalshi_ndx").start()
    return True


# ---------------------------------------------------------------- dashboard
def summarise(rs):
    """One maker strategy: orders, fills (conservative and optimistic), settled record, P/L, ROI on cost, exposure."""
    f = [r for r in rs if num(r["filled"]) > 0]
    g = [r for r in f if r.get("result") in ("win", "loss", "void")]
    o = [r for r in rs if num(r["opt_filled"]) > 0]
    og = [r for r in o if r.get("result") in ("win", "loss", "void")]
    cost, pl = sum(num(r["cost"]) for r in g), sum(num(r["profit"]) for r in g)
    ocost, opl = sum(num(r["opt_cost"]) for r in og), sum(num(r["opt_profit"]) for r in og)
    w, l = sum(r["result"] == "win" for r in g), sum(r["result"] == "loss" for r in g)
    done = [r for r in rs if r["status"] != "resting"]
    return {"orders": len(rs), "resting": len(rs) - len(done), "cancelled": sum(r["status"] == "cancelled" for r in rs),
            "filled": len(f), "contracts": round(sum(num(r["filled"]) for r in rs), 2),
            "fill_rate": round(100 * sum(num(r["filled"]) > 0 for r in done) / len(done), 1) if done else None,
            "opt_filled": len(o), "settled": len(g), "record": f"{w}-{l}", "staked": round(cost, 2),
            "pl": round(pl, 2), "roi": round(100 * pl / cost, 1) if cost else None, "opt_settled": len(og),
            "opt_staked": round(ocost, 2), "opt_pl": round(opl, 2), "opt_roi": round(100 * opl / ocost, 1) if ocost else None,
            "open_exposure": round(sum(expo(r) for r in rs), 2)}


def ndx_summary(rs):
    """ndx_hourly entries: settled record, contracts, P/L, P/L per contract (cents) and ROI on cost."""
    g = [r for r in rs if r.get("result") in ("win", "loss", "void")]
    n, cost, pl = sum(num(r["qty"]) for r in g), sum(num(r["cost"]) for r in g), sum(num(r["profit"]) for r in g)
    return {"entries": len(rs), "contracts": round(sum(num(r["qty"]) for r in rs), 2), "open": len(rs) - len(g),
            "settled": len(g), "record": f"{sum(r['result'] == 'win' for r in g)}-{sum(r['result'] == 'loss' for r in g)}",
            "settled_contracts": round(n, 2), "staked": round(cost, 2), "pl": round(pl, 2),
            "pl_per_contract_c": round(100 * pl / n, 2) if n else None, "roi": round(100 * pl / cost, 1) if cost else None,
            "avg_edge_c": round(100 * sum(num(r["edge"]) for r in rs) / len(rs), 2) if rs else None,
            "avg_shown": round(sum(num(r["shown"]) for r in rs) / len(rs), 1) if rs else None}


def ndx_view():
    rows, days = list(load(NDX_ORDERS).values()), load_days()

    def dirn(r):
        d = days.get(r.get("day")) or {}
        return "unknown" if not num(d.get("prev")) else "up" if num(d.get("last")) > num(d.get("prev")) else "down"
    by_day = {k: [r for r in rows if dirn(r) == k] for k in ("up", "down", "unknown")}
    return {"state": NDX_STATE, "all": ndx_summary(rows),
            "by_side": {s: ndx_summary([r for r in rows if r["side"] == s]) for s in ("yes", "no")},
            "by_day": {k: ndx_summary(v) for k, v in by_day.items()},
            "by_side_day": {f"{s}_{k}": ndx_summary([r for r in v if r["side"] == s])
                            for k, v in by_day.items() for s in ("yes", "no")},
            "net_edge_5c": ndx_summary([r for r in rows if num(r["net_edge"]) >= NDX_EDGE - 1e-9]),
            "final_volume_500": ndx_summary([r for r in rows if num(r.get("final_volume")) >= 500]),
            "days": days,
            "rules": {"edge": NDX_EDGE, "edge_after_fee": NDX_EDGE_AFTER_FEE, "minutes_left": [NDX_LEFT[0] / 60,
                      NDX_LEFT[1] / 60], "max_qty": NDX_QTY, "ndx_max_age_s": NDX_MAX_AGE, "every_s": NDX_EVERY,
                      "taker_fee": TAKER},
            "orders": sorted(rows, key=lambda r: r["placed_at"], reverse=True)[:500]}


def view(now=None):
    rows = list(load().values())
    rk = risk({r["id"]: r for r in rows})
    rk.pop("exposure")
    acts = []
    if os.path.exists(ACTIONS):
        with open(ACTIONS, encoding="utf-8") as f:
            acts = [json.loads(x) for x in f.readlines()[-300:] if x.strip()]
    stop = stop_check(rows)
    return {"paper": True, "on": on(),
            "status": "running" if on() else "off: set KALSHI_MAKER_ON=1 to run (Thomas: Kalshi trading stays stopped)",
            "state": STATE, "risk": rk, "blocked": len(BLOCKED), "stop": stop["flag"], "fav_maker_no_stop": stop,
            "by_strategy": [dict(strategy=s, **summarise([r for r in rows if r["strategy"] == s]),
                                 **({"stop": stop["flag"]} if s == "fav_maker_no" else {})) for s in STRATS],
            "all": summarise(rows),
            "rules": {"qty": QTY, "no_mid_max": NO_MID_MAX, "no_cancel": NO_CANCEL, "skip_categories": sorted(SKIP_CATS),
                      "skip_lip": True, "close_cap_days": CLOSE_CAP / 86400, "gas_bid": GAS_BID, "gas_hours": GAS_HOURS,
                      "event_max": EVENT_MAX, "market_cap_pct": 100 * MARKET_CAP, "total_cap_pct": 100 * TOTAL_CAP,
                      "maker_fee": MAKER, "stop": stop["rule"]},
            "ndx_hourly": ndx_view(),
            # every settled result, oldest first, for the cumulative P/L chart (the order lists below are capped)
            "settled": sorted([[r.get("graded_at") or r["placed_at"], r["strategy"], num(r["profit"])]
                               for r in rows + list(load(NDX_ORDERS).values())
                               if r.get("result") in ("win", "loss", "void")]),
            "orders": sorted(rows, key=lambda r: r["placed_at"], reverse=True)[:1000], "actions": acts[::-1]}
