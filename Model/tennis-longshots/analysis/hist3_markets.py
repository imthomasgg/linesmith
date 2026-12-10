"""#8 part 2: named pre-match markets from the free all-markets pull (out/hist3.jsonl.gz), names and lines from
out/oddspapi_markets.json (the one approved markets call). No API calls here.

Per market family, per match and book: the main line (both sides priced at entry, no-vig closest to 50/50; fixed
markets have one line). Entry = 12 h before start (or first price if later), close = last pre-match price.
Settled = one outcome's last price <= 1.05 and the other >= 5 (in-play settlement); unsettled (incl. pushes) left out.
Dog = the player with the longer FanDuel match-winner price at entry. Writes out/research3_part2.md."""
import gzip, json, os, sys
from collections import defaultdict
from common import OUT, fixtures, md_table, american

SPLIT = "2026-11-15"
M = {str(m["marketId"]): m for m in json.load(open(os.path.join(OUT, "oddspapi_markets.json"), encoding="utf-8"))}
ONAME = {str(o["outcomeId"]): o["outcomeName"] for m in M.values() for o in m["outcomes"]}


def fam(m):
    k = (m["period"], m["marketType"])
    return {("result", "spreads-games"): "Game handicap (match)",
            ("result", "totals-games"): "Total games (match)",
            ("result", "totals"): "Total sets O/U 2.5",
            ("result", "spreads"): "Set handicap 1.5",
            ("result", "winaset-team1"): "Player wins a set",
            ("result", "winaset-team2"): "Player wins a set",
            ("result", "bothwinset"): "Both win a set (= over 2.5 sets)",
            ("p1", "moneyline"): "First set winner",
            ("result", "moneyline"): "Match winner"}.get(k)


# which outcome is the side of interest: returns list of (label, function(outcome_names, market, dog) -> outcome id)
def sides(family, m, dog):
    o = {x["outcomeName"]: str(x["outcomeId"]) for x in m["outcomes"]}
    p = "1" if dog == 0 else "2"; q = "2" if dog == 0 else "1"
    if family in ("Game handicap (match)", "Set handicap 1.5", "First set winner", "Match winner"):
        return [("dog side", o.get(p)), ("favourite side", o.get(q))]
    if family in ("Total games (match)", "Total sets O/U 2.5"):
        return [("over", o.get("Over")), ("under", o.get("Under"))]
    if family == "Both win a set (= over 2.5 sets)":
        return [("yes (3 sets)", o.get("Yes")), ("no (2 sets)", o.get("No"))]
    if family == "Player wins a set":
        team = 1 if m["marketType"].endswith("team1") else 2
        if (team == 1) != (dog == 0):
            return []  # only the dog's market
        return [("dog wins a set: yes", o.get("Yes")), ("dog wins a set: no", o.get("No"))]
    return []


def pre_price(oc, t):
    if not oc:
        return None
    pts = [p for (u, p, a) in oc["pre"] if a and p > 1 and u <= t]
    if pts:
        return pts[-1]
    live = [p for (u, p, a) in oc["pre"] if a and p > 1]
    return live[0] if live else None


def close_price(oc):
    if not oc:
        return None
    pts = [p for (u, p, a) in oc["pre"] if a and p > 1]
    return pts[-1] if pts else None


def winner(mk):
    lasts = {k: v["last"][1] for k, v in mk.items()}
    w = [k for k, v in lasts.items() if 0 < v <= 1.05]
    if len(w) == 1 and all(v >= 5 for k, v in lasts.items() if k != w[0]):
        return w[0]
    return None


def main():
    FX = fixtures()
    recs = []
    with gzip.open(os.path.join(OUT, "hist3.jsonl.gz"), "rt", encoding="utf-8") as f:
        try:
            for line in f:
                try:
                    recs.append(json.loads(line))
                except Exception:
                    pass
        except (EOFError, OSError):
            pass
    obs = defaultdict(list)  # (family, book) -> list of bets
    marg = defaultdict(list)  # (family, book) -> (entry margin, close margin, longshot)
    bad = [0]
    inferred = [0]
    dogwin = defaultdict(list)  # (longshot, period) -> dog won match, all matches with a known winner
    from hist2_analyses import winner_of
    for r in recs:
        fx = FX.get(r["id"])
        books = r.get("books") or {}
        fd = books.get("fanduel") or {}
        if not fx or "121" not in fd:
            continue
        t0 = r["t0"]; te = t0 - 12 * 3600
        a, b = pre_price(fd["121"].get("121"), te), pre_price(fd["121"].get("122"), te)
        if not a or not b:
            continue
        dog = 0 if a > b else 1
        dog_amer = american(max(a, b))
        per = "test" if fx["startTime"] >= SPLIT else "train"
        # match facts from any book's settled market: match winner, first-set winner, whether each player won a set
        F = {}
        for book, mk in books.items():
            for mid, oc in mk.items():
                m = M.get(mid)
                if not m or not fam(m):
                    continue
                w = winner(oc)
                if w is None:
                    continue
                wn = ONAME.get(w); fm = fam(m)
                if fm == "Match winner":
                    F.setdefault("ml", 0 if wn == "1" else 1)
                elif fm == "First set winner":
                    F.setdefault("fs", 0 if wn == "1" else 1)
                elif fm == "Player wins a set":
                    F.setdefault("set" + m["marketType"][-1], wn == "Yes")
                elif fm == "Both win a set (= over 2.5 sets)":
                    F.setdefault("three", wn == "Yes")
                elif fm == "Total sets O/U 2.5" and m.get("handicap") == 2.5:
                    F.setdefault("three", wn == "Over")
                elif fm == "Total games (match)" and m.get("handicap") is not None:
                    L = m["handicap"]  # Over won -> total > L; Under won -> total < L
                    if wn == "Over":
                        F["tg_lo"] = max(F.get("tg_lo", -1), L)
                    else:
                        F["tg_hi"] = min(F.get("tg_hi", 999), L)
                elif fm == "Game handicap (match)" and m.get("handicap") is not None:
                    L = m["handicap"]  # player 1 at L: "1" won -> margin1 > -L; "2" won -> margin1 < -L
                    if wn == "1":
                        F["gm_lo"] = max(F.get("gm_lo", -999), -L)
                    else:
                        F["gm_hi"] = min(F.get("gm_hi", 999), -L)
        if "ml" not in F:  # FanDuel/Pinnacle often never settle in-play when the dog wins: use the next round
            wn = winner_of(r["id"], FX, {})
            if wn is not None:
                F["ml"] = wn; inferred[0] += 1
        if "ml" in F:
            F.setdefault("set" + ("1" if F["ml"] == 0 else "2"), True)  # the match winner won a set
            dogwin[(dog_amer >= 500, per)].append(F["ml"] == dog)
        if "three" not in F and "set1" in F and "set2" in F:
            F["three"] = F["set1"] and F["set2"]
        if "ml" in F and "three" in F:
            F.setdefault("set" + ("2" if F["ml"] == 0 else "1"), F["three"])

        def derived(fm, m, oid):  # did outcome oid win, from match facts (None if unknown)
            on = ONAME.get(oid); h = m.get("handicap")
            if fm == "Match winner" and "ml" in F:
                return (on == "1") == (F["ml"] == 0)
            if fm == "First set winner" and "fs" in F:
                return (on == "1") == (F["fs"] == 0)
            if fm in ("Total sets O/U 2.5", "Both win a set (= over 2.5 sets)") and "three" in F and h in (2.5, 0, None):
                return F["three"] == (on in ("Over", "Yes"))
            if fm == "Set handicap 1.5" and h is not None and abs(h) == 1.5 and "ml" in F:
                pl = 0 if on == "1" else 1
                line = h if pl == 0 else -h
                if F["ml"] == pl:  # match winner: +1.5 wins; -1.5 wins only 2-0
                    return True if line > 0 else (None if "three" not in F else not F["three"])
                # match loser: -1.5 loses; +1.5 wins only if it took a set
                return False if line < 0 else (None if "three" not in F else F["three"])
            if fm in ("Total games (match)", "Game handicap (match)") and h is not None and h % 1 == 0.5:
                import math
                lo_k, hi_k = ("tg_lo", "tg_hi") if fm.startswith("Total") else ("gm_lo", "gm_hi")
                lo = math.floor(F[lo_k]) + 1 if lo_k in F else None  # integer value >= lo
                hi = math.ceil(F[hi_k]) - 1 if hi_k in F else None  # integer value <= hi
                thr = h if fm.startswith("Total") else -h  # Over / "1" wins iff value > thr
                first = (on == "Over") if fm.startswith("Total") else (on == "1")
                if lo is not None and lo > thr:
                    return first
                if hi is not None and hi < thr:
                    return not first
                return None
            if fm == "Player wins a set":
                k = "set" + m["marketType"][-1]
                if k in F:
                    return F[k] == (on == "Yes")
            return None

        for book, mk in books.items():
            cands = defaultdict(list)
            for mid, oc in mk.items():
                m = M.get(mid)
                if not m or len(m["outcomes"]) != 2:
                    continue
                fm = fam(m)
                if not fm:
                    continue
                ids = [str(x["outcomeId"]) for x in m["outcomes"]]
                pe = [pre_price(oc.get(i), te) for i in ids]
                if None in pe:
                    continue
                nv0 = (1 / pe[0]) / (1 / pe[0] + 1 / pe[1])
                pcc = [close_price(oc.get(i)) for i in ids]
                if None not in pcc and abs(nv0 - (1 / pcc[0]) / (1 / pcc[0] + 1 / pcc[1])) > 0.35:
                    bad[0] += 1  # entry price looks like a swapped/erroneous opener
                    continue
                cands[fm].append((abs(nv0 - 0.5), mid, m, ids, pe, oc))
            for fm, cs in cands.items():
                if fm == "Player wins a set":
                    cs = [c for c in cs if sides(fm, c[2], dog)]
                    if not cs:
                        continue
                _, mid, m, ids, pe, oc = min(cs, key=lambda c: c[0])
                pc = [close_price(oc.get(i)) for i in ids]
                marg[(fm, book)].append((sum(1 / x for x in pe) - 1,
                                         (sum(1 / x for x in pc) - 1) if None not in pc else None, dog_amer >= 500))
                w = winner(oc)
                for label, oid in sides(fm, m, dog):
                    if not oid:
                        continue
                    d = derived(fm, m, oid)
                    hit = d if d is not None else ((w == oid) if w is not None else None)
                    if hit is None:
                        continue
                    k = ids.index(oid)
                    nv = (1 / pe[k]) / (1 / pe[0] + 1 / pe[1])
                    obs[(fm, book)].append({"side": label, "per": per, "ls": dog_amer >= 500, "nv": nv, "pe": pe[k],
                                            "pc": pc[k], "hit": hit, "mid": r["id"], "dw": (F["ml"] == dog) if "ml" in F else None,
                                            "line": (m.get("handicap") if ONAME.get(oid) != "2" else -m["handicap"]) if m.get("handicap") is not None else None})
    fams = ["Match winner", "First set winner", "Game handicap (match)", "Total games (match)", "Set handicap 1.5",
            "Player wins a set", "Both win a set (= over 2.5 sets)", "Total sets O/U 2.5"]
    t_m = []
    for fm in fams:
        for book in ("fanduel", "pinnacle"):
            for ls in (False, True):
                g = [x for x in marg.get((fm, book), []) if (x[2] or not ls)]
                if len(g) < 30:
                    continue
                gc = [x for x in g if x[1] is not None]
                t_m.append([fm, book, "dog +500 matches" if ls else "all matches", len(g),
                            f"{100 * sum(x[0] for x in g) / len(g):.1f}%",
                            f"{100 * sum(x[1] for x in gc) / len(gc):.1f}%" if gc else "",
                            len(obs.get((fm, book), [])) // 2 if not ls else ""])
    t_r = []
    for fm in fams:
        for book in ("fanduel", "pinnacle"):
            xs = obs.get((fm, book), [])
            for side in sorted({x["side"] for x in xs}):
                for ls in (False, True):
                    for per in ("train", "test"):
                        g = [x for x in xs if x["side"] == side and x["per"] == per and (x["ls"] or not ls)]
                        if len(g) < 25:
                            continue
                        n = len(g)
                        gc = [x for x in g if x["pc"]]
                        roi_e = sum((x["pe"] - 1) if x["hit"] else -1 for x in g) / n
                        roi_c = sum((x["pc"] - 1) if x["hit"] else -1 for x in gc) / len(gc) if gc else None
                        dws = [x['dw'] for x in g if x['dw'] is not None]
                        sdw = sum(dws) / max(1, len(dws))
                        pop = [v for (l2, p2), vs in dogwin.items() if p2 == per and (l2 or not ls) for v in vs]
                        pdw = sum(pop) / max(1, len(pop))
                        lines = sorted(x["line"] for x in g if x["line"] is not None)
                        t_r.append([fm, book, side, "dog +500" if ls else "all", per, n,
                                    f"{lines[len(lines) // 2]:g}" if lines and fm in ("Game handicap (match)", "Total games (match)") else "",
                                    f"{100 * sum(x['nv'] for x in g) / n:.1f}%", f"{100 * sum(x['hit'] for x in g) / n:.1f}%",
                                    f"{100 * roi_e:+.0f}%", f"{100 * roi_c:+.0f}%" if roi_c is not None else "",
                                    f"{100 * sdw:.1f}% vs {100 * pdw:.1f}%",
                                    "; ".join(t for t in ("small" if n < 100 else "", "biased sample" if abs(sdw - pdw) > 0.025 else "") if t)])
    md = "\n\n# Part 2: named markets from the free all-markets pull\n\n"
    md += (f"{len(recs)} of 3,225 matches pulled (FanDuel and Pinnacle, free history). Market names and lines come from "
           "OddsPapi's market list (1 request, approved). Each match uses the main line of each market (the line closest "
           "to 50/50 at entry). Entry = 12 h before start or first price if later; close = last pre-match price. "
           "Results: match winner from either book's in-play settlement (winning side ends at or below 1.05), else from which "
           "player appears in the next round (FanDuel and Pinnacle often stop pricing before settling when the dog wins, "
           f"so settlement alone misses about a third of dog wins; {inferred[0]} winners were inferred this way). Set results "
           "(who won a set, 2 or 3 sets, first set) come from any settled set market of either book, plus 'the match "
           "winner won a set'; set handicap and total sets are worked out from those. Game lines are settled only where "
           "other settled game lines in the match bound the result. Anything still unknown is left out, so each row's "
           "dog match-win rate is shown next to the rate over all matches; rows off by more than 2.5 points are marked "
           "'biased sample'. Pushes on whole-number lines are left out. Dog = longer FanDuel match-winner price at entry. Handicap and total "
           "lines are shown for the side in the row (median of the main lines). "
           f"{bad[0]} market prices were dropped because entry and close no-vig differed by more than 35 points "
           "(swapped or erroneous openers).\n\n")
    md += "## Margins (overround) on the main line\n\n"
    md += md_table(["market", "book", "matches", "n", "margin at entry", "margin at close", "settled (all)"], t_m)
    md += "\n## No-vig implied vs actual hit rate, and flat ROI (settled main lines)\n\n"
    md += md_table(["market", "book", "side", "matches", "period", "n", "median line", "no-vig implied", "hit rate",
                    "ROI at entry", "ROI at close", "dog won match: sample vs all", "note"], t_r)
    open(os.path.join(OUT, "research3_part2.md"), "w", encoding="utf-8").write(md)
    print(md)


if __name__ == "__main__":
    main()
