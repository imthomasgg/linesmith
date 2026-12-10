"""Lead-lag: does Pinnacle (or Betfair) shorten a dog before FanDuel does? Free data only.
Pinnacle/FanDuel series: out/hist3.jsonl.gz. Betfair: out/betfair_hist.jsonl (fetch_betfair.py, free history).
Entry = 12 h before start (or first FanDuel price if later). Writes out/leadlag.md."""
import gzip, json, os, statistics as st, sys
from collections import defaultdict, Counter
from common import OUT, fixtures, md_table, american
from hist2_analyses import winner_of
from hist3_markets import winner

SPLIT = "2026-11-15"


def series(oc):
    return [(u, p) for (u, p, a) in (oc or {}).get("pre", []) if a and p > 1]


def at(ser, t):
    v = None
    for u, p in ser:
        if u <= t:
            v = p
        else:
            break
    return v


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
            fd, pn = (B.get("fanduel") or {}).get("121"), (B.get("pinnacle") or {}).get("121")
            if not fx or not fd:
                continue
            t0 = r["t0"]
            f1, f2 = series(fd.get("121")), series(fd.get("122"))
            if not f1 or not f2:
                continue
            te = max(t0 - 12 * 3600, min(f1[0][0], f2[0][0]))
            a, b = at(f1, te) or f1[0][1], at(f2, te) or f2[0][1]
            dog = 0 if a > b else 1
            fdd = f1 if dog == 0 else f2
            x = {"id": r["id"], "t0": t0, "te": te, "dog": dog, "tier": fx.get("categoryName"),
                 "per": "after" if fx["startTime"] >= SPLIT else "before", "day": fx["startTime"][:10],
                 "fd": fdd, "fd_e": at(fdd, te) or fdd[0][1], "fd_c": fdd[-1][1]}
            if pn:
                p1, p2 = series(pn.get("121")), series(pn.get("122"))
                if p1 and p2:
                    x["pn"] = (p1, p2)
            # winner: either book's settled price, else next round
            w = None
            for bk in (fd, pn):
                if bk:
                    ww = winner(bk)
                    if ww:
                        w = 0 if ww == "121" else 1; break
            if w is None:
                w = winner_of(r["id"], FX, {})
            x["dog_won"] = None if w is None else (w == dog)
            out.append(x)
    return out


def nv_series(p1, p2, dog):
    """Pinnacle no-vig dog probability as a step series over the union of timestamps."""
    ts = sorted({u for u, _ in p1} | {u for u, _ in p2})
    out = []
    for u in ts:
        a, b = at(p1, u), at(p2, u)
        if a and b:
            d, o = (a, b) if dog == 0 else (b, a)
            out.append((u, (1 / d) / (1 / d + 1 / o)))
    return out


def first_cross(ser, t_from, t_to, base, pts):
    for u, v in ser:
        if t_from < u <= t_to and v >= base + pts / 100:
            return u
    return None


def analyse(X, sharp_key, label):
    """sharp_key(x) -> list of (unix, dog prob) for the sharp book; returns markdown."""
    md = []
    rows = []
    for x in X:
        s = sharp_key(x)
        if not s or x["dog_won"] is None:
            continue
        sb = at(s, x["te"]) or s[0][1]
        fdp = [(u, 1 / p) for u, p in x["fd"]]
        fb = 1 / x["fd_e"]
        steam = 100 * (1 / x["fd_c"] - fb)
        t_fd = first_cross(fdp, x["te"], x["t0"], fb, 2)
        rows.append(dict(x=x, s=s, sb=sb, fdp=fdp, fb=fb, steam=steam, t_fd=t_fd))
    st_rows = [r for r in rows if r["steam"] >= 2]
    md.append(f"\n## {label}\n\n{len(rows)} matches with both series and a known winner; {len(st_rows)} FanDuel steams "
              "(dog 2+ points shorter at close than at entry).\n")
    # 1. who moved first, for FanDuel steams
    t = []
    for thr in (2, 3):
        lead, first, none_ = [], 0, 0
        for r in st_rows:
            t_s = first_cross(r["s"], r["x"]["te"], r["x"]["t0"], r["sb"], thr)
            if t_s is None:
                none_ += 1; continue
            if r["t_fd"] is None or t_s < r["t_fd"]:
                first += 1
            if r["t_fd"]:
                lead.append((r["t_fd"] - t_s) / 60)
        lead.sort()
        q = lambda p: f"{lead[int(p * (len(lead) - 1))]:+.0f}" if lead else ""
        t.append([f"{thr} pts", len(st_rows), f"{first} ({100 * first / max(1, len(st_rows)):.0f}%)", none_,
                  f"{q(0.5)} min", f"{q(0.25)} / {q(0.75)}",
                  f"{100 * sum(1 for v in lead if v >= 30) / max(1, len(lead)):.0f}%"])
    md.append(md_table([f"{label} move threshold", "FanDuel steams", f"{label} moved first", f"{label} never moved",
                        "median lead (FanDuel time - sharp time)", "25th / 75th pct", "lead of 30+ min"], t))
    # 2. simulated alert: sharp shortened by thr from its entry level while FanDuel is still within 1 point of entry
    t = []
    for thr in (2, 3, 5):
        for scope in ("all", "+500"):
            for per in ("before", "after", "all"):
                bets, alerts_fd_followed = [], 0
                for r in rows:
                    x = r["x"]
                    if per != "all" and x["per"] != per:
                        continue
                    if scope == "+500" and american(x["fd_e"]) < 500:
                        continue
                    for u, v in r["s"]:
                        if not (x["te"] < u < x["t0"] - 300 and v >= r["sb"] + thr / 100):
                            continue
                        fd_now = at(x["fd"], u)
                        if fd_now and 1 / fd_now < r["fb"] + 0.01:
                            bets.append((fd_now, x["dog_won"], r["steam"] >= 2, x["day"]))
                        break
                if len(bets) < 10:
                    t.append([f"{thr} pts", scope, per, len(bets), "", "", "", ""]); continue
                n = len(bets)
                roi = sum((p - 1) if w else -1 for p, w, _, _ in bets) / n
                imp = sum(1 / p for p, *_ in bets) / n
                days = len({d for *_, d in bets})
                t.append([f"{thr} pts", scope, per, n, f"{100 * sum(w for _, w, _, _ in bets) / n:.1f}% vs {100 * imp:.1f}%",
                          f"{100 * roi:+.0f}%", f"{100 * sum(s for _, _, s, _ in bets) / n:.0f}%",
                          f"{n / max(1, days):.1f}" + (" (small)" if n < 100 else "")])
    md.append("\n### Simulated alert: bet the FanDuel dog when the sharp book has shortened it and FanDuel has not\n\n"
              "Trigger: sharp dog probability up by the threshold from its entry level, FanDuel dog still within 1 point "
              "of its entry price, at least 5 minutes before the start. Bet 1 unit at the FanDuel price at that moment. "
              "'FanDuel followed' = FanDuel dog steamed 2+ points by the close (so the alert was not a false alarm).\n")
    md.append(md_table(["threshold", "dogs", "period", "alerts (n)", "dog win % vs implied", "ROI", "FanDuel followed",
                        "alerts per day (days with any)"], t))
    return "\n".join(md)


def main():
    X = load()
    md = ["# Lead-lag: does the sharp book move before FanDuel?\n",
          f"{len(X)} matches from the free all-markets pull (Oct 9 - Dec 6). Dog = longer FanDuel price 12 h before "
          "start. Probabilities: FanDuel raw implied, Pinnacle no-vig, Betfair best back implied. Winners from settled "
          "prices, else next round. Paper only; no paid requests.\n"]
    md.append(analyse(X, lambda x: nv_series(*x["pn"], x["dog"]) if "pn" in x else None, "Pinnacle"))
    bf = {}
    p = os.path.join(OUT, "betfair_hist.jsonl")
    if os.path.exists(p):
        for line in open(p, encoding="utf-8"):
            try:
                r = json.loads(line); bf[r["id"]] = r
            except Exception:
                pass
    if bf:
        def bfs(x):
            r = bf.get(x["id"])
            if not r or not r.get("s1") or not r.get("s2"):
                return None
            s1 = [(u, p) for u, p in r["s1"] if p > 1]; s2 = [(u, p) for u, p in r["s2"] if p > 1]
            return nv_series(s1, s2, x["dog"]) if s1 and s2 else None
        sub = [x for x in X if x["id"] in bf]
        md.append(analyse(sub, bfs, "Betfair"))
        md.append(analyse([x for x in sub if "pn" in x], lambda x: nv_series(*x["pn"], x["dog"]),
                          "Pinnacle on the same Betfair matches"))
        # does Betfair lead Pinnacle?
        t = []
        for thr in (2, 3):
            lead = []
            for x in sub:
                if "pn" not in x or not bfs(x):
                    continue
                b, pnn = bfs(x), nv_series(*x["pn"], x["dog"])
                tb = first_cross(b, x["te"], x["t0"], at(b, x["te"]) or b[0][1], thr)
                tp = first_cross(pnn, x["te"], x["t0"], at(pnn, x["te"]) or pnn[0][1], thr)
                if tb and tp:
                    lead.append((tp - tb) / 60)
            lead.sort()
            if lead:
                t.append([f"{thr} pts", len(lead), f"{100 * sum(v > 0 for v in lead) / len(lead):.0f}%",
                          f"{lead[len(lead) // 2]:+.0f} min"])
        md.append("\n### Betfair vs Pinnacle: which moves first (both moved)\n\n" +
                  md_table(["threshold", "matches", "Betfair first", "median (Pinnacle time - Betfair time)"], t))
    s = "\n".join(md)
    open(os.path.join(OUT, "leadlag.md"), "w", encoding="utf-8").write(s)
    print(s)


if __name__ == "__main__":
    main()
