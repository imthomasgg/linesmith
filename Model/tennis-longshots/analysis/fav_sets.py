"""Favourite -1.5 sets (favourite wins 2-0) lead: settlement checks, where it comes from, FanDuel price availability.
Data: out/hist3.jsonl.gz (free history, FanDuel + Pinnacle). No API calls. Writes out/fav_sets_research.md."""
import gzip, json, math, os, random
from collections import defaultdict, Counter
from common import OUT, fixtures, md_table, american
from hist3_markets import pre_price, close_price, winner
from hist2_analyses import winner_of

SPLIT = "2026-11-15"


def oc(mk, mid, oid):
    return (mk.get(mid) or {}).get(oid)


def settled_pair(mk, mid):
    """winning outcome id of a two-way (or multi-way) market if it settled in-play, else None"""
    return winner(mk[mid]) if mid in mk else None


def nv(p, q):
    return (1 / p) / (1 / p + 1 / q)


def load():
    FX = fixtures()
    out = []
    with gzip.open(os.path.join(OUT, "hist3.jsonl.gz"), "rt", encoding="utf-8") as f:
        for line in f:
            try:
                r = json.loads(line)
            except Exception:
                continue
            fx = FX.get(r["id"]); B = r.get("books") or {}
            fd, pn = B.get("fanduel") or {}, B.get("pinnacle") or {}
            if not fx or "121" not in fd:
                continue
            te = r["t0"] - 12 * 3600
            a, b = pre_price(fd["121"].get("121"), te), pre_price(fd["121"].get("122"), te)
            if not a or not b:
                continue
            fav = 0 if a < b else 1
            x = {"id": r["id"], "tier": fx.get("categoryName") or "?", "per": "after" if fx["startTime"] >= SPLIT else "before",
                 "fav": fav, "fav_dec": min(a, b), "fav_am": american(min(a, b)), "dog_am": american(max(a, b))}
            x["women"] = "women" in x["tier"].lower() or "wta" in x["tier"].lower()
            # --- Pinnacle fav -1.5 sets: market 12239 (p1 -1.5 / p2 +1.5) or 12241 (p1 +1.5 / p2 -1.5)
            mid, o_f, o_d = ("12239", "12239", "12240") if fav == 0 else ("12241", "12242", "12241")
            if mid in pn:
                pf, pd = pre_price(oc(pn, mid, o_f), te), pre_price(oc(pn, mid, o_d), te)
                cf, cd = close_price(oc(pn, mid, o_f)), close_price(oc(pn, mid, o_d))
                if pf and pd and cf and cd and abs(nv(pf, pd) - nv(cf, cd)) <= 0.35:
                    x.update(pin_e=pf, pin_c=cf, pin_nv=nv(pf, pd), pin_nv_c=nv(cf, cd))
                w = settled_pair(pn, mid)
                if w:
                    x["s_pin_hcp"] = (w == o_f)
            if "12231" in pn:  # Pinnacle total sets O/U 2.5
                w = settled_pair(pn, "12231")
                if w:
                    x["s_pin_tot_under"] = (w == "12232")
            # --- FanDuel equivalents
            dog_ws = "12247" if fav == 0 else "12245"  # dog to win a set
            no_id = "12248" if fav == 0 else "12246"
            yes_id = dog_ws
            if dog_ws in fd:
                p_no, p_yes = pre_price(oc(fd, dog_ws, no_id), te), pre_price(oc(fd, dog_ws, yes_id), te)
                c_no, c_yes = close_price(oc(fd, dog_ws, no_id)), close_price(oc(fd, dog_ws, yes_id))
                if p_no and p_yes and c_no and c_yes and abs(nv(p_no, p_yes) - nv(c_no, c_yes)) <= 0.35:
                    x.update(fd_no_e=p_no, fd_no_c=c_no, fd_no_nv=nv(p_no, p_yes))
                w = settled_pair(fd, dog_ws)
                if w:
                    x["s_fd_dogset"] = (w == no_id)
            if mid in fd:
                p1, p2 = pre_price(oc(fd, mid, o_f), te), pre_price(oc(fd, mid, o_d), te)
                if p1 and p2:
                    x.update(fd_hcp_e=p1, fd_hcp_c=close_price(oc(fd, mid, o_f)))
            if "12883" in fd:
                cs20 = "12883" if fav == 0 else "12885"
                p = pre_price(oc(fd, "12883", cs20), te)
                if p:
                    x.update(fd_cs_e=p, fd_cs_c=close_price(oc(fd, "12883", cs20)))
                w = settled_pair(fd, "12883")
                if w:
                    x["s_fd_cs"] = (w == cs20)
            if "121033" in fd:
                w = settled_pair(fd, "121033")
                if w:
                    x["s_fd_both_no"] = (w == "121034")
            # --- match winner: settled ML of either book, else next round
            ml = None
            for bk in (fd, pn):
                if "121" in bk:
                    w = winner(bk["121"])
                    if w:
                        ml = 0 if w == "121" else 1; break
            x["ml_src"] = "settled" if ml is not None else None
            if ml is None:
                ml = winner_of(r["id"], FX, {})
                x["ml_src"] = "next round" if ml is not None else None
            x["fav_won"] = None if ml is None else (ml == fav)
            # --- combined fav 2-0 result. 2-0 = fav won and dog won no set.
            votes = []
            for k in ("s_pin_hcp", "s_fd_dogset", "s_fd_cs"):
                if k in x:
                    votes.append(x[k])
            if x["fav_won"] is not None:
                for k in ("s_pin_tot_under", "s_fd_both_no"):
                    if k in x:
                        votes.append(x["fav_won"] and x[k])
                if x["fav_won"] is False:
                    votes.append(False)
            x["votes"] = votes
            x["res"] = None if not votes else (sum(votes) * 2 > len(votes)) if sum(votes) * 2 != len(votes) else None
            out.append(x)
    return out


def durations(X):
    """Match length (OddsPapi trueStart/trueEnd) as an independent check: 2-1 matches run longer. Estimates, for
    favourite wins with no set result, the chance each went 2-0, and sets x['p20'] (known result: 0/1)."""
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import lowtier as T
    FX = fixtures()
    bins = [0, 80, 95, 110, 125, 140, 10 ** 6]
    def b(d):
        return next(i for i in range(len(bins) - 1) if bins[i] <= d < bins[i + 1])
    for x in X:
        x["dur"] = T.duration_min(FX[x["id"]]) if x["id"] in FX else None
    kf = [x for x in X if x["fav_won"] and x["res"] is not None]
    c20, c21 = Counter(b(x["dur"]) for x in kf if x["dur"] and x["res"]), Counter(b(x["dur"]) for x in kf if x["dur"] and not x["res"])
    n20, n21 = sum(c20.values()), sum(c21.values())
    f20 = {i: (c20[i] + 1) / (n20 + 6) for i in range(6)}; f21 = {i: (c21[i] + 1) / (n21 + 6) for i in range(6)}
    miss = [x for x in X if x["fav_won"] and x["res"] is None]
    md_ = [x for x in miss if x["dur"]]
    pi = 0.5
    for _ in range(200):  # EM for the 2-0 share among missing favourite wins
        post = [pi * f20[b(x["dur"])] / (pi * f20[b(x["dur"])] + (1 - pi) * f21[b(x["dur"])]) for x in md_]
        pi = sum(post) / max(1, len(post))
    for x in X:
        if x["res"] is not None:
            x["p20"] = float(x["res"])
        elif x["fav_won"]:
            x["p20"] = (pi * f20[b(x["dur"])] / (pi * f20[b(x["dur"])] + (1 - pi) * f21[b(x["dur"])])) if x["dur"] else pi
        else:
            x["p20"] = None
    import statistics as st
    def med(g):
        ds = [x["dur"] for x in g if x["dur"]]
        return f"{st.median(ds):.0f} min (n {len(ds)})" if ds else ""
    acc = (sum(1 for x in kf if x["dur"] and x["res"] and x["dur"] < 110) + sum(1 for x in kf if x["dur"] and not x["res"] and x["dur"] >= 110)) / max(1, n20 + n21)
    return ("\n### Independent check: match length\n\n"
            "OddsPapi records real start and end times for many matches, independent of any betting market. Among "
            f"favourite wins with a known result, 2-0 matches ran a median {med([x for x in kf if x['res']])} and 2-1 "
            f"matches {med([x for x in kf if not x['res']])}; a 110-minute cut-off alone sorts them correctly "
            f"{100 * acc:.0f}% of the time, so the settled results line up with match length. Favourite wins with no "
            f"set result ran a median {med(miss)}, between the two: they are not a random slice. Fitting the "
            f"length mix says about {100 * pi:.0f}% of them were 2-0, versus "
            f"{100 * sum(x['res'] for x in kf) / len(kf):.0f}% of the known ones, so the missing results lean heavily "
            "to 2-1. The 'incl. missing' column below fills each missing favourite win with this estimate (using its "
            "own length where known).\n")


def roi(g, pk):
    g = [x for x in g if x.get(pk) and x["res"] is not None]
    if not g:
        return None, 0
    return sum((x[pk] - 1) if x["res"] else -1 for x in g) / len(g), len(g)


def row(label, g, pe="pin_e", pc="pin_c", nvk="pin_nv"):
    g0 = g
    g = [x for x in g if x.get(pe) and x["res"] is not None]
    n = len(g)
    if n < 20:
        return [label, n, "", "", "", "", "", "small" if n else ""]
    re, _ = roi(g, pe); rc, _ = roi(g, pc)
    rets = [(x[pe] - 1) if x["res"] else -1 for x in g]
    random.seed(7)
    bs = sorted(sum(random.choice(rets) for _ in range(n)) / n for _ in range(2000))
    ge = [x for x in g0 if x.get(pe) and x.get("p20") is not None]
    est = sum((x[pe] - 1) * x["p20"] - (1 - x["p20"]) for x in ge) / len(ge)
    return [label, n, f"{100 * sum(x[nvk] for x in g) / n:.1f}%", f"{100 * sum(x['res'] for x in g) / n:.1f}%",
            f"{100 * re:+.1f}%", f"{100 * rc:+.1f}%" if rc is not None else "", f"{100 * est:+.1f}% (n {len(ge)})",
            f"{100 * bs[50]:+.0f} to {100 * bs[1950]:+.0f}" + ("; small" if n < 100 else "")]


HDR = ["group", "n (result known)", "no-vig implied", "hit (fav 2-0)", "ROI at entry", "ROI at close",
       "entry ROI incl. missing (estimated)", "95% range of entry ROI (known)"]


def main():
    X = load()
    dur_md = durations(X)
    md = ["# Favourite -1.5 sets (favourite wins 2-0): checks\n",
          f"{len(X)} matches from the free all-markets pull. Favourite = shorter FanDuel match-winner price 12 h before start "
          "(entry); close = last pre-match price. Pinnacle market 12239/12241 (Set Handicap 1.5). Paper only, flat 1 unit.\n"]
    # ---------------- 1. settlement sources and agreement
    md.append("## 1. Is the set result right?\n")
    md.append("Jeff Sackmann's tennis_atp and tennis_wta GitHub repositories are no longer online (404; only the "
              "Match Charting Project remains), so no independent archive was available. Instead each match's 2-0/2-1 "
              "result is read from five separate settled markets in two separate books and checked for agreement.\n")
    srcs = [("s_pin_hcp", "Pinnacle set handicap settled"), ("s_pin_tot_under", "Pinnacle total sets settled (+ winner)"),
            ("s_fd_dogset", "FanDuel dog to win a set settled"), ("s_fd_cs", "FanDuel correct score settled"),
            ("s_fd_both_no", "FanDuel both win a set settled (+ winner)")]

    def val(x, k):
        if k not in x:
            return None
        if k in ("s_pin_tot_under", "s_fd_both_no"):
            return None if x["fav_won"] is None else (x["fav_won"] and x[k])
        return x[k]
    t = []
    for i, (k1, n1) in enumerate(srcs):
        for k2, n2 in srcs[i + 1:]:
            both = [(val(x, k1), val(x, k2)) for x in X if val(x, k1) is not None and val(x, k2) is not None]
            if both:
                t.append([n1, n2, len(both), f"{100 * sum(a == b for a, b in both) / len(both):.1f}%"])
    md.append(md_table(["source A", "source B", "matches with both", "agree"], t))
    cross = [x for x in X if val(x, "s_pin_hcp") is not None and any(val(x, k) is not None for k in ("s_fd_dogset", "s_fd_cs", "s_fd_both_no"))]
    dis = [x for x in X if len(set(x["votes"])) > 1]
    md.append(f"\nPinnacle and FanDuel both have a settled set result for {len(cross)} matches. {len(dis)} matches have "
              f"any disagreement between sources ({sum(1 for x in dis if x['res'] is None)} tied and left out; the rest use the majority).\n")
    # missingness
    base = [x for x in X if x.get("pin_e")]
    known = [x for x in base if x["res"] is not None]
    miss = [x for x in base if x["res"] is None]

    def desc(g):
        fw = [x for x in g if x["fav_won"] is not None]
        tiers = Counter(x["tier"] for x in g)
        return [len(g), f"{sum(x['fav_am'] for x in g) / max(1, len(g)):.0f}",
                f"{100 * sum(x['pin_nv'] for x in g) / max(1, len(g)):.1f}%",
                f"{100 * sum(not x['fav_won'] for x in fw) / max(1, len(fw)):.1f}% (n {len(fw)})",
                ", ".join(f"{k} {100 * v / len(g):.0f}%" for k, v in tiers.most_common(4)) if g else ""]
    md.append("\n### Matches with no set result: do they differ?\n")
    md.append(md_table(["Pinnacle fav -1.5 priced", "n", "avg fav price (American)", "fav -1.5 no-vig implied",
                        "dog won match", "tier mix"], [["set result known"] + desc(known), ["set result missing"] + desc(miss)]))
    fwm = [x for x in miss if x["fav_won"] is True]
    if known:
        re, n = roi(known, "pin_e")
        lo = (sum((x["pin_e"] - 1) if x["res"] else -1 for x in known) - len(fwm)) / (len(known) + len(fwm))
        hi = (sum((x["pin_e"] - 1) if x["res"] else -1 for x in known) + sum(x["pin_e"] - 1 for x in fwm)) / (len(known) + len(fwm))
        imp = sum((x["pin_e"] - 1) * x["pin_nv"] - (1 - x["pin_nv"]) for x in fwm)
        md.append(f"\nOf the {len(miss)} missing, {len(fwm)} are favourite wins with an unknown score (dog wins are already "
                  f"counted as losses). If every one of them was 2-1 the entry ROI would be {100 * lo:+.1f}%; if every one "
                  f"was 2-0, {100 * hi:+.1f}%; if they hit at Pinnacle's implied rate, "
                  f"{100 * (sum((x['pin_e'] - 1) if x['res'] else -1 for x in known) + imp) / (len(known) + len(fwm)):+.1f}% "
                  f"(known only: {100 * re:+.1f}%, n {n}). ")
        kf = [x for x in known if x["fav_won"]]
        r20 = sum(x["res"] for x in kf) / max(1, len(kf))
        mar = (sum((x["pin_e"] - 1) if x["res"] else -1 for x in known)
               + sum((x["pin_e"] - 1) * r20 - (1 - r20) for x in fwm)) / (len(known) + len(fwm))
        md.append(f"If the missing favourite wins went 2-0 as often as the known ones "
                  f"({100 * r20:.1f}% of {len(kf)}): entry ROI {100 * mar:+.1f}% over {len(known) + len(fwm)} matches. "
                  "The match-length check below shows that assumption is far too generous.\n")
    md.append(dur_md)
    # ---------------- 2. where it comes from
    md.append("\n## 2. Where it comes from (Pinnacle price)\n")
    rows = [row("all", X)]
    for per in ("before", "after"):
        rows.append(row(f"{per} Nov 15", [x for x in X if x["per"] == per]))
    for tier in sorted({x["tier"] for x in X}):
        rows.append(row(f"tier: {tier}", [x for x in X if x["tier"] == tier]))
    rows.append(row("men", [x for x in X if not x["women"]]))
    rows.append(row("women", [x for x in X if x["women"]]))
    bands = [("fav shorter than -1000", -10 ** 9, -1000), ("fav -1000 to -400", -1000, -400),
             ("fav -400 to -150", -400, -150), ("fav longer than -150", -150, 10 ** 9)]
    for name, lo, hi in bands:
        rows.append(row(name, [x for x in X if lo < x["fav_am"] <= hi]))
    for name, lo, hi in bands:
        for per in ("before", "after"):
            rows.append(row(f"{name}, {per} Nov 15", [x for x in X if lo < x["fav_am"] <= hi and x["per"] == per]))
    rows.append(row("winner from settled price only", [x for x in X if x["ml_src"] == "settled"]))
    rows.append(row("Pinnacle and FanDuel results both present", cross))
    md.append(md_table(HDR, rows))
    md.append("\nSurface is not in the OddsPapi fixture data and the Sackmann archive is gone, so no surface split.\n")
    # ---------------- 3. FanDuel equivalents
    md.append("\n## 3. Can you get the price at FanDuel?\n")
    pinned = [x for x in X if x.get("pin_e")]
    t = []
    for k, name in (("fd_no_e", "FanDuel 'dog to win a set: No'"), ("fd_hcp_e", "FanDuel set handicap fav -1.5"),
                    ("fd_cs_e", "FanDuel correct score fav 2-0")):
        g = [x for x in pinned if x.get(k)]
        if not g:
            continue
        better = sum(x[k] >= x["pin_e"] for x in g)
        t.append([name, f"{len(g)} of {len(pinned)}", f"{100 * better / len(g):.0f}%",
                  f"{100 * sum(1 / x[k] - 1 / x['pin_e'] for x in g) / len(g):+.1f} pts"])
    md.append(md_table(["FanDuel bet (same outcome)", "offered when Pinnacle priced", "FanDuel price >= Pinnacle",
                        "avg implied gap (FanDuel - Pinnacle)"], t))
    rows = [row("FanDuel 'dog wins a set: No', all", X, "fd_no_e", "fd_no_c", "fd_no_nv")]
    for per in ("before", "after"):
        rows.append(row(f"FanDuel 'No', {per} Nov 15", [x for x in X if x["per"] == per], "fd_no_e", "fd_no_c", "fd_no_nv"))
    for name, lo, hi in bands:
        rows.append(row(f"FanDuel 'No', {name}", [x for x in X if lo < x["fav_am"] <= hi], "fd_no_e", "fd_no_c", "fd_no_nv"))
    g = [x for x in X if x.get("fd_no_e") and x.get("pin_e")]
    for x in g:
        x["best_e"] = max(x["fd_no_e"], x["pin_e"]); x["best_c"] = max(x["fd_no_c"] or 0, x["pin_c"]); x["best_nv"] = x["pin_nv"]
    rows.append(row("best of FanDuel / Pinnacle (both priced)", g, "best_e", "best_c", "best_nv"))
    md.append("\n" + md_table(HDR, rows))
    md.append("\nThe free history endpoint only accepts FanDuel and Pinnacle, so other books cannot be checked without paid "
              "requests; none were made.\n")
    s = "\n".join(md)
    open(os.path.join(OUT, "fav_sets_research.md"), "w", encoding="utf-8").write(s)
    print(s)


if __name__ == "__main__":
    main()
