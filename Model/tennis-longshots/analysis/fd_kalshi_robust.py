"""Robustness of the fixed "buy the Kalshi dog after FanDuel moves" triggers. Research only, free data.
A = FanDuel no-vig dog +2 pts vs 60 min earlier, first Kalshi dog buy 15+ min later, hold.
B = +3 pts, 1+ min later, hold. Window 12 h before the real start to 10 min before; first trigger per match.
Writes out/fd_kalshi_robustness.md."""
import bisect, json, os, random, statistics as st
from collections import defaultdict
from datetime import datetime, timezone
from common import OUT, md_table, american
import kalshi_leadlag as K

TRIG = [("A: +2 pts, buy 15 min later", .02, 900), ("B: +3 pts, buy 1 min later", .03, 60)]
FILLS = [("next dog-buy trade (as tested)", 0, 0), ("next trade +1 cent", .01, 0), ("next trade +2 cents", .02, 0),
         ("worse of next and 5th dog-buy trade after", 0, 5)]


def at(ser, t):
    i = bisect.bisect_right([u for u, _ in ser], t) - 1
    return ser[i][1] if i >= 0 else None


def nv_series(d, f):
    out = []
    for u in sorted({u for u, _ in d} | {u for u, _ in f}):
        a, b = at(d, u), at(f, u)
        if a and b:
            out.append((u, (1 / a) / (1 / a + 1 / b)))
    return out


def make(fid, t0, books, t1, t2, r1, cat, dog=None, won=None):
    """Match record. books: {slug: {"121": [[u, p, active]], "122": [...]}} (participant 1 / 2). r1: participant 1's Kalshi result."""
    fd = books.get("fanduel") or {}
    s = [[(u, p) for u, p, a in fd.get(k, []) if a and p > 1 and u < t0] for k in ("121", "122")]
    if len(s[0]) < 2 or len(s[1]) < 2:
        return None
    te = max(t0 - 12 * 3600, min(s[0][0][0], s[1][0][0]))
    a, b = at(s[0], te) or s[0][0][1], at(s[1], te) or s[1][0][1]
    if dog is None:
        dog = 0 if a > b else 1
    if won is None:
        if r1 not in ("yes", "no"):
            return None
        won = (r1 == "yes") == (dog == 0)
    nvs = {}
    for slug, bk in books.items():
        q = [[(u, p) for u, p, act in bk.get(k, []) if act and p > 1 and u < t0] for k in ("121", "122")]
        if len(q[0]) >= 2 and len(q[1]) >= 2:
            nvs[slug] = nv_series(q[dog], q[1 - dog])
    r = {"t1": t1, "t2": t2}
    tr = [z for z in K.dog_trades(r, dog) if z[0] < t0]
    if len(tr) < 3:
        return None
    day = datetime.fromtimestamp(t0, timezone.utc).strftime("%Y-%m-%d")
    return dict(id=fid, t0=t0, te=te, dog=dog, won=won, nv=nvs, tr=tr, tt=[z[0] for z in tr],
                big=american(a if dog == 0 else b) >= 500, cat=cat, day=day,
                per="after" if day >= "2026-11-15" else "before")


def bet(m, book, pts, delay, add=0, nth=0):
    nv = m["nv"].get(book)
    if not nv:
        return None
    for u, v in nv:
        if u <= m["te"] or u > m["t0"] - 600:
            continue
        b = at(nv, u - 3600)
        if b is not None and v - b >= pts - 1e-9:
            buys = [z for z in m["tr"][bisect.bisect_left(m["tt"], u + delay):] if z[3] == 1]
            if not buys or buys[0][0] >= m["t0"]:
                return None
            p = buys[0][2]
            if not (0.03 <= p <= 0.97):
                return None
            if nth:
                later = [z for z in buys[:nth] if z[0] < m["t0"]]
                p = max(p, later[-1][2])
            p = min(0.99, p + add)
            cost = p + K.FEE * p * (1 - p)
            return dict(p=p, pl=(1 - cost) / cost if m["won"] else -1.0, won=m["won"], per=m["per"], day=m["day"],
                        big=m["big"], id=m["id"])
    return None


def roi(B):
    return 100 * sum(b["pl"] for b in B) / len(B) if B else None


def row(label, B):
    if not B:
        return label + [0, "", "", "", ""]
    bb = [b for b in B if b["per"] == "before"]; ba = [b for b in B if b["per"] == "after"]
    f = lambda v: "" if v is None else f"{v:+.0f}%"
    return label + [len(B), f"{100 * sum(b['won'] for b in B) / len(B):.1f}% vs {100 * sum(b['p'] for b in B) / len(B):.1f}%",
                    f"{sum(b['pl'] for b in B):+.1f}", f(roi(B)), f"{f(roi(bb))} (n {len(bb)}) / {f(roi(ba))} (n {len(ba)})"]


def boot(B, n=5000, seed=1):
    rnd = random.Random(seed)
    v = sorted(sum(b["pl"] for b in rnd.choices(B, k=len(B))) / len(B) for _ in range(n))
    return 100 * v[int(.05 * n)], 100 * v[int(.95 * n)], 100 * sum(x <= 0 for x in v) / n


def insample():
    X, KK, res, _ = K.load_all()
    books = {}
    for line in open(os.path.join(OUT, "hist2.jsonl"), encoding="utf-8"):
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r["id"] in KK:
            books[r["id"]] = {slug: {"121": b["ml"][0], "122": b["ml"][1]} for slug, b in r["books"].items()
                              if b.get("ml") and len(b["ml"]) == 2}
    M = []
    for fid, r in KK.items():
        x = X[fid]
        if fid not in books:
            continue
        dm = r["m1"] if x["dog"] == 0 else r["m2"]
        won = {"yes": True, "no": False}.get(res.get(dm), x["dog_won"])
        if won is None:
            continue
        m = make(fid, x["t0"], books[fid], r["t1"], r["t2"], None, x["tier"], dog=x["dog"], won=won)
        if m:
            m["te"] = x["te"]
            M.append(m)
    return M


def oos():
    p = os.path.join(OUT, "oos_data.jsonl")
    M = []
    if not os.path.exists(p):
        return M
    for line in open(p, encoding="utf-8"):
        try:
            r = json.loads(line)
        except Exception:
            continue
        m = make(r["id"], r["t0"], r["books"], r["t1"], r["t2"], r["r1"], r["cat"])
        if m:
            M.append(m)
    return M


def main():
    M = insample()
    days = len({m["day"] for m in M})
    md = ["# Robustness: buy the Kalshi dog after FanDuel moves (fixed triggers)\n",
          "Research only, free data. Triggers fixed in advance (no tuning): **A** = FanDuel no-vig dog probability +2 points "
          "versus 60 minutes earlier, buy at the first Kalshi dog-buy trade 15+ minutes later, hold; **B** = +3 points, "
          "1+ minute later, hold. 1 unit per bet, Kalshi taker fee included. 'P/L' in units.\n"]
    # 1. in-sample with fill stress
    rows, base = [], {}
    for tn, pts, d in TRIG:
        for fn, add, nth in FILLS:
            B = [b for b in (bet(m, "fanduel", pts, d, add, nth) for m in M) if b]
            rows.append(row([tn, fn, "all"], B))
            rows.append(row([tn, fn, "+500"], [b for b in B if b["big"]]))
            if fn.startswith("next dog"):
                base[tn] = B
    md.append(f"## 1. In-sample (Oct 9 - Dec 6, {len(M)} Challenger / ITF matches, {days} days): worse fills\n")
    md.append("Kalshi's pre-match book is thin (median $0 traded at the stale price), so the tested fill may be optimistic. "
              "Here the same bets are re-priced 1-2 cents worse, or at the worse of the next and the 5th dog-buy trade.\n")
    md.append(md_table(["trigger", "fill", "dogs", "bets", "win % vs implied", "P/L", "ROI", "before / after Nov 15"], rows))
    # 2. bootstrap, drop top 3, by week
    t, wk = [], []
    for tn, B in base.items():
        lo, hi, pneg = boot(B)
        top = sorted(B, key=lambda b: -b["pl"])[3:]
        t.append([tn, len(B), f"{roi(B):+.1f}%", f"{lo:+.1f}% to {hi:+.1f}%", f"{pneg:.0f}%", f"{roi(top):+.1f}%",
                  f"{sum(b['pl'] for b in B):+.1f} -> {sum(b['pl'] for b in top):+.1f}"])
        byw = defaultdict(list)
        for b in B:
            byw[datetime.strptime(b["day"], "%Y-%m-%d").strftime("%G-W%V")].append(b)
        for w in sorted(byw):
            wk.append([tn, w, len(byw[w]), f"{sum(b['pl'] for b in byw[w]):+.1f}", f"{roi(byw[w]):+.0f}%"])
        pos = sum(1 for w in byw if sum(b["pl"] for b in byw[w]) > 0)
        t[-1].append(f"{pos} of {len(byw)}")
    md.append("\n## 2. How solid is the in-sample result?\n")
    md.append(md_table(["trigger", "bets", "ROI", "90% bootstrap interval", "share of resamples at or below 0",
                        "ROI without the 3 biggest winners", "P/L -> without top 3", "profitable weeks"], t))
    md.append("\n### By week\n")
    md.append(md_table(["trigger", "week", "bets", "P/L", "ROI"], wk))
    # 3. Pinnacle as the trigger
    rows = []
    for tn, pts, d in TRIG:
        B = [b for b in (bet(m, "pinnacle", pts, d) for m in M) if b]
        rows.append(row([tn.replace("FanDuel", "Pinnacle"), "all"], B))
        rows.append(row([tn, "+500"], [b for b in B if b["big"]]))
    md.append("\n## 3. Pinnacle as the trigger instead of FanDuel (same rules, same Kalshi fills)\n")
    md.append(md_table(["trigger (Pinnacle move)", "dogs", "bets", "win % vs implied", "P/L", "ROI", "before / after Nov 15"], rows))
    # 4. out of sample
    O = oos()
    if O:
        rows = []
        for grp, f in (("Challenger, Oct 2-9 (before the tested window)", lambda m: m["cat"] == "Challenger"),
                       ("ATP tour", lambda m: m["cat"] == "ATP"), ("WTA tour", lambda m: m["cat"] == "WTA")):
            S = [m for m in O if f(m)]
            for tn, pts, d in TRIG:
                for book, fn, add in (("fanduel", "next trade", 0), ("fanduel", "+1 cent", .01), ("fanduel", "+2 cents", .02),
                                      ("pinnacle", "next trade", 0)):
                    B = [b for b in (bet(m, book, pts, d, add) for m in S) if b]
                    top = sorted(B, key=lambda b: -b["pl"])[3:]
                    rows.append(row([grp, tn, ("FanDuel" if book == "fanduel" else "Pinnacle") + ", " + fn, len(S)], B) +
                                [f"{roi(top):+.0f}%" if top else ""])
                    if book == "fanduel" and add == 0:
                        rows[-1].append(f"{sum(b['big'] for b in B)} bets, " + (f"{roi([b for b in B if b['big']]):+.0f}%" if any(b['big'] for b in B) else "–"))
                    else:
                        rows[-1].append("")
        md.append("\n## 4. Out of sample (never used to pick the rules)\n")
        md.append("Kalshi's Challenger / ITF match markets only go back to Oct 3, so the only earlier window is Oct 3-9 "
                  "(Challenger; no ITF matched in the cached fixtures). ATP / WTA tour matches (Oct 3 - Dec 8) are a "
                  "different market, also out of sample. Free history calls only.\n")
        md.append(md_table(["sample", "trigger", "trigger book, fill", "matches", "bets", "win % vs implied", "P/L", "ROI",
                            "before / after Nov 15", "ROI without top 3 winners", "+500 dogs"], rows))
    s = "\n".join(md)
    open(os.path.join(OUT, "fd_kalshi_robustness.md"), "w", encoding="utf-8").write(s)
    print(s)


if __name__ == "__main__":
    main()
