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
  readings); new ones join kalshi_temp's event book (tracking/kalshi_temp_series.json).
- "ladder check" (no model, any other lead with mutually exclusive markets): the day it lists, the sum of the YES
  asks and of the YES bids across each event; a set of asks under 97c or bids over 103c is a pricing gap.
- none: a lead to read by hand.
PAPER TAKER RULE (locked 2026-12-18, do not tune), on temperature markets, every PRICE_EVERY (10 min), from the fair
values kalshi_temp.price_events() has just computed (at most FAIR_MAX_AGE old). Until 2026-12-21 the paper
market-making test (kalshi_temp_mm.py) priced the events every 5 min and this rule read its prices; Thomas scrapped
that test on 2026-12-21, and since then this thread prices them itself, right before the rule, every 10 min. The
model and the rule are unchanged.
- Buy YES at the ask when fair - ask - fee >= TAKE_EDGE (10c); buy NO at 1 - YES bid when YES bid - fair - fee >= 10c.
  Fee: Kalshi's taker fee, 0.07 x price x (1 - price) a contract, rounded up to the cent on the order.
- The listing's quote must be confirmed on the public order book (GET /markets/{ticker}/orderbook): the paper fill
  is at the book's ask, for min(TAKE_QTY 5, the size shown there) contracts, if the edge still holds there.
- One entry per market and side, ever; at most EVENT_TAKES (2) entries per event (its bands are one bet).
- Held to settlement, graded from Kalshi's own result.
BIGGER SIZES (Thomas, 2026-12-26; a record beside the test, the rule, its size and the pass bar don't use it): each
  entry also logs every offer on our side of that same order book (`depth`, "price x contracts" from the best ask
  up). by_size() works out from it what $10, $25, $50 or $100 a trade (SIZES, fees included) would have bought and
  made, walking up the book and stopping in one of two ways:
  - "any": at the last offer still under the model's fair value after the fee;
  - "rule": at the last offer that still has the rule's own 10c edge.
  It counts only offers that were really there, so a trade often spends less than its size. It can't show other
  traders reacting to a big order. Entries from before this was added have no depth and are left out.
PASS BAR (tightened 2026-12-18 on Thomas's say-so, before any entry had settled), a significance test (judge()):
- The number: P/L per contract at settlement after fees, contract-weighted. A contract bought near 50c swings about
  50c, so a few hundred trades can't tell a 3c edge from luck; its standard error treats all entries of one city and
  local day as one bet, or all entries of one day across cities if that is wider (edge_stats()).
- PASS at the final check (CHECKPOINT, 2027-03-13): +3c or more (BAR_EDGE), z of Z_FINAL (1.96) or more (the 95% band
  above zero) and 200+ paper trades (BAR_N).
- Interim "not dead yet" checks (INTERIM: 2027-01-09 and 2027-02-06): an early pass needs z of Z_EARLY (3) or more,
  an early fail the top of the 95% band under +3c after FUTILE_N (100) trades; otherwise alive, not proven.
- Final check with neither: NOT PROVEN, which is not a pass. Each check is read at noon ET on the entries made before
  it, once they have settled. A pass earns a small real-money trial, not scale.
DIGEST: once a day after DIGEST_HOUR (9 am ET), only if a new lead was found since the last one: the leads, plus one
line on the paper taker rule. Webhook: KALSHI_NEW_WEBHOOK, else the stale-lines daily one. KALSHI_NEW_DIGEST=0
turns it off.

One daemon thread inside the dashboard (start()): every PRICE_EVERY it prices the temperature events
(kalshi_temp.price_events()), runs the taker rule, grades, and sends the digest when due; the series list is read
every WATCH_EVERY. Files: tracking/kalshi_new_series.csv (one row per new series), kalshi_new_takes.csv (one row per
paper entry), kalshi_new_series_state.json (tickers seen, contracts seen), kalshi_temp_events.json (kalshi_temp's
event book). view() feeds /api/kalshi_new."""
import csv, json, math, os, re, sys, threading, time, traceback, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import stale_lines as S
import kalshi_temp as T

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
BAR_EDGE, BAR_N, FUTILE_N = 0.03, 200, 100
Z_FINAL, Z_EARLY = 1.96, 3.0
INTERIM, CHECKPOINT = ["2027-01-09", "2027-02-06"], "2027-03-13"
CHECK_HOUR = "T17:00:00Z"  # noon ET
CHECK_AT = CHECKPOINT + CHECK_HOUR
DIGEST_HOUR = 9
SIZES = (10, 25, 50, 100)  # dollars a trade
COLS = ["found_at", "ticker", "title", "category", "frequency", "tags", "sources", "contract", "new_contract",
        "fee_type", "lead", "why", "model", "markets", "open_markets", "first_open", "ladder", "seeded", "checked_at"]
TCOLS = ["id", "placed_at", "series", "event", "ticker", "station", "kind", "band", "side", "price", "qty", "shown",
         "fair", "edge", "net_edge", "fee", "cost", "mu", "sigma", "lead_h", "obs", "yes_bid", "yes_ask", "result",
         "official", "payout", "profit", "graded_at", "depth"]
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
    return str(s.get("contract_url") or "").rsplit("/", 1)[-1]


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


def tidy(v, most=300):
    """A text of Kalshi's as the log and the digest can hold it: cut, no half characters (they fail the save), and no
    [text](address) or web address, which Discord would show as a link."""
    return str(v or "").encode("utf-8", "ignore").decode().replace("](", "] (").replace("://", ": //")[:most]


def classify(s, contracts, now, seeded=False):
    """The log row of a new series."""
    c = contract(s)
    newc = bool(c) and c not in contracts
    cat, fr = s.get("category") or "", s.get("frequency") or ""
    why = [w for w, on in ((f"recurs {fr.replace('_', ' ')}", fr in RECUR), (f"new contract ({c})", newc)) if on]
    lead = cat not in SKIP_CATS and bool(why)
    return {"found_at": SEEDED_AT if seeded else S.iso(now), "ticker": tidy(s["ticker"]), "title": tidy(s.get("title")),
            "category": tidy(cat), "frequency": tidy(fr), "tags": tidy(", ".join(str(t) for t in s.get("tags") or [])),
            "sources": tidy("; ".join(str(x.get("name") or "") for x in S.dicts(s.get("settlement_sources"))), 1000), "contract": tidy(c),
            "new_contract": int(newc), "fee_type": tidy(s.get("fee_type")), "lead": int(lead),
            "why": tidy("; ".join(why)) if lead else "", "model": model_for(s) if lead else "", "seeded": int(seeded)}


def check_markets(r, now):
    """How many markets the series has, how many trade, and when the first opens; for a ladder-check lead also the
    sums of the YES asks and bids of each open event."""
    d = T.kget(f"/markets?limit=200&series_ticker={urllib.parse.quote(r['ticker'])}")
    if d is None:
        return False
    ms = S.dicts(d.get("markets"))
    live = [m for m in ms if m.get("status") == "active"]
    opens = sorted(m["open_time"] for m in ms if m.get("open_time"))
    if r.get("model") == "ladder check" and live and not r.get("ladder"):
        r["ladder"] = ladder_check(r["ticker"])
    r.update(markets=len(ms), open_markets=len(live), first_open=tidy(opens[0]) if opens else "", checked_at=S.iso(now))
    return True


def ladder_check(series):
    """Model-free look at a new ladder: across each open event with mutually exclusive markets, the YES asks should
    sum to a dollar or more and the YES bids to a dollar or less."""
    evs = T.open_events(series) or []
    out, gap = [], False
    for e in evs[:20]:
        ms = [m for m in S.dicts(e.get("markets")) if m.get("status") == "active"]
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
    """Temperature series the event book doesn't have yet go to its extra list."""
    base = {p + i for i in T.STATIONS for p in T.PRE}
    extra = sorted(r["ticker"] for r in rows.values() if r.get("model") == "temperature" and r["ticker"] not in base)
    try:
        with open(T.EXTRA_FILE, encoding="utf-8") as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = []
    if extra != old:
        os.makedirs(S.TRACK, exist_ok=True)
        with open(T.EXTRA_FILE, "w", encoding="utf-8") as f:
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
    ss = S.dicts(ss)
    for s in ss:
        tk = s.get("ticker")
        if not tk or not S.plain(tk) or tk in seen:
            continue
        try:
            seeded = first and bool(TEMP_RE.match(tk)) and model_for(s) == "temperature"
            if not first or seeded:
                rows[tk] = classify(s, contracts - ({contract(s)} if seeded else set()), now, seeded)
                new.append(tk)
        except Exception as e:  # one entry that won't read is left out, not the whole watch (self-audit 2026-12-23);
            S.log(f"kalshi new series: {tk} left out, {type(e).__name__}: {e}")  # not in `seen`, so looked at again
            continue
        seen.add(tk)
    contracts |= {contract(s) for s in ss if contract(s)}
    # markets of the new series (and, once a day for a week, of those that had none yet)
    n = 0
    for r in sorted(rows.values(), key=lambda r: r["found_at"], reverse=True):
        age = now - S.ts(r["found_at"])
        due = not r.get("checked_at") or (not num(r.get("open_markets")) and age < RECHECK_DAYS * 86400
                                           and now - S.ts(r["checked_at"]) >= 86400)
        if due and num(r.get("lead")) and n < MARKET_CHECKS:
            try:
                n += check_markets(r, now)
            except Exception as e:  # its markets won't read: asked again at the next watch, and the other new series are
                n += 1              # still found and saved (self-audit 2026-12-30)
                S.log(f"kalshi new series: the markets of {r['ticker']} won't read, {type(e).__name__}: {str(e)[:200]}")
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
    return T.fee(p, n, T.TAKER)


def signal(p, b, a):
    """(side, price) when the listing is TAKE_EDGE or more off the fair value p after the fee, else None."""
    if 0 < a < 1 and p - a - T.TAKER * a * (1 - a) >= TAKE_EDGE - 1e-9:
        return "yes", a
    if 0 < b < 1 and b - p - T.TAKER * b * (1 - b) >= TAKE_EDGE - 1e-9:
        return "no", round(1 - b, 4)
    return None


def price(now):
    """One pass of the taker rule over the events kalshi_temp.price_events() has just priced."""
    takes = load(TAKES, "id")
    evs = T.load_events()["events"]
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
            if qty <= 0 or not (0 < ask < 1) or ps - ask - T.TAKER * ask * (1 - ask) < TAKE_EDGE - 1e-9:
                continue
            fee = taker_fee(ask, qty)
            r = {"id": f"{tk}|{sg[0]}", "placed_at": S.iso(now), "series": e["series"], "event": et, "ticker": tk,
                 "station": e["station"], "kind": e["kind"], "band": T.label(lo, hi), "side": sg[0], "price": ask,
                 "qty": qty, "shown": shown, "fair": round(ps, 4), "edge": round(ps - ask, 4),
                 "net_edge": round(ps - ask - fee / qty, 4), "fee": fee, "cost": round(qty * ask + fee, 4),
                 "mu": f.get("mu"), "sigma": f.get("sigma"), "lead_h": f.get("lead_h"), "obs": f.get("obs"),
                 "yes_bid": q[0], "yes_ask": q[1], "depth": depth_text(other)}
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
            sv = T.settle_value(m, r["side"]) if m else None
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


# ---------------------------------------------------------------- the same entries at bigger sizes
def depth_text(bids):
    """The offers on our side, best first, as "price x contracts" ("0.33x3 0.5x40"), from the other side's bids."""
    lv = [(round(1 - p, 4), q) for p, q in sorted(bids, reverse=True)]
    return " ".join(f"{a:g}x{round(q, 2):.12g}" for a, q in lv if 0 < a < 1)


def depth_of(r):
    """[(price, contracts)] of an entry's logged offers, best first; [] when it has none."""
    try:
        return sorted(tuple(float(x) for x in lv.split("x", 1)) for lv in (r.get("depth") or "").split())
    except ValueError:
        return []


def walk(levels, fair, size, min_edge):
    """(contracts, cost with fees) of buying up the offers with `size` dollars, only at prices whose edge under the
    fair value after the fee is min_edge or more."""
    n = spent = fees = 0.0
    for a, q in levels:
        f = T.TAKER * a * (1 - a)
        if fair - a - f < min_edge - 1e-4:  # `fair` is logged to 4 places
            break
        k = min(q, math.floor((size - spent - fees) / (a + f) * 100 + 1e-6) / 100)
        if k <= 0:
            break
        n, spent, fees = n + k, spent + k * a, fees + k * f
        if k < q:
            break
    return round(n, 2), round(spent + math.ceil(fees * 100 - 1e-6) / 100, 4)


def by_size(takes):
    """What the entries with a logged book would have bought, and made once settled, at each of SIZES. The return's
    95% band is edge_stats()'s, per dollar spent."""
    rs = [(r, lv) for r in takes for lv in [depth_of(r)] if lv]
    out = []
    for mode, edge in (("any", 1e-4), ("rule", TAKE_EDGE)):
        for size in SIZES:
            sim = []
            for r, lv in rs:
                n, cost = walk(lv, num(r["fair"]), size, edge)
                if n > 0:
                    x = {"event": r["event"], "station": r.get("station"), "n": n, "cost": cost, "size": size,
                         "edge": n * num(r["fair"]) - cost, "done": r.get("result") in ("win", "loss", "void")}
                    if x["done"]:
                        x["profit"] = n * num(r["payout"]) / num(r["qty"]) - cost
                    sim.append(x)
            done = [x for x in sim if x["done"]]
            es, N = edge_stats(done, "cost"), sum(x["n"] for x in sim)
            pc = lambda v: None if v is None else round(v * 100, 1)
            out.append({"mode": mode, "size": size, "entries": len(sim), "settled": len(done),
                        "spent": round(sum(x["cost"] for x in sim) / len(sim), 2) if sim else None,
                        "full": sum(1 for x in sim if x["cost"] >= 0.95 * size),
                        "contracts": round(N / len(sim), 1) if sim else None,
                        "model_edge": round(sum(x["edge"] for x in sim) / N, 4) if N else None,
                        "profit": round(sum(x["profit"] for x in done), 2), "staked": round(es["contracts"], 2),
                        "roi": pc(es["per"]), "lo": pc(es["lo"]), "hi": pc(es["hi"])})
    base = [r for r, _ in rs if r.get("result") in ("win", "loss", "void")]
    es = edge_stats(base, "cost")
    return {"entries": len(rs), "settled": len(base), "since": min((r["placed_at"] for r, _ in rs), default=None),
            "without": len(takes) - len(rs), "rows": out,
            "tested": {"spent": round(sum(num(r["cost"]) for r, _ in rs) / len(rs), 2) if rs else None,
                       "contracts": round(sum(num(r["qty"]) for r, _ in rs) / len(rs), 1) if rs else None,
                       "profit": round(sum(num(r["profit"]) for r in base), 2),
                       "roi": None if es["per"] is None else round(es["per"] * 100, 1)}}


# ---------------------------------------------------------------- the pass bar
def day_of(r):
    """The day part of a row's event ticker ("26DEC19" of KXHIGHCEGLL-26DEC19)."""
    return r["event"].split("-", 1)[1] if "-" in r["event"] else r["event"]


def edge_stats(rs, qty="qty"):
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


def verdict(rs, now):
    """judge() on the paper entries."""
    v = judge(rs, now, "qty", lambda r: r["placed_at"], BAR_N, FUTILE_N)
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
    tv = verdict(list(load(TAKES, "id").values()), now)
    c = lambda v: "n/a" if v is None else f"{v * 100:+.1f}c"
    z = lambda v: "" if v["z"] is None else f", z {v['z']:+.1f}"
    out.append(f"Temperature taker rule (paper): {tv['trades']} trades, {c(tv['per_contract'])} a contract{z(tv)}. Bar: +3c "
               f"with z of 2 or more at the final check on {CHECKPOINT}"
               + (f"; next check {tv['next_check']}." if tv["next_check"] else "."))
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
def reprice(now):
    """kalshi_temp's event book: fair values for the taker rule. A failed cycle leaves the last prices (the rule
    refuses any over FAIR_MAX_AGE old) and doesn't stop the watch."""
    try:
        T.price_events(now)
    except Exception as e:
        T.BOOK["error"] = f"{type(e).__name__}: {e}"
        S.log("kalshi temp prices failed: " + traceback.format_exc().replace("\n", " | "))


def run():
    with RLOCK:
        now = clock()
        reprice(now)
        st = load_state()
        if not st.get("baseline") or now - st.get("last_watch", 0) >= WATCH_EVERY:
            try:
                watch(now)
            except Exception as e:  # tried again next cycle; the paper rule and the digest go on (self-audit 2026-12-23)
                STATE["error"] = f"{type(e).__name__}: {e}"
                S.log("kalshi new series watch failed: " + traceback.format_exc().replace("\n", " | "))
        price(now)
        digest(now)
        STATE["last_run"] = S.iso(now)
        return STATE


def loop():
    time.sleep(75)  # let the dashboard start first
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
            "rules": {"take_edge": TAKE_EDGE, "qty": TAKE_QTY, "event_takes": EVENT_TAKES, "taker_fee": T.TAKER,
                      "watch_min": WATCH_EVERY // 60, "price_min": PRICE_EVERY // 60}, "model": T.book_view(),
            "verdict": verdict(takes, now), "taker": summarise(takes), "by_size": by_size(takes),
            "by_side": [dict(side=s, **summarise([r for r in takes if r["side"] == s])) for s in ("yes", "no")],
            "series": sorted(rows, key=lambda r: (r["found_at"], r["ticker"]), reverse=True)[:500],
            "takes": [{k: x for k, x in r.items() if k != "depth"}
                      for r in sorted(takes, key=lambda r: r["placed_at"], reverse=True)[:400]]}
