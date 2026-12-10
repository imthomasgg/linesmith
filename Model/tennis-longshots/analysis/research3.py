"""#8 other markets, from cached data only (no API calls). Writes out/research3_markets.md."""
import json, os
from collections import Counter
from datetime import timedelta
from common import OUT, backtest_rows, band, fixtures, hist_cache, md_table, american
from hist2_analyses import load, price_at, start_of, dog_won_set_from_cache

SPLIT = "2026-11-15"


def q_from_p(p):
    """Per-set win chance q for a best-of-3 match win chance p, if sets were independent: p = q^2 (3 - 2q)."""
    lo, hi = 0.0, 1.0
    for _ in range(60):
        m = (lo + hi) / 2
        if m * m * (3 - 2 * m) < p:
            lo = m
        else:
            hi = m
    return (lo + hi) / 2


def main():
    H2, FX, HC = load(), fixtures(), hist_cache()
    # 1) inventory
    inv = Counter()
    for mid, bk in H2.items():
        for slug, mk in bk.items():
            for m in mk:
                inv[(slug, m)] += 1
    names = {"ml": "match winner (121/122)", "12245": "player 1 wins a set, Yes", "12247": "player 2 wins a set, Yes",
             "12246": "player 1 wins a set, No", "12248": "player 2 wins a set, No"}
    t_inv = [[s, names.get(m, m), n] for (s, m), n in sorted(inv.items())]

    # 2) match-winner margin, FanDuel entry/close vs Pinnacle close, same matches
    mg = []
    for label, cond in (("all priced matches", lambda r: True), ("dog +500 or longer at entry", None)):
        rows = []
        for mid, h in HC.items():
            e, c, p = h.get("entry"), h.get("close"), h.get("pin_close")
            if not e or None in e or not c or None in c or not p or None in p:
                continue
            if cond is None and american(max(e)) < 500:
                continue
            rows.append((sum(1 / x for x in e) - 1, sum(1 / x for x in c) - 1, sum(1 / x for x in p) - 1))
        n = len(rows)
        mg.append([label, n, f"{100 * sum(r[0] for r in rows) / n:.1f}%", f"{100 * sum(r[1] for r in rows) / n:.1f}%",
                   f"{100 * sum(r[2] for r in rows) / n:.1f}%"])

    # 3) dog +1.5 sets (= dog wins a set): FanDuel Yes vs ML-implied (independent sets) vs actual
    won_set = dog_won_set_from_cache()
    res = []
    for r in backtest_rows():
        b = (H2.get(r["match_id"]) or {}).get("fanduel") or {}
        e = (HC.get(r["match_id"]) or {}).get("entry")
        f = FX.get(r["match_id"])
        if not b or not e or not f or None in e:
            continue
        dog = 0 if e[0] > e[1] else 1
        t0 = start_of(f)
        pe = price_at(b.get("12245" if dog == 0 else "12247"), t0 - timedelta(hours=12), first_if_none=True)
        pc = price_at(b.get("12245" if dog == 0 else "12247"), t0)
        if not pe:
            continue
        y = True if r["result"] == "dog_won" else won_set.get(r["match_id"])
        if y is None:
            continue
        p_ml = (1 / e[dog]) / (1 / e[0] + 1 / e[1])
        q = q_from_p(p_ml)
        res.append({"per": "test" if r["commence"] >= SPLIT else "train", "band": band(r["dog_price"]), "pe": pe, "pc": pc,
                    "y": y, "indep": 1 - (1 - q) ** 2, "p_ml": p_ml})
    t3 = []
    for per in ("train", "test", "all"):
        for bnd in (None, "+500-700", "+701-1000", "+1001-1500", "+1500 up"):
            g = [x for x in res if (per == "all" or x["per"] == per) and (bnd is None or x["band"] == bnd)]
            if not g:
                continue
            n = len(g)
            gc = [x for x in g if x["pc"]]
            roi_e = sum((x["pe"] - 1) if x["y"] else -1 for x in g) / n
            roi_c = sum((x["pc"] - 1) if x["y"] else -1 for x in gc) / len(gc) if gc else None
            t3.append([per, bnd or "all +500 dogs", n, f"{100 * sum(x['p_ml'] for x in g) / n:.1f}%",
                       f"{100 * sum(x['indep'] for x in g) / n:.1f}%", f"{100 * sum(1 / x['pe'] for x in g) / n:.1f}%",
                       f"{100 * sum(x['y'] for x in g) / n:.1f}%", f"{100 * roi_e:+.0f}%",
                       f"{100 * roi_c:+.0f}%" if roi_c is not None else "", "small" if n < 100 else ""])

    # 3b) all fetched matches: dog = longer FanDuel price at entry (any price), result from FanDuel's settled Yes
    allr = []
    for mid, bk in H2.items():
        fd = bk.get("fanduel") or {}
        f = FX.get(mid)
        if not f or "ml" not in fd:
            continue
        t0 = start_of(f); te = t0 - timedelta(hours=12)
        e = [price_at(fd["ml"][k], te, first_if_none=True) for k in (0, 1)]
        if None in e:
            continue
        dog = 0 if e[0] > e[1] else 1
        ys = fd.get("12245" if dog == 0 else "12247")
        if not ys:
            continue
        last = [pr for (u, pr, a) in ys if pr > 0]
        y = True if last and last[-1] <= 1.05 else False if last and last[-1] >= 15 else None
        pe, pc = price_at(ys, te, first_if_none=True), price_at(ys, t0)
        if y is None or not pe:
            continue
        a = american(e[dog])
        bnd = "dog shorter than +300" if a < 300 else "+300 to +499" if a < 500 else "+500 or longer"
        allr.append({"per": "test" if f["startTime"] >= SPLIT else "train", "bnd": bnd, "pe": pe, "pc": pc, "y": y})
    t3b = []
    for per in ("train", "test"):
        for bnd in ("dog shorter than +300", "+300 to +499", "+500 or longer"):
            g = [x for x in allr if x["per"] == per and x["bnd"] == bnd]
            if not g:
                continue
            n = len(g); gc = [x for x in g if x["pc"]]
            t3b.append([per, bnd, n, f"{100 * sum(1 / x['pe'] for x in g) / n:.1f}%", f"{100 * sum(x['y'] for x in g) / n:.1f}%",
                        f"{100 * sum((x['pe'] - 1) if x['y'] else -1 for x in g) / n:+.0f}%",
                        f"{100 * sum((x['pc'] - 1) if x['y'] else -1 for x in gc) / len(gc):+.0f}%" if gc else "",
                        "small" if n < 100 else ""])

    md = "# #8 Other markets (set handicap, total games, total sets) from cached data, 2026-12-08\n\n"
    md += ("Paper analysis only. No API calls: cached files only, as asked.\n\n"
           "**Bottom line: the cache can't answer most of #8.** The research fetches saved only the match-winner "
           "market and FanDuel's 'player wins a set' Yes prices; game handicap, set handicap, total games and total "
           "sets (12231) prices were never stored, and lowtier_hist_cache.jsonl holds match-winner prices only. "
           "set_scores.jsonl has set results (not prices). Testing those markets needs a new free history pull for "
           "them.\n\n"
           "What the cache does cover: in best of 3, **dog +1.5 sets wins exactly when the dog wins a set**, so "
           "FanDuel's 'dog wins a set' Yes price is the set-handicap dog side. FanDuel only posts the Yes side in this "
           "history, so its margin on that market can't be measured directly.\n\n")
    md += "## 1. Markets in the cached price histories (out/hist2.jsonl, 3,225 matches)\n\n"
    md += md_table(["book", "market", "matches"], t_inv)
    md += "\n## 2. Match-winner margin (overround), same matches (lowtier_hist_cache.jsonl)\n\n"
    md += md_table(["matches", "n", "FanDuel at entry (12 h)", "FanDuel at close", "Pinnacle at close"], mg)
    md += ("\n## 3. Dog +1.5 sets (= dog wins a set), backtest longshots (dog +500 or longer at entry)\n\n"
           "'ML no-vig' = FanDuel's no-vig match-win chance for the dog. 'If sets independent' = the chance of the dog "
           "taking a set implied by that match price if every set were an independent coin flip with the same odds. "
           "'Yes implied' = FanDuel's Yes price at entry (with vig). ROI = flat 1 unit on the Yes.\n\n")
    md += md_table(["period", "dog band", "n", "ML no-vig", "if sets independent", "Yes implied", "dog won a set",
                    "ROI at entry", "ROI at close", "note"], t3)
    md += ("\n## 3b. Dog +1.5 sets on every fetched match (settled from FanDuel's own Yes price)\n\n"
           "All fetched matches with FanDuel set markets (each had a +300 or longer side at some point, so this is not "
           "every priced match). Dog = the longer FanDuel price at entry. Unsettled markets left out. Caution: this "
           "settlement method likely reads low (for +500 dogs it gives 11-12% won a set vs 15% from the backtest results "
           "plus set scores in table 3), probably because some won-set markets were pulled rather than settled at 1.0; "
           "table 3 is the more reliable figure for longshots.\n\n")
    md += md_table(["period", "dog price at entry", "n", "Yes implied", "dog won a set", "ROI at entry", "ROI at close", "note"], t3b)
    md += ("\nReading: real mismatches are much 'stickier' than independent sets (a dog who loses the first set rarely "
           "comes back), so the independent-sets figure overstates the dog's chance. FanDuel's Yes sits between that "
           "and reality, far above the actual rate, which is why it loses ~40%.\n")
    open(os.path.join(OUT, "research3_markets.md"), "w", encoding="utf-8").write(md)
    print(md)


if __name__ == "__main__":
    main()
