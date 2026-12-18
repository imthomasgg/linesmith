"""Kalshi new-series watcher with a quick pricing model, PAPER ONLY (Thomas, 2026-12-18). It flags every new series
the hour Kalshi lists it, says how it settles, prices the ones it has a model for, and paper-trades the listing when
it is far off that model. It places no orders, holds no Kalshi credentials and makes no signed or write requests:
public GETs only. (Its one outgoing message is the daily Discord digest, through stale_lines.post.)

WHY (research report "How top traders beat prediction markets", 2026-12-18): new products are where prices are
least settled: thin placeholder books and few professionals for the first days. The report's test: "Each day,
compare Kalshi's series list and unopened markets with the day before ... name the settlement source ... post an
alert. Treat each alert as a lead to check."

WATCH (every WATCH_EVERY, 1 h): GET /series changed since the last look (min_updated_ts), and the whole list once a
day. A ticker not seen before is a new series, logged with its title, category, how often it recurs, settlement
source, contract, fee type, whether that contract is new to Kalshi (a new product) and when its first markets open
(GET /markets?series_ticker=). The first run only takes the baseline (nothing is "new" then), except the
temperature series listed on 2026-12-16, which are seeded as the first leads.
LEAD (fixed): not Sports, and either recurring (daily / weekly / hourly / 15-minute / monthly) or on a contract Kalshi
hasn't used before. Everything else is listed but not flagged.
QUICK MODEL:
- "temperature": a KXHIGHC / KXLOWC + airport series in degrees C. Priced by kalshi_temp.fair() (forecasts + airport
  readings); new ones are handed to the market-making test too (tracking/kalshi_temp_series.json).
- "ladder check" (no model, any other lead with mutually exclusive markets): the day it lists, the sum of the YES
  asks and of the YES bids across each event; a set of asks under 97c or bids over 103c is a pricing gap.
- none: a lead to read by hand.
PAPER TAKER RULE (locked 2026-12-18, do not tune), on temperature markets, every PRICE_EVERY (10 min), from the fair
values the market-making test just computed (at most FAIR_MAX_AGE old):
- Buy YES at the ask when fair - ask - fee >= TAKE_EDGE (10c); buy NO at 1 - YES bid when YES bid - fair - fee >= 10c.
  Fee: Kalshi's taker fee, 0.07 x price x (1 - price) a contract, rounded up to the cent on the order.
- The listing's quote must be confirmed on the public order book (GET /markets/{ticker}/orderbook): the paper fill
  is at the book's ask, for min(TAKE_QTY 5, the size shown there) contracts, if the edge still holds there.
- One entry per market and side, ever; at most EVENT_TAKES (2) entries per event (its bands are one bet).
- Held to settlement, graded from Kalshi's own result.
PASS BAR (tightened 2026-12-18 with the market-making test's, before any entry had settled; see kalshi_temp_mm.py):
the same significance test, kalshi_temp_mm.judge(). PASS at the final check (2027-03-13): +3c or more a contract
after fees, z of 1.96 or more with the entries of one city and day counted as one bet, and 200+ paper trades (BAR_N).
Interim checks on 2027-01-09 and 2027-02-06: an early pass needs z of 3 or more, an early fail the top of the 95%
band under +3c after FUTILE_N (100) trades; otherwise alive, not proven. Final check with neither: NOT PROVEN.
DIGEST: once a day after DIGEST_HOUR (9 am ET), only if a new lead was found since the last one: the leads, plus one
line each on the two paper tests. Webhook: KALSHI_NEW_WEBHOOK, else the stale-lines daily one. KALSHI_NEW_DIGEST=0
turns it off.

One daemon thread inside the dashboard (start()). Files: tracking/kalshi_new_series.csv (one row per new series),
kalshi_new_takes.csv (one row per paper entry), kalshi_new_series_state.json (tickers seen, contracts seen).
view() feeds /api/kalshi_new."""
import csv, json, math, os, re, sys, threading, time, traceback, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import stale_lines as S
import kalshi_temp as T
import kalshi_maker_paper as KM
import kalshi_temp_mm as MM

LOG_CSV = os.path.join(S.TRACK, "kalshi_new_series.csv")
TAKES = os.path.join(S.TRACK, "kalshi_new_takes.csv")
STATE_FILE = os.path.join(S.TRACK, "kalshi_new_series_state.json")
WATCH_EVERY, FULL_EVERY, PRICE_EVERY, GRADE_EVERY = 3600, 86400, 600, 3600
OVERLAP, MARKET_CHECKS, RECHECK_DAYS = 7200, 40, 7
RECUR = {"daily", "weekly", "hourly", "fifteen_min", "monthly"}
SKIP_CATS = {"Sports"}
TEMP_RE = re.compile(r"^KX(HIGH|LOW)C[A-Z]{4}$")
SEEDED_AT = "2026-12-16T15:00:00Z"  # when Kalshi listed the international temperature series
TAKE_EDGE, TAKE_QTY, EVENT_TAKES, FAIR_MAX_AGE = 0.10, 5, 2, 900
BAR_EDGE, BAR_N, FUTILE_N, CHECKPOINT = MM.BAR_EDGE, 200, 100, MM.CHECKPOINT
DIGEST_HOUR = 9
COLS = ["found_at", "ticker", "title", "category", "frequency", "tags", "sources", "contract", "new_contract",
        "fee_type", "lead", "why", "model", "markets", "open_markets", "first_open", "ladder", "seeded", "checked_at"]
TCOLS = ["id", "placed_at", "series", "event", "ticker", "station", "kind", "band", "side", "price", "qty", "shown",
         "fair", "edge", "net_edge", "fee", "cost", "mu", "sigma", "lead_h", "obs", "yes_bid", "yes_ask", "result",
         "official", "payout", "profit", "graded_at"]
STATE = {"last_run": None, "last_watch": None, "error": None, "series": 0, "new": 0, "signals": 0}
RLOCK = threading.RLock()
clock = time.time
num = T.num


# ---------------------------------------------------------------- files
def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = {}
    for k, v in (("seen", []), ("contracts", [])):
        st.setdefault(k, v)
    return st


def save_state(st):
    os.makedirs(S.TRACK, exist_ok=True)
    with open(STATE_FILE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(st, f)
    os.replace(STATE_FILE + ".tmp", STATE_FILE)


def load(path=None, key="ticker"):
    path = path or LOG_CSV
    if not os.path.exists(path):
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        return {r[key]: r for r in csv.DictReader(f)}


def save(rows, path=None, cols=None, key="found_at"):
    path, cols = path or LOG_CSV, cols or COLS
    os.makedirs(S.TRACK, exist_ok=True)
    with open(path + ".tmp", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in sorted(rows.values(), key=lambda r: (r[key], r[cols[1] if cols is COLS else cols[0]])):
            w.writerow({c: r.get(c, "") for c in cols})
    os.replace(path + ".tmp", path)


# ---------------------------------------------------------------- the watch
def contract(s):
    return (s.get("contract_url") or "").rsplit("/", 1)[-1]


def series_list(since=None):
    """Kalshi's series, all of them or those changed since a time. None if the read fails."""
    out, cur = [], ""
    for _ in range(40):
        q = [f"min_updated_ts={int(since)}"] if since else []
        if cur:
            q.append("cursor=" + urllib.parse.quote(cur))
        d = T.fetch(T.KB + "/series" + ("?" + "&".join(q) if q else ""), "kalshi", 240)
        if d is None:
            return None
        out += d.get("series") or []
        cur = d.get("cursor")
        if not cur or not d.get("series"):
            break
    return out


def model_for(s):
    t = s.get("title") or ""
    if TEMP_RE.match(s.get("ticker") or "") and "temperature" in t.lower() and "\u00b0C" in t:
        return "temperature"
    return "ladder check" if s.get("frequency") in RECUR else ""


def classify(s, contracts, now, seeded=False):
    """The log row of a new series."""
    c = contract(s)
    newc = bool(c) and c not in contracts
    cat, fr = s.get("category") or "", s.get("frequency") or ""
    why = [w for w, on in ((f"recurs {fr.replace('_', ' ')}", fr in RECUR), (f"new contract ({c})", newc)) if on]
    lead = cat not in SKIP_CATS and bool(why)
    return {"found_at": SEEDED_AT if seeded else S.iso(now), "ticker": s["ticker"], "title": s.get("title") or "",
            "category": cat, "frequency": fr, "tags": ", ".join(s.get("tags") or []),
            "sources": "; ".join(x.get("name") or "" for x in s.get("settlement_sources") or []), "contract": c,
            "new_contract": int(newc), "fee_type": s.get("fee_type") or "", "lead": int(lead),
            "why": "; ".join(why) if lead else "", "model": model_for(s) if lead else "", "seeded": int(seeded)}


def check_markets(r, now):
    """How many markets the series has, how many trade, and when the first opens; for a ladder-check lead also the
    sums of the YES asks and bids of each open event."""
    d = T.kget(f"/markets?limit=200&series_ticker={urllib.parse.quote(r['ticker'])}")
    if d is None:
        return False
    ms = d.get("markets") or []
    live = [m for m in ms if m.get("status") == "active"]
    opens = sorted(m["open_time"] for m in ms if m.get("open_time"))
    r.update(markets=len(ms), open_markets=len(live), first_open=opens[0] if opens else "", checked_at=S.iso(now))
    if r.get("model") == "ladder check" and live and not r.get("ladder"):
        r["ladder"] = ladder_check(r["ticker"])
    return True


def ladder_check(series):
    """Model-free look at a new ladder: across each open event with mutually exclusive markets, the YES asks should
    sum to a dollar or more and the YES bids to a dollar or less."""
    evs = T.open_events(series) or []
    out, gap = [], False
    for e in evs[:20]:
        ms = [m for m in e.get("markets") or [] if m.get("status") == "active"]
        if not e.get("mutually_exclusive") or len(ms) < 2:
            continue
        asks = sum(num(m.get("yes_ask_dollars")) or 1.0 for m in ms)
        bids = sum(num(m.get("yes_bid_dollars")) for m in ms)
        gap = gap or asks < 0.97 or bids > 1.03
        out.append((asks, bids))
    if not out:
        return "no mutually exclusive event open"
    a, b = min(x[0] for x in out), max(x[1] for x in out)
    return f"{'GAP: ' if gap else ''}{len(out)} events, lowest ask sum {a:.2f}, highest bid sum {b:.2f}"


def hand_over(rows):
    """Temperature series the market-making test doesn't have yet go to its extra list."""
    base = {p + i for i in T.STATIONS for p in MM.PRE}
    extra = sorted(r["ticker"] for r in rows.values() if r.get("model") == "temperature" and r["ticker"] not in base)
    try:
        with open(MM.EXTRA_FILE, encoding="utf-8") as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = []
    if extra != old:
        os.makedirs(S.TRACK, exist_ok=True)
        with open(MM.EXTRA_FILE, "w", encoding="utf-8") as f:
            json.dump(extra, f)


def watch(now):
    st, rows = load_state(), load()
    first = not st.get("baseline")
    full = first or now - st.get("last_full", 0) >= FULL_EVERY
    ss = series_list(None if full else st.get("last_watch", now) - OVERLAP)
    if ss is None:
        STATE["error"] = "series list read failed"
        return 0
    seen, contracts, new = set(st["seen"]), set(st["contracts"]), []
    for s in ss:
        tk = s.get("ticker")
        if not tk or tk in seen:
            continue
        seeded = first and bool(TEMP_RE.match(tk)) and model_for(s) == "temperature"
        if not first or seeded:
            rows[tk] = classify(s, contracts - ({contract(s)} if seeded else set()), now, seeded)
            new.append(tk)
        seen.add(tk)
    contracts |= {contract(s) for s in ss if contract(s)}
    # markets of the new series (and, once a day for a week, of those that had none yet)
    n = 0
    for r in sorted(rows.values(), key=lambda r: r["found_at"], reverse=True):
        age = now - S.ts(r["found_at"])
        due = not r.get("checked_at") or (not num(r.get("open_markets")) and age < RECHECK_DAYS * 86400
                                           and now - S.ts(r["checked_at"]) >= 86400)
        if due and num(r.get("lead")) and n < MARKET_CHECKS:
            n += check_markets(r, now)
    st.update(seen=sorted(seen), contracts=sorted(contracts), last_watch=now)
    if first:
        st["baseline"] = S.iso(now)
    if full:
        st["last_full"] = now
    save(rows)
    save_state(st)
    hand_over(rows)
    STATE.update(last_watch=S.iso(now), series=len(seen), new=len(new), error=None)
    if new:
        S.log(f"kalshi new series: {len(new)} new ({', '.join(new[:8])})")
    return len(new)


# ---------------------------------------------------------------- the paper taker rule on model-priced markets
def taker_fee(p, n):
    return KM.fee(p, n, KM.TAKER)


def signal(p, b, a):
    """(side, price) when the listing is TAKE_EDGE or more off the fair value p after the fee, else None."""
    if 0 < a < 1 and p - a - KM.TAKER * a * (1 - a) >= TAKE_EDGE - 1e-9:
        return "yes", a
    if 0 < b < 1 and b - p - KM.TAKER * b * (1 - b) >= TAKE_EDGE - 1e-9:
        return "no", round(1 - b, 4)
    return None


def price(now):
    """One pass of the taker rule over the events the market-making test has just priced."""
    takes = load(TAKES, "id")
    evs = MM.load_state()["events"]
    n = 0
    for et, e in sorted(evs.items()):
        f = e.get("fair") or {}
        if e.get("closed") or f.get("skip") or not f.get("probs") or now - f.get("at", 0) > FAIR_MAX_AGE \
                or now >= e["close"]:
            continue
        mine = [r for r in takes.values() if r["event"] == et]
        for tk, lo, hi in e["bands"]:
            if len(mine) >= EVENT_TAKES:
                break
            p, q = f["probs"].get(tk), (f.get("quotes") or {}).get(tk)
            sg = signal(p, q[0], q[1]) if p is not None and q else None
            if not sg or any(r["ticker"] == tk and r["side"] == sg[0] for r in mine):
                continue
            STATE["signals"] += 1
            bk = T.book(tk)  # confirm on the order book: the ask of a side = 1 - the best bid of the other
            other = sorted((bk or {}).get("no" if sg[0] == "yes" else "yes") or [], reverse=True)
            if not other:
                continue
            ask, shown = round(1 - other[0][0], 4), other[0][1]
            ps = p if sg[0] == "yes" else 1 - p
            qty = min(TAKE_QTY, shown)
            if qty <= 0 or not (0 < ask < 1) or ps - ask - KM.TAKER * ask * (1 - ask) < TAKE_EDGE - 1e-9:
                continue
            fee = taker_fee(ask, qty)
            r = {"id": f"{tk}|{sg[0]}", "placed_at": S.iso(now), "series": e["series"], "event": et, "ticker": tk,
                 "station": e["station"], "kind": e["kind"], "band": MM.label(lo, hi), "side": sg[0], "price": ask,
                 "qty": qty, "shown": shown, "fair": round(ps, 4), "edge": round(ps - ask, 4),
                 "net_edge": round(ps - ask - fee / qty, 4), "fee": fee, "cost": round(qty * ask + fee, 4),
                 "mu": f.get("mu"), "sigma": f.get("sigma"), "lead_h": f.get("lead_h"), "obs": f.get("obs"),
                 "yes_bid": q[0], "yes_ask": q[1]}
            takes[r["id"]] = r
            mine.append(r)
            n += 1
    # settlement
    st = load_state()
    due = [r for r in takes.values() if not r.get("result")]
    if due and now - st.get("graded", 0) >= GRADE_EVERY:
        mk = T.markets([r["ticker"] for r in due])
        for r in due:
            m = mk.get(r["ticker"])
            sv = KM.settle_value(m, r["side"]) if m else None
            if not sv:
                continue
            v, r["result"] = sv
            r["payout"] = round(num(r["qty"]) * v, 4)
            r["profit"] = round(r["payout"] - num(r["cost"]), 4)
            r["official"], r["graded_at"] = m.get("expiration_value") or "", S.iso(now)
        st["graded"] = now
        save_state(st)
    if n or due:
        save(takes, TAKES, TCOLS, "placed_at")
    return n


def summarise(rs):
    done = [r for r in rs if r.get("result") in ("win", "loss", "void")]
    c, pnl = sum(num(r["qty"]) for r in done), sum(num(r["profit"]) for r in done)
    return {"entries": len(rs), "open": len(rs) - len(done), "trades": len(done), "contracts": round(c, 2),
            "profit": round(pnl, 2), "per_contract": round(pnl / c, 4) if c else None,
            "wins": sum(1 for r in done if r["result"] == "win"),
            "model_edge": round(sum(num(r["net_edge"]) for r in done) / len(done), 4) if done else None}


def verdict(rs, now):
    """kalshi_temp_mm.judge() on the paper entries."""
    v = MM.judge(rs, now, "qty", lambda r: r["placed_at"], BAR_N, FUTILE_N)
    v.update(trades=v["n"], need_trades=BAR_N,
             bar=f"+{BAR_EDGE * 100:.0f}c a contract after fees with the 95% band above zero, over {BAR_N}+ paper "
                 f"trades, at the final check on {CHECKPOINT}")
    return v


# ---------------------------------------------------------------- the daily digest
def hook():
    if os.environ.get("KALSHI_NEW_DIGEST") == "0":
        return None
    return (os.environ.get("KALSHI_NEW_WEBHOOK") or os.environ.get("STALE_DAILY_WEBHOOK")
            or S.webhook_file(S.DAILY_FILE) or os.environ.get("DISCORD_WEBHOOK"))


def digest_text(rows, since, now):
    """The digest for the leads found since `since`, or None when there are none."""
    new = [r for r in rows if r["found_at"] > since and not num(r.get("seeded"))]
    leads = [r for r in new if num(r.get("lead"))]
    if not leads:
        return None
    out = [f"**Kalshi new series** {len(new)} new since the last digest, {len(leads)} worth a look (paper only)"]
    for r in sorted(leads, key=lambda r: r["found_at"], reverse=True)[:8]:
        out.append(f"- `{r['ticker']}` {r['title']} ({r['category']}, {r['why']}). Settles on: {r['sources'] or '?'}."
                   f" Model: {r['model'] or 'none yet'}." + (f" {r['ladder']}." if r.get("ladder") else "")
                   + (f" First markets open {r['first_open'][:16].replace('T', ' ')} UTC." if r.get("first_open") else ""))
    if len(leads) > 8:
        out.append(f"- and {len(leads) - 8} more on the dashboard")
    mv, tv = MM.verdict(list(MM.load().values()), now), verdict(list(load(TAKES, "id").values()), now)
    c = lambda v: "n/a" if v is None else f"{v * 100:+.1f}c"
    z = lambda v: "" if v["z"] is None else f", z {v['z']:+.1f}"
    out.append(f"Temperature market making (paper): {mv['fills']} fills, {c(mv['per_contract'])} a contract{z(mv)}. "
               f"Taker rule: {tv['trades']} trades, {c(tv['per_contract'])}{z(tv)}. Bar: +3c with z of 2 or more at the "
               f"final check on {CHECKPOINT}" + (f"; next check {mv['next_check']}." if mv["next_check"] else "."))
    return "\n".join(out)[:1900]


def digest(now):
    st = load_state()
    day = S.et(now).strftime("%Y-%m-%d")
    if st.get("digest_day") == day or S.et(now).hour < DIGEST_HOUR or not st.get("baseline"):
        return False
    since = st.get("digest_at") or st["baseline"]
    msg = digest_text(list(load().values()), since, now)
    url = hook()
    sent = bool(msg and url and S.post(url, msg, "kalshi new series digest failed"))
    if msg and url and not sent:
        return False  # tried again next cycle
    st.update(digest_day=day, digest_at=S.iso(now))
    save_state(st)
    return sent


# ---------------------------------------------------------------- the thread
def run():
    with RLOCK:
        now = clock()
        st = load_state()
        if not st.get("baseline") or now - st.get("last_watch", 0) >= WATCH_EVERY:
            watch(now)
        price(now)
        digest(now)
        STATE["last_run"] = S.iso(now)
        return STATE


def loop():
    time.sleep(150)  # after the market-making test's first cycle
    while True:
        t0 = time.time()
        try:
            run()
        except Exception as e:
            STATE["error"] = f"{type(e).__name__}: {e}"
            S.log("kalshi new series crashed: " + traceback.format_exc().replace("\n", " | "))
        time.sleep(max(60, PRICE_EVERY - (time.time() - t0)))


def start():
    S.log("kalshi new series watcher (paper): start")
    threading.Thread(target=loop, daemon=True, name="kalshi_new_series").start()
    return True


def view(now=None):
    now = now or clock()
    rows, takes, st = list(load().values()), list(load(TAKES, "id").values()), load_state()
    week = S.iso(now - 7 * 86400)
    return {"paper": True, "state": STATE, "baseline": st.get("baseline"), "series_seen": len(st["seen"]),
            "found": len(rows), "leads": sum(1 for r in rows if num(r.get("lead"))),
            "found_week": sum(1 for r in rows if r["found_at"] >= week),
            "leads_week": sum(1 for r in rows if r["found_at"] >= week and num(r.get("lead"))),
            "digest": {"on": bool(hook()), "last": st.get("digest_at")},
            "rules": {"take_edge": TAKE_EDGE, "qty": TAKE_QTY, "event_takes": EVENT_TAKES, "taker_fee": KM.TAKER,
                      "watch_min": WATCH_EVERY // 60},
            "verdict": verdict(takes, now), "taker": summarise(takes),
            "by_side": [dict(side=s, **summarise([r for r in takes if r["side"] == s])) for s in ("yes", "no")],
            "series": sorted(rows, key=lambda r: (r["found_at"], r["ticker"]), reverse=True)[:500],
            "takes": sorted(takes, key=lambda r: r["placed_at"], reverse=True)[:400]}
