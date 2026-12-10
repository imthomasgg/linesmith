"""Kalshi as a steam signal (paper research, free public data only).
Part A: pre-match. Does one-sided Kalshi dog buying / a Kalshi dog price rise come before FanDuel's dog steams?
Part B: in-play. Do bursts of Kalshi dog buying after the real start predict the dog winning beyond the price?
Inputs: out/kalshi_trades.jsonl (fetch_kalshi.py), out/kalshi_markets.json, out/hist3.jsonl.gz (via leadlag.load),
out/hist2.jsonl (FanDuel in-play ML points). Writes out/kalshi_leadlag.md."""
import json, os, statistics as st
from collections import defaultdict
from common import OUT, md_table, american
import leadlag as L

FEE = 0.07  # Kalshi taker fee per contract = 0.07 * P * (1 - P) (rounded up per order; ignored here)
DAYS = None


def dog_trades(r, dog):
    """Kalshi trades as the dog side: (unix, contracts, dog price, +1 dog buying / -1 fav buying, $ on the dog side)."""
    dm, fm = (r["t1"], r["t2"]) if dog == 0 else (r["t2"], r["t1"])
    out = []
    for u, c, yp, side in dm:
        out.append((u, c, yp, 1 if side == "yes" else -1))
    for u, c, yp, side in fm:
        out.append((u, c, 1 - yp, -1 if side == "yes" else 1))
    out.sort()
    return [(u, c, p, s, c * (p if s > 0 else 1 - p)) for u, c, p, s in out]


def price_at(tr, t, k=5):
    """Median dog price of the last k trades at or before t (smooths single odd prints)."""
    ps = [p for u, c, p, s, d in tr if u <= t][-k:]
    return st.median(ps) if ps else None


def kalshi_roi(p, won):
    cost = p + FEE * p * (1 - p)
    return (1 - cost) / cost if won else -1.0


def fd_roi(dec, won):
    return dec - 1 if won else -1.0


def summarize(bets, label_cols, price_key="p"):
    """bets: dicts with won, roi, imp, day, per. Returns a row."""
    n = len(bets)
    if n == 0:
        return label_cols + [0, "", "", ""]
    roi = sum(b["roi"] for b in bets) / n
    w = sum(b["won"] for b in bets) / n
    imp = sum(b["imp"] for b in bets) / n
    return label_cols + [n, f"{100 * w:.1f}% vs {100 * imp:.1f}%", f"{100 * roi:+.0f}%" + (" (small)" if n < 100 else ""),
                         f"{n / DAYS:.1f}"]


def load_all():
    X = {x["id"]: x for x in L.load()}
    K = {}
    for line in open(os.path.join(OUT, "kalshi_trades.jsonl"), encoding="utf-8"):
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r["id"] in X:
            K[r["id"]] = r
    res = {m["ticker"]: m.get("result") for m in json.load(open(os.path.join(OUT, "kalshi_markets.json"), encoding="utf-8"))}
    fdip = {}
    for line in open(os.path.join(OUT, "hist2.jsonl"), encoding="utf-8"):
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r["id"] in K:
            ml = (r["books"].get("fanduel") or {}).get("ml")
            if ml and len(ml) == 2:
                fdip[r["id"]] = ml
    return X, K, res, fdip


def part_a(X, K):
    md = ["\n## Part A: pre-match. Does Kalshi move before FanDuel?\n"]
    rows = []
    for fid, r in K.items():
        x = X[fid]
        if x["dog_won"] is None:
            continue
        tr = [t for t in dog_trades(r, x["dog"]) if t[0] < x["t0"]]
        fdp = [(u, 1 / p) for u, p in x["fd"]]
        fb = 1 / x["fd_e"]
        rows.append(dict(x=x, tr=tr, fdp=fdp, fb=fb, steam=100 * (1 / x["fd_c"] - fb),
                         t_fd=L.first_cross(fdp, x["te"], x["t0"], fb, 2)))
    # volume before the start, by window
    t = []
    for a, b in ((24, 12), (12, 6), (6, 2), (2, 0)):
        c = [sum(tt[1] for tt in r["tr"] if r["x"]["t0"] - a * 3600 <= tt[0] < r["x"]["t0"] - b * 3600) for r in rows]
        d = [sum(tt[4] for tt in r["tr"] if r["x"]["t0"] - a * 3600 <= tt[0] < r["x"]["t0"] - b * 3600) for r in rows]
        t.append([f"{a}h - {b}h before", f"{100 * sum(v > 0 for v in c) / len(c):.0f}%", f"{st.median(c):,.0f}",
                  f"${st.median(d):,.0f}", f"${sorted(d)[int(.75 * len(d))]:,.0f}"])
    md.append(f"{len(rows)} matched matches with a known winner (Challenger, ITF men, ITF women). Start = OddsPapi's real "
              "start time. Contracts pay $1; '$' is the money paid for the contracts.\n")
    md.append(md_table(["window", "matches with any trade", "median contracts", "median $", "75th pct $"], t))
    tot = [sum(tt[4] for tt in r["tr"]) for r in rows]
    md.append(f"\nMedian money traded in the 24 h before the start: ${st.median(tot):,.0f} per match "
              f"(75th pct ${sorted(tot)[int(.75 * len(tot))]:,.0f}).\n")

    # lead-lag on FanDuel steams
    def k_price_cross(r, cents):
        x, tr = r["x"], r["tr"]
        base = price_at(tr, x["te"])
        after = [tt for tt in tr if tt[0] > x["te"]]
        if base is None:
            if len(after) < 5:
                return None
            base = st.median([tt[2] for tt in after[:5]])
            after = after[5:]
        for i, tt in enumerate(after):
            p = st.median([q[2] for q in after[max(0, i - 4): i + 1]])
            if p >= base + cents / 100:
                return tt[0]
        return None

    def k_flow_cross(r, usd, win=3600):
        x, tr = r["x"], r["tr"]
        q = [tt for tt in tr if tt[0] > x["te"]]
        j, net, gross = 0, 0.0, 0.0
        for tt in q:
            net += tt[4] * tt[3]; gross += tt[4]
            while q[j][0] <= tt[0] - win:
                net -= q[j][4] * q[j][3]; gross -= q[j][4]; j += 1
            if net >= usd and net >= 0.5 * gross:
                return tt[0]
        return None

    trig = [("Kalshi dog price +3c", lambda r: k_price_cross(r, 3)),
            ("Kalshi dog price +5c", lambda r: k_price_cross(r, 5)),
            ("net dog buying $500 in 1 h", lambda r: k_flow_cross(r, 500)),
            ("net dog buying $2,000 in 1 h", lambda r: k_flow_cross(r, 2000))]
    for r in rows:
        r["trig"] = {name: f(r) for name, f in trig}
    st_rows = [r for r in rows if r["steam"] >= 2]
    t = []
    for name, _ in trig:
        lead, first, never = [], 0, 0
        for r in st_rows:
            tk = r["trig"][name]
            if tk is None:
                never += 1; continue
            if r["t_fd"] is None or tk < r["t_fd"]:
                first += 1
            if r["t_fd"]:
                lead.append((r["t_fd"] - tk) / 60)
        lead.sort()
        q = lambda p: f"{lead[int(p * (len(lead) - 1))]:+.0f}" if lead else ""
        fired = [r for r in rows if r["trig"][name]]
        fa = sum(1 for r in fired if r["steam"] < 2)
        t.append([name, len(st_rows), f"{first} ({100 * first / len(st_rows):.0f}%)", never, f"{q(.5)} min",
                  f"{q(.25)} / {q(.75)}", f"{100 * sum(v >= 30 for v in lead) / max(1, len(lead)):.0f}%",
                  f"{fa} of {len(fired)} ({100 * fa / max(1, len(fired)):.0f}%)"])
    md.append(f"\n### Who moves first on FanDuel steams\n\nA FanDuel steam = FanDuel dog 2+ points shorter at the close than "
              f"12 h before the start ({len(st_rows)} of {len(rows)} matches). Kalshi price = median of the last 5 trades. "
              "Net dog buying = money from takers buying the dog minus money buying the favourite, in the last hour, and at "
              "least half of all money traded in that hour. Lead = FanDuel's 2-point move time minus the Kalshi trigger "
              "time (positive = Kalshi first). False alarm = trigger fired but FanDuel never steamed 2+ points.\n")
    md.append(md_table(["Kalshi trigger", "FanDuel steams", "Kalshi first", "Kalshi never triggered", "median lead",
                        "25th / 75th pct", "lead of 30+ min", "false alarms (all matches it fired on)"], t))

    # simulated alert: bet FanDuel dog when the trigger fires and FanDuel is still within 1 point of entry
    t = []
    for name, _ in trig:
        for scope in ("all", "+500"):
            for per in ("before", "after", "all"):
                bets = []
                for r in rows:
                    x = r["x"]
                    if per != "all" and x["per"] != per:
                        continue
                    if scope == "+500" and american(x["fd_e"]) < 500:
                        continue
                    tk = r["trig"][name]
                    if not tk or tk > x["t0"] - 300:
                        continue
                    fd_now = L.at(x["fd"], tk)
                    if fd_now and 1 / fd_now < r["fb"] + 0.01:
                        bets.append(dict(won=x["dog_won"], roi=fd_roi(fd_now, x["dog_won"]), imp=1 / fd_now))
                t.append(summarize(bets, [name, scope, per]))
    md.append("\n### Simulated pre-match alert: bet the FanDuel dog when Kalshi triggers and FanDuel has not moved\n\n"
              "Bet 1 unit at FanDuel's price at the trigger time, only if FanDuel's dog is still within 1 point of its "
              "12 h-before price and the trigger is at least 5 minutes before the start. Alerts per day = alerts / "
              f"{DAYS} calendar days.\n")
    md.append(md_table(["trigger", "dogs", "period", "alerts (n)", "dog win % vs FanDuel implied", "ROI", "alerts per day"], t))
    return "\n".join(md)


def part_b(X, K, res, fdip):
    md = ["\n## Part B: in-play. Does a burst of Kalshi dog buying after the start predict the dog?\n"]
    data = []
    for fid, r in K.items():
        x = X[fid]
        dm = r["m1"] if x["dog"] == 0 else r["m2"]
        won = {"yes": True, "no": False}.get(res.get(dm))
        if won is None:
            won = x["dog_won"]
        if won is None:
            continue
        tr = dog_trades(r, x["dog"])
        pre = price_at([t for t in tr if t[0] < x["t0"]], x["t0"])
        ip = [t for t in tr if t[0] >= x["t0"] + 120]
        fd = None
        if fid in fdip:
            s = [(u, p) for u, p, a in fdip[fid][x["dog"]] if a and p > 1]
            fd = s
        data.append(dict(x=x, won=won, pre=pre, ip=ip, fd=fd))
    vol = [sum(t[4] for t in d["ip"]) for d in data]
    md.append(f"{len(data)} matched matches with a known winner. In-play = trades from 2 minutes after OddsPapi's real "
              f"start to 8 h after. Median in-play money ${st.median(vol):,.0f} per match (75th pct "
              f"${sorted(vol)[int(.75 * len(vol))]:,.0f}).\n\n"
              "No score data: the test can't say whether the dog was a set or a break down. As a proxy, rows are split by "
              "the dog's Kalshi price at the signal versus its pre-match Kalshi price (lower = the dog was losing).\n\n"
              "Signal (one per match, the first time it happens): in a rolling 10-minute window, net dog buying of at least "
              "$X and at least 70% of all money in the window on the dog. No look-ahead: only trades up to the signal "
              "time are used. Bet prices:\n"
              "- Kalshi: the price of the first dog-buying trade at least 30 seconds after the signal (a realistic fill), "
              "plus Kalshi's taker fee (7% x P x (1-P) per contract).\n"
              "- FanDuel: FanDuel's in-play dog price at the signal from the free OddsPapi history (the last point at or "
              "before the signal, only if under 2 minutes old). FanDuel in-play history exists for most matches, but "
              "points are a few seconds to minutes apart and FanDuel suspends often, so a real bet might not get this price.\n")

    def signals(d, usd, win=600):
        ip = d["ip"]
        j, net, gross = 0, 0.0, 0.0
        for i, t in enumerate(ip):
            net += t[4] * t[3]; gross += t[4]
            while ip[j][0] <= t[0] - win:
                net -= ip[j][4] * ip[j][3]; gross -= ip[j][4]; j += 1
            if net >= usd and net >= 0.7 * gross:
                return t[0], ip[j][2]
        return None

    t, tf = [], []
    for usd in (500, 2000, 5000):
        sig = []
        for d in data:
            s = signals(d, usd)
            if not s:
                continue
            ts_, p_before = s
            nxt = [z for z in d["ip"] if z[0] >= ts_ + 30 and z[3] > 0]
            if not nxt:
                continue
            p = nxt[0][2]
            if not (0.03 <= p <= 0.92):
                continue
            fdp = None
            if d["fd"]:
                q = [(u, pp) for u, pp in d["fd"] if u <= ts_]
                if q and ts_ - q[-1][0] <= 120:
                    fdp = q[-1][1]
            behind = d["pre"] is not None and p < d["pre"] - 0.05
            sig.append(dict(won=d["won"], p=p, pb=p_before, fdp=fdp, per=d["x"]["per"], behind=behind,
                            pre_dog=d["pre"] is not None and d["pre"] < 0.5))
        for per in ("before", "after", "all"):
            for grp, f in (("all signals", lambda s: True), ("dog priced below its pre-match level", lambda s: s["behind"]),
                           ("dog at or above its pre-match level", lambda s: not s["behind"])):
                b = [dict(won=s["won"], roi=kalshi_roi(s["p"], s["won"]), imp=s["p"]) for s in sig
                     if (per == "all" or s["per"] == per) and f(s)]
                t.append(summarize(b, [f"${usd:,}", per, grp]))
                bf = [dict(won=s["won"], roi=fd_roi(s["fdp"], s["won"]), imp=1 / s["fdp"]) for s in sig
                      if s["fdp"] and (per == "all" or s["per"] == per) and f(s)]
                tf.append(summarize(bf, [f"${usd:,}", per, grp]))
        mv = [s["p"] - s["pb"] for s in sig]
        if mv:
            md.append(f"- ${usd:,} signal: Kalshi dog price rose a median {100 * st.median(mv):+.0f} cents from the start "
                      "of the burst window to the fill, i.e. part of the move is already in the price.")
    md.append("\n### Bet at the Kalshi price (incl. fee)\n")
    md.append(md_table(["net dog buying in 10 min", "period", "group", "signals (n)", "dog win % vs Kalshi implied", "ROI",
                        "signals per day"], t))
    md.append("\n### Same signals, bet at FanDuel's in-play price (where a fresh FanDuel point exists)\n")
    md.append(md_table(["net dog buying in 10 min", "period", "group", "signals (n)", "dog win % vs FanDuel implied", "ROI",
                        "signals per day"], tf))
    # baseline: Kalshi in-play calibration for dogs with no signal requirement
    b = []
    for d in data:
        q = [z for z in d["ip"] if z[0] >= d["x"]["t0"] + 1800 and z[3] > 0]
        if q and 0.03 <= q[0][2] <= 0.92:
            b.append(dict(won=d["won"], roi=kalshi_roi(q[0][2], d["won"]), imp=q[0][2]))
    md.append("\nBaseline (no signal): buy the pre-match dog on Kalshi at the first dog-buying trade 30+ minutes after the "
              "start, every match:\n")
    md.append(md_table(["baseline", "period", "group", "n", "dog win % vs Kalshi implied", "ROI", "per day"],
                       [summarize(b, ["every match", "all", "all"])]))
    return "\n".join(md)


def main():
    global DAYS
    X, K, res, fdip = load_all()
    days = {X[i]["day"] for i in K}
    DAYS = max(1, len(days))
    md = ["# Kalshi as a steam signal (Challenger, ITF men, ITF women)\n",
          f"Paper research on free public data: Kalshi's public trade history (no account, no key) matched to the "
          f"OddsPapi free history. {len(K)} matched matches over {DAYS} days ({min(days)} to {max(days)}). Dog = longer "
          "FanDuel price 12 h before the start. Several thresholds and splits are tested, so any single good-looking "
          "cell is likely to be noise; look for results that hold before and after Nov 15.\n"]
    md.append(part_a(X, K))
    md.append(part_b(X, K, res, fdip))
    s = "\n".join(md)
    open(os.path.join(OUT, "kalshi_leadlag.md"), "w", encoding="utf-8").write(s)
    print(s)


if __name__ == "__main__":
    main()
