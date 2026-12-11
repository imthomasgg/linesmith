"""Recheck of the pre-match 'copy a large Kalshi order on the dog' backtest (research only; read-only on live data).

Part 1: the original 59-day backtest (kalshi_bigtrades.py, FanDuel-matched matches only). Was any 'pre-match' copy bet
        really in play? Flags: start used was OddsPapi's scheduled time (no confirmed real start), order after the
        confirmed real start, order within 1 h of the market's end (the live tracker's new in-play rule). Then rerun
        with the corrected definition.
Part 2: all Kalshi Challenger / ITF men / ITF women events matched to an OddsPapi fixture with a confirmed real start
        (trueStartTime), not only the ~25% with FanDuel prices. Dog = Kalshi price of the player just before the order
        (< 0.5), as the live tracker does. Missing trades are downloaded from the public Kalshi API into --work.

Corrected pre-match: start = earliest of OddsPapi real start, OddsPapi scheduled start and Kalshi's occurrence time;
order in [start - 24 h, start) and at least 1 h before the market's end (min of Kalshi close_time and the event's
last trade).

Usage: python kalshi_bigorders_recheck.py --analysis /srv/linesmith/Model/tennis-longshots/analysis --work /srv/research/kbo
Writes WORK/kalshi_bigorders_recheck.md and WORK/bets_*.csv. Never writes into --analysis."""
import argparse, bisect, csv, json, os, re, statistics as st, sys, time, unicodedata, urllib.error, urllib.request
from datetime import datetime, timezone

ap = argparse.ArgumentParser()
ap.add_argument("--analysis", default=os.path.dirname(os.path.abspath(__file__)))
ap.add_argument("--work", required=True)
ap.add_argument("--no-fetch", action="store_true", help="skip all Kalshi downloads (use what is cached)")
ap.add_argument("--max-fetch", type=int, default=10 ** 6, help="max events to download trades for this run")
ap.add_argument("--since", default="2026-10-01", help="ignore Kalshi events before this date (UTC)")
A = ap.parse_args()
sys.path.insert(0, A.analysis); sys.path.insert(0, os.path.dirname(A.analysis))
os.makedirs(A.work, exist_ok=True)

import common  # noqa: E402
from common import fixtures, md_table  # noqa: E402
import kalshi_leadlag as K  # noqa: E402
import kalshi_bigtrades as BT  # noqa: E402

B = "https://api.elections.kalshi.com/trade-api/v2"
SERIES = {"Challenger": "KXATPCHALLENGERMATCH", "ITF Men": "KXITFMATCH", "ITF Women": "KXITFWMATCH"}
LOGF = os.path.join(A.work, "recheck.log")
MK_NEW = os.path.join(A.work, "kalshi_markets_refresh.json")
TR_NEW = os.path.join(A.work, "kalshi_trades_extra.jsonl")
RULES = [("10x market median and $500+", lambda usd, med: usd >= 500 and med is not None and usd >= 10 * med),
         ("$1,000+", lambda usd, med: usd >= 1000),
         ("$2,500+", lambda usd, med: usd >= 2500),
         ("$5,000+", lambda usd, med: usd >= 5000)]
H = 3600


def log(s):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {s}"
    print(line, flush=True)
    with open(LOGF, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() if s else None


def day(u):
    return datetime.fromtimestamp(u, timezone.utc).strftime("%Y-%m-%d")


def period(u):
    d = day(u)
    return "1: Oct 9 - Nov 14" if d < "2026-11-15" else ("2: Nov 15 - Dec 6" if d < "2026-12-07" else "3: Dec 7 on")


# ---------- Kalshi download (public, read-only) ----------
def g(path):
    for i in range(6):
        wait = 0.15 - (time.time() - g.last)
        if wait > 0:
            time.sleep(wait)
        g.last = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(B + path, headers={
                    "Accept": "application/json", "User-Agent": "research (read-only)"}), timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(10 * (i + 1)); continue
            if e.code >= 500:
                time.sleep(20); continue
            log(f"HTTP {e.code} {path[:120]}"); return None
        except Exception as e:
            log(f"{e} {path[:120]}"); time.sleep(15)
    return None
g.last = 0


def markets():
    old = json.load(open(os.path.join(common.OUT, "kalshi_markets.json"), encoding="utf-8"))
    allm = {m["ticker"]: m for m in old}
    if os.path.exists(MK_NEW):
        for m in json.load(open(MK_NEW, encoding="utf-8")):
            allm[m["ticker"]] = m
    elif not A.no_fetch:
        new = []
        for tier, s in SERIES.items():
            cur = ""
            for _ in range(100):
                d = g(f"/markets?series_ticker={s}&status=settled&limit=1000" + (f"&cursor={cur}" if cur else ""))
                if d is None:
                    break
                for m in d.get("markets") or []:
                    new.append({k: m.get(k) for k in ("ticker", "event_ticker", "yes_sub_title", "occurrence_datetime",
                                                       "close_time", "result", "volume_fp")} | {"tier": tier})
                cur = d.get("cursor")
                if not cur or not d.get("markets"):
                    break
        if new:
            json.dump(new, open(MK_NEW, "w", encoding="utf-8"))
            for m in new:
                allm[m["ticker"]] = m  # refreshed result / close_time wins
        log(f"markets: {len(old)} cached, {len(new)} refreshed, {len(allm)} total")
    return allm


def trades(ticker, t_from, t_to):
    out, cur = [], ""
    for _ in range(80):
        d = g(f"/markets/trades?ticker={ticker}&limit=1000&min_ts={int(t_from)}&max_ts={int(t_to)}" + (f"&cursor={cur}" if cur else ""))
        if d is None:
            return None
        for t in d.get("trades") or []:
            out.append([int(ts(t["created_time"])), float(t["count_fp"]), float(t["yes_price_dollars"]), t.get("taker_side")])
        cur = d.get("cursor")
        if not cur or not d.get("trades"):
            break
    return sorted(out)


# ---------- fixtures / names ----------
def all_fixtures():
    FX = fixtures()
    p = os.path.join(common.TRACK, "fixtures_cache.json")
    if os.path.exists(p):
        for f in json.load(open(p, encoding="utf-8")).get("fixtures", []):
            o = FX.get(f["fixtureId"])
            if o is not None and not o.get("trueStartTime") and f.get("trueStartTime"):
                FX[f["fixtureId"]] = o | {"trueStartTime": f["trueStartTime"]}
    return FX


def toks(name):
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\(.*?\)", " ", s)
    return {t for t in re.split(r"[^a-z]+", s) if len(t) >= 3}


def fx_names(f):
    out = []
    for k in ("participant1Name", "participant2Name"):
        n = f.get(k) or ""
        if "," in n:
            a, b = n.split(",", 1); n = f"{b.strip()} {a.strip()}"
        out.append(n)
    return out


# ---------- orders (generic, no FanDuel) ----------
def build_orders(ta, tb):
    """ta / tb: fills [u, contracts, yes price, taker side] in player A's / player B's market.
    Returns time-sorted orders (u, $, player 0/1 bought, price paid for that player, market median $ or None)
    and all trades as (u, player bought, price of that player)."""
    raw, flat = [], []
    for mi, mk in ((0, ta), (1, tb)):
        cur = None
        for u, c, yp, side in mk:
            pl = mi if side == "yes" else 1 - mi
            pp = yp if side == "yes" else 1 - yp
            paid = c * pp
            flat.append((u, pl, pp, yp if mi == 0 else 1 - yp))  # last = price of player A
            if cur and cur[0] == u and cur[1] == side:
                cur[2] += paid; cur[3] = pp
            else:
                if cur:
                    raw.append(tuple(cur))
                cur = [u, side, paid, pp, pl, mi]
        if cur:
            raw.append(tuple(cur))
    raw.sort(key=lambda o: o[0])
    flat.sort()
    seen, out = {}, []
    for u, side, usd, pp, pl, mi in raw:
        arr = seen.setdefault(mi, [])
        med = arr[len(arr) // 2] if len(arr) >= 20 else None
        out.append((u, usd, pl, pp, med))
        bisect.insort(arr, usd)
    return out, flat


def roi(p, won, slip=0.0):
    return K.kalshi_roi(min(p + slip, 0.99), won)


def summarize(bets, ndays):
    n = len(bets)
    if not n:
        return [0, "", "", "", "", "", "", ""]
    r0 = [roi(b["p"], b["won"]) for b in bets]
    r1 = [roi(b["p"], b["won"], .01) for b in bets]
    r2 = [roi(b["p"], b["won"], .02) for b in bets]
    m = sum(r0) / n
    se = (st.pstdev(r0) / n ** .5) if n > 1 else 0
    top = sorted(r0)[:-5] if n > 5 else []
    small = " (small)" if n < 100 else ""
    return [n, f"{sum(b['won'] for b in bets)} = {100 * sum(b['won'] for b in bets) / n:.0f}% vs {100 * sum(b['p'] for b in bets) / n:.0f}%",
            f"{100 * m:+.0f}%{small}", f"{100 * sum(r1) / n:+.0f}%", f"{100 * sum(r2) / n:+.0f}%",
            f"{100 * sum(top) / len(top):+.0f}%" if top else "", f"{m / se:.1f}" if se else "", f"{n / ndays:.2f}"]


HDR = ["bets", "wins vs implied", "ROI at next price", "ROI +1c", "ROI +2c", "ROI without top 5 winners", "t", "per day"]


def table(groups, ndays_by):
    """groups: list of (label cols, bets, ndays)"""
    return [lab + summarize(b, nd) for lab, b, nd in groups]


def main():
    log("start")
    X, KK, res_old, fdip = K.load_all()
    MK = markets()
    res = {t: m.get("result") for t, m in MK.items()}
    for t, v in res_old.items():
        res.setdefault(t, v)
    FX = all_fixtures()
    log(f"{len(KK)} FanDuel-matched Kalshi matches in the original data, {len(FX)} fixtures")

    def mend(m1, m2, trs):
        c = [ts(MK[t]["close_time"]) for t in (m1, m2) if t in MK and MK[t].get("close_time")]
        last = max((z[0] for tr in trs for z in tr), default=None)
        cand = [v for v in c + ([last] if last else []) if v]
        return min(cand) if cand else None

    def starts(fid, m1):
        f = FX.get(fid) or {}
        real, sched = ts(f.get("trueStartTime")), ts(f.get("startTime"))
        mk = MK.get(m1) or {}
        kocc = ts(mk.get("occurrence_datetime"))
        new = min(v for v in (real, sched, kocc) if v) if any((real, sched, kocc)) else None
        return real, sched, kocc, new

    # ================= Part 1 =================
    days = {X[i]["day"] for i in KK}
    D1 = len(days)
    orig = {rn: [] for rn, _ in RULES}
    corr = {rn: [] for rn, _ in RULES}
    corr_conf = {rn: [] for rn, _ in RULES}
    flags_rows = []
    gap_real = []  # end - real start (h)
    for fid, r in KK.items():
        x = X[fid]
        dm = r["m1"] if x["dog"] == 0 else r["m2"]
        won = {"yes": True, "no": False}.get(res.get(dm), x["dog_won"])
        if won is None:
            continue
        real, sched, kocc, snew = starts(fid, r["m1"])
        end = mend(r["m1"], r["m2"], (r["t1"], r["t2"]))
        if real and end:
            gap_real.append((end - real) / H)
        tr = K.dog_trades(r, x["dog"])
        od = BT.orders(r, x["dog"])
        src = "real" if real and abs(real - x["t0"]) < 60 else "scheduled"
        for defn, store in (("orig", orig), ("corr", corr), ("conf", corr_conf)):
            if defn != "orig" and snew is None:
                continue
            if defn == "conf" and not real:
                continue
            t0 = x["t0"] if defn == "orig" else snew
            for rn, f in RULES:
                for u, usd, p, s, med in od:
                    if s != 1 or not f(usd, med):
                        continue
                    if not (t0 - 24 * H <= u < t0):
                        continue
                    if defn != "orig" and end and end - u < H:
                        continue
                    nxt = [z for z in tr if z[0] >= u + 30 and z[3] == 1]
                    if not nxt or not (0.03 <= nxt[0][2] <= 0.97):
                        continue
                    b = dict(id=fid, u=u, usd=usd, p=nxt[0][2], won=won, per=period(x["t0"]), tier=x["tier"],
                             mins=(t0 - u) / 60)
                    store[rn].append(b)
                    if defn == "orig":
                        b.update(src=src, after_real=bool(real and u >= real), close1h=bool(end and end - u < H),
                                 before_new=u < snew if snew else None, mins_to_end=(end - u) / 60 if end else None)
                        flags_rows.append(dict(rule=rn, match=fid, event=r["event"], order_time=datetime.fromtimestamp(u, timezone.utc).isoformat(),
                                               usd=round(usd), copy_price=nxt[0][2], won=int(won), start_src=src,
                                               after_real_start=int(b["after_real"]), market_end_within_1h=int(b["close1h"]),
                                               min_to_market_end=None if end is None else round((end - u) / 60),
                                               hours_before_start_used=round((x["t0"] - u) / H, 2)))
                    break

    with open(os.path.join(A.work, "bets_original_flags.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(flags_rows[0].keys()) if flags_rows else ["rule"])
        w.writeheader(); w.writerows(flags_rows)

    md = ["# Kalshi big-order dog copies: start-time recheck and expanded backtest\n",
          f"Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. Research only; the live tracker is untouched.\n",
          "Copy bet = first qualifying pre-match dog order per match and rule; bought at the first same-side trade 30+ s "
          "later ('next price') plus Kalshi's taker fee; +1c / +2c add slippage. 't' = mean ROI / standard error.\n",
          "## Part 1: did the original backtest have the start-time problem?\n",
          f"Original: {len(KK)} FanDuel-matched matches over {D1} days. Its start was OddsPapi's real start when known, "
          "else OddsPapi's scheduled start (never Kalshi's late time).\n"]
    t = []
    for rn, _ in RULES:
        B0 = orig[rn]
        n = len(B0)
        if not n:
            t.append([rn, 0, "", "", "", ""]); continue
        t.append([rn, n, sum(b["src"] == "scheduled" for b in B0), sum(b["after_real"] for b in B0),
                  sum(b["close1h"] for b in B0), sum(b["close1h"] or b["after_real"] for b in B0)])
    md.append(md_table(["rule", "original pre-match copy bets", "start was only the scheduled time",
                        "order after the confirmed real start", "market ended within 1 h of the order",
                        "likely in-play (either)"], t))
    if gap_real:
        q = sorted(gap_real)
        md.append(f"\nSanity: market end minus confirmed real start, median {st.median(q):.1f} h "
                  f"(10th pct {q[len(q) // 10]:.1f} h, n {len(q)}).\n")
    md.append("\n### Original vs corrected (FanDuel dog label, same matches)\n")
    rows = []
    for rn, _ in RULES:
        for lab, S in (("original", orig), ("corrected", corr), ("corrected, confirmed real start only", corr_conf)):
            rows.append([rn, lab] + summarize(S[rn], D1))
    md.append(md_table(["rule", "definition"] + HDR, rows))
    md.append("\n### Corrected, by period\n")
    rows = []
    for rn, _ in RULES:
        for pr in sorted({b["per"] for b in corr[rn]}):
            rows.append([rn, pr] + summarize([b for b in corr[rn] if b["per"] == pr], D1))
    md.append(md_table(["rule", "period"] + HDR, rows))

    # ================= Part 2 =================
    since = ts(A.since + "T00:00:00Z")
    ev = {}
    for m in MK.values():
        ev.setdefault(m["event_ticker"], []).append(m)
    ev = {k: v for k, v in ev.items() if len(v) == 2 and v[0].get("tier") in SERIES}
    fx_by = {}
    for fid, f in FX.items():
        if f.get("categoryName") in SERIES and f.get("startTime"):
            fx_by.setdefault(f["categoryName"], []).append((ts(f["startTime"]), fid, f, [toks(n) for n in fx_names(f)]))
    for v in fx_by.values():
        v.sort(key=lambda z: z[0])
    starts_by = {k: [z[0] for z in v] for k, v in fx_by.items()}
    old_by_event = {r["event"]: (fid, r) for fid, r in KK.items()}
    cnt = dict(events=0, no_fixture=0, no_real=0, matched=0)
    todo, M = [], []
    for k, v in ev.items():
        kocc = ts(v[0].get("occurrence_datetime") or v[0].get("close_time"))
        if not kocc or kocc < since:
            continue
        cnt["events"] += 1
        tier = v[0]["tier"]
        a, b = toks(v[0]["yes_sub_title"]), toks(v[1]["yes_sub_title"])
        lst, ss = fx_by.get(tier, []), starts_by.get(tier, [])
        best = None
        for j in range(bisect.bisect_left(ss, kocc - 36 * H), bisect.bisect_right(ss, kocc + 36 * H)):
            u, fid, f, (n1, n2) = lst[j]
            if (n1 & a and n2 & b) or (n1 & b and n2 & a):
                if best is None or abs(u - kocc) < abs(best[0] - kocc):
                    best = (u, fid, f)
        if not best:
            cnt["no_fixture"] += 1; continue
        f = best[2]
        if not f.get("trueStartTime"):
            cnt["no_real"] += 1; continue
        cnt["matched"] += 1
        real, sched = ts(f["trueStartTime"]), ts(f["startTime"])
        snew = min(z for z in (real, sched, kocc) if z)
        M.append(dict(event=k, fid=best[1], tier=tier, m=(v[0]["ticker"], v[1]["ticker"]), start=snew, real=real))

    have = {}
    if os.path.exists(TR_NEW):
        for line in open(TR_NEW, encoding="utf-8"):
            try:
                r = json.loads(line); have[r["event"]] = r
            except Exception:
                pass
    for m in M:
        if m["event"] in old_by_event:
            fid, r = old_by_event[m["event"]]
            ta, tb = (r["t1"], r["t2"]) if r["m1"] == m["m"][0] else (r["t2"], r["t1"])
            m["tr"] = (ta, tb); m["src"] = "original"
        elif m["event"] in have:
            r = have[m["event"]]; m["tr"] = (r["t1"], r["t2"]); m["src"] = "new"
        else:
            todo.append(m)
    log(f"part 2: {cnt}; {len(todo)} events need trades")
    if not A.no_fetch:
        for i, m in enumerate(todo[:A.max_fetch], 1):
            a = trades(m["m"][0], m["start"] - 24 * H, m["start"] + 8 * H)
            b = trades(m["m"][1], m["start"] - 24 * H, m["start"] + 8 * H)
            if a is None or b is None:
                continue
            with open(TR_NEW, "a", encoding="utf-8") as f:
                f.write(json.dumps({"event": m["event"], "t1": a, "t2": b}) + "\n")
            m["tr"] = (a, b); m["src"] = "new"
            if i % 200 == 0:
                log(f"trades {i}/{len(todo)}")
    M = [m for m in M if "tr" in m]
    n_empty = sum(1 for m in M if not m["tr"][0] and not m["tr"][1])
    log(f"part 2: {len(M)} events with trades ({n_empty} with none)")

    bets = {rn: [] for rn, _ in RULES}
    gap = []
    fdlab = {"agree": 0, "total": 0}
    for m in M:
        ta, tb = m["tr"]
        if not ta and not tb:
            continue
        r0, r1 = res.get(m["m"][0]), res.get(m["m"][1])
        wa = True if r0 == "yes" else False if r0 == "no" else (False if r1 == "yes" else True if r1 == "no" else None)
        if wa is None:
            continue
        end = mend(m["m"][0], m["m"][1], (ta, tb))
        if end:
            gap.append((end - m["real"]) / H)
        od, flat = build_orders(ta, tb)
        ft = [z[0] for z in flat]
        for rn, f in RULES:
            for u, usd, pl, pp, med in od:
                if not f(usd, med) or not (m["start"] - 24 * H <= u < m["start"]):
                    continue
                if end and end - u < H:
                    continue
                j = bisect.bisect_left(ft, u) - 1
                if j < 0:
                    continue
                pre = flat[j][3] if pl == 0 else 1 - flat[j][3]
                if pre >= 0.5:
                    continue
                nx = next((z for z in flat[bisect.bisect_left(ft, u + 30):] if z[1] == pl), None)
                if not nx or not (0.03 <= nx[2] <= 0.97):
                    continue
                won = wa if pl == 0 else not wa
                bets[rn].append(dict(event=m["event"], u=u, usd=usd, p=nx[2], pre=pre, won=won, per=period(m["start"]),
                                     tier=m["tier"], src=m["src"], mins=(m["start"] - u) / 60))
                break
    D2 = len({day(m["start"]) for m in M})
    with open(os.path.join(A.work, "bets_expanded.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["rule", "event", "tier", "order_time", "usd", "pre_price", "copy_price", "won", "period", "data", "min_before_start"])
        for rn, _ in RULES:
            for b in bets[rn]:
                w.writerow([rn, b["event"], b["tier"], datetime.fromtimestamp(b["u"], timezone.utc).isoformat(), round(b["usd"]),
                            b["pre"], b["p"], int(b["won"]), b["per"], b["src"], round(b["mins"])])

    md.append("\n## Part 2: all Kalshi matches with a confirmed start\n")
    md.append(f"Kalshi Challenger / ITF events since {A.since}: {cnt['events']}. No OddsPapi fixture found: {cnt['no_fixture']}. "
              f"Fixture but no confirmed real start: {cnt['no_real']}. Used: {len(M)} events with trades over {D2} days "
              f"({sum(m['src'] == 'original' for m in M)} from the original FanDuel-matched set). Dog = Kalshi price just "
              "before the order under 0.5.\n")
    if gap:
        q = sorted(gap)
        md.append(f"Sanity: market end minus confirmed real start, median {st.median(q):.1f} h (10th pct {q[len(q) // 10]:.1f} h).\n")
    rows = []
    for rn, _ in RULES:
        rows.append([rn, "all"] + summarize(bets[rn], D2))
        for pr in sorted({b["per"] for b in bets[rn]}):
            rows.append([rn, pr] + summarize([b for b in bets[rn] if b["per"] == pr], D2))
        for sname in ("original", "new"):
            rows.append([rn, f"{'FanDuel-matched' if sname == 'original' else 'newly added'} matches"] +
                        summarize([b for b in bets[rn] if b["src"] == sname], D2))
        for tier in SERIES:
            rows.append([rn, tier] + summarize([b for b in bets[rn] if b["tier"] == tier], D2))
    md.append(md_table(["rule", "slice"] + HDR, rows))
    s = "\n".join(md)
    open(os.path.join(A.work, "kalshi_bigorders_recheck.md"), "w", encoding="utf-8").write(s)
    print(s)
    log("done")


if __name__ == "__main__":
    main()
