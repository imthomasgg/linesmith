"""Kalshi maker paper tracker, PAPER ONLY (Thomas, 2026-12-17). It records the bids it would rest; it places none.
It holds no Kalshi credentials and makes no signed or write requests: only public GETs to Kalshi's market data.
It forward-tests the maker pockets found by the Kalshi research (kalshi-avenues/calibration and econ REPORT.md).
Each order is tagged with its strategy, so results split:
- fav_maker: favourites in one-off non-sports markets. Every EVERY (10 min) it reads open events (Kalshi's listing,
  with their markets) whose category is not in SKIP_CATS (Sports). One-off = the series' frequency is "one_off" or
  "custom", as the research split them (daily / weekly / monthly / quarterly / annual / hourly / fifteen_min series are
  recurring: scheduled closes, left out). As in the research sample, the series has SERIES_MIN_VOL+ contracts traded
  and the market MIN_VOL+ (both as of now). Where the YES mid is 90-95c and the spread 1-4c: a 100-contract (QTY)
  YES bid at the best YES bid. Cancelled when the YES mid falls below 88c. At most EVENT_MAX orders per event.
- fav_maker_no: the NO-side mirror. YES mid 5-10c, spread 1-4c: a NO bid at the best NO bid (1 - YES ask).
  Cancelled when the YES mid rises above 12c. Same series, volume and per-event rules.
  No look-ahead: nothing about a one-off market's close time is used to pick, order or cancel it (one-off markets can
  close early when YES happens, which is what biased the research's "N days before close" tests). Candidates are taken
  in Kalshi's own listing order.
- gas_weekly: the weekly AAA gas ladder (KXAAAGASW). 24-48 h before its close (a fixed weekly schedule, known in
  advance), the side whose best bid is 80-95c (80 <= bid < 95, as in the research) gets a 100-contract bid at that
  best bid. No price-based cancel (as in the research): it rests until the market closes.
Fills, all strategies: only from Kalshi's public trades printed after the bid was placed; the bid never moves.
- Conservative (filled, cost, profit): contracts that printed strictly through our price (YES bid at b: a YES print
  below b; NO bid: a NO print below it), whichever side was the taker, since such a print means every bid at our price
  was used up first. Capped at the order size. Fill price = our bid.
- Optimistic (opt_filled, opt_cost, opt_profit; opt flag): also counts prints at exactly our price (queue ignored).
- A resting order's trades are only fetched when its market's traded volume changed since the last look (saves calls).
- The unfilled rest is cancelled when the market closes. Filled contracts are held to settlement and graded from
  Kalshi's own result (yes / no; a settled market with another result is a void at its settlement value).
Fees: the series' own fee_type and fee_multiplier (GET /series/{S}). Makers pay 0.0175 x multiplier x contracts x
P (1-P), rounded up to the cent per fill, only on "quadratic_with_maker_fees" series; nothing otherwise.
Risk, shared by all strategies, on a paper bankroll (BANKROLL + settled conservative P/L). Exposure of an order =
cost of its unsettled filled contracts + its resting contracts at the bid (plus maker fee). Per market (all
strategies together) at most MARKET_CAP of the bankroll, in total at most TOTAL_CAP. One order per market per
strategy, always QTY contracts: an order that doesn't fit is not placed, logged once as a block, and may be placed
later when there is room. When the caps bind: gas_weekly first, then fav_maker, then fav_maker_no.
Kill switch (file KILL, env KALSHI_MAKER_OFF=1, or the dashboard's /api/kalshi_maker/kill): no new orders and every resting
order cancelled.
Load: one call at least PACE seconds after the last; per cycle at most PAGES listing pages (the scan carries on
where the last cycle stopped: a full sweep of Kalshi's ~90 pages takes a few cycles), SERIES_LOOKUPS new series
(cached on disk for SERIES_TTL) and TRADE_CHECKS trade pulls, and nothing new starts after BUDGET seconds.
Runs as one thread inside the dashboard (start()). Files: tracking/kalshi_maker_orders.csv (one row per order),
tracking/kalshi_maker_actions.jsonl (place, fill, opt_fill, cancel, block, grade), tracking/kalshi_maker_series.json
(series cache). view() feeds /api/kalshi_maker."""
import csv, gzip, json, math, os, sys, threading, time, traceback, urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import stale_lines as S

KB = "https://api.elections.kalshi.com/trade-api/v2"
ORDERS = os.path.join(S.TRACK, "kalshi_maker_orders.csv")
ACTIONS = os.path.join(S.TRACK, "kalshi_maker_actions.jsonl")
KILL = os.path.join(S.TRACK, "kalshi_maker_KILL")
SERIES_FILE = os.path.join(S.TRACK, "kalshi_maker_series.json")
STRATS = ["gas_weekly", "fav_maker", "fav_maker_no"]  # placement priority when the caps bind
SKIP_CATS = {"Sports"}
ONE_OFF = {"one_off", "custom"}
SERIES_MIN_VOL, MIN_VOL = 200000, 1000
FAV_MID, NO_MID, SPREAD = (0.90, 0.95), (0.05, 0.10), (0.01, 0.04)
FAV_CANCEL, NO_CANCEL = 0.88, 0.12
EVENT_MAX = 3
GAS, GAS_BID, GAS_HOURS = "KXAAAGASW", (0.80, 0.95), (24, 48)
QTY, MAKER = 100, 0.0175
BANKROLL = float(os.environ.get("KALSHI_MAKER_BANKROLL") or 30000)  # paper dollars (research: ~$30k tied up)
MARKET_CAP, TOTAL_CAP = 0.01, 1.0
EVERY, PACE, PAGES, SERIES_LOOKUPS, TRADE_CHECKS, BUDGET = 600, 1.0, 30, 60, 150, 300
SERIES_TTL, GRADE_EVERY = 7 * 86400, 3600
CLOSED = {"closed", "determined", "disputed", "amended", "finalized", "settled"}
COLS = ["id", "strategy", "placed_at", "category", "series", "event", "ticker", "title", "side", "price", "qty",
        "yes_bid", "yes_ask", "mid", "spread", "volume", "fee_type", "fee_mult", "status", "filled", "cost", "fees",
        "opt", "opt_filled", "opt_cost", "last_check", "last_vol", "last_mid", "closed_at", "note", "result",
        "payout", "profit", "opt_profit", "graded_at"]
STATE = {"last_run": None, "error": None, "cursor": "", "pages": 0, "sweeps": 0, "calls": 0, "candidates": 0,
         "seconds": None}
SERIES, BLOCKED = {}, {}  # series ticker -> info; order id -> block reason already logged (this process)
clock = time.time


# ---------------------------------------------------------------- Kalshi public data (read-only GETs)
def kget(path):
    for i in range(4):
        wait = PACE - (time.time() - kget.last)
        if wait > 0:
            time.sleep(wait)
        kget.last = time.time()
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
kget.last = 0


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


def scan(budget):
    """Up to PAGES pages of open events with their markets, carrying on from where the last cycle stopped:
    yields (time read, events)."""
    for _ in range(PAGES):
        if clock() - budget["t0"] > BUDGET:
            break
        cur = STATE["cursor"]
        d = kget("/events?status=open&limit=200&with_nested_markets=true"
                 + (f"&cursor={urllib.parse.quote(cur)}" if cur else ""))
        if d is None:
            STATE["cursor"] = ""  # a bad cursor would stall the sweep: start over
            break
        STATE["pages"] += 1
        STATE["cursor"] = d.get("cursor") or ""
        yield clock(), d.get("events") or []
        if not STATE["cursor"] or not d.get("events"):
            STATE["sweeps"] += 1
            STATE["cursor"] = ""
            break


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


def fav_side(e, m):
    """fav_maker / fav_maker_no / None from the price rules alone (cheap: run before any series lookup)."""
    if e.get("category") in SKIP_CATS or m.get("status") not in ("active", "open") \
            or m.get("market_type", "binary") != "binary":
        return None
    b, a, mid, sp = quote(m)
    if b <= 0 or not (SPREAD[0] - 1e-9 <= sp <= SPREAD[1] + 1e-9):
        return None
    if FAV_MID[0] - 1e-9 <= mid <= FAV_MID[1] + 1e-9:
        return "fav_maker"
    if NO_MID[0] - 1e-9 <= mid <= NO_MID[1] + 1e-9:
        return "fav_maker_no"
    return None


def one_off(m, s):
    """The research's universe: one-off series with real volume, a market with real volume."""
    return bool(s) and s["frequency"] in ONE_OFF and s["volume"] >= SERIES_MIN_VOL and num(m.get("volume_fp")) >= MIN_VOL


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


# ---------------------------------------------------------------- order log
def load():
    if not os.path.exists(ORDERS):
        return {}
    with open(ORDERS, newline="", encoding="utf-8") as f:
        return {r["id"]: r for r in csv.DictReader(f)}


def save(rows):
    os.makedirs(S.TRACK, exist_ok=True)
    with open(ORDERS + ".tmp", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        for r in sorted(rows.values(), key=lambda r: (r["placed_at"], r["id"])):
            w.writerow({c: r.get(c, "") for c in COLS})
    os.replace(ORDERS + ".tmp", ORDERS)


def act(now, rid, action, **kw):
    os.makedirs(S.TRACK, exist_ok=True)
    with open(ACTIONS, "a", encoding="utf-8") as f:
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
         "fee_type": s.get("fee_type", ""), "fee_mult": s.get("fee_mult", ""), "status": "resting", "filled": 0.0,
         "cost": 0.0, "fees": 0.0, "opt": 0, "opt_filled": 0.0, "opt_cost": 0.0, "last_check": t,
         "last_vol": num(m.get("volume_fp")), "last_mid": mid}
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
        elif r["strategy"] == "fav_maker" and r["last_mid"] < FAV_CANCEL - 1e-9:
            cancel(r, now, f"mid below {round(100 * FAV_CANCEL)}c")
        elif r["strategy"] == "fav_maker_no" and r["last_mid"] > NO_CANCEL + 1e-9:
            cancel(r, now, f"mid above {round(100 * NO_CANCEL)}c")


def grade_due(r, now):
    return (not r.get("result") and r["status"] != "resting" and (num(r["filled"]) or num(r["opt_filled"]))
            and (not r.get("graded_at") or now - S.ts(r["graded_at"]) >= GRADE_EVERY))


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
        res = m.get("result")
        if res in ("yes", "no"):
            v, r["result"] = (1.0, "win") if res == r["side"] else (0.0, "loss")
        elif m.get("status") in ("settled", "finalized") and res:
            sv = num(m.get("settlement_value_dollars"), 0.5)
            v, r["result"] = (sv if r["side"] == "yes" else 1 - sv), "void"
        else:
            r["graded_at"] = S.iso(now)  # looked, not settled yet: again in GRADE_EVERY
            continue
        r["payout"] = round(num(r["filled"]) * v, 2)
        r["profit"] = round(r["payout"] - num(r["cost"]), 2)
        r["opt_profit"] = round(num(r["opt_filled"]) * v - num(r["opt_cost"]), 2)
        r["graded_at"] = S.iso(now)
        act(now, r["id"], "grade", result=r["result"], profit=r["profit"], opt_profit=r["opt_profit"])
        n += 1
    return n


# ---------------------------------------------------------------- one cycle
def run():
    now = clock()
    rows, kill = load(), killed()
    load_series()
    budget = {"series": SERIES_LOOKUPS, "trades": TRADE_CHECKS, "t0": now}
    # 1. orders already on the book (and filled ones due a settlement check): one batched market read
    t_mk = clock()
    mk = markets([r["ticker"] for r in rows.values() if r["status"] == "resting" or grade_due(r, now)])
    manage(rows, mk, now, kill, budget, t_mk, clock())
    g = grade(rows, mk, now)
    # 2. new bids: the gas ladder, then one-off favourites from this cycle's listing pages
    rk = risk(rows)
    rk["killed"] = kill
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
                strat = fav_side(e, m)
                if not strat or f"{strat}|{m['ticker']}" in rows:
                    continue
                s = series(e.get("series_ticker", ""), now, budget)
                if one_off(m, s):
                    cands.append({"strategy": strat, "e": e, "m": m, "side": "yes" if strat == "fav_maker" else "no",
                                  "t": t, "s": s})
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


def start():
    S.log("kalshi maker paper: start")
    threading.Thread(target=loop, daemon=True, name="kalshi_maker").start()


# ---------------------------------------------------------------- dashboard
def summarise(rs):
    """One strategy: orders, fills (conservative and optimistic), settled record, P/L, ROI on cost, open exposure."""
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


def view(now=None):
    rows = list(load().values())
    rk = risk({r["id"]: r for r in rows})
    rk.pop("exposure")
    acts = []
    if os.path.exists(ACTIONS):
        with open(ACTIONS, encoding="utf-8") as f:
            acts = [json.loads(x) for x in f.readlines()[-300:] if x.strip()]
    return {"paper": True, "state": STATE, "risk": rk, "blocked": len(BLOCKED),
            "by_strategy": [dict(strategy=s, **summarise([r for r in rows if r["strategy"] == s])) for s in STRATS],
            "all": summarise(rows),
            "rules": {"qty": QTY, "fav_mid": FAV_MID, "no_mid": NO_MID, "spread": SPREAD, "fav_cancel": FAV_CANCEL,
                      "no_cancel": NO_CANCEL, "gas_bid": GAS_BID, "gas_hours": GAS_HOURS, "event_max": EVENT_MAX,
                      "market_cap_pct": 100 * MARKET_CAP, "total_cap_pct": 100 * TOTAL_CAP, "maker_fee": MAKER},
            "orders": sorted(rows, key=lambda r: r["placed_at"], reverse=True)[:1000], "actions": acts[::-1]}
