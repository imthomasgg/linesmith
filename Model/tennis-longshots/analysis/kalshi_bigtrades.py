"""Unusually large single Kalshi orders as a signal (paper research; free public data already downloaded).
Kalshi's public trades are anonymous (fields: time, size, yes/no price, taker side, trade id), so there is no account to
follow. An 'order' = fills in the same market, same taker side, same second. Pre-match and in-play (OddsPapi real start).
Writes out/kalshi_bigtrades.md."""
import bisect, os, statistics as st
from common import OUT, md_table
import kalshi_leadlag as K

RULES = [("10x market median and $500+", lambda usd, med: usd >= 500 and med is not None and usd >= 10 * med),
         ("$1,000+", lambda usd, med: usd >= 1000),
         ("$2,500+", lambda usd, med: usd >= 2500),
         ("$5,000+", lambda usd, med: usd >= 5000)]


def orders(r, dog):
    """Aggregate fills to orders. Returns time-sorted (unix, $, dog-equivalent price, +1 on dog / -1 on fav)."""
    out = []
    for mk, is_dog in ((r["t1"], dog == 0), (r["t2"], dog == 1)):
        cur = None
        for u, c, yp, side in mk:
            key = (u, side)
            paid = c * (yp if side == "yes" else 1 - yp)
            on_dog = (side == "yes") == is_dog
            pdog = yp if is_dog else 1 - yp
            if cur and cur[0] == key:
                cur[1] += paid; cur[2] = pdog
            else:
                if cur:
                    out.append((cur[0][0], cur[1], cur[2], cur[3], cur[4]))
                cur = [key, paid, pdog, 1 if on_dog else -1, id(mk)]
        if cur:
            out.append((cur[0][0], cur[1], cur[2], cur[3], cur[4]))
    out.sort()
    # running per-market median of order $ (strictly earlier orders only)
    seen, res = {}, []
    for u, usd, p, s, m in out:
        arr = seen.setdefault(m, [])
        med = arr[len(arr) // 2] if len(arr) >= 20 else None
        res.append((u, usd, p, s, med))
        bisect.insort(arr, usd)
    return res


def main():
    X, KK, res, fdip = K.load_all()
    days = {X[i]["day"] for i in KK}
    D = len(days)
    sig = {(rn, ph, sd): [] for rn, _ in RULES for ph in ("pre", "in") for sd in (1, -1)}
    allcount = {(rn, ph): 0 for rn, _ in RULES for ph in ("pre", "in")}
    for fid, r in KK.items():
        x = X[fid]
        dm = r["m1"] if x["dog"] == 0 else r["m2"]
        won = {"yes": True, "no": False}.get(res.get(dm), x["dog_won"])
        if won is None:
            continue
        tr = K.dog_trades(r, x["dog"])
        od = orders(r, x["dog"])
        fd = None
        if fid in fdip:
            fd = {sd: [(u, p) for u, p, a in fdip[fid][x["dog"] if sd == 1 else 1 - x["dog"]] if a and p > 1] for sd in (1, -1)}
        for rn, f in RULES:
            done = set()
            for u, usd, p, s, med in od:
                ph = "in" if u >= x["t0"] + 120 else ("pre" if u < x["t0"] and u >= x["t0"] - 24 * 3600 else None)
                if ph is None or not f(usd, med):
                    continue
                allcount[(rn, ph)] += 1
                if (ph, s) in done:
                    continue
                nxt = [z for z in tr if z[0] >= u + 30 and z[3] == s]
                if not nxt:
                    continue
                pf = nxt[0][2] if s == 1 else 1 - nxt[0][2]  # price of the side we copy
                po = p if s == 1 else 1 - p
                if not (0.03 <= pf <= 0.97):
                    continue
                done.add((ph, s))
                w = won if s == 1 else not won
                fdp = None
                if fd:
                    q = [(a, b) for a, b in fd[s] if a <= u]
                    if q and u - q[-1][0] <= (120 if ph == "in" else 3600):
                        fdp = q[-1][1]
                sig[(rn, ph, s)].append(dict(won=w, pf=pf, po=po, fdp=fdp, per=x["per"], mv=pf - po))
    md = ["# Unusually large single Kalshi orders (Challenger, ITF men, ITF women)\n",
          f"Paper research on the {len(KK)} matched matches already downloaded ({D} days, {min(days)} to {max(days)}). "
          "Kalshi's public trade feed has no account field (only time, size, yes/no price, taker side and a trade id), so "
          "new or historically profitable accounts can't be identified; this tests large orders only.\n",
          "- Order = all fills in one market on the same taker side within the same second.",
          "- Market median = median order size in that market up to that moment (needs 20+ earlier orders; no look-ahead).",
          "- Pre-match = the 24 h before OddsPapi's real start; in-play = 2+ minutes after it.",
          "- One copy bet per match, rule, phase and side (the first qualifying order). Dog / favourite = FanDuel's 12 h-before prices.",
          "- Copy prices: Kalshi fill = first trade on the same side 30+ seconds after the order, plus Kalshi's taker fee "
          "(7% x P x (1-P)); 'own price' = the large order's last fill price (not available to a follower, shown for "
          "reference); FanDuel = FanDuel's price at that moment from the free history (in-play: under 2 minutes old).",
          "- Many rules x phases x sides x periods are tested, so expect some cells to look good by chance.\n"]
    t = [[rn, f"{allcount[(rn, 'pre')] / D:.0f}", f"{allcount[(rn, 'in')] / D:.0f}"] for rn, _ in RULES]
    md.append("## How many large orders\n\n" + md_table(["rule", "pre-match orders per day", "in-play orders per day"], t))
    for side, sname in ((1, "dog"), (-1, "favourite (i.e. fading the dog)")):
        rows = []
        for rn, _ in RULES:
            for ph in ("pre", "in"):
                for per in ("before", "after", "all"):
                    S = [s for s in sig[(rn, ph, side)] if per == "all" or s["per"] == per]
                    n = len(S)
                    if n == 0:
                        rows.append([rn, ph, per, 0, "", "", "", "", "", ""]); continue
                    rk = sum(K.kalshi_roi(s["pf"], s["won"]) for s in S) / n
                    ro = sum(K.kalshi_roi(s["po"], s["won"]) for s in S) / n
                    F = [s for s in S if s["fdp"]]
                    rf = f"{100 * sum(K.fd_roi(s['fdp'], s['won']) for s in F) / len(F):+.0f}% (n {len(F)})" if F else ""
                    sm = " (small)" if n < 100 else ""
                    rows.append([rn, "pre-match" if ph == "pre" else "in-play", per, n,
                                 f"{100 * sum(s['won'] for s in S) / n:.1f}% vs {100 * sum(s['pf'] for s in S) / n:.1f}%",
                                 f"{100 * rk:+.0f}%{sm}", f"{100 * ro:+.0f}%", rf,
                                 f"{100 * st.median(s['mv'] for s in S):+.0f}c", f"{n / D:.1f}"])
        md.append(f"\n## Copy a large order on the {sname}\n\n" + md_table(
            ["rule", "phase", "period", "copy bets (n)", "win % vs Kalshi fill implied", "ROI at Kalshi fill",
             "ROI at the order's own price", "ROI at FanDuel price", "median price move order -> fill", "per day"], rows))
    s = "\n".join(md)
    open(os.path.join(OUT, "kalshi_bigtrades.md"), "w", encoding="utf-8").write(s)
    print(s)


if __name__ == "__main__":
    main()
