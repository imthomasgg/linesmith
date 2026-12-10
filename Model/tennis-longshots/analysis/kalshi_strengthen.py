"""Can the pre-match 'large Kalshi order on the dog' hint be strengthened? Research only, downloaded data only.
Features (no look-ahead): relative size, sweep, timing, follow-through, FanDuel window. Placebo: random dog labels and
the favourite side. Writes out/kalshi_strengthen.md."""
import bisect, os, random, statistics as st
from common import OUT, md_table
import kalshi_leadlag as K

FT = 20 * 60  # follow-through window


def build(X, KK, res, fdip, flip=None):
    """One record per pre-match order (both sides). flip: dict id -> True to swap the dog label (placebo)."""
    out = []
    for fid, r in KK.items():
        x = X[fid]
        dog = x["dog"] if not (flip and flip.get(fid)) else 1 - x["dog"]
        dm = r["m1"] if dog == 0 else r["m2"]
        won_dog = {"yes": True, "no": False}.get(res.get(dm))
        if won_dog is None:
            won_dog = x["dog_won"] if dog == x["dog"] else (None if x["dog_won"] is None else not x["dog_won"])
        if won_dog is None:
            continue
        t0 = x["t0"]
        tr = [t for t in K.dog_trades(r, dog) if t[0] < t0]  # (u, c, pdog, +1 dog buy/-1 fav buy, $)
        # orders: same market, same taker side, same second -> rebuild from raw per market
        orders = []
        for mk, is_dog in ((r["t1"], dog == 0), (r["t2"], dog == 1)):
            cur = None
            for u, c, yp, side in mk:
                if u >= t0:
                    break
                paid = c * (yp if side == "yes" else 1 - yp)
                s = 1 if (side == "yes") == is_dog else -1
                pd = yp if is_dog else 1 - yp
                if cur and cur["u"] == u and cur["side"] == side:
                    cur["usd"] += paid; cur["prices"].append(pd)
                else:
                    if cur:
                        orders.append(cur)
                    cur = {"u": u, "side": side, "mk": id(mk), "usd": paid, "s": s, "prices": [pd]}
            if cur:
                orders.append(cur)
        orders.sort(key=lambda o: o["u"])
        meds, cum = {}, 0.0
        import bisect
        fd = {}
        if fid in fdip:
            for s in (1, -1):
                idx = dog if s == 1 else 1 - dog
                fd[s] = [(u, p) for u, p, a in fdip[fid][idx] if a and p > 1]
        fdt = {k: [u for u, p in v] for k, v in fd.items()}
        def fd_at(s, t, maxage=3600):
            if s not in fd:
                return None
            i = bisect.bisect_right(fdt[s], t) - 1
            return fd[s][i][1] if i >= 0 and t - fd[s][i][0] <= maxage else None
        tt = [t[0] for t in tr]
        def first_side(t_from, s):
            for j in range(bisect.bisect_left(tt, t_from), len(tr)):
                if tr[j][3] == s:
                    return tr[j]
            return None
        fd_entry = {s: fd_at(s, x["te"], 12 * 3600) for s in (1, -1)}
        for o in orders:
            arr = meds.setdefault(o["mk"], [])
            med = arr[len(arr) // 2] if len(arr) >= 20 else None
            bisect.insort(arr, o["usd"])
            share = o["usd"] / (cum + o["usd"])
            cum += o["usd"]
            if o["u"] < t0 - 24 * 3600 or o["usd"] < 500:
                continue
            s = o["s"]
            side_p = lambda pdog: pdog if s == 1 else 1 - pdog
            first, last = side_p(o["prices"][0]), side_p(o["prices"][-1])
            nx = first_side(o["u"] + 30, s)
            if not nx:
                continue
            pf = side_p(nx[2])
            # follow-through: same-side net $ in the next 20 min, price after, and a bet placed after the window
            w = tr[bisect.bisect_right(tt, o["u"]):bisect.bisect_right(tt, o["u"] + FT)]
            net_after = sum(t[4] * t[3] * s for t in w)
            lt = first_side(o["u"] + FT, s)
            p_later = side_p(lt[2]) if lt and lt[0] < t0 else None
            fdu, fd30 = fd_at(s, o["u"]), fd_at(s, o["u"] + 1800)
            fdc = fd_at(s, t0 - 1, 6 * 3600)
            won = won_dog if s == 1 else not won_dog
            out.append(dict(id=fid, u=o["u"], s=s, usd=o["usd"], med=med, share=share, move=100 * (last - first),
                            nprice=len(set(o["prices"])), mins=(t0 - o["u"]) / 60, net_after=net_after, p_later=p_later,
                            held=None if p_later is None else p_later >= last - 0.005, pf=pf, po=last, won=won,
                            fdu=fdu, fd30=fd30, fdc=fdc, fde=fd_entry[s], per=x["per"], day=x["day"]))
    return out


BASES = [("dog orders $1,000+", lambda o: o["usd"] >= 1000),
         ("dog orders 10x median and $500+", lambda o: o["usd"] >= 500 and o["med"] and o["usd"] >= 10 * o["med"]),
         ("dog orders $2,500+", lambda o: o["usd"] >= 2500)]
imp = lambda d: 1 / d
FEATS = [
    ("all (no extra filter)", lambda o: True, "k"),
    ("share of pre-match volume so far < 5%", lambda o: o["share"] < .05, "k"),
    ("share 5-15%", lambda o: .05 <= o["share"] < .15, "k"),
    ("share 15-40%", lambda o: .15 <= o["share"] < .40, "k"),
    ("share 40%+", lambda o: o["share"] >= .40, "k"),
    ("size vs market median < 10x / no median yet", lambda o: not o["med"] or o["usd"] < 10 * o["med"], "k"),
    ("size vs median 10-30x", lambda o: o["med"] and 10 * o["med"] <= o["usd"] < 30 * o["med"], "k"),
    ("size vs median 30-100x", lambda o: o["med"] and 30 * o["med"] <= o["usd"] < 100 * o["med"], "k"),
    ("size vs median 100x+", lambda o: o["med"] and o["usd"] >= 100 * o["med"], "k"),
    ("one fill price (passive)", lambda o: o["nprice"] == 1, "k"),
    ("swept 2+ price levels", lambda o: o["nprice"] >= 2, "k"),
    ("moved price 2+ cents in the order", lambda o: o["move"] >= 2, "k"),
    ("timing: 6 h+ before start", lambda o: o["mins"] >= 360, "k"),
    ("timing: 6-2 h", lambda o: 120 <= o["mins"] < 360, "k"),
    ("timing: 2 h - 60 min", lambda o: 60 <= o["mins"] < 120, "k"),
    ("timing: 60-30 min", lambda o: 30 <= o["mins"] < 60, "k"),
    ("timing: last 30 min", lambda o: o["mins"] < 30, "k"),
    ("follow-through: more same-side buying next 20 min, price held (bet after 20 min)",
     lambda o: o["p_later"] is not None and o["net_after"] > 0 and o["held"], "later"),
    ("snap-back: price fell back within 20 min (bet after 20 min)",
     lambda o: o["p_later"] is not None and o["held"] is False, "later"),
    ("FanDuel had not moved yet (within 1 pt of its 12 h price)",
     lambda o: o["fdu"] and o["fde"] and imp(o["fdu"]) < imp(o["fde"]) + .01, "k"),
    ("FanDuel had already moved 1+ pt", lambda o: o["fdu"] and o["fde"] and imp(o["fdu"]) >= imp(o["fde"]) + .01, "k"),
]


def cells(rec, side=1):
    """Evaluate every base x feature cell. Returns rows + list of (name, roi_before, roi_after, n)."""
    rows, stats = [], []
    for bn, bf in BASES:
        for fn, ff, price in FEATS:
            bets, seen = [], set()
            for o in rec:
                if o["s"] != side or o["id"] in seen or not bf(o) or not ff(o):
                    continue
                p = o["pf"] if price == "k" else o["p_later"]
                if p is None or not (0.03 <= p <= 0.97):
                    continue
                seen.add(o["id"]); bets.append((o, p))
            n = len(bets)
            def roi(B):
                return 100 * sum(K.kalshi_roi(p, o["won"]) for o, p in B) / len(B) if B else None
            bb = [b for b in bets if b[0]["per"] == "before"]; ba = [b for b in bets if b[0]["per"] == "after"]
            F = [(o, o["fdu"]) for o, p in bets if o["fdu"]]
            rf = 100 * sum(K.fd_roi(f, o["won"]) for o, f in F) / len(F) if F else None
            stats.append((bn, fn, roi(bb), roi(ba), len(bb), len(ba), roi(bets), n))
            f = lambda v: "" if v is None else f"{v:+.0f}%"
            rows.append([bn, fn, n, (f"{100 * sum(o['won'] for o, p in bets) / n:.1f}% vs {100 * sum(p for o, p in bets) / n:.1f}%" if n else ""),
                         f(roi(bets)) + (" (small)" if 0 < n < 100 else ""), f"{f(roi(bb))} (n {len(bb)}) / {f(roi(ba))} (n {len(ba)})",
                         f"{f(rf)} (n {len(F)})" if F else ""])
    return rows, stats


def count_good(stats, nmin=20):
    """'Looks profitable': ROI > 0 both before and after Nov 15, each half with n >= nmin."""
    return sum(1 for s in stats if s[2] is not None and s[3] is not None and s[4] >= nmin and s[5] >= nmin
               and s[2] > 0 and s[3] > 0)


def main():
    X, KK, res, fdip = K.load_all()
    rec = build(X, KK, res, fdip)
    rows, stats = cells(rec, 1)
    ncell = len(stats)
    good = count_good(stats)
    good_list = [s for s in stats if s in [t for t in stats if t[2] is not None and t[3] is not None and t[4] >= 20
                                         and t[5] >= 20 and t[2] > 0 and t[3] > 0]]
    # placebos
    frows, fstats = cells(rec, -1)
    fav_good = count_good(fstats)
    plac = []
    for seed in range(20):
        rnd = random.Random(seed)
        flip = {i: rnd.random() < .5 for i in KK}
        _, ps = cells(build(X, KK, res, fdip, flip), 1)
        plac.append(count_good(ps))
    # FanDuel window detail for the main base ($1,000+ dog)
    base = []
    seen = set()
    for o in rec:
        if o["s"] == 1 and o["usd"] >= 1000 and o["id"] not in seen:
            seen.add(o["id"]); base.append(o)
    fdw = [o for o in base if o["fdu"] and o["fde"]]
    not_moved = [o for o in fdw if imp(o["fdu"]) < imp(o["fde"]) + .01]
    moved30 = [o for o in not_moved if o["fd30"] and imp(o["fd30"]) >= imp(o["fdu"]) + .01]
    movedc = [o for o in not_moved if o["fdc"] and imp(o["fdc"]) >= imp(o["fdu"]) + .01]

    md = ["# Strengthening the pre-match 'large Kalshi order on the dog' hint\n",
          f"Research only, on the {len(KK)} downloaded Challenger / ITF matches (Oct 9 - Dec 6) plus cached FanDuel history. "
          "No look-ahead: market medians and volume shares use only earlier orders; follow-through cells are priced at the "
          "first same-side trade 20+ minutes after the order. One bet per match per cell (the first qualifying order). "
          "Kalshi ROI includes the taker fee; FanDuel ROI uses FanDuel's price at the order time (point under 1 h old).\n",
          "## Multiple testing\n",
          f"- Cells tested on the dog side: **{ncell}** ({len(BASES)} bases x {len(FEATS)} feature filters), each also split before/after Nov 15.",
          f"- 'Looks profitable' = ROI above 0 both before and after Nov 15, with 20+ bets in each half.",
          f"- Real data, dog side: **{good}** of {ncell} cells look profitable.",
          f"- Placebo 1, the same grid on favourite-side orders: {fav_good} of {ncell}.",
          f"- Placebo 2, the same grid with the dog label flipped at random per match (20 runs): mean {st.mean(plac):.1f}, "
          f"range {min(plac)}-{max(plac)} cells.",
          "",
          "If the real count is not clearly above the placebo counts, the 'good' cells are what chance alone produces.\n"]
    if good_list:
        md.append("Cells that passed (hypotheses only):\n")
        md.append(md_table(["base", "filter", "ROI before", "ROI after", "n before", "n after", "ROI all", "n"],
                           [[a, b, f"{c:+.0f}%", f"{d:+.0f}%", e, f_, f"{g:+.0f}%", h] for a, b, c, d, e, f_, g, h in good_list]))
    md.append("\n## FanDuel window (base: first $1,000+ pre-match dog order per match)\n")
    md.append(f"- {len(base)} matches with such an order; {len(fdw)} with a FanDuel price at the order and 12 h before.")
    md.append(f"- FanDuel had not moved yet (within 1 point of its 12 h price) at the order: {len(not_moved)} "
              f"({100 * len(not_moved) / max(1, len(fdw)):.0f}%).")
    md.append(f"- Of those, FanDuel's dog shortened 1+ point within 30 min: {len(moved30)} "
              f"({100 * len(moved30) / max(1, len(not_moved)):.0f}%); by the close: {len(movedc)} "
              f"({100 * len(movedc) / max(1, len(not_moved)):.0f}%).\n")
    md.append("## Dog side, all cells\n")
    md.append(md_table(["base", "filter", "bets (n)", "win % vs Kalshi implied", "ROI at Kalshi next price",
                        "ROI before / after Nov 15", "ROI at FanDuel price"], rows))
    md.append("\n## Placebo: favourite side, all cells\n")
    md.append(md_table(["base (favourite side)", "filter", "bets (n)", "win % vs Kalshi implied", "ROI at Kalshi next price",
                        "ROI before / after Nov 15", "ROI at FanDuel price"], frows))
    s = "\n".join(md)
    open(os.path.join(OUT, "kalshi_strengthen.md"), "w", encoding="utf-8").write(s)
    print("\n".join(md[:14]))
    print("\n".join(md[14:30]))


if __name__ == "__main__":
    main()
