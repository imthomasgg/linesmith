"""Read-only test: where do Kalshi (and Polymarket) lag the sportsbooks on markets Linesmith already watches?
Runs on the server against the logs the trackers already keep; writes nothing to tracking/ and places nothing.
Usage: python live_logs.py [/srv/linesmith] > out.txt

A. Kalshi paper bot (pre-game, Dec 15 on): Kalshi asks 3%+ under the scanner's sharp fair (Pinnacle game lines,
   FanDuel NBA props). Those orders ARE the "Kalshi is behind the books" cases; this sums how they did.
B. Live NBA moneylines (nba_live_fav_polls.jsonl, one line a minute a game): the books' no-vig price (FanDuel,
   DraftKings, Fanatics, quotes 60 s old or newer) vs Kalshi's mid. Buy Kalshi when the books say it is cheap.
   Outcome: does Kalshi move to the books in the next 1-5 minutes, do the books move to Kalshi, and P/L at the result.
C. Live NBA props (nba_live_props_polls/*.jsonl.gz, Dec 18 on): same, on the exact line, Kalshi bid / ask known.
D. Stale-line alerts with the Polymarket check (stale_flags.csv, Dec 20 on): how often Polymarket priced like the
   stale book instead of like Pinnacle.
Kalshi results come from Kalshi's public market data (GET only), as the trackers already do."""
import csv, glob, gzip, json, math, os, re, sys, time, unicodedata, urllib.error, urllib.request
from collections import defaultdict
from datetime import datetime, timezone

ROOT = sys.argv[1] if len(sys.argv) > 1 else "/srv/linesmith"
ST = os.path.join(ROOT, "stale-lines", "tracking")
LT = os.path.join(ROOT, "Model", "tennis-longshots", "tracking")
KAL = "https://api.elections.kalshi.com/trade-api/v2"
TAKER = 0.07
FRESH = 60


def ts(s):
    return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()


def f_(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def dec(am):
    am = float(am)
    return 1 + am / 100 if am > 0 else 1 + 100 / -am


def fee(p):
    """Kalshi taker fee per contract (rounded up to the cent per order; one-contract rounding ignored)."""
    return TAKER * p * (1 - p)


def devig(a, b):
    """Power devig of a two-way market, as stale_lines.devig: fair share of side a from implied a, b."""
    if a + b <= 1:
        return a / (a + b)
    lo, hi = 1.0, 3.0
    for _ in range(60):
        k = (lo + hi) / 2
        lo, hi = (k, hi) if a ** k + b ** k > 1 else (lo, k)
    return a ** ((lo + hi) / 2)


def norm(name):
    n = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode().lower()
    n = re.sub(r"[.'’]", "", n).strip()
    n = re.sub(r"\b(jr|sr|ii|iii|iv|v)$", "", n)
    return re.sub(r"[^a-z]+", " ", n).strip()


_last = [0.0]


def kget(path):
    for i in range(4):
        w = 0.25 - (time.time() - _last[0])
        if w > 0:
            time.sleep(w)
        _last[0] = time.time()
        try:
            req = urllib.request.Request(KAL + path, headers={"Accept": "application/json",
                                                              "User-Agent": "linesmith research (read-only)"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                time.sleep(2 * (i + 1)); continue
            return None
        except Exception:
            time.sleep(2)
    return None


def event_markets(ev):
    out, cur = [], ""
    for _ in range(10):
        d = kget(f"/markets?event_ticker={ev}&limit=1000" + (f"&cursor={cur}" if cur else ""))
        if not d:
            break
        out += d.get("markets") or []
        cur = d.get("cursor") or ""
        if not cur:
            break
    return out


def mci(xs, groups=None):
    """Mean and 95% half-width; with groups, the standard error is clustered by group (one game moves together)."""
    n = len(xs)
    if n == 0:
        return None, None
    m = sum(xs) / n
    if n < 2:
        return m, None
    if groups is None:
        sd = (sum((x - m) ** 2 for x in xs) / (n - 1)) ** 0.5
        return m, 1.96 * sd / n ** 0.5
    by = defaultdict(float)
    for x, g in zip(xs, groups):
        by[g] += x - m
    G = len(by)
    if G < 2:
        return m, None
    var = sum(v * v for v in by.values()) / n ** 2 * G / (G - 1)
    return m, 1.96 * var ** 0.5


def fmt(m, h, k=100, d=1, sign=True):
    if m is None:
        return "-"
    s = f"{m * k:+.{d}f}" if sign else f"{m * k:.{d}f}"
    return s + ("" if h is None else f" ±{h * k:.{d}f}")


# ======================================================================= A. Kalshi paper bot
def part_a():
    print("=" * 100)
    print("A. Kalshi paper bot: pre-game Kalshi asks 3%+ under the scanner's sharp fair (Pinnacle / FanDuel props)")
    files = [os.path.join(ST, "kalshi_paper_orders.csv")] + sorted(glob.glob(os.path.join(ST, "kalshi_paper_archive", "*", "kalshi_paper_orders.csv")))
    rows, seen = [], set()
    for p in files:
        if not os.path.exists(p):
            continue
        with open(p, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                if r["id"] in seen:
                    continue
                seen.add(r["id"]); r["_file"] = os.path.relpath(p, ST); rows.append(r)
    print(f"files: {[os.path.relpath(p, ST) for p in files if os.path.exists(p)]}")
    kill = os.path.exists(os.path.join(ST, "kalshi_paper_KILL"))
    print(f"orders (all rows incl. blocked): {len(rows)}; kill switch on now: {kill}")
    if not rows:
        return
    ts_ = sorted(r["placed_at"] for r in rows if r.get("placed_at"))
    print(f"placed from {ts_[0]} to {ts_[-1]}")
    st = defaultdict(int)
    for r in rows:
        st[r["status"]] += 1
    print("status counts:", dict(st))
    filled = [r for r in rows if r["status"] != "blocked" and int(r.get("filled") or 0) > 0]

    def summ(rs, label):
        g = [r for r in rs if r.get("result") in ("win", "loss")]
        pl = sum(f_(r["profit"]) or 0 for r in g)
        stake = sum(f_(r["cost"]) or 0 for r in g)
        clv = [f_(r["clv"]) for r in rs if f_(r.get("clv")) is not None]
        ev = [f_(r["ask_ev"]) for r in rs if f_(r.get("ask_ev")) is not None]
        # flat 1-unit view: each filled order as 1 unit at its average cost
        flat = []
        for r in g:
            c = f_(r["avg_cost"])
            if c and 0 < c < 1:
                flat.append((1 / c - 1) if r["result"] == "win" else -1.0)
        fm, fh = mci(flat, [r["event_id"] for r in g if f_(r["avg_cost"]) and 0 < f_(r["avg_cost"]) < 1])
        cm, ch = mci([c / 100 for c in clv]) if clv else (None, None)
        w = sum(r["result"] == "win" for r in g); l = sum(r["result"] == "loss" for r in g)
        exp = sum(f_(r["fair"]) or 0 for r in g)
        print(f"  {label:28s} filled {len(rs):4d} graded {len(g):4d} rec {w}-{l} (fair said {exp:.1f} wins) "
              f"$ staked {stake:8.2f} P/L {pl:+8.2f} ROI {100 * pl / stake if stake else 0:+6.1f}% | flat-1u ROI {fmt(fm, fh)}% | "
              f"avg EV at ask {sum(ev) / len(ev) if ev else 0:.2f}% | CLV n={len(clv)} avg {fmt(cm, ch)}%")
    summ(filled, "ALL filled")
    by = defaultdict(list)
    for r in filled:
        by[(r["sport"], r["kind"], r["market"])].append(r)
    for k in sorted(by, key=lambda k: -len(by[k])):
        summ(by[k], " ".join(k)[:28])
    # how long before the start were they placed
    hrs = [(ts(r["commence"]) - ts(r["placed_at"])) / 3600 for r in filled if r.get("commence") and r.get("placed_at")]
    if hrs:
        hrs.sort()
        print(f"  hours before start at placement: median {hrs[len(hrs) // 2]:.1f}, 25% {hrs[len(hrs) // 4]:.1f}, 75% {hrs[3 * len(hrs) // 4]:.1f}")
    print("  CLV field is the bot's own: sharp fair at the last poll before the start / average cost - 1.")
    print("  sample columns:", {k: rows[0].get(k) for k in ("sport", "kind", "market", "pick", "fair", "ask", "ask_ev", "avg_cost", "clv", "result", "profit")})


# ======================================================================= B. live NBA moneylines
def part_b(half=0.01):
    print("=" * 100)
    print(f"B. Live NBA moneylines: books' no-vig price vs Kalshi mid (Kalshi ask assumed mid + {100 * half:.1f}c)")
    p = os.path.join(LT, "nba_live_fav_polls.jsonl")
    if not os.path.exists(p):
        print("no polls file"); return
    polls = defaultdict(list)
    with open(p, encoding="utf-8") as f:
        for line in f:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            polls[d["ev"]].append(d)
    n = sum(len(v) for v in polls.values())
    print(f"games {len(polls)}, polls {n}, from {datetime.fromtimestamp(min(d['t'] for v in polls.values() for d in v), timezone.utc):%Y-%m-%d} "
          f"to {datetime.fromtimestamp(max(d['t'] for v in polls.values() for d in v), timezone.utc):%Y-%m-%d}")
    # results
    res = {}
    for ev in polls:
        for m in event_markets(ev):
            if m.get("result") in ("yes", "no"):
                res[(ev, m["ticker"].rsplit("-", 1)[-1])] = 1 if m["result"] == "yes" else 0
    print(f"teams with a Kalshi result: {len(res)}")
    obs = []  # one row per poll per team: (ev, team, t, kalshi mid, books fair, n fresh books, books fair per book)
    for ev, ds in polls.items():
        ds.sort(key=lambda d: d["t"])
        for d in ds:
            teams = list(d["q"].keys())
            if len(teams) != 2:
                continue
            a, b = teams
            per = {}
            for bk in set(d["q"][a]) & set(d["q"][b]):
                qa, qb = d["q"][a][bk], d["q"][b][bk]
                if qa[0] is None or qb[0] is None or qa[1] is None or qb[1] is None or max(qa[1], qb[1]) > FRESH:
                    continue
                per[bk] = devig(1 / dec(qa[0]), 1 / dec(qb[0]))
            for team, other in ((a, b), (b, a)):
                k = d["k"].get(team)
                bf = None if not per else sum(v if team == a else 1 - v for v in per.values()) / len(per)
                obs.append({"ev": ev, "team": team, "t": d["t"], "k": k, "bf": bf, "nb": len(per), "tip": d["tip"]})
    # index for look-ahead
    series = defaultdict(list)
    for o in obs:
        series[(o["ev"], o["team"])].append(o)

    def ahead(s, i, secs):
        t0 = s[i]["t"]
        for j in range(i + 1, len(s)):
            if s[j]["t"] >= t0 + secs - 20:
                return s[j] if s[j]["t"] <= t0 + secs + 90 else None
        return None

    for thr in (0.03, 0.05, 0.10):
        for nb_min in (1, 2):
            bets, first = [], set()
            for key, s in series.items():
                for i, o in enumerate(s):
                    if o["k"] is None or o["bf"] is None or o["nb"] < nb_min:
                        continue
                    if not (0.10 <= o["k"] <= 0.90):
                        continue
                    ask = o["k"] + half
                    cost = ask + fee(ask)
                    e = o["bf"] / cost - 1
                    if e < thr or e > 0.5:
                        continue
                    if key in first:
                        continue
                    first.add(key)
                    rec = {"key": key, "ev": key[0], "e": e, "gap": o["bf"] - o["k"], "cost": cost, "k": o["k"], "bf": o["bf"]}
                    for secs in (60, 180, 300):
                        a = ahead(s, i, secs)
                        rec[f"dk{secs}"] = None if not a or a["k"] is None else a["k"] - o["k"]
                        rec[f"db{secs}"] = None if not a or a["bf"] is None else a["bf"] - o["bf"]
                    r = res.get(key)
                    rec["pl"] = None if r is None else (1 / cost - 1 if r == 1 else -1.0)
                    bets.append(rec)
            if not bets:
                print(f"  edge {thr:.0%}+, {nb_min}+ fresh books: no bets"); continue
            g = [b for b in bets if b["pl"] is not None]
            pm, ph = mci([b["pl"] for b in g], [b["ev"] for b in g])
            out = [f"  edge {thr:.0%}+ ({nb_min}+ fresh books): bets {len(bets)} (games {len({b['ev'] for b in bets})}), avg edge {100 * sum(b['e'] for b in bets) / len(bets):.1f}%, "
                   f"avg gap {100 * sum(b['gap'] for b in bets) / len(bets):.1f}c | settled {len(g)} wins {sum(b['pl'] > 0 for b in g)} "
                   f"exp {sum(b['bf'] for b in g):.1f} by books, {sum(b['k'] for b in g):.1f} by Kalshi | ROI {fmt(pm, ph)}%"]
            for secs in (60, 180, 300):
                xs = [b for b in bets if b[f"dk{secs}"] is not None and b[f"db{secs}"] is not None]
                if xs:
                    # share of the gap closed by Kalshi moving up vs books moving down
                    kc = sum(b[f"dk{secs}"] for b in xs) / sum(b["gap"] for b in xs)
                    bc = -sum(b[f"db{secs}"] for b in xs) / sum(b["gap"] for b in xs)
                    out.append(f"      +{secs // 60}m (n={len(xs)}): Kalshi closed {100 * kc:.0f}% of the gap, books closed {100 * bc:.0f}%; "
                               f"Kalshi moved toward books in {100 * sum(b[f'dk{secs}'] > 0.004 for b in xs) / len(xs):.0f}%")
            print("\n".join(out))
    # control: every observation, Brier of books vs Kalshi on the result
    bs_k, bs_b, n_ = 0, 0, 0
    for o in obs:
        r = res.get((o["ev"], o["team"]))
        if r is None or o["k"] is None or o["bf"] is None or o["nb"] < 1:
            continue
        bs_k += (o["k"] - r) ** 2; bs_b += (o["bf"] - r) ** 2; n_ += 1
    if n_:
        print(f"  accuracy, all polls with both (n={n_}): Brier Kalshi {bs_k / n_:.4f} vs books {bs_b / n_:.4f} (lower is better)")


# ======================================================================= C. live NBA props
def part_c():
    print("=" * 100)
    print("C. Live NBA props: books' no-vig price on Kalshi's exact line vs Kalshi's bid / ask")
    files = sorted(glob.glob(os.path.join(LT, "nba_live_props_polls", "*.jsonl.gz")))
    if not files:
        print("no polls"); return
    polls = []
    for p in files:
        try:
            with gzip.open(p, "rt", encoding="utf-8") as f:
                for line in f:
                    try:
                        polls.append(json.loads(line))
                    except ValueError:
                        pass
        except (OSError, EOFError):
            pass
    games = sorted({d["g"] for d in polls})
    print(f"files {[os.path.basename(p) for p in files]}, polls {len(polls)}, games {len(games)}")
    SER = {"PTS": "KXNBAPTS", "REB": "KXNBAREB", "AST": "KXNBAAST", "3PM": "KXNBA3PT"}
    res = {}
    for g in games:
        for stat, ser in SER.items():
            for m in event_markets(f"{ser}-{g}"):
                strike = f_(m.get("floor_strike"))
                name = (m.get("yes_sub_title") or m.get("title") or "").rsplit(":", 1)[0]
                if strike is None or m.get("result") not in ("yes", "no"):
                    continue
                res[(g, stat, norm(name), strike)] = 1 if m["result"] == "yes" else 0
    print(f"Kalshi prop markets with a result: {len(res)}")
    BOOKS = ("fanduel", "draftkings", "fanatics", "betmgm", "williamhill_us", "espnbet", "hardrockbet", "betrivers", "novig")
    series = defaultdict(list)
    for d in sorted(polls, key=lambda d: d["t"]):
        for row in d["rows"]:
            stat, name, line, bid, ask, q = row
            per = {}
            for bk, v in (q or {}).items():
                if bk not in BOOKS or v[0] is None or v[1] is None or v[2] is None or v[2] > FRESH:
                    continue
                per[bk] = devig(1 / dec(v[0]), 1 / dec(v[1]))
            bf = sum(per.values()) / len(per) if per else None
            series[(d["g"], stat, norm(name), line)].append({"t": d["t"], "bid": bid, "ask": ask, "bf": bf, "nb": len(per),
                                                              "books": sorted(per)})

    def mid(o):
        return None if o["bid"] is None or o["ask"] is None else (o["bid"] + o["ask"]) / 2

    def ahead(s, i, secs):
        t0 = s[i]["t"]
        for j in range(i + 1, len(s)):
            if s[j]["t"] >= t0 + secs - 20:
                return s[j] if s[j]["t"] <= t0 + secs + 90 else None
        return None

    for thr in (0.03, 0.05, 0.10):
        for nb_min in (1, 2):
            bets, first = [], set()
            for key, s in series.items():
                for i, o in enumerate(s):
                    if o["bf"] is None or o["nb"] < nb_min or o["bid"] is None or o["ask"] is None:
                        continue
                    if o["ask"] - o["bid"] > 0.06:
                        continue
                    for side in ("Over", "Under"):
                        if (key, side) in first:
                            continue
                        if side == "Over":
                            px, p = o["ask"], o["bf"]
                        else:
                            px, p = 1 - o["bid"], 1 - o["bf"]
                        if not (0.10 <= px <= 0.90):
                            continue
                        cost = px + fee(px)
                        e = p / cost - 1
                        if e < thr or e > 0.5:
                            continue
                        first.add((key, side))
                        m0 = mid(o)
                        sg = 1 if side == "Over" else -1
                        rec = {"g": key[0], "e": e, "gap": sg * (o["bf"] - m0), "cost": cost, "p": p, "pk": (m0 if side == "Over" else 1 - m0),
                               "stat": key[1]}
                        for secs in (60, 300):
                            a = ahead(s, i, secs)
                            rec[f"dk{secs}"] = None if not a or mid(a) is None else sg * (mid(a) - m0)
                            rec[f"db{secs}"] = None if not a or a["bf"] is None else sg * (a["bf"] - o["bf"])
                        r = res.get(key)
                        if r is not None and side == "Under":
                            r = 1 - r
                        rec["pl"] = None if r is None else (1 / cost - 1 if r == 1 else -1.0)
                        bets.append(rec)
            if not bets:
                print(f"  edge {thr:.0%}+, {nb_min}+ fresh books: no bets"); continue
            g = [b for b in bets if b["pl"] is not None]
            pm, ph = mci([b["pl"] for b in g], [b["g"] for b in g])
            print(f"  edge {thr:.0%}+ ({nb_min}+ fresh books): bets {len(bets)} (games {len({b['g'] for b in bets})}), avg edge {100 * sum(b['e'] for b in bets) / len(bets):.1f}% "
                  f"| settled {len(g)} wins {sum(b['pl'] > 0 for b in g)} exp {sum(b['p'] for b in g):.1f} by books, {sum(b['pk'] for b in g):.1f} by Kalshi mid | ROI {fmt(pm, ph)}%")
            for secs in (60, 300):
                xs = [b for b in bets if b[f"dk{secs}"] is not None and b[f"db{secs}"] is not None and b["gap"] > 0]
                if xs:
                    gs = sum(b["gap"] for b in xs)
                    print(f"      +{secs // 60}m (n={len(xs)}): Kalshi mid closed {100 * sum(b[f'dk{secs}'] for b in xs) / gs:.0f}% of the gap, "
                          f"books closed {-100 * sum(b[f'db{secs}'] for b in xs) / gs:.0f}%")
            by = defaultdict(list)
            for b in g:
                by[b["stat"]].append(b["pl"])
            print("      by stat: " + ", ".join(f"{k} {len(v)} {100 * sum(v) / len(v):+.1f}%" for k, v in sorted(by.items())))


# ======================================================================= D. Polymarket check on stale-line alerts
def part_d():
    print("=" * 100)
    print("D. Stale-line game-line alerts with the Polymarket check (EV of the flagged price vs each source's fair)")
    p = os.path.join(ST, "stale_flags.csv")
    if not os.path.exists(p):
        print("no log"); return
    with open(p, encoding="utf-8", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r.get("kind") == "game"]
    pm = []
    for r in rows:
        try:
            c = json.loads(r.get("confirm") or "{}")
        except ValueError:
            continue
        if "polymarket" in c:
            pm.append((r, c["polymarket"]))
    print(f"game-line plays {len(rows)}, with a Polymarket value {len(pm)}")
    if not pm:
        return
    ev_pin = [f_(r["ev"]) for r, _ in pm]
    lag = [v <= 0 for _, v in pm]
    print(f"  Polymarket priced like the stale book (EV <= 0 by Polymarket) in {sum(lag)} of {len(pm)}")
    by = defaultdict(list)
    for (r, v) in pm:
        by["lagged" if v <= 0 else "agreed"].append(r)
    for k, rs in by.items():
        clv = [f_(r["clv"]) for r in rs if f_(r.get("clv")) is not None and r.get("result") != "void"]
        pl = [f_(r["profit"]) for r in rs if r.get("result") in ("win", "loss", "push")]
        print(f"  {k}: plays {len(rs)}, CLV n={len(clv)} avg {sum(clv) / len(clv) if clv else float('nan'):+.2f}, graded {len(pl)} units {sum(pl):+.2f}")
    gaps = sorted(((1 + (f_(r['ev']) or 0) / 100) / (1 + v / 100) - 1) for r, v in pm)
    print(f"  Pinnacle fair over Polymarket fair on the same side: median {100 * gaps[len(gaps) // 2]:+.1f}%, "
          f"75th pct {100 * gaps[3 * len(gaps) // 4]:+.1f}%")


if __name__ == "__main__":
    print(f"run {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC, root {ROOT}")
    for fn in (part_a, part_b, part_c, part_d):
        try:
            fn()
        except Exception as e:  # keep going: one part failing should not hide the others
            import traceback
            print(f"!! {fn.__name__} failed: {e}"); traceback.print_exc(file=sys.stdout)
    print("=" * 100)
    print("Part B again with Kalshi ask = mid + 1.5c (worst case inside the 3c spread filter):")
    try:
        part_b(half=0.015)
    except Exception as e:
        print("!! failed", e)
