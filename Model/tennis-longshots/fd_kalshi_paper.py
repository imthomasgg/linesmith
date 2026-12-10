"""Paper log (Thomas, 2026-12-09): "buy the Kalshi dog after FanDuel moves", checked after matches finish.
Pre-registered triggers, fixed from the research (analysis/out/fd_to_kalshi.md); do not tune:
  A  "2pt_60m_15min": FanDuel no-vig dog probability up 2+ points vs 60 min earlier -> first Kalshi dog buy 15+ min later, hold
  B  "3pt_60m_1min":  up 3+ points vs 60 min earlier -> first Kalshi dog buy 1+ min later, hold
Window: from 12 h before the real start (or FanDuel's first price) to 10 min before it; first trigger per match.
Dog = longer FanDuel price at that entry time. Fill = first Kalshi trade where a taker bought the dog (the ask), plus
Kalshi's taker fee 7% x P x (1-P). Result from the settled Kalshi market. Stake 1 unit.
Data: free OddsPapi historical-odds (reused from fav_sets_sweep's cache when there) and Kalshi's public read-only API.
Never calls a paid OddsPapi endpoint. No alerts, nothing on the dashboard. Output: tracking/fd_kalshi_paper.csv
ATP tour (Thomas, 2026-12-10): rule A only, from ATP singles starting 2026-12-10 on. ATP was the only tier where A held
out of sample (+17% over 130 bets, analysis/tier_split.py); not proven, so this is a paper check, not a pick.
Challenger / ITF switched off (Thomas, 2026-12-10): failed testing, so only ATP (rule A) is still checked. Their rows
already in the CSV stay; ACTIVE controls which tiers the sweep looks at."""
import bisect, csv, json, os, re, statistics as st, time, unicodedata, urllib.error, urllib.request
from datetime import timedelta

import lowtier as T

OUT = os.path.join(T.TRACK, "fd_kalshi_paper.csv")
CHECKED = os.path.join(T.TRACK, "fd_kalshi_checked.txt")
KB = "https://api.elections.kalshi.com/trade-api/v2"
SERIES = {"Challenger": "KXATPCHALLENGERMATCH", "ITF Men": "KXITFMATCH", "ITF Women": "KXITFWMATCH", "ATP": "KXATPMATCH"}
TRIGGERS = [("2pt_60m_15min", 0.02, 900), ("3pt_60m_1min", 0.03, 60)]
ACTIVE = {"ATP"}                              # tiers the sweep checks; Challenger / ITF failed testing (2026-12-10)
TIER_TRIGGERS = {"ATP": {"2pt_60m_15min"}}   # tiers not listed run every trigger
TIER_FROM = {"ATP": "2026-12-10"}             # ATP added later: don't backfill before this
WIN, FEE, BACKFILL_FROM = 3600, 0.07, "2026-12-07"
COLS = ["logged_at", "match_id", "kalshi_event", "tier", "tournament", "start_utc", "dog", "favourite", "dog_fd_entry",
        "plus500", "trigger", "fd_move_time", "fd_nv_before_pct", "fd_nv_at_pct", "kalshi_dog_at_move", "fill_time",
        "fill_price", "fill_cost_incl_fee", "stale_usd", "catchup_min", "result", "pl"]


# ---------------------------------------------------------------- Kalshi (public, read-only)
def kget(path):
    for i in range(5):
        wait = 0.3 - (time.time() - kget.last)
        if wait > 0:
            time.sleep(wait)
        kget.last = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(KB + path, headers={
                    "Accept": "application/json", "User-Agent": "research paper tracker (read-only)"}), timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                time.sleep(5 * (i + 1)); continue
            return None
        except Exception:
            time.sleep(5)
    return None
kget.last = 0


def toks(name):
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    return {t for t in re.split(r"[^a-z]+", re.sub(r"\(.*?\)", " ", s)) if len(t) >= 3}


def settled_markets(min_close):
    out = []
    for tier, s in SERIES.items():
        if tier not in ACTIVE:
            continue
        cur = ""
        for _ in range(20):
            d = kget(f"/markets?series_ticker={s}&status=settled&limit=1000&min_close_ts={int(min_close)}" +
                     (f"&cursor={cur}" if cur else ""))
            if not d:
                break
            out += [dict(m, tier=tier) for m in d.get("markets") or []]
            cur = d.get("cursor")
            if not cur or not d.get("markets"):
                break
    return out


def match_event(fx, t0, markets):
    """Kalshi markets (for participant 1, for participant 2) of this fixture, or None."""
    n1, n2 = toks(fx.get("participant1Name")), toks(fx.get("participant2Name"))
    ev = {}
    for m in markets:
        if m["tier"] == fx.get("categoryName"):
            ev.setdefault(m["event_ticker"], []).append(m)
    for k, v in ev.items():
        if len(v) != 2:
            continue
        when = T.ts(v[0].get("occurrence_datetime") or v[0]["close_time"]).timestamp()
        if abs(when - t0) > 36 * 3600:
            continue
        a, b = toks(v[0].get("yes_sub_title")), toks(v[1].get("yes_sub_title"))
        if n1 & a and n2 & b:
            return v[0], v[1]
        if n1 & b and n2 & a:
            return v[1], v[0]
    return None


def trades(ticker, t_from, t_to):
    out, cur = [], ""
    for _ in range(20):
        d = kget(f"/markets/trades?ticker={ticker}&limit=1000&min_ts={int(t_from)}&max_ts={int(t_to)}" +
                 (f"&cursor={cur}" if cur else ""))
        if d is None:
            return None
        out += [(int(T.ts(t["created_time"]).timestamp()), float(t["count_fp"]), float(t["yes_price_dollars"]), t["taker_side"])
                for t in d.get("trades") or []]
        cur = d.get("cursor")
        if not cur or not d.get("trades"):
            break
    return sorted(out)


# ---------------------------------------------------------------- signal (same rules as the research)
def at(ser, t):
    i = bisect.bisect_right([u for u, _ in ser], t) - 1
    return ser[i][1] if i >= 0 else None


def nv_series(dog, fav):
    out = []
    for u in sorted({u for u, _ in dog} | {u for u, _ in fav}):
        a, b = at(dog, u), at(fav, u)
        if a and b:
            out.append((u, (1 / a) / (1 / a + 1 / b)))
    return out


def dog_trades(tdog, tfav):
    """(unix, contracts, dog price, +1 taker bought dog / -1 bought fav, $ on the bought side)."""
    out = [(u, c, yp, 1 if s == "yes" else -1) for u, c, yp, s in tdog]
    out += [(u, c, 1 - yp, -1 if s == "yes" else 1) for u, c, yp, s in tfav]
    out.sort()
    return [(u, c, p, s, c * (p if s > 0 else 1 - p)) for u, c, p, s in out]


def signals(fd1, fd2, t0, k1, k2, kres1, triggers=None):
    """fd1/fd2: FanDuel [(unix, dec)] for participants 1/2 before t0. k1/k2: Kalshi trades of their markets.
    kres1: True if participant 1 won. Returns (dog index, dog entry price, [signal dicts])."""
    te = max(t0 - 12 * 3600, min(fd1[0][0], fd2[0][0]))
    a, b = at(fd1, te) or fd1[0][1], at(fd2, te) or fd2[0][1]
    dog = 0 if a > b else 1
    fdd, fdf = (fd1, fd2) if dog == 0 else (fd2, fd1)
    nv = nv_series(fdd, fdf)
    tr = [z for z in (dog_trades(k1, k2) if dog == 0 else dog_trades(k2, k1)) if z[0] < t0]
    tt = [z[0] for z in tr]
    won = kres1 if dog == 0 else not kres1

    def kp(t):
        i = bisect.bisect_right(tt, t)
        ps = [z[2] for z in tr[max(0, i - 5):i]]
        return st.median(ps) if ps else None

    out = []
    for name, pts, delay in TRIGGERS:
        if triggers is not None and name not in triggers:
            continue
        hit = None
        for u, v in nv:
            if u <= te or u > t0 - 600:
                continue
            base = at(nv, u - WIN)
            if base is not None and v - base >= pts - 1e-9:
                hit = (u, v, base); break
        if not hit:
            continue
        u, v, base = hit
        f = next((z for z in tr[bisect.bisect_left(tt, u + delay):] if z[3] == 1), None)
        if not f or f[0] >= t0 or not (0.03 <= f[2] <= 0.97):
            continue
        k_now = kp(u)
        cu = None
        for z in tr[bisect.bisect_right(tt, u):]:
            p = kp(z[0])
            if p is not None and p >= v - .01:
                cu = z[0]; break
        end = cu or min(t0, u + 1800)
        stale = sum(z[4] for z in tr[bisect.bisect_left(tt, u):bisect.bisect_left(tt, end)]
                    if z[3] == 1 and k_now is not None and z[2] <= k_now + .01)
        p = f[2]
        cost = p + FEE * p * (1 - p)
        out.append({"trigger": name, "fd_move_time": T.iso(T.datetime.fromtimestamp(u, T.timezone.utc)),
                    "fd_nv_before_pct": round(100 * base, 2), "fd_nv_at_pct": round(100 * v, 2),
                    "kalshi_dog_at_move": "" if k_now is None else round(k_now, 4),
                    "fill_time": T.iso(T.datetime.fromtimestamp(f[0], T.timezone.utc)), "fill_price": round(p, 4),
                    "fill_cost_incl_fee": round(cost, 4), "stale_usd": round(stale, 2),
                    "catchup_min": "" if cu is None else round((cu - u) / 60, 1),
                    "result": "won" if won else "lost", "pl": round((1 - cost) / cost if won else -1.0, 4)})
    return dog, (a if dog == 0 else b), out


# ---------------------------------------------------------------- job
def load_cache():
    c = {}
    if os.path.exists(T.ML_HIST_CACHE):
        for line in open(T.ML_HIST_CACHE, encoding="utf-8"):
            try:
                r = json.loads(line); c[r["id"]] = r["books"]
            except Exception:
                pass
    return c


def sweep(max_calls=40, fixtures=None, api=None):
    """Check finished singles in ACTIVE tiers (since BACKFILL_FROM, or TIER_FROM) not yet checked. Free calls only."""
    if fixtures is None:
        if not os.path.exists(T.FX_CACHE):
            return 0
        fixtures = json.load(open(T.FX_CACHE, encoding="utf-8"))["fixtures"]
    checked = set(open(CHECKED, encoding="utf-8").read().split()) if os.path.exists(CHECKED) else set()
    cutoff = T.now() - timedelta(hours=6)
    todo = [f for f in fixtures if f.get("categoryName") in ACTIVE and f.get("statusId") == 2 and not T.is_doubles(f)
            and f["startTime"] >= max(BACKFILL_FROM, TIER_FROM.get(f.get("categoryName"), "")) and T.ts(f.get("trueStartTime") or f["startTime"]) < cutoff
            and f["fixtureId"] not in checked]
    todo.sort(key=lambda f: f["startTime"])
    if not todo:
        return 0
    oldest = T.ts(todo[0].get("trueStartTime") or todo[0]["startTime"]).timestamp()
    markets = settled_markets(oldest - 2 * 86400)
    cache, api, calls = load_cache(), api, 0
    rows, done = [], []
    for fx in todo:
        fid = fx["fixtureId"]
        t0 = T.ts(fx.get("trueStartTime") or fx["startTime"]).timestamp()
        age_days = (T.now().timestamp() - t0) / 86400
        pair = match_event(fx, t0, markets)
        if not pair:
            if age_days > 3:
                done.append(fid)  # never listed (or never settled) on Kalshi
            continue
        books = cache.get(fid)
        if books is None:
            if calls >= max_calls:
                continue
            if api is None:
                api = T.Api()
            try:
                hist = T.history(api, fid)
            except SystemExit as e:
                print("fd_kalshi sweep stopped:", e); break
            except Exception as e:
                print("fd_kalshi sweep:", fid, e); continue
            calls += 1
            books = {slug: {k: [[int(T.ts(e["createdAt"]).timestamp()), float(e.get("price") or 0), 1 if e.get("active") else 0]
                                for e in v] for k, v in s.items()} for slug, s in hist.items()}
        done.append(fid)
        fd = books.get("fanduel")
        if not fd:
            continue
        ser = [[(u, p) for u, p, a in fd.get(k, []) if a and p > 1 and u < t0] for k in (T.P1, T.P2)]
        if len(ser[0]) < 2 or len(ser[1]) < 2:
            continue
        m1, m2 = pair
        if m1.get("result") not in ("yes", "no"):
            done.pop(); continue
        k1, k2 = trades(m1["ticker"], t0 - 24 * 3600, t0), trades(m2["ticker"], t0 - 24 * 3600, t0)
        if k1 is None or k2 is None:
            done.pop(); continue
        dog, dog_price, sig = signals(ser[0], ser[1], t0, k1, k2, m1["result"] == "yes",
                                      TIER_TRIGGERS.get(fx.get("categoryName")))
        names = (T.pname(fx["participant1Name"]), T.pname(fx["participant2Name"]))
        for s in sig:
            rows.append({"logged_at": T.iso(T.now()), "match_id": fid, "kalshi_event": m1["event_ticker"],
                         "tier": fx.get("categoryName"), "tournament": fx.get("tournamentName"),
                         "start_utc": T.iso(T.datetime.fromtimestamp(t0, T.timezone.utc)), "dog": names[dog],
                         "favourite": names[1 - dog], "dog_fd_entry": T.american(dog_price),
                         "plus500": "1" if T.american(dog_price) >= 500 else "0"} | s)
    if rows:
        new = not os.path.exists(OUT)
        with open(OUT, "a", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, COLS)
            if new:
                w.writeheader()
            w.writerows(rows)
    if done:
        with open(CHECKED, "a", encoding="utf-8") as f:
            f.write("".join(x + "\n" for x in done))
    print(f"fd_kalshi sweep: {len(todo)} waiting, checked {len(done)}, {calls} free history calls, logged {len(rows)} signals.")
    return len(done)


if __name__ == "__main__":
    import sys
    sweep(int(sys.argv[1]) if len(sys.argv) > 1 else 40)
