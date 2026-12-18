"""Paper market-making test on Kalshi's international temperature markets, PAPER ONLY (Thomas, 2026-12-18). It records
the quotes it would rest and the fills the public tape would have given them. It places no orders, holds no Kalshi
credentials and makes no signed or write requests: public GETs only (Kalshi's market data and, through
kalshi_temp.py, Open-Meteo forecasts and aviationweather.gov airport readings).

WHY (research report "How top traders beat prediction markets", 2026-12-18): on 2026-12-16 Kalshi listed daily high /
low temperature ladders for cities outside the US (KXHIGHC{airport} / KXLOWC{airport}, six 2 degree C bands a day,
settled on The Weather Company's reading at the airport). The books are placeholder-wide (1-2c bid, 30-99c ask) and
about 200-260 mid-priced trades print a day. The test: does a maker with a fair value, quoting inside that spread,
get filled at prices that hold up at settlement?

RULE (locked 2026-12-18, do not tune; the model's constants come from research/kalshi_temp/REPORT.md):
- Every EVERY (5 min), for each open event of the series (series_list()): the fair value of each band from
  kalshi_temp.fair().
- Quotes: a band with a fair value of FAIR_MIN-FAIR_MAX (20-80c) gets two resting paper bids of QTY (5) contracts:
  YES at fair - EDGE (5c) and NO at (1 - fair) - EDGE, rounded down to the cent. Post only: a bid at or above that
  side's displayed ask is not placed. A resting quote stays put while its target is within REQUOTE (2c) of it;
  otherwise it is pulled and placed again at the new target.
- Fills (the report's rule): a public trade printed after the quote was placed, at our price or beyond it (YES bid
  at b: a YES print at b or lower; a NO bid likewise on the NO price), whichever side was the taker, up to the
  quote's size. Fill price = our bid. The strict count (prints strictly beyond our price only, which means every bid
  at our price was used up first) is kept alongside. Trades are read once a cycle, so a quote can't dodge anything
  that printed in the minutes since the last look.
- Stand down: when an event's quotes take a contract or more in a cycle, all of that event's quotes are pulled and
  none placed for COOLDOWN (30 min).
- No quotes while the model has no price (stale forecast or readings), under the kill switch, or after the stop.
- Fills are held to settlement and graded from Kalshi's own result. No exits.
RISK, on a paper bankroll (BANKROLL $1,000 + settled P/L): the bands of an event are one bet. An event's worst case
  = the largest loss, over its six outcomes, of everything filled plus every resting quote that would lose there.
  A quote is placed (or kept) only while that stays within EVENT_CAP (1.5% of the bankroll) and the sum over all
  unsettled events within TOTAL_CAP (25%). STOP: settled P/L at or below -STOP_LOSS (10% of BANKROLL): no more
  quotes, the test has failed early.
FEES: the maker fee the series states (GET /series/{S}, read once a day): none on "quadratic" series, which these are.
REWARDS: hourly, Kalshi's public list of liquidity-reward programs for these series (GET /incentive_programs). None
  exists yet (2026-12-18). If one starts: each cycle, the public order book of every market with a program and our
  two paper quotes go through Kalshi's published scoring (lip_side(): per side, levels from the best bid down until
  the target size is reached, weighted by the discount per cent below the reference level; both sides must reach the
  target) and the pool's share for the cycle is added to "rewards". It is a paper estimate at our 5-contract size and
  is NOT part of the pass bar.
LEARNING: when an event settles, the official value, the airport readings' extreme and the model's mean at the start
  of the day go into tracking/kalshi_temp_cal.json, from which kalshi_temp.learned() updates the station bias and the
  official-vs-readings weights by fixed formula.
PASS BAR (tightened 2026-12-18 on Thomas's say-so, an hour after the start and before any fill had settled; the
  quoting RULE above is untouched). The report's bar was "+3c a contract over 300+ fills in three weeks", but a
  contract bought near 50c swings about 50c at settlement, so 300 fills measure the edge to about +-3c at best: a
  +3c result there is one standard error from zero, and fills on the same city and day move together. The bar is
  now a significance test (judge()):
  - The number: P/L per contract at settlement, contract-weighted, over fills of a contract or more.
  - Its standard error treats all fills of one city and local day as one bet, or all fills of one day across cities
    if that is wider (edge_stats()).
  - PASS at the final check: +3c or more (BAR_EDGE), z = estimate / standard error of Z_FINAL (1.96) or more, i.e. the
    95% band is above zero, and 300+ fills (BAR_N). A true 3c edge needs roughly 900-1,100 fills for that; a bigger
    one clears it sooner.
  - Interim "not dead yet" checks (INTERIM: 2027-01-09, the original checkpoint, and 2027-02-06): PASS early only on
    overwhelming evidence (+3c or more, z of Z_EARLY 3.0 or more, 300+ fills: the stricter early threshold keeps three
    looks from adding up to a false pass). FAIL early if even the top of the 95% band is under +3c after FUTILE_N
    (150) fills. Otherwise the test is alive, not proven, and carries on.
  - Final check with neither: NOT PROVEN, which is not a pass. The -10% stop still fails the test at any time.
  A pass earns a small real-money trial, not scale.
CHECKPOINT: the final check, 2027-03-13 (twelve weeks of fills from 2026-12-19); each check is read at noon ET on
  fills made before it, once they have settled.

Kill switch: the file tracking/kalshi_temp_mm_KILL or KALSHI_TEMP_MM_OFF=1 (no quotes; grading carries on).
One daemon thread inside the dashboard (start()). Files: tracking/kalshi_temp_mm_fills.csv (one row per quote that
filled), kalshi_temp_mm_actions.jsonl (fill, stand_down, grade, learn), kalshi_temp_mm_state.json (events, resting
quotes, counters). view() feeds /api/kalshi_temp."""
import csv, json, math, os, sys, threading, time, traceback, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import stale_lines as S
import kalshi_temp as T
import kalshi_maker_paper as KM

FILLS = os.path.join(S.TRACK, "kalshi_temp_mm_fills.csv")
ACTIONS = os.path.join(S.TRACK, "kalshi_temp_mm_actions.jsonl")
STATE_FILE = os.path.join(S.TRACK, "kalshi_temp_mm_state.json")
KILL = os.path.join(S.TRACK, "kalshi_temp_mm_KILL")
EXTRA_FILE = os.path.join(S.TRACK, "kalshi_temp_series.json")  # more temperature series, found by the watcher
PRE = ("KXHIGHC", "KXLOWC")
EVERY, DISCOVER_EVERY, GRADE_EVERY, LIP_EVERY, FEE_EVERY = 300, 1800, 3600, 3600, 86400
TRADE_CHECKS, LIP_BOOKS = 80, 24
EDGE, FAIR_MIN, FAIR_MAX, REQUOTE = 0.05, 0.20, 0.80, 0.02
QTY, MIN_FILL = 5, 1.0
BANKROLL = 1000.0
EVENT_CAP, TOTAL_CAP, STOP_LOSS = 0.015, 0.25, 0.10
COOLDOWN = 1800
BAR_EDGE, BAR_N, FUTILE_N = 0.03, 300, 150
Z_FINAL, Z_EARLY = 1.96, 3.0
STARTED, INTERIM, CHECKPOINT = "2026-12-19", ["2027-01-09", "2027-02-06"], "2027-03-13"
CHECK_HOUR = "T17:00:00Z"  # noon ET
CHECK_AT = CHECKPOINT + CHECK_HOUR
DROP_AFTER, METAR_WAIT = 4 * 86400, 1200
COLS = ["id", "placed_at", "series", "event", "ticker", "station", "kind", "band", "side", "price", "qty", "fair",
        "fair_last", "mu", "sigma", "lead_h", "obs", "yes_bid", "yes_ask", "filled", "cost", "fees", "strict_filled",
        "strict_cost", "first_fill_at", "last_fill_at", "status", "result", "official", "payout", "profit",
        "strict_profit", "graded_at"]
STATE = {"last_run": None, "error": None, "events": 0, "quotes": 0, "calls": 0, "seconds": 0, "skips": {}}
RLOCK, ALOCK = threading.RLock(), threading.Lock()
clock = time.time
num = T.num


# ---------------------------------------------------------------- files
def killed():
    return os.environ.get("KALSHI_TEMP_MM_OFF") == "1" or os.path.exists(KILL)


def series_list():
    out = [p + i for i in sorted(T.STATIONS) for p in PRE]
    try:
        with open(EXTRA_FILE, encoding="utf-8") as f:
            out += [s for s in json.load(f) if isinstance(s, str) and s not in out]
    except (OSError, ValueError):
        pass
    return out


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = {}
    for k, v in (("events", {}), ("quotes", {}), ("lip", {}), ("fees", {}), ("counts", {}),
                 ("rewards", {"earned": 0.0, "by_day": {}, "valid": 0, "snaps": 0})):
        st.setdefault(k, v)
    return st


def save_state(st):
    os.makedirs(S.TRACK, exist_ok=True)
    with open(STATE_FILE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(st, f)
    os.replace(STATE_FILE + ".tmp", STATE_FILE)


def load():
    if not os.path.exists(FILLS):
        return {}
    with open(FILLS, newline="", encoding="utf-8") as f:
        return {r["id"]: r for r in csv.DictReader(f)}


def save(rows):
    os.makedirs(S.TRACK, exist_ok=True)
    with open(FILLS + ".tmp", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        for r in sorted(rows.values(), key=lambda r: (r["placed_at"], r["id"])):
            w.writerow({c: r.get(c, "") for c in COLS})
    os.replace(FILLS + ".tmp", FILLS)


def act(now, rid, action, **kw):
    os.makedirs(S.TRACK, exist_ok=True)
    with ALOCK, open(ACTIONS, "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": S.iso(now), "id": rid, "action": action, **kw}) + "\n")


def bump(st, k, n=1):
    st["counts"][k] = st["counts"].get(k, 0) + n


# ---------------------------------------------------------------- quotes, fills, risk
def cents_down(p):
    return math.floor(p * 100 + 1e-6) / 100


def label(lo, hi):
    return f"{hi} or below" if lo is None else f"{lo} or above" if hi is None else f"{lo} to {hi}"


def fill(q, trades, upto):
    """Fill a resting paper bid from public trades printed after the last look, up to `upto`. Returns the contracts
    filled now (at our price or beyond); q["strict"] counts prints strictly beyond our price."""
    t0, p, side, got = q["last_check"], q["price"], q["side"], 0.0
    left, sleft = q["qty"] - q["filled"], q["qty"] - q["strict"]
    for t in sorted(trades, key=lambda t: t["created_time"]):
        ts = S.ts(t["created_time"])
        if not (t0 < ts <= upto):
            continue
        y = num(t.get("yes_price_dollars"))
        px = y if side == "yes" else num(t.get("no_price_dollars"), round(1 - y, 4))
        n = num(t.get("count_fp", t.get("count")))
        if n <= 0 or px <= 0 or px > p + 1e-9:
            continue
        if left > 1e-9:
            k = round(min(left, n), 2)
            q["filled"], left, got = round(q["filled"] + k, 2), left - k, got + k
            q["first_fill_at"] = q.get("first_fill_at") or t["created_time"]
            q["last_fill_at"] = t["created_time"]
        if px < p - 1e-9 and sleft > 1e-9:
            k = round(min(sleft, n), 2)
            q["strict"], sleft = round(q["strict"] + k, 2), sleft - k
    q["last_check"] = max(t0, upto)
    return round(got, 2)


def worst(tickers, pos, quotes):
    """Largest loss over an event's outcomes (one band is YES, the rest NO). pos: [(ticker, side, contracts, cost)]
    filled; quotes: [(ticker, side, contracts, price)] resting, each counted only where it would lose."""
    w = 0.0
    for k in tickers:
        loss = 0.0
        for tk, side, n, cost in pos:
            loss += cost - (n if (side == "yes") == (tk == k) else 0.0)
        for tk, side, n, p in quotes:
            loss += max(0.0, n * p - (n if (side == "yes") == (tk == k) else 0.0))
        w = max(w, loss)
    return round(w, 4)


def positions(rows, event):
    return [(r["ticker"], r["side"], num(r["filled"]), num(r["cost"])) for r in rows.values()
            if r["event"] == event and not r.get("result") and num(r["filled"]) > 0]


def settled_pnl(rows):
    return round(sum(num(r["profit"]) for r in rows.values() if r.get("result") in ("win", "loss", "void")), 2)


def stopped(rows):
    return settled_pnl(rows) <= -STOP_LOSS * BANKROLL


def to_row(q, e, rows, fr):
    """The fills row of a quote (made on its first fill), brought up to date."""
    r = rows.get(q["id"]) or {"id": q["id"], "placed_at": q["placed_at"], "series": e["series"], "event": q["event"],
                              "ticker": q["ticker"], "station": e["station"], "kind": e["kind"], "band": q["band"],
                              "side": q["side"], "price": q["price"], "qty": q["qty"], "fair": q["fair"],
                              "mu": q.get("mu"), "sigma": q.get("sigma"), "lead_h": q.get("lead_h"),
                              "obs": q.get("obs"), "yes_bid": q.get("yes_bid"), "yes_ask": q.get("yes_ask")}
    p = q["price"]
    fee = KM.fee(p, q["filled"], fr)
    sfee = KM.fee(p, q["strict"], fr)
    r.update(fair_last=q.get("fair_last"), filled=q["filled"], fees=fee, cost=round(q["filled"] * p + fee, 4),
             strict_filled=q["strict"], strict_cost=round(q["strict"] * p + sfee, 4),
             first_fill_at=q.get("first_fill_at", ""), last_fill_at=q.get("last_fill_at", ""),
             status="filled" if q["filled"] >= q["qty"] - 1e-9 else "partial")
    rows[q["id"]] = r
    return r


# ---------------------------------------------------------------- Kalshi reads
def discover(st, now):
    """Open events of every series into st["events"]; an event that doesn't parse as a ladder is counted, not used."""
    bad = 0
    for s in series_list():
        evs = T.open_events(s)
        if evs is None:
            continue
        for x in evs:
            et = x.get("event_ticker")
            if not et or et in st["events"]:
                continue
            e = T.parse_event(x.get("markets"))
            if not e or e["unit"] != "C":
                bad += 1
                continue
            st["events"][et] = {"series": s, "station": e["station"], "kind": e["kind"], "unit": e["unit"],
                                "t0": e["t0"], "t1": e["t1"], "close": e["t1"] - 60, "title": x.get("title") or et,
                                "bands": [list(b) for b in e["bands"]], "mu0": None, "cool": 0, "closed": False,
                                "seen": now}
    st["discovered"], st["unparsed"] = now, bad


def fee_rate(st, series, now):
    f = st["fees"].get(series)
    if not f or now - f["t"] >= FEE_EVERY:
        d = T.kget("/series/" + urllib.parse.quote(series))
        s = (d or {}).get("series")
        if s:
            f = st["fees"][series] = {"t": now, "type": s.get("fee_type"), "mult": s.get("fee_multiplier")}
    return KM.rate(f["type"], f["mult"]) if f else None


# ---------------------------------------------------------------- liquidity rewards
def lip_side(levels, target, d, mine=None):
    """Kalshi's published scoring of one side: (counted, our share). levels: others' resting bids [(price, size)];
    mine: (price, size). From the best bid down, levels count until the cumulative size reaches the target; the
    reference is the first level where it reaches a fifth of it; a level scores size x d ^ (cents below the
    reference). The side counts only if the target is reached."""
    agg = {}
    for p, s in levels or []:
        agg.setdefault(round(p, 4), [0.0, 0.0])[0] += s
    if mine and mine[1] > 0:
        agg.setdefault(round(mine[0], 4), [0.0, 0.0])[1] += mine[1]
    cum, ref, q, ok = 0.0, None, [], False
    for p in sorted(agg, reverse=True):
        o, m = agg[p]
        cum += o + m
        q.append((p, o, m))
        if ref is None and cum >= target / 5:
            ref = p
        if cum >= target:
            ok = True
            break
    if not ok:
        return False, 0.0
    tot = my = 0.0
    for p, o, m in q:
        w = d ** max(0, round((ref - p) * 100))
        tot, my = tot + w * (o + m), my + w * m
    return True, (my / tot if tot else 0.0)


def programs(st, now):
    """Live liquidity-reward programs on our series, by market ticker, read every LIP_EVERY."""
    if now - st.get("lip_t", 0) < LIP_EVERY:
        return st["lip"]
    out, ok = {}, True
    for s in series_list():
        d = T.kget(f"/incentive_programs?status=active&limit=1000&series_ticker={urllib.parse.quote(s)}")
        if d is None:
            ok = False
            continue
        for p in d.get("incentive_programs") or []:
            tk = p.get("market_ticker") or ""
            if p.get("incentive_type") not in (None, "liquidity") or not tk.startswith(s + "-"):
                continue
            try:
                a, b = S.ts(p["start_date"]), S.ts(p["end_date"])
            except (KeyError, TypeError, ValueError):
                continue
            if a <= now < b and b > a:
                out[tk] = {"start": a, "end": b, "pool": num(p.get("period_reward")) / 10000,
                           "target": num(p.get("target_size_fp")), "discount": num(p.get("discount_factor_bps")) / 1e4}
    if ok:
        st["lip"], st["lip_t"] = out, now
    return st["lip"]


def rewards(st, now):
    """Paper share of the reward pools for this cycle: markets with a live program where we rest a quote."""
    lip, rw, n = st["lip"], st["rewards"], 0
    for tk in sorted({q["ticker"] for q in st["quotes"].values() if q["ticker"] in lip}):
        p = lip[tk]
        if n >= LIP_BOOKS or p["target"] <= 0 or not (p["start"] <= now < p["end"]):
            continue
        b = T.book(tk)
        n += 1
        if b is None:
            continue
        sh = []
        for side in ("yes", "no"):
            q = st["quotes"].get(f"{tk}|{side}")
            sh.append(lip_side(b[side], p["target"], p["discount"], (q["price"], q["qty"] - q["filled"]) if q else None))
        rw["snaps"] += 1
        if sh[0][0] and sh[1][0]:
            got = p["pool"] / (p["end"] - p["start"]) * EVERY * 0.5 * (sh[0][1] + sh[1][1])
            day = S.et(now).strftime("%Y-%m-%d")
            rw["valid"] += 1
            rw["earned"] = round(rw["earned"] + got, 6)
            rw["by_day"][day] = round(rw["by_day"].get(day, 0.0) + got, 6)


# ---------------------------------------------------------------- settlement and learning
def grade(st, rows, now):
    """Closed events, every GRADE_EVERY: Kalshi's result for each filled row, and the settled day for the model."""
    todo = {k: e for k, e in st["events"].items() if e.get("closed") and not e.get("done")
            and now - e.get("graded", 0) >= GRADE_EVERY}
    for et in [k for k, e in st["events"].items() if e.get("done") and now - e["close"] > DROP_AFTER]:
        del st["events"][et]
    if not todo:
        return 0
    mk = T.markets([b[0] for e in todo.values() for b in e["bands"]])
    cal, n, learned = None, 0, 0
    for et, e in todo.items():
        e["graded"] = now
        if e.get("metar") is None and now >= e["t1"] + METAR_WAIT:  # once the day's last readings are in
            e["metar"] = T.metar_extreme(T.OBS["by"].get(e["station"]), e["t0"], e["t1"], e["kind"])
        ms = [mk.get(b[0]) for b in e["bands"]]
        if any(m is None for m in ms):
            if now - e["close"] > DROP_AFTER:
                e["done"] = True
            continue
        val = next((num(m.get("expiration_value"), None) for m in ms if m.get("expiration_value") not in (None, "")), None)
        open_rows = [r for r in rows.values() if r["event"] == et and not r.get("result")]
        for r in open_rows:
            sv = KM.settle_value(mk[r["ticker"]], r["side"])
            if not sv:
                continue
            v, r["result"] = sv
            r["payout"] = round(num(r["filled"]) * v, 4)
            r["profit"] = round(r["payout"] - num(r["cost"]), 4)
            r["strict_profit"] = round(num(r["strict_filled"]) * v - num(r["strict_cost"]), 4)
            r["official"], r["graded_at"] = "" if val is None else val, S.iso(now)
            act(now, r["id"], "grade", result=r["result"], profit=r["profit"], official=val)
            n += 1
        settled = all(KM.settle_value(m, "yes") for m in ms)
        if settled and not any(not r.get("result") for r in rows.values() if r["event"] == et):
            if val is not None:
                cal = cal or T.load_cal()
                cal["days"][et] = {"station": e["station"], "kind": e["kind"], "official": val, "metar": e.get("metar"),
                                   "mu0": e.get("mu0"), "t1": e["t1"]}
                act(now, et, "learn", official=val, metar=e.get("metar"), mu0=e.get("mu0"))
                learned += 1
            e["done"], e["official"] = True, val
        elif now - e["close"] > DROP_AFTER and not open_rows:
            e["done"] = True
    if learned:
        T.save_cal(cal)
    return n


# ---------------------------------------------------------------- one cycle
def run():
    with RLOCK:
        return _run()


def _run():
    now = clock()
    t_start, c0 = time.time(), T.CALLS.get("kalshi", 0)
    st, rows = load_state(), load()
    st.setdefault("started", S.iso(now))
    kill, stop = killed(), stopped(rows)
    if now - st.get("discovered", 0) >= DISCOVER_EVERY or not st["events"]:
        discover(st, now)
    evs, quotes = st["events"], st["quotes"]
    live = {k: e for k, e in evs.items() if not e.get("closed")}
    mk = T.markets([b[0] for e in live.values() for b in e["bands"]]) if live else {}
    icaos = sorted({e["station"] for e in live.values()})
    fc, obs = T.forecasts(icaos, now), T.observations(icaos, now)
    lrn = T.learned(T.load_cal())
    programs(st, now)

    # 1. fills on the resting quotes, from the trades printed since the last look
    hit, checks = {}, 0
    for tk in sorted({q["ticker"] for q in quotes.values()}):
        qs, m = [q for q in quotes.values() if q["ticker"] == tk], mk.get(tk)
        if not m:
            continue
        vol = num(m.get("volume_fp"))
        if all(vol == q.get("last_vol") for q in qs) or checks >= TRADE_CHECKS:
            continue
        upto = clock()
        tr = T.trades_since(tk, min(q["last_check"] for q in qs), upto)
        checks += 1
        if tr is None:
            continue
        for q in qs:
            e = evs[q["event"]]
            got = fill(q, tr, min(upto, e["close"]))
            q["last_vol"] = vol
            if got > 0:
                fr = fee_rate(st, e["series"], now) or 0.0
                r = to_row(q, e, rows, fr)
                hit[q["event"]] = hit.get(q["event"], 0.0) + got
                bump(st, "fills")
                act(now, q["id"], "fill", ticker=tk, side=q["side"], price=q["price"], qty=got, filled=r["filled"],
                    strict=q["strict"], fair=q["fair"], fair_last=q.get("fair_last"))
    for et, got in hit.items():
        if got >= MIN_FILL - 1e-9:
            evs[et]["cool"] = now + COOLDOWN
            for key in [k for k, q in quotes.items() if q["event"] == et]:
                del quotes[key]
            bump(st, "stand_downs")
            act(now, et, "stand_down", filled=round(got, 2), until=S.iso(now + COOLDOWN))

    # 2. fair values and quotes, event by event
    bank = BANKROLL + settled_pnl(rows)
    wc = {et: worst([b[0] for b in e["bands"]], positions(rows, et),
                    [(q["ticker"], q["side"], q["qty"] - q["filled"], q["price"]) for q in quotes.values() if q["event"] == et])
          for et, e in evs.items() if not e.get("done")}
    skips = {}
    for et, e in sorted(live.items(), key=lambda x: (x[1]["close"], x[0])):
        tks = [b[0] for b in e["bands"]]
        mine = {k: q for k, q in quotes.items() if q["event"] == et}
        if now >= e["close"] or any((mk.get(tk) or {}).get("status") in KM.CLOSED for tk in tks):
            for k in mine:
                del quotes[k]
            e["closed"] = True
            wc[et] = worst(tks, positions(rows, et), [])
            continue
        fr = fee_rate(st, e["series"], now)
        f = T.fair({"station": e["station"], "kind": e["kind"], "unit": e["unit"], "t0": e["t0"], "t1": e["t1"],
                    "bands": [tuple(b) for b in e["bands"]]}, fc.get(e["station"]), obs.get(e["station"]), now, lrn)
        e["fair"] = {"at": now, "skip": f.get("skip"), "mu": f.get("mu"), "sigma": f.get("sigma"),
                     "lead_h": f.get("lead_h"), "obs": f.get("obs"), "obs_age_min": f.get("obs_age_min"),
                     "probs": {k: round(v, 4) for k, v in (f.get("probs") or {}).items()},
                     "quotes": {tk: list(KM.quote(mk[tk])[:2]) for tk in tks if tk in mk}}
        if "skip" in f:
            skips[f["skip"]] = skips.get(f["skip"], 0) + 1
        elif e.get("mu0") is None and now >= e["t0"] and f.get("mu0") is not None:
            e["mu0"] = f["mu0"]  # the model's mean at the start of the day, for the bias learning
        want = []
        if "probs" in f and fr is not None and not kill and not stop and now >= e.get("cool", 0):
            for tk, lo, hi in sorted(e["bands"], key=lambda b: (abs(f["probs"][b[0]] - 0.5), b[0])):
                p, m = f["probs"][tk], mk.get(tk)
                if not m or m.get("status") != "active" or not (FAIR_MIN <= p <= FAIR_MAX):
                    continue
                b, a = KM.quote(m)[:2]
                for side, ps, ask in (("yes", p, a), ("no", 1 - p, 1 - b)):
                    want.append((tk, side, cents_down(ps - EDGE), ps, ask, b, a, label(lo, hi), m))
        keep, acc = {}, []
        pos, other = positions(rows, et), sum(wc.values()) - wc.get(et, 0.0)
        for tk, side, tgt, ps, ask, b, a, lab, m in want:
            key = f"{tk}|{side}"
            q = mine.get(key)
            if q and abs(tgt - q["price"]) < REQUOTE - 1e-9 and q["price"] < ask - 1e-9 and q["qty"] - q["filled"] > 1e-9:
                price = q["price"]
            else:
                q, price = None, tgt
                if price < 0.01 - 1e-9:
                    continue
                if price >= ask - 1e-9:
                    bump(st, "would_cross")
                    continue
            trial = acc + [(tk, side, QTY if q is None else q["qty"] - q["filled"], price)]
            w = worst(tks, pos, trial)
            if w > EVENT_CAP * bank + 1e-9 or w + other > TOTAL_CAP * bank + 1e-9:
                bump(st, "risk_blocks")
                continue
            acc = trial
            if q is None:
                st["seq"] = st.get("seq", 0) + 1
                q = {"id": f"{tk}|{side}|{int(now)}|{st['seq']}", "event": et, "ticker": tk, "side": side,
                     "price": price, "qty": QTY, "filled": 0.0, "strict": 0.0, "placed_at": S.iso(now),
                     "last_check": now, "last_vol": num(m.get("volume_fp")), "fair": round(ps, 4), "band": lab,
                     "mu": f.get("mu"), "sigma": f.get("sigma"), "lead_h": f.get("lead_h"), "obs": f.get("obs"),
                     "yes_bid": b, "yes_ask": a}
                bump(st, "placed")
            q["fair_last"] = round(ps, 4)
            keep[key] = q
        for k in mine:
            if k not in keep:
                del quotes[k]
                bump(st, "pulled")
        quotes.update(keep)
        wc[et] = worst(tks, pos, acc)

    rewards(st, now)
    graded = grade(st, rows, now)
    save(rows)
    save_state(st)
    STATE.update(last_run=S.iso(now), error=T.FC["error"] or T.OBS["error"], events=len(live), quotes=len(quotes),
                 calls=T.CALLS.get("kalshi", 0) - c0, seconds=round(time.time() - t_start, 1), skips=skips,
                 trade_checks=checks, graded=graded, worst_case=round(sum(wc.values()), 2), kill=kill, stop=stop)
    return STATE


def loop():
    time.sleep(75)  # let the dashboard start first
    while True:
        t0 = time.time()
        try:
            run()
        except Exception as e:
            STATE["error"] = f"{type(e).__name__}: {e}"
            S.log("kalshi temp mm crashed: " + traceback.format_exc().replace("\n", " | "))
        time.sleep(max(60, EVERY - (time.time() - t0)))


def start():
    S.log("kalshi temp mm (paper): start")
    threading.Thread(target=loop, daemon=True, name="kalshi_temp_mm").start()
    return True


# ---------------------------------------------------------------- dashboard
def day_of(r):
    """The day part of a row's event ticker ("26DEC19" of KXHIGHCEGLL-26DEC19)."""
    return r["event"].split("-", 1)[1] if "-" in r["event"] else r["event"]


def edge_stats(rs, qty="filled"):
    """P/L per contract of settled rows (contract-weighted) with a standard error that treats the rows of one city
    and day as one bet, or those of one day across all cities if that is wider. {"per", "se", "z", "lo", "hi"} (95%
    band), None where there is too little to say."""
    c, pnl = sum(num(r[qty]) for r in rs), sum(num(r["profit"]) for r in rs)
    out = {"contracts": c, "per": None, "se": None, "z": None, "lo": None, "hi": None, "clusters": 0, "days": 0}
    if c <= 0:
        return out
    per = pnl / c

    def se(key):
        by = {}
        for r in rs:
            x = by.setdefault(key(r), [0.0, 0.0])
            x[0] += num(r["profit"]); x[1] += num(r[qty])
        g = len(by)
        return g, (math.sqrt(g / (g - 1) * sum((a - per * b) ** 2 for a, b in by.values())) / c if g > 1 else None)

    (g1, s1), (g2, s2) = se(lambda r: (r.get("station"), day_of(r))), se(day_of)
    out.update(per=per, clusters=g1, days=g2)
    if s1 is not None and s2 is not None:
        sd = max(s1, s2)
        out.update(se=sd, lo=per - Z_FINAL * sd, hi=per + Z_FINAL * sd, z=max(-99.0, min(99.0, per / max(sd, 1e-9))))
    return out


def look(s, n, final, floor_n, futile_n):
    """What one scheduled check says of the settled record so far: "PASS", "FAIL", at the final check "NOT PROVEN",
    or None (alive, carry on)."""
    if s["z"] is not None and n >= floor_n and s["per"] >= BAR_EDGE and s["z"] >= (Z_FINAL if final else Z_EARLY):
        return "PASS"
    if s["hi"] is not None and n >= futile_n and s["hi"] < BAR_EDGE:
        return "FAIL"
    return "NOT PROVEN" if final else None


def judge(rows, now, qty, when, floor_n, futile_n, min_qty=0.0):
    """The pass bar. Each check in INTERIM, then the final one, is read on the rows made before it (when(r), ISO)
    once they have all settled; the first PASS or FAIL stands."""
    r4 = lambda v: None if v is None else round(v, 4)
    settled = lambda rs: [r for r in rs if r.get("result") in ("win", "loss", "void")]
    count = lambda rs: sum(1 for r in rs if num(r[qty]) >= min_qty)
    checks, state, nxt = [], None, None
    for d, final in [(x, False) for x in INTERIM] + [(CHECKPOINT, True)]:
        at = d + CHECK_HOUR
        if now < S.ts(at):
            nxt = d
            break
        rs = [r for r in rows if when(r) < at]
        if len(settled(rs)) < len(rs):
            state, nxt = "waiting for the last days to settle", d
            break
        st = edge_stats(settled(rs), qty)
        out = look(st, count(settled(rs)), final, floor_n, futile_n)
        checks.append({"date": d, "final": final, "result": out or "alive, not proven", "n": count(settled(rs)),
                       "per_contract": r4(st["per"]), "z": None if st["z"] is None else round(st["z"], 2)})
        if out:
            state = out
            break
    st, n = edge_stats(settled(rows), qty), count(settled(rows))
    today = look(st, n, False, floor_n, futile_n)
    return {"state": state or "running", "next_check": nxt, "checkpoint": CHECKPOINT, "interim": list(INTERIM),
            "checks": checks, "n": n,
            "need_n": floor_n, "per_contract": r4(st["per"]), "need_per_contract": BAR_EDGE, "se": r4(st["se"]),
            "z": None if st["z"] is None else round(st["z"], 2), "need_z": Z_FINAL, "early_z": Z_EARLY,
            "lo": r4(st["lo"]), "hi": r4(st["hi"]), "ci95": None if st["se"] is None else round(Z_FINAL * st["se"], 4),
            "city_days": st["clusters"], "futile_n": futile_n,
            "today": "nothing settled yet" if not n else {"PASS": "would pass an interim check today",
                                                         "FAIL": "would fail an interim check today"}.get(today, "alive, not proven yet"),
            "days_left": max(0, math.ceil((S.ts(nxt + CHECK_HOUR) - now) / 86400)) if nxt else 0}


def summarise(rs):
    """Totals of fill rows. P/L per contract is contract-weighted; its +-95% is edge_stats()'s."""
    done = [r for r in rs if r.get("result") in ("win", "loss", "void")]
    full = [r for r in done if num(r["filled"]) >= MIN_FILL]
    n, c, pnl = len(full), sum(num(r["filled"]) for r in done), sum(num(r["profit"]) for r in done)
    sc, sp = sum(num(r["strict_filled"]) for r in done), sum(num(r["strict_profit"]) for r in done)
    per = pnl / c if c else None
    es = edge_stats(done)
    edge = [num(r["fair"]) - num(r["price"]) for r in done]
    return {"rows": len(rs), "open": len(rs) - len(done), "fills": n, "contracts": round(c, 2), "profit": round(pnl, 2),
            "per_contract": None if per is None else round(per, 4),
            "ci95": None if es["se"] is None else round(Z_FINAL * es["se"], 4),
            "wins": sum(1 for r in done if r["result"] == "win"), "cost": round(sum(num(r["cost"]) for r in done), 2),
            "model_edge": round(sum(edge) / len(edge), 4) if edge else None,
            "strict_fills": sum(1 for r in done if num(r["strict_filled"]) >= MIN_FILL),
            "strict_contracts": round(sc, 2), "strict_profit": round(sp, 2),
            "strict_per_contract": round(sp / sc, 4) if sc else None}


def verdict(rows, now):
    """judge() on the fill rows, plus the stop."""
    v = judge(rows, now, "filled", lambda r: r.get("first_fill_at") or r["placed_at"], BAR_N, FUTILE_N, MIN_FILL)
    if stopped({r["id"]: r for r in rows}):
        v["state"] = "FAIL (stopped: the paper loss limit was hit)"
    s = summarise(rows)
    v.update(fills=v["n"], need_fills=BAR_N, strict_per_contract=s["strict_per_contract"], strict_fills=s["strict_fills"],
             bar=f"+{BAR_EDGE * 100:.0f}c a contract at settlement with the 95% band above zero, over {BAR_N}+ paper "
                 f"fills, at the final check on {CHECKPOINT}")
    return v


def view(now=None):
    now = now or clock()
    rows, st = list(load().values()), load_state()
    lrn, cal = T.learned(T.load_cal()), T.load_cal()
    by = lambda k: [dict({k: v}, **summarise([r for r in rows if r[k] == v])) for v in sorted({r[k] for r in rows})]
    evs = []
    for et, e in sorted(st["events"].items(), key=lambda x: (x[1]["close"], x[0])):
        if e.get("done"):
            continue
        f = e.get("fair") or {}
        evs.append({"event": et, "title": e.get("title"), "station": e["station"], "city": (T.STATIONS.get(e["station"]) or [0, 0, e["station"]])[2],
                    "kind": e["kind"], "close": S.iso(e["close"]), "closed": bool(e.get("closed")), "skip": f.get("skip"),
                    "mu": f.get("mu"), "sigma": f.get("sigma"), "lead_h": f.get("lead_h"), "obs": f.get("obs"),
                    "cooldown": e.get("cool", 0) > now,
                    "bands": [{"ticker": tk, "band": label(lo, hi), "fair": (f.get("probs") or {}).get(tk),
                               "yes_bid": ((f.get("quotes") or {}).get(tk) or [None, None])[0],
                               "yes_ask": ((f.get("quotes") or {}).get(tk) or [None, None])[1],
                               "our_yes": (st["quotes"].get(f"{tk}|yes") or {}).get("price"),
                               "our_no": (st["quotes"].get(f"{tk}|no") or {}).get("price")} for tk, lo, hi in e["bands"]]})
    acts = []
    if os.path.exists(ACTIONS):
        with open(ACTIONS, encoding="utf-8") as f:
            acts = [json.loads(x) for x in f.readlines()[-200:] if x.strip()]
    rmap = {r["id"]: r for r in rows}
    days = {}
    for r in rows:
        if r.get("result") in ("win", "loss", "void"):
            d = days.setdefault((r.get("graded_at") or "")[:10], [0.0, 0.0, 0])
            d[0] += num(r["profit"]); d[1] += num(r["filled"]); d[2] += 1
    return {"paper": True, "status": "kill switch on" if killed() else "stopped" if stopped(rmap) else "running",
            "state": STATE, "started": st.get("started"), "verdict": verdict(rows, now), "all": summarise(rows),
            "by_side": by("side"), "by_kind": by("kind"), "by_station": by("station"),
            "by_day": [{"day": k, "profit": round(v[0], 2), "contracts": round(v[1], 2), "fills": v[2]} for k, v in sorted(days.items())],
            "risk": {"bankroll": round(BANKROLL + settled_pnl(rmap), 2), "event_cap": EVENT_CAP * BANKROLL,
                     "total_cap": TOTAL_CAP * BANKROLL, "worst_case": STATE.get("worst_case"),
                     "open_cost": round(sum(num(r["cost"]) for r in rows if not r.get("result")), 2),
                     "stop_at": -STOP_LOSS * BANKROLL},
            "counts": st["counts"], "resting": len(st["quotes"]),
            "rewards": {"programs": len(st["lip"]), "checked": S.iso(st["lip_t"]) if st.get("lip_t") else None,
                        "earned": round(st["rewards"]["earned"], 2), "by_day": st["rewards"]["by_day"],
                        "snapshots": st["rewards"]["snaps"], "valid": st["rewards"]["valid"]},
            "learning": {"settled_days": len(cal.get("days", {})), "bias": lrn["bias"], "mismatch": lrn["w"],
                         "mismatch_days": lrn["n"]["mismatch"]},
            "data": {"forecast_error": T.FC["error"], "readings_error": T.OBS["error"],
                     "forecast_at": S.iso(T.FC["t"]) if T.FC["t"] else None, "calls": dict(T.CALLS)},
            "rules": {"edge": EDGE, "fair_min": FAIR_MIN, "fair_max": FAIR_MAX, "qty": QTY, "requote": REQUOTE,
                      "cooldown_min": COOLDOWN // 60, "every_min": EVERY // 60, "series": len(series_list())},
            "events": evs, "fills": sorted(rows, key=lambda r: r.get("first_fill_at") or r["placed_at"], reverse=True)[:400],
            "actions": acts[::-1]}
