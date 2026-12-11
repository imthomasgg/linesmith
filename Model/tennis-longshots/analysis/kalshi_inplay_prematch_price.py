"""Backtest: in-play Kalshi big-order dog copies, split by the dog's PRE-MATCH price (research only, read-only).

Live-tracker rule replayed on history: first in-play order per event that backs the pre-match dog and meets the rule
(10x the market's median order so far with 20+ earlier orders, and $500+). Copy at the first same-player trade 30+ s
later plus Kalshi's taker fee. In-play = order at or after the start used (earliest of OddsPapi real start, OddsPapi
scheduled start, Kalshi occurrence time) or within 1 h of the market's end. Pre-match price = the backed player's
Kalshi price at the last trade before min(start used, order). Dog = pre-match price under 0.5.

Uses only the caches written by kalshi_bigorders_recheck.py (no downloads):
  python kalshi_inplay_prematch_price.py --analysis /srv/linesmith/Model/tennis-longshots/analysis --work /srv/research/kbo
Prints a markdown report and writes WORK/inplay_prematch_bets.csv."""
import argparse, bisect, csv, json, os, random, statistics as st, sys
from datetime import datetime, timezone

ap = argparse.ArgumentParser()
ap.add_argument("--analysis", default=os.path.dirname(os.path.abspath(__file__)))
ap.add_argument("--work", required=True)
ap.add_argument("--since", default="2026-10-01")
A = ap.parse_args()
sys.argv = [sys.argv[0], "--analysis", A.analysis, "--work", A.work, "--no-fetch", "--since", A.since]
sys.path.insert(0, A.analysis)
import kalshi_bigorders_recheck as R  # noqa: E402  (parses the argv above; main() is not run)

H = 3600
RULES = [("10x median, $500+", lambda usd, med: usd >= 500 and med is not None and usd >= 10 * med),
         ("$1,000+", lambda usd, med: usd >= 1000), ("$5,000+", lambda usd, med: usd >= 5000)]


def roi(p, won, slip=0.0):
    return R.K.kalshi_roi(min(p + slip, 0.99), won)


def load_events():
    MK = R.markets()
    _, _, res_old, _ = R.K.load_all()
    res = {t: m.get("result") for t, m in MK.items()}
    for t, v in res_old.items():
        res.setdefault(t, v)
    FX = R.all_fixtures()
    since = R.ts(A.since + "T00:00:00Z")
    ev = {}
    for m in MK.values():
        ev.setdefault(m["event_ticker"], []).append(m)
    ev = {k: v for k, v in ev.items() if len(v) == 2 and v[0].get("tier") in R.SERIES}
    fx_by = {}
    for fid, f in FX.items():
        if f.get("categoryName") in R.SERIES and f.get("startTime"):
            fx_by.setdefault(f["categoryName"], []).append((R.ts(f["startTime"]), fid, f, [R.toks(n) for n in R.fx_names(f)]))
    for v in fx_by.values():
        v.sort(key=lambda z: z[0])
    starts_by = {k: [z[0] for z in v] for k, v in fx_by.items()}
    trs = {}
    if os.path.exists(R.TR_NEW):
        for line in open(R.TR_NEW, encoding="utf-8"):
            try:
                r = json.loads(line); trs[r["event"]] = (r["t1"], r["t2"])
            except Exception:
                pass
    X, KK, _, _ = R.K.load_all()
    for fid, r in KK.items():
        trs.setdefault(r["event"], ("orig", r))
    out = []
    for k, v in ev.items():
        kocc = R.ts(v[0].get("occurrence_datetime") or v[0].get("close_time"))
        if not kocc or kocc < since or k not in trs or trs[k] is None:
            continue
        tier = v[0]["tier"]
        a, b = R.toks(v[0]["yes_sub_title"]), R.toks(v[1]["yes_sub_title"])
        lst, ss = fx_by.get(tier, []), starts_by.get(tier, [])
        best = None
        for j in range(bisect.bisect_left(ss, kocc - 36 * H), bisect.bisect_right(ss, kocc + 36 * H)):
            u, fid, f, (n1, n2) = lst[j]
            if (n1 & a and n2 & b) or (n1 & b and n2 & a):
                if best is None or abs(u - kocc) < abs(best[0] - kocc):
                    best = (u, fid, f)
        if not best:
            continue
        f = best[2]
        real, sched = R.ts(f.get("trueStartTime")), R.ts(f.get("startTime"))
        snew = min(z for z in (real, sched, kocc) if z)
        t = trs[k]
        if t[0] == "orig":
            r = t[1]
            ta, tb = (r["t1"], r["t2"]) if r["m1"] == v[0]["ticker"] else (r["t2"], r["t1"])
        else:
            ta, tb = t
        r0, r1 = res.get(v[0]["ticker"]), res.get(v[1]["ticker"])
        wa = True if r0 == "yes" else False if r0 == "no" else (False if r1 == "yes" else True if r1 == "no" else None)
        if wa is None or (not ta and not tb):
            continue
        c = [R.ts(MK[x]["close_time"]) for x in (v[0]["ticker"], v[1]["ticker"]) if MK.get(x, {}).get("close_time")]
        last = max((z[0] for tr in (ta, tb) for z in tr), default=None)
        cand = [x for x in c + ([last] if last else []) if x]
        out.append(dict(event=k, tier=tier, start=snew, real=real, end=min(cand) if cand else None, ta=ta, tb=tb, wa=wa))
    return out


def bets_for(E, rule):
    B = []
    for m in E:
        od, flat = R.build_orders(m["ta"], m["tb"])
        ft = [z[0] for z in flat]
        for u, usd, pl, pp, med in od:
            if not rule(usd, med):
                continue
            inplay = u >= m["start"] or (m["end"] and m["end"] - u < H)
            if not inplay or u < m["start"] - 24 * H:
                continue
            j = bisect.bisect_left(ft, min(m["start"], u)) - 1
            if j < 0:
                continue  # no pre-match price known
            pre = flat[j][3] if pl == 0 else 1 - flat[j][3]
            if pre >= 0.5:
                continue
            nx = next((z for z in flat[bisect.bisect_left(ft, u + 30):] if z[1] == pl), None)
            if not nx or not (0.01 <= nx[2] <= 0.99):
                continue
            won = m["wa"] if pl == 0 else not m["wa"]
            B.append(dict(event=m["event"], tier=m["tier"], u=u, usd=usd, med=med, pre=pre, own=pp, p=nx[2], won=won,
                          mins_in=(u - m["start"]) / 60, day=R.day(m["start"])))
            break  # first qualifying dog order per event (as the dashboard's copy bets)
    return B


def boot(bets, n=4000):
    if len(bets) < 5:
        return ""
    r = [roi(b["p"], b["won"]) for b in bets]
    rnd = random.Random(1)
    ms = sorted(sum(rnd.choice(r) for _ in r) / len(r) for _ in range(n))
    return f"{100 * ms[int(.05 * n)]:+.0f}% to {100 * ms[int(.95 * n)]:+.0f}%"


def row(lab, bets):
    n = len(bets)
    if not n:
        return [lab, 0, "", "", "", "", "", ""]
    r = [roi(b["p"], b["won"]) for b in bets]
    w = sum(b["won"] for b in bets)
    best = max(range(n), key=lambda i: r[i])
    rx = r[:best] + r[best + 1:]
    se = st.pstdev(r) / n ** .5 if n > 1 else 0
    return [lab, n, f"{w} ({100 * w / n:.0f}%) vs {100 * sum(b['p'] for b in bets) / n:.0f}%",
            f"{100 * sum(r) / n:+.1f}%", boot(bets), f"{100 * sum(roi(b['p'], b['won'], .01) for b in bets) / n:+.1f}%",
            f"{100 * sum(rx) / len(rx):+.1f}%" if rx else "", f"{sum(r) / n / se:.1f}" if se else ""]


HDR = ["slice", "bets", "won vs implied", "ROI at copy price", "90% range", "ROI +1c slippage", "ROI without best bet", "t"]


def main():
    E = load_events()
    days = sorted({R.day(m["start"]) for m in E})
    md = [f"# In-play big-order dog copies by pre-match price\n",
          f"{len(E)} settled Kalshi Challenger / ITF events with trades, {days[0]} to {days[-1]} ({len(days)} days). "
          "Copy = first in-play dog order per event meeting the rule, at the next same-player trade 30+ s later + fee.\n"]
    allb = {}
    for rn, f in RULES:
        B = bets_for(E, f)
        allb[rn] = B
        hi = [b for b in B if b["pre"] >= 0.30]
        lo = [b for b in B if b["pre"] < 0.30]
        md.append(f"\n## {rn}\n")
        rows = [row("all dogs", B), row("pre-match 0.30+", hi), row("pre-match under 0.30", lo)]
        for a, b in ((0, .1), (.1, .2), (.2, .3), (.3, .4), (.4, .5)):
            rows.append(row(f"pre-match {a:.2f}-{b:.2f}", [x for x in B if a <= x["pre"] < b]))
        if rn.startswith("10x"):
            for a, b in ((0.25, None), (0.35, None)):
                rows.append(row(f"pre-match {a:.2f}+", [x for x in B if x["pre"] >= a]))
            mid = sorted(B, key=lambda x: x["u"])
            h = len(mid) // 2
            for lab, part in (("first half (time)", mid[:h]), ("second half (time)", mid[h:])):
                rows.append(row(f"0.30+, {lab}", [x for x in part if x["pre"] >= .3]))
            for t in R.SERIES:
                rows.append(row(f"0.30+, {t}", [x for x in hi if x["tier"] == t]))
            for lab, g in (("order 15-100x median", lambda x: x["med"] and 15 * x["med"] <= x["usd"] < 100 * x["med"]),
                           ("order 100x+ median", lambda x: x["med"] and x["usd"] >= 100 * x["med"])):
                rows.append(row(f"0.30+, {lab}", [x for x in hi if g(x)]))
            rows.append(row("0.30+, copy price 0.10+", [x for x in hi if x["p"] >= .10]))
            rows.append(row("0.30+, first 30 min in play", [x for x in hi if x["mins_in"] < 30]))
            rows.append(row("0.30+, 30+ min in play", [x for x in hi if x["mins_in"] >= 30]))
            weeks = {}
            for x in hi:
                wk = datetime.strptime(x["day"], "%Y-%m-%d").isocalendar()[1]
                weeks.setdefault(wk, []).append(x)
            for wk in sorted(weeks):
                rows.append(row(f"0.30+, ISO week {wk}", weeks[wk]))
        md.append(R.md_table(HDR, rows))
    with open(os.path.join(A.work, "inplay_prematch_bets.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["rule", "event", "tier", "order_time", "usd", "market_median", "pre_price", "order_price",
                    "copy_price", "won", "mins_in_play"])
        for rn, B in allb.items():
            for b in B:
                w.writerow([rn, b["event"], b["tier"], datetime.fromtimestamp(b["u"], timezone.utc).isoformat(), round(b["usd"]),
                            b["med"], b["pre"], b["own"], b["p"], int(b["won"]), round(b["mins_in"])])
    print("\n".join(md))


if __name__ == "__main__":
    main()
