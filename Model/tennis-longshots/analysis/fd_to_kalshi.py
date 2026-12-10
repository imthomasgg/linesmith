"""Reverse signal: when FanDuel's dog shortens pre-match, buy the dog on Kalshi before Kalshi catches up?
Research only, downloaded data (Kalshi trades + FanDuel history in hist2). Writes out/fd_to_kalshi.md."""
import bisect, os, random, statistics as st
from common import OUT, md_table, american
import kalshi_leadlag as K
import leadlag as L

WIN = 3600          # FanDuel move measured over the last 60 minutes
TRIG = [("+1 pt", lambda a, b: a - b >= .01), ("+2 pts", lambda a, b: a - b >= .02), ("+3 pts", lambda a, b: a - b >= .03),
        ("+10% relative", lambda a, b: b > 0 and a / b - 1 >= .10), ("+20% relative", lambda a, b: b > 0 and a / b - 1 >= .20)]
DELAYS = (60, 300, 900)


def prep(X, KK, res, fdip):
    M = []
    for fid, r in KK.items():
        x = X[fid]
        if fid not in fdip:
            continue
        dmk = r["m1"] if x["dog"] == 0 else r["m2"]
        won = {"yes": True, "no": False}.get(res.get(dmk), x["dog_won"])
        if won is None:
            continue
        t0 = x["t0"]
        for tgt in (x["dog"], 1 - x["dog"]):  # target side: dog (real) or favourite (placebo)
            a = [(u, p) for u, p, act in fdip[fid][tgt] if act and p > 1 and u < t0]
            b = [(u, p) for u, p, act in fdip[fid][1 - tgt] if act and p > 1 and u < t0]
            if len(a) < 3 or len(b) < 3:
                continue
            nv = L.nv_series(a, b, 0)
            tr = [t for t in K.dog_trades(r, tgt) if t[0] < t0]  # 'dog' here = target side
            if len(tr) < 5:
                continue
            M.append(dict(id=fid, x=x, tgt="dog" if tgt == x["dog"] else "fav", nv=nv, nvt=[u for u, _ in nv], tr=tr,
                          tt=[t[0] for t in tr], won=won if tgt == x["dog"] else not won, t0=t0, te=x["te"],
                          big=american(x["fd_e"]) >= 500, per=x["per"], day=x["day"], fdpts=[u for u, _ in a]))
    return M


def kp(m, t):
    """Kalshi target-side price at t: median of the last 5 trades."""
    i = bisect.bisect_right(m["tt"], t)
    ps = [z[2] for z in m["tr"][max(0, i - 5):i]]
    return st.median(ps) if ps else None


def nv_at(m, t):
    i = bisect.bisect_right(m["nvt"], t) - 1
    return m["nv"][i][1] if i >= 0 else None


def trigger(m, f):
    for u, v in m["nv"]:
        if u <= m["te"] or u > m["t0"] - 600:
            continue
        b = nv_at(m, u - WIN)
        if b is not None and f(v, b):
            return u, v, b
    return None


def fill(m, t, side=1):
    """First Kalshi trade at/after t where a taker bought (side=1) / sold (side=-1) the target. Returns (time, price)."""
    for j in range(bisect.bisect_left(m["tt"], t), len(m["tr"])):
        z = m["tr"][j]
        if z[3] == side:
            return z[0], z[2]
    return None


def evaluate(M, tgt, trig_fn, delay, random_time=None):
    out = []
    for m in M:
        if m["tgt"] != tgt:
            continue
        if random_time:
            lo, hi = m["te"], m["t0"] - 600
            if hi <= lo:
                continue
            t = random_time.uniform(lo, hi); v = nv_at(m, t)
            if v is None:
                continue
            tg = (t, v, nv_at(m, t - WIN))
        else:
            tg = trigger(m, trig_fn)
        if not tg:
            continue
        t, v, b = tg
        f = fill(m, t + delay)
        if not f or f[0] >= m["t0"] or not (0.03 <= f[1] <= 0.97):
            continue
        k_now, k_before = kp(m, t), kp(m, t - WIN)
        stale = k_now is not None and k_before is not None and k_now < k_before + .01
        # catch-up: Kalshi within 1 cent of FanDuel's no-vig level at the move
        cu = None
        for j in range(bisect.bisect_right(m["tt"], t), len(m["tr"])):
            if m["tr"][j][0] >= m["t0"]:
                break
            p = kp(m, m["tr"][j][0])
            if p is not None and p >= v - .01:
                cu = m["tr"][j][0]; break
        # liquidity at the stale price: target-side buys at or below k_now + 1c between the move and catch-up (or 30 min)
        end = cu or min(m["t0"], t + 1800)
        liq = sum(z[4] for z in m["tr"][bisect.bisect_left(m["tt"], t):bisect.bisect_left(m["tt"], end)]
                  if z[3] == 1 and k_now is not None and z[2] <= k_now + .01)
        p = f[1]
        cost = p + K.FEE * p * (1 - p)
        hold = K.kalshi_roi(p, m["won"])
        conv = hold
        if cu and cu > f[0]:
            ex = fill(m, cu, -1)
            if ex and ex[0] < m["t0"]:
                q = ex[1]
                conv = (q - K.FEE * q * (1 - q) - cost) / cost
        out.append(dict(won=m["won"], p=p, hold=hold, conv=conv, gap=None if k_now is None else v - k_now, stale=stale,
                        cu=None if cu is None else (cu - t) / 60, liq=liq, big=m["big"], per=m["per"], day=m["day"]))
    return out


def summ(B, D, key="hold"):
    n = len(B)
    if not n:
        return [0, "", "", "", ""]
    r = lambda S: f"{100 * sum(b[key] for b in S) / len(S):+.0f}%" if S else ""
    bb = [b for b in B if b["per"] == "before"]; ba = [b for b in B if b["per"] == "after"]
    return [n, f"{100 * sum(b['won'] for b in B) / n:.1f}% vs {100 * sum(b['p'] for b in B) / n:.1f}%",
            r(B) + (" (small)" if n < 100 else ""), f"{r(bb)} (n {len(bb)}) / {r(ba)} (n {len(ba)})", f"{n / D:.1f}"]


def good(B, key="hold", nmin=20):
    bb = [b for b in B if b["per"] == "before"]; ba = [b for b in B if b["per"] == "after"]
    return len(bb) >= nmin and len(ba) >= nmin and sum(b[key] for b in bb) > 0 and sum(b[key] for b in ba) > 0


def main():
    X, KK, res, fdip = K.load_all()
    M = prep(X, KK, res, fdip)
    D = len({m["day"] for m in M})
    md = ["# FanDuel moves first: buy the dog on Kalshi?\n",
          f"Research only, on {len({m['id'] for m in M})} downloaded Challenger / ITF matches ({D} days) with both Kalshi "
          "trades and FanDuel pre-match history. Trigger: FanDuel no-vig dog probability up by the threshold versus 60 "
          "minutes earlier, between 12 h and 10 min before the real start (first time per match). Fill: the first Kalshi "
          "trade where a taker bought the dog at or after the FanDuel move + delay (a taker buy trades at the ask, so no "
          "extra half-spread is added), plus Kalshi's taker fee. Hold = to settlement. Convergence = sell at the first "
          "taker-sell trade after Kalshi's price (median of last 5 trades) reaches FanDuel's no-vig level at the move "
          "(within 1 cent), fees on both legs; if it never catches up before the start, held to settlement.\n"]
    gaps = []
    for m in M:
        if m["tgt"] == "dog":
            g = [b - a for a, b in zip(m["fdpts"], m["fdpts"][1:]) if m["t0"] - 12 * 3600 <= a]
            gaps += g
    gaps.sort()
    md.append(f"**FanDuel timing resolution:** in the 12 h before the start, FanDuel price points are a median "
              f"{gaps[len(gaps) // 2] / 60:.0f} min apart (25th pct {gaps[len(gaps) // 4] / 60:.0f} min, 75th pct "
              f"{gaps[3 * len(gaps) // 4] / 60:.0f} min). The history records a point when the price changes, so a move is "
              "known to within that gap at worst; a live scanner polling every minute would see it sooner or later than "
              "this.\n")
    # stale stats (delay 1 min)
    t = []
    for tn, tf in TRIG:
        B = evaluate(M, "dog", tf, 60)
        if not B:
            continue
        g = sorted(b["gap"] for b in B if b["gap"] is not None)
        cu = sorted(b["cu"] for b in B if b["cu"] is not None)
        lq = sorted(b["liq"] for b in B)
        t.append([tn, len(B), f"{100 * sum(b['stale'] for b in B) / len(B):.0f}%",
                  f"{100 * st.median(g):+.1f} pts" if g else "", f"{100 * sum(1 for b in B if b['cu'] is not None) / len(B):.0f}%",
                  f"{st.median(cu):.0f} min" if cu else "", f"${st.median(lq):,.0f} (75th ${lq[3 * len(lq) // 4]:,.0f})"])
    md.append("## When FanDuel moves, is Kalshi stale?\n")
    md.append(md_table(["FanDuel move (60 min)", "signals", "Kalshi had not moved yet (under +1c in the same hour)",
                        "median gap: FanDuel no-vig minus Kalshi", "Kalshi caught up before the start",
                        "median minutes to catch up", "$ bought at the stale price before catch-up"], t))
    cells, good_real = 0, 0
    rows, rowsc = [], []
    for tn, tf in TRIG:
        for d in DELAYS:
            B = evaluate(M, "dog", tf, d)
            for scope in ("all", "+500"):
                S = [b for b in B if scope == "all" or b["big"]]
                cells += 1
                good_real += good(S)
                rows.append([tn, f"{d // 60} min", scope] + summ(S, D))
                rowsc.append([tn, f"{d // 60} min", scope] + summ(S, D, "conv"))
    # placebos
    good_fav = 0
    for tn, tf in TRIG:
        for d in DELAYS:
            B = evaluate(M, "fav", tf, d)
            for scope in ("all", "+500"):
                good_fav += good([b for b in B if scope == "all" or b["big"]])
    good_rand = []
    for seed in range(10):
        rnd, g = random.Random(seed), 0
        for tn, tf in TRIG:
            for d in DELAYS:
                B = evaluate(M, "dog", None, d, random_time=rnd)
                for scope in ("all", "+500"):
                    g += good([b for b in B if scope == "all" or b["big"]])
        good_rand.append(g)
    base = evaluate(M, "dog", None, 60, random_time=random.Random(99))
    md.append("\n## Multiple testing\n")
    md.append(f"- Cells: {cells} (5 triggers x 3 delays x 2 scopes), each split before/after Nov 15; hold-to-settlement "
              "ROI is the test, convergence is reported alongside.")
    md.append(f"- 'Looks profitable' = ROI above 0 both before and after Nov 15, 20+ bets in each half.")
    md.append(f"- Real (dog side, FanDuel move triggers): **{good_real}** of {cells}.")
    md.append(f"- Placebo, the same triggers on the favourite side: {good_fav} of {cells}.")
    md.append(f"- Placebo, a random time per match instead of a FanDuel move (10 runs): mean {st.mean(good_rand):.1f}, "
              f"range {min(good_rand)}-{max(good_rand)}.")
    md.append(f"- Baseline, buy every dog on Kalshi at a random pre-match time: " + " · ".join(
        f"{h}: {v}" for h, v in zip(["n", "win vs implied", "ROI", "before / after", "per day"], summ(base, D))) + "\n")
    hdr = ["FanDuel move", "delay", "dogs", "bets (n)", "win % vs Kalshi fill implied", "ROI", "before / after Nov 15", "per day"]
    md.append("## Buy the Kalshi dog after a FanDuel move, hold to settlement\n")
    md.append(md_table(hdr, rows))
    md.append("\n## Same bets, sell when Kalshi catches up (convergence trade, fees on both legs)\n")
    md.append(md_table(hdr, rowsc))
    s = "\n".join(md)
    open(os.path.join(OUT, "fd_to_kalshi.md"), "w", encoding="utf-8").write(s)
    print(s)


if __name__ == "__main__":
    main()
