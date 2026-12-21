"""Pre-game exchange-lag test (research only). Inputs from pull_pregame.py and fetch_kalshi.py.

Question: on the game lines the stale-line scanner already watches (moneylines, NBA / NHL / NCAAB / NFL, last 2 h
before the start), how often are Kalshi and Polymarket behind Pinnacle's no-vig price, and would buying them have paid?
Fair = Pinnacle, power devig, quote at most 1 h old (the scanner's rule). The same tests run on the four US books the
scanner recommends, as the yardstick.

Idea 1 (value): the exchange's ask, after its taker fee, is X% or more better than Pinnacle's fair. First sighting of
  each game, side and book. Graded on CLV vs Pinnacle's no-vig close (last snapshot before the start) and on the result.
Idea 2 (lag after a move): Pinnacle moved 2c+ since the last snapshot, the book did not move half as far the same way,
  and its price is now 1%+ better than fair. Same grading.
Idea 3 (who moves first): over every pair of snapshots, the share of a Pinnacle-vs-book gap that each side closes, and
  for Kalshi, minute by minute after a 2c+ Pinnacle move (Kalshi's own 1-minute quotes).
Usage: python analyze_pregame.py [data dir] > results.txt"""
import bisect, gzip, json, math, os, random, sys
from collections import defaultdict
from datetime import datetime

D = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("XLAG_OUT", "/mnt/project-files/exchange-lag/data")
SPORTS = ["basketball_nba", "icehockey_nhl", "basketball_ncaab", "americanfootball_nfl"]
SHORT = {"basketball_nba": "NBA", "icehockey_nhl": "NHL", "basketball_ncaab": "NCAAB", "americanfootball_nfl": "NFL"}
FEE = {"kalshi": 0.07, "kalshi_live": 0.07, "polymarket": 0.05, "polymarket_us": 0.095}  # taker coefficient x p(1-p)
EXCH = ["kalshi_live", "kalshi", "polymarket", "polymarket_us", "novig"]
US = ["fanduel", "draftkings", "fanatics", "williamhill_us"]
TARGETS = EXCH + US
NAME = {"kalshi_live": "Kalshi (own quotes)", "kalshi": "Kalshi (Odds API)", "polymarket": "Polymarket",
        "polymarket_us": "Polymarket US", "novig": "Novig", "fanduel": "FanDuel", "draftkings": "DraftKings",
        "fanatics": "Fanatics", "williamhill_us": "Caesars"}
WINDOW = 125 * 60
SHARP_AGE = 3600
MAX_EV = 0.25


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def devig(a, b):
    if a + b <= 1:
        return a / (a + b)
    lo, hi = 1.0, 3.0
    for _ in range(60):
        k = (lo + hi) / 2
        lo, hi = (k, hi) if a ** k + b ** k > 1 else (lo, k)
    return a ** ((lo + hi) / 2)


def payout(book, dec_price):
    """Decimal payout per unit staked when taking this price. Exchanges: Odds API decimal = 1 / ask, then the fee."""
    if book in FEE:
        ask = 1 / dec_price
        return 1 / (ask + FEE[book] * ask * (1 - ask))
    return dec_price


def mci(xs, groups):
    n = len(xs)
    if n == 0:
        return None, None
    m = sum(xs) / n
    by = defaultdict(float)
    for x, g in zip(xs, groups):
        by[g] += x - m
    G = len(by)
    if G < 2:
        return m, None
    return m, 1.96 * (sum(v * v for v in by.values()) * G / (G - 1)) ** 0.5 / n


def f(m, h, k=100, d=1):
    if m is None:
        return "-"
    return f"{k * m:+.{d}f}" + ("" if h is None else f" ±{k * h:.{d}f}")


# ------------------------------------------------------------------ load
games = json.load(open(os.path.join(D, "kalshi_games.json")))
candles = defaultdict(dict)  # odds id -> team -> (times, rows)
p = os.path.join(D, "kalshi_candles.jsonl.gz")
if os.path.exists(p):
    with gzip.open(p, "rt") as fh:
        for line in fh:
            r = json.loads(line)
            rows = sorted((c for c in r["c"] if c[0]), key=lambda c: c[0])
            candles[r["id"]][r["team"]] = ([c[0] for c in rows], rows)


def kq(gid, team, t, max_age=600):
    """Kalshi's own (bid, ask) for team at time t: the last 1-minute candle ending at or before t."""
    c = candles.get(gid, {}).get(team)
    if not c:
        return None
    i = bisect.bisect_right(c[0], t) - 1
    if i < 0 or t - c[0][i] > max_age:
        return None
    _, b, a, _ = c[1][i]
    return (b, a) if b and a and 0 < b < a < 1 else None


def k_ask(gid, team, other, t):
    """Best price to back team on Kalshi: its YES ask or 1 - the other team's YES bid. Returns (ask, mid of team)."""
    q1, q2 = kq(gid, team, t), kq(gid, other, t)
    opts = []
    if q1:
        opts.append(q1[1])
    if q2:
        opts.append(1 - q2[0])
    if not opts:
        return None
    mids = ([(q1[0] + q1[1]) / 2] if q1 else []) + ([1 - (q2[0] + q2[1]) / 2] if q2 else [])
    return min(opts), sum(mids) / len(mids)


series = {}  # (sport, gid) -> list of obs dicts sorted by time
for sport in SPORTS:
    p = os.path.join(D, f"snaps_{sport}.jsonl.gz")
    if not os.path.exists(p):
        continue
    with gzip.open(p, "rt") as fh:
        for line in fh:
            d = json.loads(line)
            if not d.get("snap"):
                continue
            T = ts(d["snap"])
            for e in d["data"]:
                c = ts(e["commence_time"])
                if not (0 < c - T <= WINDOW):
                    continue
                home, away = e["home_team"], e["away_team"]
                o = {"T": T, "c": c, "home": home, "away": away, "q": {}}
                for b in e.get("bookmakers") or []:
                    for m in b.get("markets") or []:
                        if m["key"] != "h2h":
                            continue
                        pr = {x["name"]: x["price"] for x in m["outcomes"]}
                        if home in pr and away in pr and len(pr) == 2:
                            o["q"][b["key"]] = (pr[home], pr[away], T - ts(m["last_update"]))
                pin = o["q"].get("pinnacle")
                o["pin"] = None
                if pin and pin[2] <= SHARP_AGE:
                    o["pin"] = devig(1 / pin[0], 1 / pin[1])
                nv = [devig(1 / v[0], 1 / v[1]) for b, v in o["q"].items() if b in ("pinnacle", "novig") + tuple(US) and v[2] <= SHARP_AGE]
                o["cons"] = sum(nv) / len(nv) if o["pin"] is not None and len(nv) >= 4 else None
                g = games.get(e["id"])
                if g:
                    a1, a2 = k_ask(e["id"], home, away, T), k_ask(e["id"], away, home, T)
                    if a1 and a2:
                        o["q"]["kalshi_live"] = (1 / a1[0], 1 / a2[0], 0)
                        o["kmid"] = (a1[1] + 1 - a2[1]) / 2
                series.setdefault((sport, e["id"]), {})[T] = o
series = {k: [v[t] for t in sorted(v)] for k, v in series.items()}


def result(gid, team):
    g = games.get(gid)
    if not g:
        return None
    r = g["markets"].get(team, (None, ""))[1]
    return {"yes": 1, "no": 0}.get(r)


def close_fair(s):
    for o in reversed(s):
        if o["pin"] is not None:
            return o["pin"]
    return None


print(f"data: {D}")
for sport in SPORTS:
    ks = [k for k in series if k[0] == sport]
    if not ks:
        continue
    n = sum(len(series[k]) for k in ks)
    cov = defaultdict(int)
    for k in ks:
        for o in series[k]:
            for b in o["q"]:
                cov[b] += 1
    res = sum(result(k[1], series[k][0]["home"]) is not None for k in ks)
    print(f"{SHORT[sport]}: {len(ks)} games, {n} game-snapshots, results for {res}; quotes: "
          + ", ".join(f"{NAME.get(b, b)} {100 * cov[b] / n:.0f}%" for b in ["pinnacle"] + TARGETS))

# ------------------------------------------------------------------ feed check: Odds API Kalshi vs Kalshi's own quotes
diffs = []
for k, s in series.items():
    for o in s:
        if "kalshi" in o["q"] and "kalshi_live" in o["q"]:
            for i in (0, 1):
                diffs.append(1 / o["q"]["kalshi"][i] - 1 / o["q"]["kalshi_live"][i])
if diffs:
    diffs.sort()
    print(f"\nFeed check, Kalshi ask from the Odds API minus Kalshi's own best ask at the same minute (n={len(diffs)}): "
          f"median {100 * diffs[len(diffs) // 2]:+.1f}c, within 1c {100 * sum(abs(x) <= 0.0101 for x in diffs) / len(diffs):.0f}%, "
          f"Odds API cheaper by 2c+ {100 * sum(x <= -0.0199 for x in diffs) / len(diffs):.1f}%")


# ------------------------------------------------------------------ how often is a price better than Pinnacle's fair at all
print("\nHow often a price (after fees) beats Pinnacle's no-vig price, share of game-snapshots (either side), last 2 h:")
print(f"{'book':22s} {'snapshots':>9s} {'0%+':>6s} {'1%+':>6s} {'2%+':>6s} {'3%+':>6s}")
for b in TARGETS:
    n = 0; c = [0, 0, 0, 0]
    for k, s_ in series.items():
        for o in s_:
            q = o["q"].get(b)
            if not q or o["pin"] is None:
                continue
            n += 1
            ev = max(o["pin"] * payout(b, q[0]), (1 - o["pin"]) * payout(b, q[1])) - 1
            for j, t in enumerate((0, 0.01, 0.02, 0.03)):
                c[j] += ev >= t
    if n:
        print(f"{NAME.get(b, b):22s} {n:9d} " + " ".join(f"{100 * x / n:5.1f}%" for x in c))


# ------------------------------------------------------------------ idea 1 and 2
def run(rule, thr, books=TARGETS, sports=SPORTS, minutes=None):
    """Returns {book: [bet dicts]}. rule 'value' or 'lag'."""
    out = defaultdict(list)
    for (sport, gid), s in series.items():
        if sport not in sports:
            continue
        cf = close_fair(s)
        seen = set()
        for i, o in enumerate(s):
            if o["pin"] is None:
                continue
            if minutes and not (minutes[0] <= (o["c"] - o["T"]) / 60 < minutes[1]):
                continue
            prev = s[i - 1] if i > 0 else None
            for book in books:
                q = o["q"].get(book)
                if not q:
                    continue
                for side in (0, 1):
                    if (book, side) in seen:
                        continue
                    fair = o["pin"] if side == 0 else 1 - o["pin"]
                    pay = payout(book, q[side])
                    ev = fair * pay - 1
                    if rule == "value":
                        if not (thr <= ev <= MAX_EV):
                            continue
                    elif rule == "cons":
                        if o["cons"] is None:
                            continue
                        evc = (o["cons"] if side == 0 else 1 - o["cons"]) * pay - 1
                        if not (thr <= evc <= MAX_EV and ev > 0):
                            continue
                    else:  # lag: Pinnacle moved toward this side by thr+ since the last snapshot, the book didn't follow
                        if prev is None or prev["pin"] is None or o["T"] - prev["T"] > 11 * 60 or not (0.01 <= ev <= MAX_EV):
                            continue
                        pq = prev["q"].get(book)
                        if not pq:
                            continue
                        dpin = (o["pin"] - prev["pin"]) * (1 if side == 0 else -1)
                        dbook = 1 / pq[side] - 1 / q[side]  # implied prob drop of this side's price = book moved against us
                        dbook = -dbook  # book's implied prob rise for this side
                        if dpin < thr or dbook >= dpin / 2:
                            continue
                    seen.add((book, side))
                    team = o["home"] if side == 0 else o["away"]
                    r = result(gid, team)
                    nxt = s[i + 1] if i + 1 < len(s) else None
                    rec = {"g": gid, "sport": sport, "ev": ev, "T": o["T"], "team": o["home"] if side == 0 else o["away"],
                           "price": q[side], "pay": pay, "fair": fair, "mins": (o["c"] - o["T"]) / 60,
                           "clv": None if cf is None else (cf if side == 0 else 1 - cf) * pay - 1,
                           "pl": None if r is None else (pay - 1 if r == 1 else -1.0)}
                    # who closes the gap by the next snapshot: book's implied prob vs Pinnacle fair
                    if nxt and nxt["pin"] is not None and book in nxt["q"] and nxt["T"] - o["T"] <= 11 * 60:
                        imp0 = 1 / q[side]; imp1 = 1 / nxt["q"][book][side]
                        f1 = nxt["pin"] if side == 0 else 1 - nxt["pin"]
                        rec["gap"] = fair - imp0; rec["dbook"] = imp1 - imp0; rec["dpin"] = f1 - fair
                    # how long the price stayed (Kalshi's own quotes only): minutes until the ask rose above it
                    if book == "kalshi_live":
                        other = o["away"] if side == 0 else o["home"]
                        ask0 = 1 / q[side]; t = o["T"]; last = None
                        for dt in range(60, 31 * 60, 60):
                            a = k_ask(gid, team, other, o["T"] + dt)
                            if a is None or a[0] > ask0 + 1e-9 or o["T"] + dt > o["c"]:
                                break
                            last = dt
                        rec["stay"] = 0 if last is None else last / 60
                    out[book].append(rec)
    return out


def table(title, res, books=TARGETS):
    print(f"\n{title}")
    print(f"{'book':22s} {'plays':>5s} {'/game':>6s} {'EV at bet':>9s} {'CLV vs Pin close':>17s} {'beat':>5s} "
          f"{'graded':>6s} {'ROI (results)':>15s} {'gap closed next snap: book / Pinnacle':>38s}")
    ngames = {sp: sum(1 for k in series if k[0] == sp) for sp in SPORTS}
    for b in books:
        rs = res.get(b, [])
        if not rs:
            print(f"{NAME.get(b, b):22s} {0:5d}"); continue
        sps = {r["sport"] for r in rs}
        ng = sum(ngames[sp] for sp in sps) or 1
        c = [r for r in rs if r["clv"] is not None]
        cm, ch = mci([r["clv"] for r in c], [r["g"] for r in c])
        g = [r for r in rs if r["pl"] is not None]
        pm, ph = mci([r["pl"] for r in g], [r["g"] for r in g])
        gp = [r for r in rs if r.get("gap") and r["gap"] > 0]
        gs = sum(r["gap"] for r in gp)
        cl = f"{100 * sum(r['dbook'] for r in gp) / gs:+.0f}% / {-100 * sum(r['dpin'] for r in gp) / gs:+.0f}% (n={len(gp)})" if gs else "-"
        print(f"{NAME.get(b, b):22s} {len(rs):5d} {len(rs) / ng:6.2f} {100 * sum(r['ev'] for r in rs) / len(rs):8.1f}% "
              f"{f(cm, ch):>17s} {100 * sum(r['clv'] > 0 for r in c) / max(1, len(c)):4.0f}% {len(g):6d} {f(pm, ph):>15s} {cl:>38s}")


print("\n" + "=" * 130)
print("IDEA 1. Value: buy when the price (after the exchange's taker fee) beats Pinnacle's no-vig price by X%+. Last 2 h before the start.")
print("CLV and ROI in %, ±95% band clustered by game. 'gap closed': of the gap to Pinnacle's fair, how much the book closed by")
print("moving toward Pinnacle vs Pinnacle moving toward the book, by the next snapshot (5 min NBA, 10 min others).")
for thr in (0.02, 0.03, 0.05):
    table(f"--- all four sports, edge {thr:.0%}+", run("value", thr))
for sport in SPORTS:
    table(f"--- {SHORT[sport]} only, edge 2%+", run("value", 0.02, sports=[sport]), books=EXCH + ["fanduel", "draftkings"])
for thr in (0.01, 0.02):
    table(f"--- IDEA 1b: the price beats the whole market's no-vig average (Pinnacle, Novig and the 4 US books, 4+ quoting) by {thr:.0%}+ and Pinnacle too", run("cons", thr))
table("--- all sports, edge 2%+, only in the last 30 minutes", run("value", 0.02, minutes=(0, 30)))
table("--- all sports, edge 2%+, 30-120 minutes before", run("value", 0.02, minutes=(30, 121)))

print("\n" + "=" * 130)
print("IDEA 2. Lag after a move: Pinnacle moved X+ (no-vig probability) toward a side since the last snapshot, the book's price")
print("for that side didn't move half as far, and it is now 1%+ better than Pinnacle's fair.")
for thr in (0.015, 0.02, 0.03):
    table(f"--- all sports, Pinnacle move {100 * thr:.1f}c+", run("lag", thr))

print("\nEvery Kalshi / Polymarket play at edge 2%+ (idea 1):")
r1 = run("value", 0.02, books=["kalshi_live", "polymarket", "polymarket_us"])
for b, rs in r1.items():
    for r in sorted(rs, key=lambda r: r["T"]):
        clv = "-" if r["clv"] is None else f"{100 * r['clv']:+.1f}%"
        res = "" if r["pl"] is None else ("won" if r["pl"] > 0 else "lost")
        print(f"  {NAME[b]:20s} {SHORT[r['sport']]:5s} {datetime.utcfromtimestamp(r['T']):%m-%d %H:%M}Z {r['mins']:4.0f}m before  "
              f"{r['team'][:24]:24s} price {r['price']:.2f} fair {r['fair']:.3f} EV {100 * r['ev']:+.1f}% CLV {clv} {res}")

stay = [r["stay"] for r in run("value", 0.02, books=["kalshi_live"])["kalshi_live"] if "stay" in r]
if stay:
    stay.sort()
    print(f"\nKalshi (own quotes), edge 2%+: minutes the ask stayed at or under the flagged price: median {stay[len(stay) // 2]:.0f}, "
          f"0 min (gone within a minute) {100 * sum(s == 0 for s in stay) / len(stay):.0f}%, 5+ min {100 * sum(s >= 5 for s in stay) / len(stay):.0f}% (n={len(stay)})")

# ------------------------------------------------------------------ idea 3: who moves first
print("\n" + "=" * 130)
print("IDEA 3. Who moves first. Every pair of consecutive snapshots with both quotes: of the gap between the book's")
print("no-vig price and Pinnacle's, the share closed by the book vs by Pinnacle by the next snapshot (gaps 1c+).")
print(f"{'book':22s} {'sport':6s} {'pairs':>6s} {'mean gap':>9s} {'book closes':>12s} {'Pinnacle closes':>16s}")
for b in TARGETS:
    for sp in SPORTS + ["all"]:
        num_b = num_p = den = 0.0; n = 0; gaps = []
        for (sport, gid), s in series.items():
            if sp != "all" and sport != sp:
                continue
            for o, nx in zip(s, s[1:]):
                if nx["T"] - o["T"] > 11 * 60 or o["pin"] is None or nx["pin"] is None:
                    continue
                q0, q1 = o["q"].get(b), nx["q"].get(b)
                if not q0 or not q1:
                    continue
                v0, v1 = devig(1 / q0[0], 1 / q0[1]), devig(1 / q1[0], 1 / q1[1])
                gap = o["pin"] - v0
                if abs(gap) < 0.01:
                    continue
                sg = 1 if gap > 0 else -1
                num_b += sg * (v1 - v0); num_p += -sg * (nx["pin"] - o["pin"]); den += abs(gap); n += 1; gaps.append(abs(gap))
        if n >= 20:
            print(f"{NAME.get(b, b):22s} {SHORT.get(sp, sp):6s} {n:6d} {100 * sum(gaps) / n:8.1f}c {100 * num_b / den:11.0f}% {100 * num_p / den:15.0f}%")

# Kalshi minute by minute after a Pinnacle jump (NBA has 5-minute snapshots)
print("\nKalshi's own mid after Pinnacle's no-vig price jumps 2c+ between snapshots. For jumps AWAY from Kalshi's price,")
print("the share of Pinnacle's move Kalshi had matched by Pinnacle's snapshot and 1 to 10 minutes later:")
rows = defaultdict(list)
for (sport, gid), s in series.items():
    for o0, o in zip(s, s[1:]):
        if o0["pin"] is None or o["pin"] is None or o["T"] - o0["T"] > 11 * 60:
            continue
        jump = o["pin"] - o0["pin"]
        if abs(jump) < 0.02:
            continue
        g = games.get(gid)
        if not g:
            continue
        sg = 1 if jump > 0 else -1

        def km(t):
            a1, a2 = k_ask(gid, o["home"], o["away"], t), k_ask(gid, o["away"], o["home"], t)
            return None if not a1 or not a2 else (a1[1] + 1 - a2[1]) / 2
        base = km(o0["T"])
        if base is None:
            continue
        toward = sg * (base - o0["pin"]) > 0.005   # Kalshi was already on the side Pinnacle moved to
        rows[(SHORT[sport], "toward" if toward else "away")].append(1)
        if toward:
            continue  # Pinnacle caught up with Kalshi: not a Kalshi lag
        for lab, t in (("by Pinnacle's snapshot", o["T"]), ("+1 min", o["T"] + 60), ("+2 min", o["T"] + 120),
                       ("+5 min", o["T"] + 300), ("+10 min", o["T"] + 600)):
            if t > o["c"]:
                continue
            v = km(t)
            if v is not None:
                rows[(SHORT[sport], lab)].append(sg * (v - base) / abs(jump))
for sp in ["NBA", "NHL", "NCAAB", "NFL"]:
    nt, na = len(rows.get((sp, "toward"), [])), len(rows.get((sp, "away"), []))
    if nt + na:
        print(f"  {sp}: {nt + na} Pinnacle jumps; {nt} were Pinnacle moving to where Kalshi already was, {na} moved away from Kalshi:")
    line = [f"{lab} {100 * sum(v) / len(v):.0f}% (n={len(v)})" for lab in ("by Pinnacle's snapshot", "+1 min", "+2 min", "+5 min", "+10 min")
            for v in [rows.get((sp, lab))] if v]
    if line:
        print(f"  {sp}: " + ", ".join(line))
print("\n(100% = Kalshi moved as far as Pinnacle did. Pinnacle's move happened somewhere inside the 5-10 minutes before its snapshot.)")
