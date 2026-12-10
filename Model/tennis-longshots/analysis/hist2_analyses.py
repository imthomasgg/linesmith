"""Items 1, 2 and 4 from out/hist2.jsonl (fetched by fetch_hist2.py). No API calls.
Writes out/set_market.md, out/gap.md, out/entry_time.md."""
import json, os
from collections import defaultdict
from datetime import timedelta
from common import OUT, backtest_rows, band, fixtures, hist_cache, md_table, ts, american

SPLIT = "2026-11-15"
STEAM_PTS = 2.0


def load():
    d = {}
    p = os.path.join(OUT, "hist2.jsonl")
    for line in open(p, encoding="utf-8"):
        try:
            r = json.loads(line); d[r["id"]] = r["books"]
        except Exception:
            pass
    return d


def price_at(series, t, first_if_none=False):
    """series: [[unix, price, active]] sorted. Last active price > 1 at or before t."""
    if not series:
        return None
    t = t.timestamp()
    ok = [p for (u, p, a) in series if a and p > 1 and u <= t]
    if ok:
        return ok[-1]
    if first_if_none:
        live = [p for (u, p, a) in series if a and p > 1]
        return live[0] if live else None
    return None


def start_of(f):
    return ts(f.get("trueStartTime") or f["startTime"])


def dog_won_set_from_cache():
    out = {}
    p = os.path.join(os.path.dirname(OUT), "..", "tracking", "set_scores.jsonl")
    for line in open(os.path.normpath(p), encoding="utf-8"):
        d = json.loads(line)
        side = d.get("dog_side")
        v = None
        if "score" in d and side is not None:
            v = d["score"][side] >= 1
        elif "won_set" in d and side is not None:
            v = d["won_set"][side]
        elif "three_sets" in d:
            v = d["three_sets"]
        out[d["id"]] = v
    return out


_WIN = {}


def winner_of(mid, FX, HC):
    """Winner side (0/1): settled-price winner from the cache, else the player who appears in a later fixture of
    the same tournament (as the backtest does). The cache alone misses most dog wins, so both are needed."""
    if not _WIN:
        from elo import pkey, gender
        idx = defaultdict(set)
        for f in FX.values():
            if f.get("statusId") in (0, 1, 2, 3):
                for k in ("1", "2"):
                    idx[(f.get("tournamentName"), gender(f))].add((pkey(f.get(f"participant{k}Name")), f["startTime"]))
        _WIN["idx"], _WIN["pkey"], _WIN["gender"] = idx, pkey, gender
    w = (HC.get(mid) or {}).get("winner")
    if w is not None:
        return w
    f = FX.get(mid)
    if not f:
        return None
    pk, g = _WIN["pkey"], _WIN["gender"](f)
    later = [x for x in _WIN["idx"][(f.get("tournamentName"), g)] if x[1] > f["startTime"]]
    a, b = pk(f.get("participant1Name")), pk(f.get("participant2Name"))
    ina, inb = any(x[0] == a for x in later), any(x[0] == b for x in later)
    return (0 if ina else 1) if ina != inb else None


def pct(x):
    return f"{100 * x:.1f}%"


# ------------------------------------------------------------------ item 1
def set_market(H2, FX, HC):
    won_set = dog_won_set_from_cache()
    rows = []
    for r in backtest_rows():
        b = (H2.get(r["match_id"]) or {}).get("fanduel") or {}
        e = (HC.get(r["match_id"]) or {}).get("entry")
        f = FX.get(r["match_id"])
        if not b or not e or not f:
            continue
        dog = 0 if e[0] > e[1] else 1
        s = b.get("12245" if dog == 0 else "12247")
        t0 = start_of(f)
        pe = price_at(s, t0 - timedelta(hours=12), first_if_none=True)
        pc = price_at(s, t0)
        if not pe:
            continue
        if r["result"] == "dog_won":
            y = True
        else:
            y = won_set.get(r["match_id"])
        if y is None:
            continue
        rows.append({"band": band(r["dog_price"]), "tier": r["tier"], "pe": pe, "pc": pc, "y": y})

    def summ(rs):
        n = len(rs)
        if not n:
            return None
        rc = [r for r in rs if r["pc"]]
        act = sum(r["y"] for r in rs) / n
        imp = sum(1 / r["pe"] for r in rs) / n
        roi_e = sum((r["pe"] - 1) if r["y"] else -1 for r in rs) / n
        roi_c = sum((r["pc"] - 1) if r["y"] else -1 for r in rc) / len(rc) if rc else None
        clv = [100 * (1 / r["pc"] - 1 / r["pe"]) for r in rc]
        avg_price = american(n / sum(1 / r["pe"] for r in rs))
        return [n, f"{avg_price:+d}", pct(imp), pct(act), f"{100 * roi_e:+.1f}%",
                f"{100 * roi_c:+.1f}%" if roi_c is not None else "", f"{sum(clv) / len(clv):+.2f}" if clv else ""]
    groups = [("all", rows)] + [(f"dog {x}", [r for r in rows if r["band"] == x]) for x in ("+500-700", "+701-1000", "+1001-1500", "+1500 up")]
    groups += [(f"tier {t}", [r for r in rows if r["tier"] == t]) for t in sorted({r["tier"] for r in rows})]
    tab = [[g] + s for g, rs in groups if (s := summ(rs))]
    md = "## 1. 'Dog wins a set' (FanDuel, Yes) vs what happened\n\n"
    md += md_table(["group", "n", "avg Yes price", "implied (with vig)", "dog actually won a set", "flat ROI at entry",
                    "flat ROI at close", "avg CLV pts (+ = Yes shortened)"], tab)
    md += ("\nEntry = same time as the backtest (12 h before start, or FanDuel's first price if later). FanDuel only lists "
           "the Yes side, so implied is with vig (no no-vig figure). Pinnacle had no set markets in the history. "
           "Dog winners count as winning a set; losers use the set scores from set_scores.py (unknowns left out).\n")
    return md


# ------------------------------------------------------------------ item 2
def auc(scores, labels):
    pos = [s for s, l in zip(scores, labels) if l]
    neg = [s for s, l in zip(scores, labels) if not l]
    if not pos or not neg:
        return None
    allv = sorted([(s, 1) for s in pos] + [(s, 0) for s in neg])
    # rank-based AUC with ties averaged
    ranks, i = {}, 0
    vals = [v for v, _ in allv]
    rsum = 0.0
    while i < len(allv):
        j = i
        while j < len(allv) and vals[j] == vals[i]:
            j += 1
        avg = (i + j + 1) / 2
        rsum += avg * sum(1 for k in range(i, j) if allv[k][1] == 1)
        i = j
    return (rsum - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg))


def gap(H2, FX, HC):
    rows = []
    for r in backtest_rows():
        bk = H2.get(r["match_id"]) or {}
        fd, pn = (bk.get("fanduel") or {}).get("ml"), (bk.get("pinnacle") or {}).get("ml")
        e = (HC.get(r["match_id"]) or {}).get("entry")
        f = FX.get(r["match_id"])
        if not fd or not pn or not e or not f:
            continue
        dog = 0 if e[0] > e[1] else 1
        t0 = start_of(f)
        te = t0 - timedelta(hours=12)
        firsts = [u for side in pn for (u, pr, act) in side if act and pr > 1]
        if not firsts:
            continue
        from datetime import datetime, timezone
        tp = datetime.fromtimestamp(max(min(firsts), 0), timezone.utc)
        tc = max(te, tp)  # compare once both books have a price (Pinnacle often posts after the 12 h mark)
        if tc > t0 - timedelta(hours=1):
            continue
        fe = price_at(fd[dog], tc, first_if_none=True)
        fc = price_at(fd[dog], t0)
        pa, pb = price_at(pn[dog], tc), price_at(pn[1 - dog], tc)
        if not fe or not pa or not pb or 1 / fe > 0.2:  # keep it a longshot (+400 or longer) at the compare time
            continue
        hrs = (t0 - tc).total_seconds() / 3600
        pin_fair = (1 / pa) / (1 / pa + 1 / pb)
        g = 100 * (pin_fair - 1 / fe)   # + = Pinnacle thinks the dog is likelier than FanDuel's price says
        steam = fc is not None and 100 * (1 / fc - 1 / fe) >= STEAM_PTS
        rows.append({"period": "test" if r["commence"] >= SPLIT else "train", "gap": g, "steam": steam,
                     "has_close": fc is not None, "won": r["result"] == "dog_won", "fe": fe, "hrs": hrs})
    out = []
    for per in ("train", "test"):
        rs = [r for r in rows if r["period"] == per and r["has_close"]]
        a = auc([r["gap"] for r in rs], [r["steam"] for r in rs])
        out.append([per, len(rs), sum(r["steam"] for r in rs), f"{a:.3f}" if a is not None else ""])
    md = "## 2. FanDuel vs Pinnacle at entry\n\n"
    md += ("Gap = Pinnacle's no-vig dog probability minus FanDuel's implied dog probability, at the backtest entry time "
           "(12 h before start) or, when Pinnacle posted later, at Pinnacle's first price (if that is 1 h+ before start); "
           "FanDuel's price at that moment is the entry for steam and ROI "
           "(points; + = FanDuel's dog price is longer than Pinnacle's fair price). Steam = FanDuel dog shortened by "
           f"{STEAM_PTS:.0f}+ implied points from entry to close. Only FanDuel and Pinnacle are available in the "
           "history (other books are refused), so there's no all-book median.\n\n")
    md += "### Does the gap predict steam? (AUC: 0.5 = no better than chance)\n\n"
    md += md_table(["period", "n", "steamed", "AUC of gap"], out)
    if rows:
        hs = sorted(r["hrs"] for r in rows)
        md += f"\nCompare time: median {hs[len(hs) // 2]:.1f} h before start (n={len(rows)}).\n"

    def bk(g):
        return "gap < -2" if g < -2 else "-2 to 0" if g < 0 else "0 to +2" if g < 2 else "+2 or more"
    t2 = []
    for per in ("train", "test"):
        for b in ("gap < -2", "-2 to 0", "0 to +2", "+2 or more"):
            rs = [r for r in rows if r["period"] == per and bk(r["gap"]) == b]
            if not rs:
                continue
            rc = [r for r in rs if r["has_close"]]
            roi = sum((r["fe"] - 1) if r["won"] else -1 for r in rs) / len(rs)
            t2.append([per, b, len(rs), f"{100 * sum(r['steam'] for r in rc) / len(rc):.1f}%" if rc else "",
                       sum(r["won"] for r in rs), pct(sum(r["won"] for r in rs) / len(rs)),
                       pct(sum(1 / r["fe"] for r in rs) / len(rs)), f"{100 * roi:+.1f}%"])
    md += "\n### Steam rate and dog paper ROI by gap bucket\n\n"
    md += md_table(["period", "gap bucket", "n", "steam rate", "dog wins", "dog win rate", "FD implied", "flat ROI at FD entry"], t2)
    md += f"\nTrain = matches before {SPLIT}, test = from {SPLIT} on. Buckets are fixed in advance, not fitted.\n"
    return md


# ------------------------------------------------------------------ item 4
def entry_time(H2, FX, HC):
    offsets = [24, 12, 6, 3, 1]
    res = []
    for h in offsets:
        rows = []
        for mid, bk in H2.items():
            fd = (bk.get("fanduel") or {}).get("ml")
            f = FX.get(mid)
            w = winner_of(mid, FX, HC)
            if not fd or not f or w is None:
                continue
            t0 = start_of(f)
            a, b = price_at(fd[0], t0 - timedelta(hours=h)), price_at(fd[1], t0 - timedelta(hours=h))
            if not a or not b:
                continue
            dog = 0 if a > b else 1
            pe = a if dog == 0 else b
            if american(pe) < 500:
                continue
            pc = price_at(fd[dog], t0)
            rows.append({"pe": pe, "pc": pc, "won": w == dog})
        n = len(rows)
        if not n:
            continue
        rc = [r for r in rows if r["pc"]]
        clv = [100 * (1 / r["pc"] - 1 / r["pe"]) for r in rc]
        roi = sum((r["pe"] - 1) if r["won"] else -1 for r in rows) / n
        res.append([f"{h} h before", n, sum(r["won"] for r in rows), pct(sum(r["won"] for r in rows) / n),
                    pct(sum(1 / r["pe"] for r in rows) / n), f"{100 * roi:+.1f}%",
                    f"{sum(clv) / len(clv):+.2f}" if clv else "", f"{100 * sum(1 for v in clv if v > 0) / len(clv):.0f}%" if clv else ""])
    md = "## 4. Entry time\n\n"
    md += md_table(["entry", "longshots (+500 or longer then)", "dog wins", "win rate", "FD implied", "flat ROI at entry",
                    "avg CLV pts (+ = dog shortened after entry)", "dog shortened"], res)
    md += ("\nSame pool of matches at every offset (all cached matches that had a +300 or longer side at some point, "
           "with a known winner: settled price, else next-round appearance); a match counts at an offset only if FanDuel had a price posted by then and the dog "
           "was +500 or longer at that moment, so n differs by offset.\n")
    return md


def main():
    H2, FX, HC = load(), fixtures(), hist_cache()
    print(f"{len(H2)} matches with fetched history")
    for name, fn in (("set_market.md", set_market), ("gap.md", gap), ("entry_time.md", entry_time)):
        md = fn(H2, FX, HC)
        md = f"_{len(H2)} matches fetched so far._\n\n" + md
        open(os.path.join(OUT, name), "w", encoding="utf-8").write(md)
        print(md)


if __name__ == "__main__":
    main()
