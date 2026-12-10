"""Round 2 research: (A) last-match / recent-load features, (B) early line movement. Cached data only, no API calls.

Universe for A: every cached lowtier-tier singles match with a FanDuel pre-match price (lowtier_hist_cache.jsonl)
and a known winner (settled price, else next-round appearance). Player histories use every cached finished singles
match (all categories, both fixture feeds; players keyed by name). B uses the full FanDuel/Pinnacle price
series in out/hist2.jsonl (matches that had a +300 or longer side at some point).
Writes out/research2_summary.md."""
import json, math, os, re, unicodedata
from collections import defaultdict
from datetime import timedelta, timezone, datetime
from common import OUT, TRACK, fixtures, hist_cache, md_table, ts, american
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lowtier import pname

SPLIT = "2026-11-15"
TIERS = {"Challenger", "WTA 125K", "ITF Men", "ITF Women"}


# ------------------------------------------------------------------ helpers
def is_doubles(f):
    return "/" in str(f.get("participant1Name")) or "doubles" in str(f.get("tournamentName")).lower()


def gender(f):
    s = f"{f.get('categoryName')} {f.get('tournamentName')}".lower()
    return "W" if ("women" in s or "wta" in s or "girls" in s) else "M"


def pkey(name):
    n = unicodedata.normalize("NFKD", pname(name)).encode("ascii", "ignore").decode().lower()
    return " ".join(sorted(re.sub(r"[^a-z ]", " ", n).split()))


def logit(p):
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def sig(z):
    return 1 / (1 + math.exp(-max(min(z, 35), -35)))


def fit_logistic(X, y, ridge=1e-4, iters=50):
    """Newton-Raphson logistic regression with intercept. Returns (beta, standard errors)."""
    k = len(X[0]) + 1
    Z = [[1.0] + list(x) for x in X]
    b = [0.0] * k
    for _ in range(iters):
        g = [0.0] * k
        H = [[0.0] * k for _ in range(k)]
        for z, t in zip(Z, y):
            p = sig(sum(bi * zi for bi, zi in zip(b, z)))
            w = p * (1 - p)
            for i in range(k):
                g[i] += (t - p) * z[i]
                for j in range(k):
                    H[i][j] += w * z[i] * z[j]
        for i in range(k):
            H[i][i] += ridge
            g[i] -= ridge * b[i]
        step = solve(H, g)
        b = [bi + si for bi, si in zip(b, step)]
        if max(abs(s) for s in step) < 1e-8:
            break
    inv = invert(H)
    se = [math.sqrt(max(inv[i][i], 0)) for i in range(k)]
    return b, se


def solve(A, v):
    n = len(v)
    M = [row[:] + [v[i]] for i, row in enumerate(A)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        M[c], M[p] = M[p], M[c]
        if abs(M[c][c]) < 1e-12:
            continue
        for r in range(n):
            if r != c:
                f = M[r][c] / M[c][c]
                for j in range(c, n + 1):
                    M[r][j] -= f * M[c][j]
    return [M[i][n] / M[i][i] if abs(M[i][i]) > 1e-12 else 0.0 for i in range(n)]


def invert(A):
    n = len(A)
    cols = []
    for i in range(n):
        e = [0.0] * n; e[i] = 1.0
        cols.append(solve(A, e))
    return [[cols[j][i] for j in range(n)] for i in range(n)]


def predict(b, x):
    return sig(b[0] + sum(bi * xi for bi, xi in zip(b[1:], x)))


def logloss(ps, ys):
    return sum(-math.log(max(p if t else 1 - p, 1e-9)) for p, t in zip(ps, ys)) / len(ys)


def auc(scores, labels):
    pairs = sorted(zip(scores, labels))
    pos = sum(1 for _, l in pairs if l); neg = len(pairs) - pos
    if not pos or not neg:
        return None
    rsum, i = 0.0, 0
    while i < len(pairs):
        j = i
        while j < len(pairs) and pairs[j][0] == pairs[i][0]:
            j += 1
        rsum += (i + j + 1) / 2 * sum(1 for k in range(i, j) if pairs[k][1])
        i = j
    return (rsum - pos * (pos + 1) / 2) / (pos * neg)


def price_at(series, t, first_if_none=False):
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


def first_time(series):
    ts_ = [u for (u, p, a) in series if a and p > 1]
    return min(ts_) if ts_ else None


# ------------------------------------------------------------------ data
def load_hist2():
    d = {}
    p = os.path.join(OUT, "hist2.jsonl")
    if os.path.exists(p):
        for line in open(p, encoding="utf-8"):
            try:
                r = json.loads(line); d[r["id"]] = r["books"]
            except Exception:
                pass
    return d


def sets_from_hist2(books, w):
    """Sets played (2 or 3) from FanDuel's settled 'player to win a set' markets: the loser won a set => 3."""
    fd = (books or {}).get("fanduel") or {}
    s = fd.get("12245" if w == 1 else "12247")  # the loser's 'wins a set' Yes
    if not s:
        return None
    last = [p for (u, p, a) in s if p > 0]
    if not last:
        return None
    if last[-1] <= 1.05:
        return 3
    if last[-1] >= 15:
        return 2
    return None


def build():
    FX = {k: f for k, f in fixtures().items() if not is_doubles(f) and "simulated" not in str(f.get("categoryName")).lower()}
    HC = hist_cache()
    H2 = load_hist2()
    ss = {}
    for line in open(os.path.join(TRACK, "set_scores.jsonl"), encoding="utf-8"):
        d = json.loads(line)
        if "score" in d:
            ss[d["id"]] = sum(d["score"])
        elif "three_sets" in d:
            ss[d["id"]] = 3 if d["three_sets"] else 2
    idx = defaultdict(set)
    for f in FX.values():
        if f.get("statusId") in (0, 1, 2, 3):
            for k in ("1", "2"):
                idx[(f.get("tournamentName"), gender(f))].add((pkey(f.get(f"participant{k}Name")), f["startTime"]))
    ms, seen = [], {}
    for f in sorted(FX.values(), key=lambda f: (f["fixtureId"][:2] != "id", f["fixtureId"])):
        if f.get("statusId") != 2:
            continue
        a, b = pkey(f.get("participant1Name")), pkey(f.get("participant2Name"))
        if not a or not b or a == b:
            continue
        g = gender(f)
        key = (g, f["startTime"][:10], frozenset((a, b)))
        w = (HC.get(f["fixtureId"]) or {}).get("winner")
        if w is None:
            later = [x for x in idx[(f.get("tournamentName"), g)] if x[1] > f["startTime"]]
            ina, inb = any(x[0] == a for x in later), any(x[0] == b for x in later)
            if ina != inb:
                w = 0 if ina else 1
        dur = None
        if f.get("trueStartTime") and f.get("trueEndTime"):
            m = (ts(f["trueEndTime"]) - ts(f["trueStartTime"])).total_seconds() / 60
            if 20 <= m <= 420:
                dur = m
        sets = None
        if w is not None:
            sets = sets_from_hist2(H2.get(f["fixtureId"]), w) or ss.get(f["fixtureId"])
        rec = {"ids": [f["fixtureId"]], "t": f.get("trueStartTime") or f["startTime"], "a": a, "b": b, "w": w, "g": g,
               "cat": f.get("categoryName"), "tour": f.get("tournamentName"), "dur": dur, "sets": sets}
        if key in seen:
            m0 = seen[key]
            m0["ids"].append(f["fixtureId"])
            flip = m0["a"] != a
            if m0["w"] is None and w is not None:
                m0["w"] = 1 - w if flip else w
            m0["dur"] = m0["dur"] or dur
            m0["sets"] = m0["sets"] or sets
            continue
        seen[key] = rec
        ms.append(rec)
    ms.sort(key=lambda m: m["t"])
    return ms, FX, HC, H2


def player_features(ms):
    """For each match and each side, features from that player's earlier matches only."""
    hist = defaultdict(list)  # (g, player) -> list of past match dicts (chronological)
    out = {}
    for m in ms:
        t0 = ts(m["t"])
        feats = []
        for side, p in ((0, m["a"]), (1, m["b"])):
            H = hist[(m["g"], p)]
            prev = H[-1] if H else None
            f = {"n_prior": len(H)}
            if prev:
                f["rest_days"] = (t0 - prev["t"]).total_seconds() / 86400
                f["prev_dur"] = prev["dur"]
                f["prev_sets"] = prev["sets"]
                if prev["won"] is not None and prev["sets"]:
                    f["prev_win_straight"] = 1 if (prev["won"] and prev["sets"] == 2) else 0
                    f["prev_win_3"] = 1 if (prev["won"] and prev["sets"] == 3) else 0
            for d in (2, 3):
                rec = [x for x in H if (t0 - x["t"]).total_seconds() <= d * 86400]
                f[f"m_{d}d"] = len(rec)
                durs = [x["dur"] for x in rec]
                f[f"min_{d}d"] = sum(durs) if all(v is not None for v in durs) else None
                sets = [x["sets"] for x in rec]
                f[f"sets_{d}d"] = sum(sets) if all(v is not None for v in sets) else None
            f["m_7d"] = sum(1 for x in H if (t0 - x["t"]).total_seconds() <= 7 * 86400)
            run = 0
            for x in reversed(H):
                if x["tour"] != m["tour"] or x["won"] is not True:
                    break
                run += 1
            f["run_tour"] = run
            run10 = 0
            for x in reversed(H):
                if (t0 - x["t"]).total_seconds() > 10 * 86400 or x["won"] is not True:
                    break
                run10 += 1
            f["run_10d"] = run10
            feats.append(f)
        for i in m["ids"]:
            out[i] = (feats, m)
        for side, p in ((0, m["a"]), (1, m["b"])):
            won = None if m["w"] is None else (m["w"] == side)
            hist[(m["g"], p)].append({"t": t0, "dur": m["dur"], "sets": m["sets"], "won": won, "tour": m["tour"]})
    return out


FEATURES = [
    ("rest_days", "days since last match"),
    ("prev_dur", "previous match length (min)"),
    ("prev_sets", "previous match sets (2/3)"),
    ("prev_win_straight", "won last match in straight sets"),
    ("prev_win_3", "won last match in 3 sets"),
    ("sets_2d", "sets played, last 2 days"),
    ("sets_3d", "sets played, last 3 days"),
    ("min_2d", "minutes played, last 2 days"),
    ("min_3d", "minutes played, last 3 days"),
    ("m_7d", "matches, last 7 days"),
    ("run_tour", "wins in a row this tournament"),
    ("run_10d", "wins in a row, last 10 days"),
]


def market_rows(FX, HC, pf):
    rows = []
    for mid, h in HC.items():
        f = FX.get(mid)
        if not f or mid not in pf or f.get("categoryName") not in TIERS:
            continue
        feats, m = pf[mid]
        w = m["w"]
        if w is None:
            continue
        flip = pkey(f.get("participant1Name")) != m["a"]  # stored match has players the other way round
        if flip:
            feats = feats[::-1]
            w = 1 - w
        e, c, pc = h.get("entry"), h.get("close"), h.get("pin_close")
        if not e or None in e:
            continue
        nv = lambda pr: (1 / pr[0]) / (1 / pr[0] + 1 / pr[1])
        r = {"id": mid, "t": f["startTime"], "period": "test" if f["startTime"] >= SPLIT else "train", "y": 1 if w == 0 else 0,
             "p_entry": nv(e), "e": e, "c": c if c and None not in c else None,
             "p_close": nv(c) if c and None not in c else (nv(pc) if pc and None not in pc else nv(e)),
             "f": feats}
        rows.append(r)
    return rows


# ------------------------------------------------------------------ A
def analyse_A(rows):
    md = "## A. Last match and recent load\n\n"
    cov_sets = sum(1 for r in rows if r["f"][0].get("prev_sets") and r["f"][1].get("prev_sets"))
    cov_dur = sum(1 for r in rows if r["f"][0].get("prev_dur") and r["f"][1].get("prev_dur"))
    cov_prev = sum(1 for r in rows if r["f"][0]["n_prior"] and r["f"][1]["n_prior"])
    md += (f"{len(rows)} priced matches with a known winner ({sum(r['period'] == 'train' for r in rows)} before {SPLIT}, "
           f"{sum(r['period'] == 'test' for r in rows)} from then). Both players have an earlier match on file in "
           f"{cov_prev} ({100 * cov_prev / len(rows):.0f}%); previous match length known for both in {cov_dur} "
           f"({100 * cov_dur / len(rows):.0f}%); previous match set count known for both in {cov_sets} "
           f"({100 * cov_sets / len(rows):.0f}%).\n\n")
    md += ("Model: P(player 1 wins) = logistic(a + b*logit(market) + c*(feature player 1 - feature player 2)), feature "
           "standardised (c is per 1 SD of the difference). Market = FanDuel no-vig at close (Pinnacle if FanDuel "
           "close missing). 'Test log loss change' = model fitted on the train period vs market-only model fitted on "
           "the train period, scored on the test period (negative = the feature helps). z = c / SE.\n\n")
    tab = []
    cal = []
    for key, label in FEATURES:
        rs = [r for r in rows if r["f"][0].get(key) is not None and r["f"][1].get(key) is not None
              and r["f"][0]["n_prior"] and r["f"][1]["n_prior"]]
        if len(rs) < 200:
            tab.append([label, len(rs), "", "", "", "", "too few"]); continue
        d = [r["f"][0][key] - r["f"][1][key] for r in rs]
        mu = sum(d) / len(d); sd = (sum((x - mu) ** 2 for x in d) / len(d)) ** 0.5 or 1
        for r, x in zip(rs, d):
            r["_x"] = x / sd
        tr = [r for r in rs if r["period"] == "train"]; te = [r for r in rs if r["period"] == "test"]
        res = []
        for part in (tr, te):
            b, se = fit_logistic([[logit(r["p_close"]), r["_x"]] for r in part], [r["y"] for r in part])
            res.append((b, se))
        b0, _ = fit_logistic([[logit(r["p_close"])] for r in tr], [r["y"] for r in tr])
        b1 = res[0][0]
        ll0 = logloss([predict(b0, [logit(r["p_close"])]) for r in te], [r["y"] for r in te])
        ll1 = logloss([predict(b1, [logit(r["p_close"]), r["_x"]]) for r in te], [r["y"] for r in te])
        (btr, setr), (bte, sete) = res
        tab.append([label, f"{len(tr)} / {len(te)}", f"{btr[2]:+.3f} (z {btr[2] / setr[2]:+.1f})",
                    f"{bte[2]:+.3f} (z {bte[2] / sete[2]:+.1f})", f"{ll1 - ll0:+.4f}", f"{sd:.2f}", ""])
        # calibration, dog-minus-fav orientation, buckets by sign/size of the difference
        for r in rs:
            dog = 0 if r["p_close"] < 0.5 else 1
            r["_dd"] = (r["f"][dog][key] - r["f"][1 - dog][key]) / sd
            r["_dogp"] = r["p_close"] if dog == 0 else 1 - r["p_close"]
            r["_dogwin"] = (r["y"] == 1) == (dog == 0)
        for per in ("train", "test"):
            for bname, lo, hi in (("dog lower (< -0.5 SD)", -1e9, -0.5), ("about equal", -0.5, 0.5), ("dog higher (> +0.5 SD)", 0.5, 1e9)):
                g = [r for r in rs if r["period"] == per and lo <= r["_dd"] < hi]
                if len(g) < 30:
                    continue
                act = sum(r["_dogwin"] for r in g) / len(g); exp = sum(r["_dogp"] for r in g) / len(g)
                cal.append([label, per, bname, len(g), f"{100 * act:.1f}%", f"{100 * exp:.1f}%", f"{100 * (act - exp):+.1f}"])
    md += "### Does the feature add to the market? (all priced matches)\n\n"
    md += md_table(["feature (player 1 - player 2)", "n train / test", "coef train", "coef test", "test log loss change", "1 SD =", ""], tab)
    md += "\n### Calibration: underdog's actual win rate minus the market's no-vig probability, by feature (dog minus favourite)\n\n"
    md += md_table(["feature", "period", "dog vs favourite", "n", "dog won", "market said", "difference (pts)"], cal)
    return md


def analyse_A_longshots(rows):
    out = []
    for key, label in FEATURES:
        rs = []
        for r in rows:
            e = r["e"]; dog = 0 if e[0] > e[1] else 1
            if american(e[dog]) < 500:
                continue
            fd_, ff = r["f"][dog].get(key), r["f"][1 - dog].get(key)
            if fd_ is None or ff is None or not r["f"][0]["n_prior"] or not r["f"][1]["n_prior"]:
                continue
            won = (r["y"] == 1) == (dog == 0)
            clv = 100 * (1 / r["c"][dog] - 1 / e[dog]) if r["c"] else None
            rs.append((fd_ - ff, won, e[dog], clv, r["period"]))
        if len(rs) < 60:
            continue
        for bname, cond in (("dog lower", lambda x: x < 0), ("equal", lambda x: x == 0), ("dog higher", lambda x: x > 0)):
            g = [x for x in rs if cond(x[0])]
            if len(g) < 15:
                continue
            roi = sum((p - 1) if wn else -1 for _, wn, p, _, _ in g) / len(g)
            cl = [x[3] for x in g if x[3] is not None]
            tr_ = [x for x in g if x[4] == "train"]; te_ = [x for x in g if x[4] == "test"]
            roi_tr = sum((p - 1) if wn else -1 for _, wn, p, _, _ in tr_) / len(tr_) if tr_ else None
            roi_te = sum((p - 1) if wn else -1 for _, wn, p, _, _ in te_) / len(te_) if te_ else None
            out.append([label, bname, len(g), sum(x[1] for x in g), f"{100 * sum(1 / x[2] for x in g) / len(g):.1f}%",
                        f"{100 * roi:+.0f}%", f"{100 * roi_tr:+.0f}% ({len(tr_)})" if roi_tr is not None else "",
                        f"{100 * roi_te:+.0f}% ({len(te_)})" if roi_te is not None else "",
                        f"{sum(cl) / len(cl):+.2f}" if cl else ""])
    md = "\n### Longshot subset (dog +500 or longer at the 12 h entry): paper ROI by feature, dog vs favourite\n\n"
    md += md_table(["feature", "dog vs favourite", "n", "dog wins", "FD implied", "flat ROI", "ROI train (n)", "ROI test (n)", "avg CLV pts"], out)
    return md


# ------------------------------------------------------------------ B
def analyse_B(FX, HC, H2, pf):
    rows = []
    for mid, bk in H2.items():
        f = FX.get(mid)
        fd = (bk.get("fanduel") or {}).get("ml")
        if not f or not fd or f.get("categoryName") not in TIERS:
            continue
        w = (HC.get(mid) or {}).get("winner")
        if w is None and mid in pf:
            feats, m = pf[mid]
            if m["w"] is not None:
                w = m["w"] if pkey(f.get("participant1Name")) == m["a"] else 1 - m["w"]
        if w is None:
            continue
        t0 = ts(f.get("trueStartTime") or f["startTime"])
        t_open = max(filter(None, [first_time(fd[0]), first_time(fd[1])]), default=None)
        if not t_open:
            continue
        open_ = [price_at(fd[k], datetime.fromtimestamp(t_open, timezone.utc)) for k in (0, 1)]
        close = [price_at(fd[k], t0) for k in (0, 1)]
        if None in open_ or None in close:
            continue
        pn = (bk.get("pinnacle") or {}).get("ml")
        pts = {}
        for h in (12, 6, 3):
            th = t0 - timedelta(hours=h)
            if t_open > (th - timedelta(hours=1)).timestamp():
                continue  # need at least an hour of market before the checkpoint
            pr = [price_at(fd[k], th) for k in (0, 1)]
            if None in pr:
                continue
            pp = [price_at(pn[k], th) for k in (0, 1)] if pn else [None, None]
            pts[h] = (pr, pp)
        if not pts:
            continue
        rows.append({"id": mid, "period": "test" if f["startTime"] >= SPLIT else "train", "w": w, "open": open_,
                     "close": close, "pts": pts})
    md = "## B. Early line movement (FanDuel)\n\n"
    md += (f"{len(rows)} matches from the fetched price histories (matches with a +300 or longer side at some point; "
           "not every priced match, see caveats). Open = FanDuel's first two-sided price. A checkpoint counts only if "
           "FanDuel had been open for at least an hour before it. Moves are on the underdog at that checkpoint, in "
           "implied-probability points (+ = dog shortened). Continuation = dog moves a further 1+ point the same way "
           "from the checkpoint to the start.\n\n")
    t_cont, t_out, t_roi = [], [], []
    for h in (12, 6, 3):
        rs = []
        for r in rows:
            if h not in r["pts"]:
                continue
            pr, pp = r["pts"][h]
            dog = 0 if pr[0] > pr[1] else 1
            mv = 100 * (1 / pr[dog] - 1 / r["open"][dog])
            later = 100 * (1 / r["close"][dog] - 1 / pr[dog])
            nvp = (1 / pr[dog]) / (1 / pr[0] + 1 / pr[1])
            rs.append({"mv": mv, "later": later, "won": r["w"] == dog, "p": pr[dog], "nv": nvp, "period": r["period"],
                       "pp": pp, "dog": dog, "pr": pr})
        for per in ("train", "test", "all"):
            g = [x for x in rs if per == "all" or x["period"] == per]
            moved = [x for x in g if abs(x["mv"]) >= 0.5]
            a_up = auc([x["mv"] for x in moved], [x["later"] >= 1 for x in moved])
            a_dn = auc([-x["mv"] for x in moved], [x["later"] <= -1 for x in moved])
            sh = [x for x in g if x["mv"] >= 2]; dr = [x for x in g if x["mv"] <= -2]
            t_cont.append([f"open to {h} h", per, len(g), len(moved), f"{a_up:.3f}" if a_up else "", f"{a_dn:.3f}" if a_dn else "",
                           f"{100 * sum(x['later'] >= 1 for x in sh) / len(sh):.0f}% of {len(sh)}" if sh else "",
                           f"{100 * sum(x['later'] <= -1 for x in dr) / len(dr):.0f}% of {len(dr)}" if dr else ""])
        tr = [x for x in rs if x["period"] == "train"]; te = [x for x in rs if x["period"] == "test"]
        if len(tr) > 100 and len(te) > 50:
            b, se = fit_logistic([[logit(x["nv"]), x["mv"]] for x in tr], [1 if x["won"] else 0 for x in tr])
            bt, set_ = fit_logistic([[logit(x["nv"]), x["mv"]] for x in te], [1 if x["won"] else 0 for x in te])
            b0, _ = fit_logistic([[logit(x["nv"])] for x in tr], [1 if x["won"] else 0 for x in tr])
            ll0 = logloss([predict(b0, [logit(x["nv"])]) for x in te], [x["won"] for x in te])
            ll1 = logloss([predict(b, [logit(x["nv"]), x["mv"]]) for x in te], [x["won"] for x in te])
            t_out.append([f"open to {h} h", f"{len(tr)} / {len(te)}", f"{b[2]:+.3f} (z {b[2] / se[2]:+.1f})",
                          f"{bt[2]:+.3f} (z {bt[2] / set_[2]:+.1f})", f"{ll1 - ll0:+.4f}"])
        for sub, cond in (("all dogs", lambda x: True), ("dog +500 or longer", lambda x: american(x["p"]) >= 500)):
            for bname, c2 in (("dog shortened 2+ pts", lambda x: x["mv"] >= 2), ("flat (within 2)", lambda x: -2 < x["mv"] < 2),
                              ("dog drifted 2+ pts", lambda x: x["mv"] <= -2)):
                for per in ("train", "test"):
                    g = [x for x in rs if cond(x) and c2(x) and x["period"] == per]
                    if len(g) < 15:
                        continue
                    roi = sum((x["p"] - 1) if x["won"] else -1 for x in g) / len(g)
                    t_roi.append([f"{h} h", sub, bname, per, len(g), sum(x["won"] for x in g),
                                  f"{100 * sum(x['won'] for x in g) / len(g):.1f}%", f"{100 * sum(1 / x['p'] for x in g) / len(g):.1f}%",
                                  f"{100 * roi:+.0f}%", f"{sum(x['later'] for x in g) / len(g):+.2f}"])
        if h == 12:
            rs12 = rs
    md += "### (i) Does early movement continue? AUC of the early move for a further 1+ pt move the same way\n\n"
    md += md_table(["window", "period", "n", "moved 0.5+ pts", "AUC shortening continues", "AUC drifting continues",
                    "shortened 2+: shortened again", "drifted 2+: drifted again"], t_cont)
    md += "\n### (ii) Does early movement predict the winner beyond the price at the checkpoint? (logistic, dog wins ~ logit(no-vig dog prob) + move)\n\n"
    md += md_table(["window", "n train / test", "coef of move train", "coef of move test", "test log loss change"], t_out)
    md += "\n### Paper ROI at the checkpoint price, by early move\n\n"
    md += md_table(["checkpoint", "dogs", "early move", "period", "n", "dog wins", "win rate", "FD implied", "flat ROI", "avg later move (pts)"], t_roi)

    # steam: gap alone vs gap + early move, at 12 h, longshots (+400 or longer), like item 2
    S = []
    for x in rs12:
        pp = x["pp"]
        if None in pp or 1 / x["p"] > 0.2:
            continue
        pin_fair = (1 / pp[x["dog"]]) / (1 / pp[0] + 1 / pp[1])
        gap = 100 * (pin_fair - 1 / x["p"])
        S.append({"gap": gap, "mv": x["mv"], "steam": x["later"] >= 2, "period": x["period"]})
    tr = [s for s in S if s["period"] == "train"]; te = [s for s in S if s["period"] == "test"]
    st = []
    if len(tr) > 100 and len(te) > 50:
        for name, cols in (("gap only", ["gap"]), ("early move only", ["mv"]), ("gap + early move", ["gap", "mv"])):
            b, _ = fit_logistic([[s[c] for c in cols] for s in tr], [s["steam"] for s in tr])
            sc_tr = [predict(b, [s[c] for c in cols]) for s in tr]
            sc_te = [predict(b, [s[c] for c in cols]) for s in te]
            st.append([name, f"{len(tr)} / {len(te)}", f"{auc(sc_tr, [s['steam'] for s in tr]):.3f}",
                       f"{auc(sc_te, [s['steam'] for s in te]):.3f}"])
    md += ("\n### Steam (FanDuel dog shortens 2+ pts from 12 h to the start), dogs +400 or longer at 12 h with a Pinnacle "
           "price: does adding the early move to the FanDuel-vs-Pinnacle gap help? (fitted on train, AUC on each period)\n\n")
    md += md_table(["predictor", "n train / test", "AUC train", "AUC test"], st)
    md += ("\nNote: this uses a strict 12 h checkpoint with FanDuel open for an hour before it, so n and the gap-only AUC "
           "differ a little from item 2 (which also used Pinnacle's first price when it came later).\n")
    return md


def main():
    ms, FX, HC, H2 = build()
    print(f"{len(ms)} singles matches in the history, {sum(m['w'] is not None for m in ms)} with a winner, "
          f"{sum(m['dur'] is not None for m in ms)} with a length, {sum(m['sets'] is not None for m in ms)} with a set count", flush=True)
    pf = player_features(ms)
    rows = market_rows(FX, HC, pf)
    md = ("# Tennis research round 2 (A: last match and recent load, B: early line movement), 2026-12-08\n\n"
          "Paper analysis only, not betting advice. Cached data and free price history only; no billable calls. "
          f"Train = before {SPLIT}, test = from {SPLIT} on.\n\n")
    md += analyse_A(rows) + analyse_A_longshots(rows) + "\n" + analyse_B(FX, HC, H2, pf)
    open(os.path.join(OUT, "research2_tables.md"), "w", encoding="utf-8").write(md)
    print(md)


if __name__ == "__main__":
    main()
