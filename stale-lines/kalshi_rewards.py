"""Paper test of market making for Kalshi's liquidity rewards, PAPER ONLY (Thomas, 2026-12-31: "Start with 48 hours").
It records the bids it would rest, the share of Kalshi's daily reward they would have earned and the fills the public
tape would have given them. It places no orders, holds no Kalshi credentials and makes no signed or write requests:
public GETs only.

QUESTION: on markets that close within 48 hours, are the rewards worth more than what a maker loses to better-informed
traders? Rewards are steady and small, the losses rare and large, so the two are counted apart and then together.

HOW KALSHI PAYS (its filing of 2026-12-15, in force from 2026-12-31 to 2027-06-01, and help.kalshi.com): each rewarded
market has a daily pool, a target size and a discount factor (1,000 contracts and 0.5 on all 6,894 programs of
2026-12-31). Once a second Kalshi reads the order book. Per side, bids count from the best one down until the target
size is reached; the reference price is the first level where a fifth of it is reached; a bid at or above that scores
its size, one below it scores size x 0.5 ^ (ticks below). A side is worth half the pool, split by score. A second in
which either side falls short of the target pays nobody.

RULE (locked 2026-12-31, do not tune):
- Markets: a live liquidity program, closing within HORIZON (48 h) and more than LAST (1 h) away, in CATS (politics,
  elections, economics, science and technology, entertainment). Left out: weekly and daily gas (scrapped 2026-12-21),
  natural gas prices, and power demand, which is weather (SKIP). Sports, crypto, weather and financial prices are other
  categories.
- Bids: at most one a side, QTY (500) contracts, at the reference price of everyone else's bids: the lowest price that
  still scores in full. Never at or above the other side's ask. The price follows the reference at every look.
- Which: every SELECT_EVERY (5 min) each possible bid gets an expected reward a day and is ranked by it per dollar it
  could lose (contracts x price). A bid is placed from MIN_RATE (0.5% a day) and MIN_EARN ($0.25 a day) up, best first,
  while the caps allow, and stays until it falls under half of either.
- Caps, on a paper bankroll of BANKROLL ($10,000): the most one event can lose, its markets added up, is EVENT_CAP
  ($500); all unsettled events together, the bankroll. One market holds at most QTY contracts net on a side: once
  filled, only the other side is quoted, which closes the position if it fills.
- Protection: every EVERY (30 s) it looks at the books. When a market's price (the middle of the two reference prices)
  has moved JUMP (3c; 2c under 10c or over 90c) within JUMP_WINDOW (10 min), when one side of its book has emptied, or
  when a bid took FILL_STOP (100) contracts or more since the last look, every bid of that event is pulled for COOLDOWN
  (30 min). Economic markets have no bids around the usual release times
  (RELEASES, Eastern), gas prices none while AAA updates (GAS_WINDOW). No bids in a market's last hour.
- Fills: trades printed after a bid was placed. At our price, only what is left of a trade once everyone ahead of us in
  the queue is used up (the queue is what stood at that price when we joined; it shrinks with trades and cancellations).
  Below our price, or when the book shows offers at our price or better, we are filled up to that size. A market's trades are
  read whenever the bids at our price or better have shrunk, and every TRADES_EVERY (5 min) anyway, always back to the
  last one seen, so a bid can't dodge anything that printed. Block trades don't count.
- Fills are held to settlement and graded from Kalshi's own result. mid_1h, the middle price an hour after the first
  fill, shows sooner whether the fills are bad ones.
REWARDS: at every look, our share of each side by the scoring above, times the pool for the seconds since the last look
  (GAP_MAX, 90 s, at most: time the bot was down earns nothing). Ticks are counted as whole cents, which is the stricter reading for us
  where a market trades in tenths. A market's reward for an Eastern day is rounded down to the cent, as Kalshi pays it.
  Not modelled: other makers reacting to our bids, which would lower the share.
FEES: the maker fee where the series has one (quadratic_with_maker_fees), else none.
PASS BAR (locked before the first bid; judge()). One event is one bet: its rewards plus its fills at settlement.
- The number: net dollars a day for each $1,000 at work (bids resting and positions held, averaged over time).
- PASS at the final check, CHECKPOINT (2027-01-28, four weeks): BAR_RATE ($3) or more, the low end of the estimate Thomas
  was given; z of Z_FINAL (1.96) or more, the error being the wider of events and settlement days as single bets;
  BAR_N (40) or more settled events; and still above zero after one more full EVENT_CAP loss, because a month without
  a bad event would otherwise look safer than it is.
- INTERIM check, 2027-01-14 (two weeks): PASS early only with z of Z_EARLY (3) or more, FAIL early if the top of the 95%
  range is under the bar after FUTILE_N (20) events. The net falling to -STOP_LOSS ($2,000) fails it at any time.
- Neither at the final check: NOT PROVEN, which is not a pass. A pass earns a small real-money trial, if Thomas wants one.

Kill switch: the file tracking/kalshi_rewards_KILL or KALSHI_REWARDS_OFF=1 (no bids; grading carries on).
One daemon thread inside the dashboard (start()). Files in tracking/: kalshi_rewards_fills.csv (one row per bid that
filled), kalshi_rewards_days.csv (one row per market and past day: reward, time, money at work), kalshi_rewards_state.json
(resting bids, today's rewards), kalshi_rewards_markets.json (programs, closing times, categories; safe to delete),
kalshi_rewards_actions.jsonl (fills, pulls, results). view() feeds /api/kalshi_rewards."""
import csv, json, math, os, re, sys, threading, time, traceback, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import stale_lines as S
import kalshi_temp as T

FILLS = os.path.join(S.TRACK, "kalshi_rewards_fills.csv")
DAYS = os.path.join(S.TRACK, "kalshi_rewards_days.csv")
ACTIONS = os.path.join(S.TRACK, "kalshi_rewards_actions.jsonl")
STATE_FILE = os.path.join(S.TRACK, "kalshi_rewards_state.json")
MARKETS_FILE = os.path.join(S.TRACK, "kalshi_rewards_markets.json")
KILL = os.path.join(S.TRACK, "kalshi_rewards_KILL")

HORIZON, LAST = 48 * 3600, 3600
CATS = {"Politics", "Elections", "Economics", "Science and Technology", "Entertainment"}
SKIP = re.compile(r"^(KX)?(AAAGAS[WD]|GASD?$|NGAS|TXERCOT|PJM)")
GAS = re.compile(r"^KXAAAGAS")
QTY = 500
MIN_RATE, MIN_EARN = 0.005, 0.25
BANKROLL, EVENT_CAP, STOP_LOSS = 10000.0, 500.0, 2000.0
EVERY, SELECT_EVERY, TRADES_EVERY, GAP_MAX = 30, 300, 300, 90
JUMP, JUMP_EDGE, JUMP_WINDOW, FILL_STOP, COOLDOWN = 0.03, 0.02, 600, 100.0, 1800
RELEASES = [((8, 15), (8, 45)), ((9, 45), (10, 15)), ((11, 45), (12, 15)), ((13, 45), (14, 45))]  # Eastern, Economics
GAS_WINDOW = ((2, 30), (6, 0))
PROGRAMS_EVERY, SERIES_EVERY, GRADE_EVERY = 600, 86400, 3600
BATCH, INFO_CALLS = 50, 3          # markets a call; closing-time reads a cycle
INFO_NEAR, INFO_FAR = 3600, 86400  # how often a closing time is read again: closing within 3 days, and later
MAKER = 0.0175                     # Kalshi's maker fee: MAKER x price x (1 - price) a contract, where there is one
BAR_RATE, BAR_N, FUTILE_N, Z_FINAL, Z_EARLY = 3.0, 40, 20, 1.96, 3.0
STARTED, INTERIM, CHECKPOINT = "2026-12-31", ["2027-01-14"], "2027-01-28"
CHECK_HOUR = "T17:00:00Z"  # noon ET
SETTLE_WAIT = 7 * 86400    # how long a check waits for fills on markets that have closed
FCOLS = ["id", "placed_at", "category", "series", "event", "ticker", "title", "side", "price", "qty", "ahead", "filled",
         "cost", "fees", "first_fill_at", "last_fill_at", "how", "mid", "mid_1h", "close", "result", "payout", "profit",
         "graded_at"]
DCOLS = ["day", "ticker", "event", "series", "category", "earned", "seconds", "paid_seconds", "cap_seconds"]
STATE = {"waiting": 0, "last_run": None, "error": None, "calls": 0, "seconds": 0, "universe": 0, "programs": 0}
MEM = {"m": None, "books": {}, "books_at": 0.0}  # the markets file, and the last look at every book of the universe
RLOCK, ALOCK = threading.RLock(), threading.Lock()
clock = time.time
num = T.num
q_ = urllib.parse.quote


# ---------------------------------------------------------------- files
def killed():
    return os.environ.get("KALSHI_REWARDS_OFF") == "1" or os.path.exists(KILL)


def read_json(path, d):
    try:
        with open(path, encoding="utf-8") as f:
            x = json.load(f)
        return x if isinstance(x, dict) else d
    except (OSError, ValueError):
        return d


def write_json(path, x):
    os.makedirs(S.TRACK, exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(x, f)
    os.replace(path + ".tmp", path)


def load_state():
    st = read_json(STATE_FILE, {})
    for k, v in (("quotes", {}), ("cool", {}), ("mids", {}), ("today", {}), ("counts", {}), ("day", ""), ("seq", 0)):
        st.setdefault(k, v)
    return st


def known():
    """{"programs": {ticker: {...}}, "info": {ticker: {...}}, "series": {ticker: {...}}}, kept in memory."""
    if MEM["m"] is None:
        MEM["m"] = read_json(MARKETS_FILE, {})
        for k in ("programs", "info", "series"):
            MEM["m"].setdefault(k, {})
    return MEM["m"]


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_csv(path, cols, rows):
    os.makedirs(S.TRACK, exist_ok=True)
    with open(path + ".tmp", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in cols})
    os.replace(path + ".tmp", path)


def load():
    return {r["id"]: r for r in read_csv(FILLS)}


def save(rows):
    write_csv(FILLS, FCOLS, sorted(rows.values(), key=lambda r: (r["placed_at"], r["id"])))


def act(now, what, **kw):
    os.makedirs(S.TRACK, exist_ok=True)
    with ALOCK, open(ACTIONS, "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": S.iso(now), "action": what, **kw}) + "\n")


def bump(st, k, n=1):
    st["counts"][k] = st["counts"].get(k, 0) + n


# ---------------------------------------------------------------- Kalshi reads
def kget(path):
    """One public GET. A refused one is tried again sooner than elsewhere: a long wait would hold up every other bid, and
    what stays unread is read at the next look."""
    return T.fetch(T.KB + path, "kalshi", back=1)


def chunks(x, n=BATCH):
    x = sorted(x)
    return [x[i:i + n] for i in range(0, len(x), n)]


def read_programs(k, now):
    """Live liquidity programs by market: dollars a second, target, discount. The old list stays if the read fails."""
    out, cur = {}, ""
    for _ in range(10):
        d = kget("/incentive_programs?status=active&type=liquidity&limit=10000" + (f"&cursor={q_(cur)}" if cur else ""))
        if d is None:
            return False
        for p in S.dicts(d.get("incentive_programs")):
            tk = p.get("market_ticker")
            try:
                a, b = S.ts(p["start_date"]), S.ts(p["end_date"])
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
            pool, target = num(p.get("period_reward")) / 10000, num(p.get("target_size_fp"))
            cap, disc = num(p.get("max_reward_per_account")) / 10000, num(p.get("discount_factor_bps")) / 1e4
            if p.get("incentive_type") != "liquidity" or not S.plain(tk) or b <= a or pool <= 0 or target <= 0 \
                    or not 0 <= disc <= 1:
                continue
            x = {"start": a, "end": b, "rate": pool / (b - a), "target": target, "discount": disc,
                 "event": str(p.get("event_ticker") or tk.rsplit("-", 1)[0]), "series": str(p.get("series_ticker") or tk.split("-", 1)[0])}
            if cap > 0:
                x["cap_day"] = cap * 86400 / (b - a)
            if tk not in out or x["rate"] > out[tk]["rate"]:  # two programs on one market: only the larger is counted
                out[tk] = x
        cur = d.get("next_cursor") or ""
        if not cur:
            break
    k["programs"], k["programs_at"] = out, now
    return True


def read_series(k, now):
    """Category and fee type of every series that has a program."""
    want = {p["series"] for p in k["programs"].values()} - set(k["series"])
    keep = lambda s: {"category": str(s.get("category") or ""), "fee": str(s.get("fee_type") or ""), "title": str(s.get("title") or "")[:120],
                      "mult": num(s.get("fee_multiplier"), 1.0)}
    if len(want) > 15 or now - k.get("series_at", 0) >= SERIES_EVERY:
        d = kget("/series?limit=20000")
        rows = S.dicts((d or {}).get("series"))
        if rows:
            used = {p["series"] for p in k["programs"].values()} | set(k["series"])
            k["series"].update((s["ticker"], keep(s)) for s in rows if s.get("ticker") in used)
            k["series_at"] = now
            want -= set(k["series"])
        elif len(want) > 15:
            return
    for s in sorted(want)[:15]:
        d = kget("/series/" + q_(s))
        if d is not None and isinstance(d.get("series"), dict):
            k["series"][s] = keep(d["series"])


def keep_info(k, m, now):
    """What this module needs of a market listing, kept under its ticker."""
    try:
        close = S.ts(m["close_time"])
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    title = " ".join(str(x) for x in (m.get("title"), m.get("yes_sub_title")) if x)
    k["info"][m["ticker"]] = x = {"close": close, "status": str(m.get("status")), "at": now, "event": str(m.get("event_ticker") or ""),
                                  "title": title[:180] if S.plain(title[:180]) else m["ticker"]}
    return x


def allowed(k, p):
    s = k["series"].get(p["series"])
    return bool(s and s["category"] in CATS and not SKIP.search(p["series"]))


def read_info(k, now, calls=INFO_CALLS):
    """Closing times of the allowed rewarded markets, a few calls a cycle: new ones first, then the oldest reads."""
    due = []
    for tk, p in k["programs"].items():
        if allowed(k, p):
            i = k["info"].get(tk)
            if i is None:
                due.append((0, tk))
            elif now - i["at"] >= (INFO_NEAR if i["close"] - now < 3 * 86400 else INFO_FAR):
                due.append((i["at"], tk))
    due = [tk for _, tk in sorted(due)[:calls * BATCH]]
    for part in chunks(due):
        got = T.markets(part)
        for tk, m in got.items():
            keep_info(k, m, now)
        for tk in part:
            if tk not in got and tk in k["info"]:
                k["info"][tk]["at"] = now
    return len(due)


def refresh(now):
    """The programs and their series; what is no longer rewarded or needed is dropped."""
    k = known()
    due = now - k.get("programs_at", 0) >= PROGRAMS_EVERY
    if not due and any(k["programs"].get(tk, {}).get("end", now + 1) <= now for tk in MEM["books"]):
        due = now - k.get("programs_at", 0) >= 60  # a program just ran out: Kalshi's next one starts right away
    if due and read_programs(k, now):
        read_series(k, now)
        k["info"] = {tk: i for tk, i in k["info"].items() if tk in k["programs"] or i["close"] > now - 14 * 86400}
        write_json(MARKETS_FILE, k)
    return k


def books(tickers):
    """{ticker: {"yes": [(price, size)], "no": [...]}} resting bids, best first, 50 markets a call."""
    out = {}
    for part in chunks(tickers):
        d = kget("/markets/orderbooks?" + "&".join("tickers=" + q_(t) for t in part))
        for o in S.dicts((d or {}).get("orderbooks")):
            ob = o.get("orderbook_fp")
            if not isinstance(o.get("ticker"), str) or not isinstance(ob, dict):
                continue
            try:
                out[o["ticker"]] = {s: sorted(((num(p), num(n)) for p, n in ob.get(s + "_dollars") or [] if num(n) > 0 and 0 < num(p) < 1),
                                              reverse=True) for s in ("yes", "no")}
            except (TypeError, ValueError):
                continue
    return out


def trades_since(ticker, t_from, t_to):
    out, cur = [], ""
    for _ in range(50):  # pages of 100: Kalshi's rate limit counts a page of 1,000 as far more than one call
        d = kget(f"/markets/trades?ticker={q_(ticker)}&limit=100&min_ts={int(t_from)}&max_ts={int(t_to) + 1}"
                   + (f"&cursor={q_(cur)}" if cur else ""))
        if d is None:
            return None
        got = S.dicts(d.get("trades"))
        out += got
        cur = d.get("cursor")
        if not cur or not got:
            break
    return out


# ---------------------------------------------------------------- the book and the reward
def best(b, side):
    return b[side][0][0] if b[side] else None


def mid(b):
    y, n = best(b, "yes"), best(b, "no")
    return None if y is None or n is None else round((y + 1 - n) / 2, 5)


def steady(b, target):
    """The middle between the two reference prices, which a one-contract bid can't move; None when a side is too thin."""
    y, n = reference(b["yes"], target), reference(b["no"], target)
    return None if y is None or n is None else round((y + 1 - n) / 2, 5)


def reference(levels, target):
    """The first price from the best bid down where a fifth of the target size is reached, or None."""
    c = 0.0
    for p, n in levels:
        c += n
        if c >= target / 5 - 1e-9:
            return p
    return None


def lip_side(levels, target, d, mine=None):
    """Kalshi's scoring of one side: (the target is reached, our share). levels: the others' bids; mine: (price, size)."""
    agg = {}
    for p, n in levels:
        agg.setdefault(round(p, 4), [0.0, 0.0])[0] += n
    if mine and mine[1] > 0:
        agg.setdefault(round(mine[0], 4), [0.0, 0.0])[1] += mine[1]
    cum, ref, seen = 0.0, None, []
    for p in sorted(agg, reverse=True):
        o, m = agg[p]
        cum += o + m
        seen.append((p, o, m))
        if ref is None and cum >= target / 5 - 1e-9:
            ref = p
        if cum >= target - 1e-9:
            break
    else:
        return False, 0.0
    tot = my = 0.0
    for p, o, m in seen:
        w = d ** max(0.0, round((ref - p) * 100, 4))
        tot, my = tot + w * (o + m), my + w * m
    return True, my / tot if tot else 0.0


def shares(b, p, mine):
    """Our share of each side, {"yes", "no"}, or None when a side falls short of the target. mine: {side: (price, size)}."""
    out = {}
    for s in ("yes", "no"):
        ok, out[s] = lip_side(b[s], p["target"], p["discount"], mine.get(s))
        if not ok:
            return None
    return out


def per_day(p, sh):
    """Dollars a day of one side's share."""
    return p["rate"] * 86400 * 0.5 * sh


# ---------------------------------------------------------------- risk
def held(rows):
    """{ticker: {"event", "yes": contracts, "no": contracts, "cost"}} of the unsettled fills."""
    out = {}
    for r in rows.values():
        if not r.get("result"):
            x = out.setdefault(r["ticker"], {"event": r["event"], "yes": 0.0, "no": 0.0, "cost": 0.0})
            x[r["side"]] += num(r["filled"])
            x["cost"] += num(r["cost"])
    return out


def market_worst(pos, rest):
    """The most one market can lose: positions held, plus each resting bid (side: (contracts, price)) where it loses."""
    pos = pos or {"yes": 0.0, "no": 0.0, "cost": 0.0}
    lose = lambda s: rest[s][0] * rest[s][1] if s in rest else 0.0
    return max(0.0, pos["cost"] - pos["yes"] + lose("no"), pos["cost"] - pos["no"] + lose("yes"))


def room(pos, side):
    """Contracts a bid may still take: QTY net a side."""
    pos = pos or {"yes": 0.0, "no": 0.0}
    return max(0.0, min(QTY, QTY - (pos[side] - pos["no" if side == "yes" else "yes"])))


def exposure(quotes, pos):
    """Worst case by event, from what is held and what rests."""
    rest, ev, out = {}, {tk: x["event"] for tk, x in pos.items()}, {}
    for q in quotes.values():
        rest.setdefault(q["ticker"], {})[q["side"]] = (q["qty"] - q["filled"], q["price"])
        ev[q["ticker"]] = q["event"]
    for tk, e in ev.items():
        out[e] = out.get(e, 0.0) + market_worst(pos.get(tk), rest.get(tk, {}))
    return out


# ---------------------------------------------------------------- when not to quote
def in_window(now, window):
    t = S.et(now)
    a, b = window
    return a <= (t.hour, t.minute) < b


def standing(k, st, tk, now):
    """Why a market may not be quoted now, or None."""
    p, i = k["programs"].get(tk), k["info"].get(tk)
    if not p or not (p["start"] <= now < p["end"]) or not allowed(k, p):
        return "no live reward"
    if not i or i["status"] not in ("active", "open"):
        return "not trading"
    if not now + LAST < i["close"] <= now + HORIZON:
        return "closing time"
    if st["cool"].get(p["event"], 0) > now:
        return "standing down"
    if k["series"][p["series"]]["category"] == "Economics" and any(in_window(now, w) for w in RELEASES):
        return "economic release"
    if GAS.search(p["series"]) and in_window(now, GAS_WINDOW):
        return "economic release"
    return None


# ---------------------------------------------------------------- bids
def options(k, st, tk, b, pos):
    """The possible bids of one market: {side: (price, contracts)} at the others' reference price."""
    p, out = k["programs"][tk], {}
    for side, other in (("yes", "no"), ("no", "yes")):
        ref, n = reference(b[side], p["target"]), room(pos.get(tk), side)
        if ref is None or n < 1 or (b[other] and ref >= 1 - b[other][0][0] - 1e-9):
            continue
        out[side] = (ref, n)
    return out


def worth(p, b, mine):
    """{side: dollars a day} of the bids in mine, with only the ones that pay."""
    sh = shares(b, p, mine)
    return {s: per_day(p, sh[s]) for s in mine} if sh else {}


def new_quote(st, k, tk, side, price, qty, b, earn):
    p, now = k["programs"][tk], clock()
    st["seq"] += 1
    bump(st, "placed")
    ahead = sum(n for x, n in b[side] if abs(x - price) < 1e-9)
    q = {"id": f"{tk}|{side}|{int(now)}|{st['seq']}", "ticker": tk, "event": p["event"], "series": p["series"], "side": side,
         "price": price, "qty": qty, "filled": 0.0, "ahead": ahead, "ahead0": ahead, "placed_at": S.iso(now), "last_check": now,
         "mid": mid(b), "earn": round(earn, 4), "how": "", "read": now}
    q["sig"] = signature(b, q)
    return q


def select(k, st, pos, bk, now, only=None):
    """Work out the bids that should rest now, best reward per dollar at risk first, within the caps. A resting bid whose
    price still is the target keeps its place in the queue. only: just keep up these markets (between two selections)."""
    old, cands = st["quotes"], []
    for tk, b in bk.items():
        if (only is not None and tk not in only) or standing(k, st, tk, now):
            continue
        p, o = k["programs"][tk], options(k, st, tk, b, pos)
        if only is not None:
            o = {s: v for s, v in o.items() if f"{tk}|{s}" in old}
        for _ in range(2):  # dropping one side can leave the other short of the target
            e = worth(p, b, o)
            ok = {}
            for s, (px, n) in o.items():
                ease = 0.5 if f"{tk}|{s}" in old else 1.0
                if e.get(s, 0.0) >= MIN_EARN * ease and e[s] / (px * n) >= MIN_RATE * ease:
                    ok[s] = (px, n)
            if ok == o:
                break
            o = ok
        e = worth(p, b, o)
        cands += [(e[s] / (px * n), tk, s, px, n, e[s]) for s, (px, n) in o.items() if s in e]
    keep, rest = {}, {}
    risk = exposure({}, pos)
    total = sum(risk.values())
    for r, tk, s, px, n, e in sorted(cands, key=lambda c: (-c[0], c[1], c[2])):
        ev, now_rest = k["programs"][tk]["event"], rest.get(tk, {})
        add = market_worst(pos.get(tk), {**now_rest, s: (n, px)}) - market_worst(pos.get(tk), now_rest)
        if risk.get(ev, 0.0) + add > EVENT_CAP + 1e-9 or total + add > BANKROLL + 1e-9:
            bump(st, "cap_blocks")
            continue
        risk[ev], total = risk.get(ev, 0.0) + add, total + add
        rest.setdefault(tk, {})[s] = (n, px)
        q = old.get(f"{tk}|{s}")
        if q and abs(q["price"] - px) < 1e-9 and q["qty"] - q["filled"] > 0.5:
            q["earn"] = round(e, 4)
        else:
            if q:
                bump(st, "moved")
            q = new_quote(st, k, tk, s, px, n, bk[tk], e)
        keep[f"{tk}|{s}"] = q
    # one side can lose its place to a cap: a bid left alone on a market short of the target earns nothing
    for tk in {q["ticker"] for q in keep.values()}:
        mine = {q["side"]: (q["price"], q["qty"] - q["filled"]) for q in keep.values() if q["ticker"] == tk}
        if shares(bk[tk], k["programs"][tk], mine) is None:
            for s in mine:
                del keep[f"{tk}|{s}"]
    bump(st, "pulled", sum(1 for x in old if x not in keep))
    st["quotes"] = keep


# ---------------------------------------------------------------- fills
def signature(b, q):
    """The others' bids at our price or better. A trade that reaches us has to change them first."""
    return [list(x) for x in b[q["side"]] if x[0] >= q["price"] - 1e-9] if b else None


def shrunk(q, b):
    """Any of those bids is smaller than at the last look, or gone (or the book can't be read)."""
    now, was = signature(b, q), q.get("sig")
    if now is None or was is None:
        return True
    now = {round(p, 4): n for p, n in now}
    return any(now.get(round(p, 4), 0.0) < n - 1e-9 for p, n in was)


def fill(q, trades, b, upto):
    """Fill a resting bid from the trades printed since the newest one it has seen, up to `upto` (the close), and from
    the book now. Returns the contracts filled."""
    side, p, start, newest = q["side"], q["price"], q["filled"], q["last_check"]
    left = lambda: q["qty"] - q["filled"]

    def take(n, when, how):
        n = round(min(left(), n), 2)
        if n > 0:
            q["filled"] = round(q["filled"] + n, 2)
            q["first_fill_at"], q["last_fill_at"] = q.get("first_fill_at") or when, when
            q["how"] = q["how"] or how

    for t in sorted(trades or [], key=lambda t: str(t.get("created_time"))):
        try:
            at = S.ts(t["created_time"])
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        n, y = num(t.get("count_fp")), num(t.get("yes_price_dollars"))
        newest = max(newest, at)
        if not (q["last_check"] < at <= upto) or n <= 0 or not 0 < y < 1 or t.get("is_block_trade"):
            continue
        px = y if side == "yes" else num(t.get("no_price_dollars"), round(1 - y, 4))
        if px < p - 1e-9:
            take(n, t["created_time"], "through")
        elif px <= p + 1e-9:
            if t.get("taker_side") == side:  # someone bought our side at our price: that offer would have met our bid first
                take(n, t["created_time"], "through")
            else:
                past = max(0.0, n - q["ahead"])
                q["ahead"] = max(0.0, q["ahead"] - n)
                take(past, t["created_time"], "queue")
    q["last_check"] = newest  # not the clock: a trade Kalshi lists a few seconds late still counts next time
    if b is not None:
        other = "no" if side == "yes" else "yes"
        cross = sum(n for x, n in b[other] if x >= 1 - p - 1e-9)
        if cross > 0:
            take(cross, S.iso(upto), "crossed")
        q["ahead"] = min(q["ahead"], sum(n for x, n in b[side] if abs(x - p) < 1e-9))
    return round(q["filled"] - start, 2)


def fee_rate(k, series):
    s = k["series"].get(series) or {}
    return 0.0 if s.get("fee") == "quadratic" else MAKER * (s.get("mult") or 1.0)


def to_row(k, q, rows):
    i, s = k["info"].get(q["ticker"]) or {}, k["series"].get(q["series"]) or {}
    r = rows.setdefault(q["id"], {"id": q["id"], "placed_at": q["placed_at"], "category": s.get("category", ""), "series": q["series"],
                                  "event": q["event"], "ticker": q["ticker"], "title": i.get("title", ""), "side": q["side"],
                                  "price": q["price"], "qty": q["qty"], "ahead": round(q["ahead0"], 2), "mid": q["mid"],
                                  "close": S.iso(i["close"]) if i else ""})
    fees = T.fee(q["price"], q["filled"], fee_rate(k, q["series"]))
    r.update(filled=q["filled"], fees=fees, cost=round(q["filled"] * q["price"] + fees, 4), how=q["how"],
             first_fill_at=q["first_fill_at"], last_fill_at=q["last_fill_at"])
    return r


def stand_down(st, event, why, now, **kw):
    if st["cool"].get(event, 0) <= now:
        act(now, "stand_down", event=event, why=why, **kw)
        bump(st, "stand_downs")
    st["cool"][event] = now + COOLDOWN
    for key in [x for x, q in st["quotes"].items() if q["event"] == event]:
        del st["quotes"][key]


def jumped(hist, m, now):
    """The middle price has moved too far within the window. hist: [[time, mid]], brought up to date here."""
    hist[:] = [x for x in hist if now - x[0] <= JUMP_WINDOW] + [[round(now), m]]
    lim = JUMP_EDGE if min(x[1] for x in hist) < 0.10 or max(x[1] for x in hist) > 0.90 else JUMP
    return max(abs(m - x[1]) for x in hist) >= lim - 1e-9


# ---------------------------------------------------------------- rewards
def roll_day(st, now):
    """Past days go from the state to the days file, once."""
    day = S.et(now).strftime("%Y-%m-%d")
    if st["day"] != day:
        if st["today"]:
            old = [r for r in read_csv(DAYS) if r["day"] != st["day"]]
            write_csv(DAYS, DCOLS, old + [dict(r, day=st["day"], ticker=tk) for tk, r in sorted(st["today"].items())])
        st["day"], st["today"] = day, {}


def accrue(k, st, pos, bk, now):
    """Rewards and money at work since the last look."""
    dt = min(GAP_MAX, now - st.get("accrued", now))
    st["accrued"] = now
    mine = {}
    for q in st["quotes"].values():
        mine.setdefault(q["ticker"], {})[q["side"]] = (q["price"], q["qty"] - q["filled"])
    if dt <= 0:
        return
    for tk in set(mine) | set(pos):
        p, i = k["programs"].get(tk), k["info"].get(tk) or {}
        ev = pos[tk]["event"] if tk in pos else next(q["event"] for q in st["quotes"].values() if q["ticker"] == tk)
        se = tk.split("-", 1)[0] if not p else p["series"]
        r = st["today"].setdefault(tk, {"event": ev, "series": se, "category": (k["series"].get(se) or {}).get("category", ""),
                                        "earned": 0.0, "seconds": 0.0, "paid_seconds": 0.0, "cap_seconds": 0.0})
        x = pos.get(tk)
        paired = min(x["yes"], x["no"]) if x else 0.0  # a YES and a NO are a dollar in hand, no longer at work
        r["cap_seconds"] = round(r["cap_seconds"] + dt * (sum(a * n for a, n in mine.get(tk, {}).values()) + max(0.0, (x["cost"] if x else 0.0) - paired)), 1)
        if tk not in mine:
            continue
        r["seconds"] = round(r["seconds"] + dt, 1)
        if not p or tk not in bk or not (p["start"] <= now < p["end"]) or i.get("status") not in ("active", "open"):
            continue
        sh = shares(bk[tk], p, mine[tk])
        if sh:
            got = r["earned"] + p["rate"] * 0.5 * (sh["yes"] + sh["no"]) * dt
            r["earned"] = round(min(got, p.get("cap_day", got)), 6)
            r["paid_seconds"] = round(r["paid_seconds"] + dt, 1)


def paid(x):
    """What Kalshi would pay for one market and day: rounded down to the cent."""
    return math.floor(num(x) * 100 + 1e-6) / 100


# ---------------------------------------------------------------- results
def grade(rows, k, now):
    todo = {r["ticker"] for r in rows.values() if not r.get("result")}
    n = 0
    for tk, m in (T.markets(todo) if todo else {}).items():
        keep_info(k, m, now)
        for r in rows.values():
            v = T.settle_value(m, r["side"]) if r["ticker"] == tk and not r.get("result") else None
            if v:
                r["result"], r["graded_at"] = v[1], S.iso(now)
                r["payout"] = round(num(r["filled"]) * v[0], 4)
                r["profit"] = round(r["payout"] - num(r["cost"]), 4)
                act(now, "result", id=r["id"], result=r["result"], profit=r["profit"])
                n += 1
    return n


def mark(rows, bk, now):
    """The middle price an hour after a bid's first fill (blank if nobody looked within the next 30 minutes)."""
    for r in rows.values():
        if r.get("mid_1h") in (None, "") and r.get("first_fill_at") and r["ticker"] in bk \
                and 3600 <= now - S.ts(r["first_fill_at"]) < 5400 and mid(bk[r["ticker"]]) is not None:
            r["mid_1h"] = mid(bk[r["ticker"]])


# ---------------------------------------------------------------- one look
def run():
    with RLOCK:
        return _run()


def _run():
    now, t0, c0 = clock(), time.time(), T.CALLS.get("kalshi", 0)
    st, rows = load_state(), load()
    st.setdefault("started", S.iso(now))
    k = refresh(now)
    now = clock()  # the reads above can take a while the first time
    roll_day(st, now)
    before = json.dumps(list(rows.values()))
    pos = held(rows)

    # 1. what happened to the resting bids since the last look
    tks = {q["ticker"] for q in st["quotes"].values()}
    watch = tks | {tk for tk, x in pos.items() if (k["info"].get(tk) or {}).get("close", 0) > now}
    bk, hit = books(watch), {}
    for tk in sorted(tks):
        qs, upto, tr = [q for q in st["quotes"].values() if q["ticker"] == tk], clock(), None
        if any(shrunk(q, bk.get(tk)) or upto - q.get("read", 0) >= TRADES_EVERY for q in qs):
            tr = trades_since(tk, min(q["last_check"] for q in qs), upto)
        for q in qs:
            got = fill(q, tr, bk.get(tk), min(upto, (k["info"].get(tk) or {}).get("close", upto)))
            if tr is not None:
                q["read"] = upto
            if tk in bk and (tr is not None or not shrunk(q, bk[tk])):  # after a failed read, it is asked again next time
                q["sig"] = signature(bk[tk], q)
            if got > 0:
                to_row(k, q, rows)
                hit[q["event"]] = max(hit.get(q["event"], 0.0), got)
                bump(st, "fills")
                act(now, "fill", id=q["id"], qty=got, price=q["price"], how=q["how"], mid=mid(bk[tk]) if tk in bk else None)
    pos = held(rows)
    accrue(k, st, pos, bk, now)
    for key in [x for x, q in st["quotes"].items() if q["qty"] - q["filled"] < 1]:
        del st["quotes"][key]

    # 2. protection
    for ev, got in hit.items():
        if got >= FILL_STOP:
            stand_down(st, ev, "filled", now, contracts=got)
    st["cool"] = {e: t for e, t in st["cool"].items() if t > now}
    full = now - st.get("selected", 0) >= (2 * EVERY if STATE.get("waiting") else SELECT_EVERY)  # sooner while closing times come in
    uni = {tk for tk in k["programs"] if standing(k, st, tk, now) in (None, "standing down")} if full else set()
    bk = books(watch | uni)  # again: reading the trades can take half a minute, and the new bids go by the book as it is now
    if full:
        STATE["universe"] = len(uni)
        STATE["pool_day"] = round(sum(k["programs"][tk]["rate"] * 86400 for tk in uni))
    for tk, b in bk.items():
        p = k["programs"].get(tk)
        m = steady(b, p["target"]) if p else None
        if m is not None and jumped(st["mids"].setdefault(tk, []), m, now):
            stand_down(st, p["event"], "price jump", now, ticker=tk, mid=m)
        elif p and m is None and any(q["ticker"] == tk for q in st["quotes"].values()):
            stand_down(st, p["event"], "one side of the book emptied", now, ticker=tk)
    st["mids"] = {tk: h for tk, h in st["mids"].items() if h and now - h[-1][0] <= JUMP_WINDOW}

    # 3. the bids for the next look
    net = totals(rows, st)
    stop = net["settled_net"] <= -STOP_LOSS
    if killed() or stop:
        bump(st, "pulled", len(st["quotes"]))
        st["quotes"] = {}
    elif full:
        select(k, st, pos, bk, now)
        st["selected"] = now
    else:
        # a market whose book didn't come back can't be watched: its bids are pulled until the next selection
        select(k, st, pos, bk, now, only={q["ticker"] for q in st["quotes"].values()})
    MEM["books"], MEM["books_at"] = {tk: bk[tk] for tk in bk}, now

    mark(rows, bk, now)
    if now - st.get("graded", 0) >= GRADE_EVERY:
        grade(rows, k, now)
        st["graded"] = now
    if json.dumps(list(rows.values())) != before:
        save(rows)
    write_json(STATE_FILE, st)
    if read_info(k, now, INFO_CALLS if st["quotes"] else 3 * INFO_CALLS):  # last, so that a slow answer doesn't hold up the look at the bids
        write_json(MARKETS_FILE, k)
    risk = exposure(st["quotes"], held(rows))
    STATE.update(last_run=S.iso(now), error=None, calls=T.CALLS.get("kalshi", 0) - c0, seconds=round(time.time() - t0, 1),
                 programs=len(k["programs"]), worst_case=round(sum(risk.values()), 2), kill=killed(), stop=stop,
                 waiting=sum(1 for tk, p in k["programs"].items() if allowed(k, p) and tk not in k["info"]))
    return STATE


def loop():
    time.sleep(90)  # let the dashboard start first
    while True:
        t0 = time.time()
        try:
            run()
        except Exception as e:
            STATE["error"] = f"{type(e).__name__}: {e}"
            S.log("kalshi rewards crashed: " + traceback.format_exc().replace("\n", " | "))
            time.sleep(60)
        time.sleep(max(5, EVERY - (time.time() - t0)))


def start():
    S.log("kalshi rewards (paper): start")
    threading.Thread(target=loop, daemon=True, name="kalshi_rewards").start()
    return True


# ---------------------------------------------------------------- the scorecard
def ledger(st):
    """Every market-day so far, today's included."""
    return [r for r in read_csv(DAYS) if r["day"] != st["day"]] + [dict(r, day=st["day"], ticker=tk) for tk, r in st["today"].items()]


def events(rows, days, now, k, st):
    """One entry per event: its rewards, its fills at settlement, the money and time it took. over: past its close and no
    bid left; done: over, and every fill settled."""
    info, out = k["info"], {}
    quoted = {q["event"] for q in st["quotes"].values()}

    def ev(e, r):
        return out.setdefault(e, {"event": e, "series": r["series"], "category": r["category"], "title": "", "rewards": 0.0, "pnl": 0.0,
                                  "contracts": 0.0, "fills": 0, "open": 0, "open_cost": 0.0, "cap_days": 0.0, "close": 0.0, "from": r.get("day") or ""})
    for d in days:
        x = ev(d["event"], d)
        x["rewards"] += paid(d["earned"])
        x["cap_days"] += num(d["cap_seconds"]) / 86400
        x["from"] = min(x["from"] or d["day"], d["day"])
        x["close"] = max(x["close"], (info.get(d["ticker"]) or {}).get("close", 0.0))
        x["title"] = x["title"] or (info.get(d["ticker"]) or {}).get("title", "")
    for r in rows:
        x = ev(r["event"], r)
        x["title"], x["fills"], x["contracts"] = x["title"] or r["title"], x["fills"] + 1, x["contracts"] + num(r["filled"])
        x["close"] = max(x["close"], S.ts(r["close"]) if r.get("close") else 0.0)
        if r.get("result"):
            x["pnl"] += num(r["profit"])
        else:
            x["open"] += 1
            x["open_cost"] += num(r["cost"])
    for x in out.values():
        x["over"] = x["event"] not in quoted and (x["close"] <= now or bool(x["fills"] and not x["open"]))
        x["done"] = x["over"] and not x["open"]
        x["net"] = round(x["rewards"] + x["pnl"], 2)
        x["day"] = S.et(x["close"]).strftime("%Y-%m-%d") if x["close"] else x["from"]
        for c in ("rewards", "pnl", "contracts", "open_cost", "cap_days"):
            x[c] = round(x[c], 4)
    return list(out.values())


def totals(rows, st):
    rs, days = list(rows.values()) if isinstance(rows, dict) else rows, ledger(st)
    rew = sum(paid(d["earned"]) for d in days)
    pnl = sum(num(r["profit"]) for r in rs if r.get("result"))
    return {"rewards": round(rew, 2), "pnl": round(pnl, 2), "settled_net": round(rew + pnl, 2)}


def stats(evs):
    """The record of settled events: net, dollars a day per $1,000 at work, and its 95% range with an event (or a
    settlement day, if that is wider) as one bet."""
    n, net, cap = len(evs), sum(e["net"] for e in evs), sum(e["cap_days"] for e in evs)
    out = {"n": n, "net": round(net, 2), "rewards": round(sum(e["rewards"] for e in evs), 2), "pnl": round(sum(e["pnl"] for e in evs), 2),
           "cap_days": round(cap, 1), "rate": None, "lo": None, "hi": None, "z": None, "days": 0,
           "worst": min((e["net"] for e in evs), default=None), "losers": sum(1 for e in evs if e["net"] < 0)}
    if n < 2 or cap <= 0:
        return out
    rate = net / cap

    def se(key):
        by = {}
        for e in evs:
            x = by.setdefault(e[key], [0.0, 0.0])
            x[0] += e["net"]; x[1] += e["cap_days"]
        g = len(by)
        return g, math.sqrt(g / (g - 1) * sum((a - rate * c) ** 2 for a, c in by.values())) / cap if g > 1 else 0.0
    (_, s1), (g2, s2) = se("event"), se("day")
    s = max(s1, s2, 1e-9)
    out.update(rate=round(1000 * rate, 2), lo=round(1000 * (rate - Z_FINAL * s), 2), hi=round(1000 * (rate + Z_FINAL * s), 2),
               z=round(max(-99.0, min(99.0, rate / s)), 2), days=g2)
    return out


def look(s, final):
    """What a check says: "PASS", "FAIL", at the final one "NOT PROVEN", or None (carry on)."""
    if s["z"] is not None:
        if s["n"] >= BAR_N and s["rate"] >= BAR_RATE and s["z"] >= (Z_FINAL if final else Z_EARLY) and s["net"] > EVENT_CAP:
            return "PASS"
        if s["n"] >= FUTILE_N and s["hi"] < BAR_RATE:
            return "FAIL"
    return "NOT PROVEN" if final else None


def judge(evs, now, stopped=False):
    """The pass bar, read at noon ET on each check day on the events over by then, once
    their fills have settled (or after SETTLE_WAIT)."""
    checks, state, nxt = [], None, None
    done = [e for e in evs if e["done"]]
    for d in INTERIM + [CHECKPOINT]:
        final, at = d == CHECKPOINT, S.ts(d + CHECK_HOUR)
        if now < at:
            nxt = d
            break
        due = [e for e in evs if e["over"] and e["close"] <= at]
        if any(not e["done"] for e in due) and now < at + SETTLE_WAIT:  # judged without them, losses could be missing
            state, nxt = "waiting for the last fills to settle", d
            break
        s = stats([e for e in due if e["done"]])
        out = look(s, final)
        checks.append({"date": d, "final": final, "result": out or "alive, not proven", **{x: s[x] for x in ("n", "net", "rate", "z")}})
        if out:
            state = out
            break
    s = stats(done)
    if stopped:
        state = "FAIL (stopped: the paper loss limit was hit)"
    return {"state": state or "running", "next_check": nxt, "checkpoint": CHECKPOINT, "interim": INTERIM, "checks": checks, **s,
            "need_rate": BAR_RATE, "need_n": BAR_N, "need_z": Z_FINAL, "early_z": Z_EARLY, "spare": EVENT_CAP,
            "days_left": max(0, math.ceil((S.ts(nxt + CHECK_HOUR) - now) / 86400)) if nxt else 0}


def view(now=None):
    now = now or clock()
    st, k, rows = load_state(), known(), list(load().values())
    days, bk = ledger(st), MEM["books"]
    evs = events(rows, days, now, k, st)
    tot, done = totals(rows, st), [r for r in rows if r.get("result")]
    by_cat = []
    for c in sorted({e["category"] for e in evs}):
        x = [e for e in evs if e["category"] == c]
        by_cat.append({"category": c, "events": len(x), "rewards": round(sum(e["rewards"] for e in x), 2), "pnl": round(sum(e["pnl"] for e in x), 2),
                       "net": round(sum(e["net"] for e in x), 2), "contracts": round(sum(e["contracts"] for e in x)), "open": sum(e["open"] for e in x)})
    dd = {}
    for d in days:
        x = dd.setdefault(d["day"], {"day": d["day"], "rewards": 0.0, "pnl": 0.0, "cap": 0.0, "markets": 0})
        x["rewards"] += paid(d["earned"]); x["cap"] += num(d["cap_seconds"]) / 86400; x["markets"] += num(d["seconds"]) > 0
    for r in done:
        d = S.et(S.ts(r["graded_at"])).strftime("%Y-%m-%d")
        dd.setdefault(d, {"day": d, "rewards": 0.0, "pnl": 0.0, "cap": 0.0, "markets": 0})["pnl"] += num(r["profit"])
    marked = [(num(r["mid_1h"]) if r["side"] == "yes" else 1 - num(r["mid_1h"]), r) for r in rows if r.get("mid_1h") not in (None, "")]
    mc = sum(num(r["filled"]) for _, r in marked)
    openv, unmarked = 0.0, 0
    for r in rows:
        if not r.get("result"):
            m = mid(bk[r["ticker"]]) if r["ticker"] in bk else None
            if m is None:
                unmarked += 1
            else:
                openv += num(r["filled"]) * (m if r["side"] == "yes" else 1 - m) - num(r["cost"])
    risk = exposure(st["quotes"], held({r["id"]: r for r in rows}))
    title = lambda tk: (k["info"].get(tk) or {}).get("title") or tk
    qs = [{x: q[x] for x in ("ticker", "event", "side", "price", "earn", "placed_at")} | {
        "left": round(q["qty"] - q["filled"]), "ahead": round(q["ahead"]), "title": title(q["ticker"]),
        "close": S.iso(k["info"][q["ticker"]]["close"]) if q["ticker"] in k["info"] else None} for q in st["quotes"].values()]
    verdict = judge(evs, now, tot["settled_net"] <= -STOP_LOSS)
    return {"paper": True, "status": "kill switch on" if killed() else "stopped" if verdict["state"].startswith("FAIL (stopped") else "running",
            "state": STATE, "started": st.get("started"), "verdict": verdict, "totals": tot,
            "open": {"fills": len(rows) - len(done), "cost": round(sum(num(r["cost"]) for r in rows if not r.get("result")), 2),
                     "value": round(openv, 2), "unmarked": unmarked},
            "fills": {"n": len(rows), "contracts": round(sum(num(r["filled"]) for r in rows)), "settled": len(done),
                      "marked": len(marked), "after_1h": round(sum((v - num(r["price"])) * num(r["filled"]) for v, r in marked) / mc, 4) if mc else None},
            "quotes": sorted(qs, key=lambda q: -q["earn"]), "earning_day": round(sum(q["earn"] for q in qs), 2),
            "resting_cost": round(sum(q["left"] * q["price"] for q in qs), 2), "worst_case": round(sum(risk.values()), 2),
            "by_category": by_cat, "by_day": [{**x, **{c: round(x[c], 2) for c in ("rewards", "pnl", "cap")}, "net": round(x["rewards"] + x["pnl"], 2)}
                                              for _, x in sorted(dd.items(), reverse=True)],
            "events": sorted(evs, key=lambda e: (e["done"], -e["close"]))[:300],
            "rows": sorted(rows, key=lambda r: r.get("first_fill_at") or "", reverse=True)[:300], "counts": st["counts"],
            "rules": {"qty": QTY, "bankroll": BANKROLL, "event_cap": EVENT_CAP, "horizon_h": HORIZON // 3600, "every_s": EVERY,
                      "cooldown_min": COOLDOWN // 60, "jump": JUMP, "min_rate": MIN_RATE, "stop": STOP_LOSS}}


if __name__ == "__main__":
    print(json.dumps({x: v for x, v in view().items() if x not in ("rows", "events", "quotes")}, indent=1))
