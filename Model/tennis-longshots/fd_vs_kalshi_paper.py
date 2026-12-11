"""Paper log (Thomas, 2026-12-11): "bet FanDuel when its price beats the Kalshi price by 10%+", lower-tier singles.
Research behind it: /mnt/project-files/tennis-kalshi-vs-pinnacle/REPORT.md (Kalshi was more accurate than Pinnacle on
Challenger / ITF; this reverse rule showed +30% on 168 bets, 95% range -14% to +78%: a lead, not a proven edge).
Rule, frozen from the research (do not tune):
  T = 60 min before the real start. Kalshi fair for player 1 = median of the last 5 Kalshi trades (both markets, in
  player-1 terms) at or before T, and the last one no more than 2 h before T. FanDuel = last active price at or before T.
  Edge = Kalshi fair x FanDuel decimal - 1. Bet the side with the larger edge if it is 10%+ ("primary").
  Edges of 5-10% are logged too (primary=0) so the threshold can be judged later. One row per match. Stake 1 unit.
Graded from the settled Kalshi market. Checked after the match, from free OddsPapi history (shared cache) and Kalshi's
public read-only API, so this says what the posted prices were, not whether FanDuel would have taken the bet.
Never calls a paid OddsPapi endpoint. Not on the dashboard. Output: tracking/fd_vs_kalshi_paper.csv"""
import bisect, csv, json, os, statistics as st
from datetime import timedelta

import lowtier as T
import fd_kalshi_paper as K

OUT = os.path.join(T.TRACK, "fd_vs_kalshi_paper.csv")
CHECKED = os.path.join(T.TRACK, "fd_vs_kalshi_checked.txt")
TIERS = {"Challenger", "ITF Men", "ITF Women"}
LEAD, MAX_AGE, PRIMARY, LOG_MIN = 3600, 7200, 0.10, 0.05
START_FROM = "2026-12-11"
COLS = ["logged_at", "match_id", "kalshi_event", "tier", "tournament", "start_utc", "bet_on", "opponent",
        "fd_decimal", "fd_american", "kalshi_fair_pct", "edge_pct", "primary", "fd_quote_age_min", "kalshi_last_trade_age_min",
        "result", "pl"]


def kalshi_fair(k1, k2, t):
    """Player 1 win chance from Kalshi trades at or before t: (median of last 5, age of last trade in s) or None."""
    tr = sorted([(u, yp) for u, c, yp, s in k1] + [(u, 1 - yp) for u, c, yp, s in k2])
    i = bisect.bisect_right([u for u, _ in tr], t)
    last = tr[max(0, i - 5):i]
    if not last or t - last[-1][0] > MAX_AGE:
        return None
    return st.median(p for _, p in last), t - last[-1][0]


def last_quote(ser, t):
    i = bisect.bisect_right([u for u, _ in ser], t) - 1
    return ser[i] if i >= 0 else None


def decide(fd1, fd2, k1, k2, t0):
    """fd1/fd2: FanDuel [(unix, dec)]; k1/k2: Kalshi trades of player 1 / 2's markets. Returns a bet dict or None."""
    T_ = t0 - LEAD
    kf = kalshi_fair(k1, k2, T_)
    a, b = last_quote(fd1, T_), last_quote(fd2, T_)
    if kf is None or not a or not b:
        return None
    q1, kage = kf
    best = None
    for side, (u, dec), q in ((0, a, q1), (1, b, 1 - q1)):
        e = q * dec - 1
        if e >= LOG_MIN and (best is None or e > best["edge"]):
            best = {"side": side, "dec": dec, "q": q, "edge": e, "fd_age": T_ - u, "k_age": kage}
    return best


def sweep(max_calls=40, fixtures=None, api=None):
    if fixtures is None:
        if not os.path.exists(T.FX_CACHE):
            return 0
        fixtures = json.load(open(T.FX_CACHE, encoding="utf-8"))["fixtures"]
    checked = set(open(CHECKED, encoding="utf-8").read().split()) if os.path.exists(CHECKED) else set()
    cutoff = T.now() - timedelta(hours=6)
    todo = [f for f in fixtures if f.get("categoryName") in TIERS and f.get("statusId") == 2 and not T.is_doubles(f)
            and f["startTime"] >= START_FROM and T.ts(f.get("trueStartTime") or f["startTime"]) < cutoff
            and f["fixtureId"] not in checked]
    todo.sort(key=lambda f: f["startTime"])
    if not todo:
        return 0
    oldest = T.ts(todo[0].get("trueStartTime") or todo[0]["startTime"]).timestamp()
    saved = K.ACTIVE
    K.ACTIVE = TIERS
    try:
        markets = K.settled_markets(oldest - 2 * 86400)
    finally:
        K.ACTIVE = saved
    cache, calls, rows, done = K.load_cache(), 0, [], []
    for fx in todo:
        fid = fx["fixtureId"]
        t0 = T.ts(fx.get("trueStartTime") or fx["startTime"]).timestamp()
        pair = K.match_event(fx, t0, markets)
        if not pair:
            if (T.now().timestamp() - t0) / 86400 > 3:
                done.append(fid)
            continue
        books = cache.get(fid)
        if books is None:
            if calls >= max_calls:
                continue
            if api is None:
                api = T.Api()
            try:
                hist = T.history(api, fid)
            except SystemExit as e:
                print("fd_vs_kalshi sweep stopped:", e); break
            except Exception as e:
                print("fd_vs_kalshi sweep:", fid, e); continue
            calls += 1
            books = {slug: {k: [[int(T.ts(e["createdAt"]).timestamp()), float(e.get("price") or 0), 1 if e.get("active") else 0]
                                for e in v] for k, v in s.items()} for slug, s in hist.items()}
        m1, m2 = pair
        if m1.get("result") not in ("yes", "no"):
            continue
        done.append(fid)
        fd = books.get("fanduel")
        if not fd:
            continue
        ser = [[(u, p) for u, p, a in fd.get(k, []) if a and p > 1 and u < t0] for k in (T.P1, T.P2)]
        if not ser[0] or not ser[1]:
            continue
        k1, k2 = K.trades(m1["ticker"], t0 - 24 * 3600, t0), K.trades(m2["ticker"], t0 - 24 * 3600, t0)
        if k1 is None or k2 is None:
            done.pop(); continue
        b = decide(ser[0], ser[1], k1, k2, t0)
        if not b:
            continue
        names = (T.pname(fx["participant1Name"]), T.pname(fx["participant2Name"]))
        won = (m1["result"] == "yes") == (b["side"] == 0)
        rows.append({"logged_at": T.iso(T.now()), "match_id": fid, "kalshi_event": m1["event_ticker"],
                     "tier": fx.get("categoryName"), "tournament": fx.get("tournamentName"),
                     "start_utc": T.iso(T.datetime.fromtimestamp(t0, T.timezone.utc)), "bet_on": names[b["side"]],
                     "opponent": names[1 - b["side"]], "fd_decimal": b["dec"], "fd_american": T.american(b["dec"]),
                     "kalshi_fair_pct": round(100 * b["q"], 1), "edge_pct": round(100 * b["edge"], 1),
                     "primary": "1" if b["edge"] >= PRIMARY else "0", "fd_quote_age_min": round(b["fd_age"] / 60, 1),
                     "kalshi_last_trade_age_min": round(b["k_age"] / 60, 1), "result": "won" if won else "lost",
                     "pl": round(b["dec"] - 1 if won else -1.0, 4)})
    if rows:
        new = not os.path.exists(OUT)
        with open(OUT, "a", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, COLS)
            if new:
                w.writeheader()
            w.writerows(rows)
    if done:
        with open(CHECKED, "a", encoding="utf-8") as f:
            f.write("".join(x + "\n" for x in done))
    print(f"fd_vs_kalshi sweep: {len(todo)} waiting, checked {len(done)}, {calls} free history calls, logged {len(rows)} bets.")
    return len(done)


def report():
    if not os.path.exists(OUT):
        print("no bets logged yet"); return
    R = list(csv.DictReader(open(OUT, encoding="utf-8")))
    for lbl, f in (("primary (10%+)", lambda r: r["primary"] == "1"), ("5-10% (watch only)", lambda r: r["primary"] == "0")):
        S = [r for r in R if f(r)]
        if S:
            pl = sum(float(r["pl"]) for r in S)
            print(f"{lbl}: {len(S)} bets, {sum(r['result'] == 'won' for r in S)} won, P/L {pl:+.2f}u, ROI {100 * pl / len(S):+.1f}%")


if __name__ == "__main__":
    import sys
    report() if sys.argv[1:2] == ["report"] else sweep(int(sys.argv[1]) if len(sys.argv) > 1 else 40)
