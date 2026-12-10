"""Item 5: Elo-style ratings from cached match results (no API calls), checked against the market.

Results: winner from lowtier_hist_cache.jsonl (FanDuel/Pinnacle settlement), else the player who shows up in a
later fixture of the same tournament (participant id). Men and women are separate pools (no shared players anyway).
Surface is not in the fixtures, so there is no surface split.

Time split: parameters (K, newcomer K boost, starting rating by tier, blend weight) are chosen on matches before
SPLIT; the longshot comparison is reported on backtest longshots from SPLIT onward. Ratings used for any match are
always the ratings before that match.
Writes out/elo.md, out/elo_longshots.csv."""
import csv, math, os
from collections import defaultdict
from common import OUT, backtest_rows, band, fixtures, hist_cache, md_table, ts
import sys
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from lowtier import pname

SPLIT = "2026-11-15"
BURN_IN = "2026-10-15"  # first two weeks only build ratings, they're not scored


def is_doubles(f):
    return "/" in str(f.get("participant1Name")) or "doubles" in str(f.get("tournamentName")).lower()


def gender(f):
    s = f"{f.get('categoryName')} {f.get('tournamentName')}".lower()
    return "W" if ("women" in s or "wta" in s or "girls" in s) else "M"


def pkey(name):
    """Player key from the display name, so the 'id' and 'pn' fixture feeds (different player ids) line up."""
    import re, unicodedata
    n = pname(name)
    n = unicodedata.normalize("NFKD", n).encode("ascii", "ignore").decode().lower()
    return " ".join(sorted(re.sub(r"[^a-z ]", " ", n).split()))


def build_matches():
    FX = {k: f for k, f in fixtures().items() if not is_doubles(f)
          and "simulated" not in str(f.get("categoryName")).lower()}
    H = hist_cache()
    by_t = defaultdict(set)  # (tournament name, gender) -> {(player, start)} for next-round inference
    for f in FX.values():
        if f.get("statusId") in (0, 1, 2, 3):
            for k in ("1", "2"):
                by_t[(f.get("tournamentName"), gender(f))].add((pkey(f.get(f"participant{k}Name")), f["startTime"]))
    ms, seen = [], {}
    for f in sorted(FX.values(), key=lambda f: (f["fixtureId"][:2] != "id", f["fixtureId"])):
        if f.get("statusId") != 2:
            continue
        a, b = pkey(f.get("participant1Name")), pkey(f.get("participant2Name"))
        if not a or not b or a == b:
            continue
        g = gender(f)
        dup = (g, f["startTime"][:10], frozenset((a, b)))
        w = (H.get(f["fixtureId"]) or {}).get("winner")
        src = "settled"
        if w is None:
            later = [x for x in by_t[(f.get("tournamentName"), g)] if x[1] > f["startTime"]]
            ina, inb = any(x[0] == a for x in later), any(x[0] == b for x in later)
            if ina != inb:
                w, src = (0 if ina else 1), "next_round"
        if dup in seen:
            m0 = seen[dup]
            m0["ids"].append(f["fixtureId"])
            if m0["w"] is None and w is not None:  # fill a missing result from the other feed
                m0["w"] = w if m0["a"] == a else 1 - w
                m0["src"] = src
            continue
        m = {"id": f["fixtureId"], "ids": [f["fixtureId"]], "t": f.get("trueStartTime") or f["startTime"], "a": a, "b": b,
             "w": w, "g": g, "cat": f.get("categoryName"), "src": src}
        seen[dup] = m
        ms.append(m)
    ms = [m for m in ms if m["w"] is not None]
    ms.sort(key=lambda m: m["t"])
    return ms


START = {"UTR Men": -50, "UTR Women": -50, "ITF Men": 0, "ITF Women": 0, "Challenger": 100, "WTA 125K": 100, "ATP": 250, "WTA": 250}


def run(ms, k0, boost, tier_gap, record=None):
    """Sequential Elo. K = k0 * (1 + boost / (n + 1)), n = matches the player already has.
    Newcomers start at 1500 + tier_gap * START[cat] / 100. Returns train log loss and per-match pre-ratings."""
    R, N = {}, defaultdict(int)
    ll, n_ll = 0.0, 0
    for m in ms:
        ka, kb = (m["g"], m["a"]), (m["g"], m["b"])
        for k in (ka, kb):
            if k not in R:
                R[k] = 1500 + tier_gap * START.get(m["cat"], 0) / 100
        ra, rb = R[ka], R[kb]
        pa = 1 / (1 + 10 ** ((rb - ra) / 400))
        if record is not None:
            for i in m["ids"]:
                record[i] = (pa, N[ka], N[kb], m["a"])
        if BURN_IN <= m["t"] < SPLIT:
            p = pa if m["w"] == 0 else 1 - pa
            ll -= math.log(max(p, 1e-9)); n_ll += 1
        s = 1.0 if m["w"] == 0 else 0.0
        R[ka] += k0 * (1 + boost / (N[ka] + 1)) * (s - pa)
        R[kb] -= k0 * (1 + boost / (N[kb] + 1)) * (s - pa)
        N[ka] += 1; N[kb] += 1
    return ll / max(n_ll, 1), n_ll


def logit(p):
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def main():
    ms = build_matches()
    src = defaultdict(int)
    for m in ms:
        src[m["src"]] += 1
    print(f"{len(ms)} singles results ({dict(src)}), {ms[0]['t'][:10]} to {ms[-1]['t'][:10]}")
    best = None
    for k0 in (16, 24, 32, 48, 64):
        for boost in (0, 1, 2, 4):
            for gap in (0, 1, 2):
                ll, n = run(ms, k0, boost, gap)
                if best is None or ll < best[0]:
                    best = (ll, k0, boost, gap, n)
    ll, k0, boost, gap, n_train = best
    print(f"best on training period: K={k0}, newcomer boost={boost}, tier start gap x{gap}, log loss {ll:.4f} on {n_train}")
    pre = {}
    run(ms, k0, boost, gap, record=pre)

    H = hist_cache()
    FXall = fixtures()
    rows = []
    for r in backtest_rows():
        h = H.get(r["match_id"]) or {}
        e = h.get("entry")
        if r["match_id"] not in pre or not e or None in e:
            continue
        dog = 0 if e[0] > e[1] else 1
        pa, na, nb, a_key = pre[r["match_id"]]
        fx = FXall[r["match_id"]]
        if pkey(fx.get("participant1Name")) != a_key:  # stored match lists the players the other way round
            pa, na, nb = 1 - pa, nb, na
        p_elo_dog = pa if dog == 0 else 1 - pa
        p_mkt_dog = (1 / e[dog]) / (1 / e[0] + 1 / e[1])
        rows.append({"match_id": r["match_id"], "commence": r["commence"], "tier": r["tier"], "band": band(r["dog_price"]),
                     "dog_dec": e[dog], "dog_won": r["result"] == "dog_won", "elo_dog": p_elo_dog, "mkt_dog": p_mkt_dog,
                     "n_dog": na if dog == 0 else nb, "n_fav": nb if dog == 0 else na,
                     "period": "test" if r["commence"] >= SPLIT else "train"})
    # blend weight on training longshots (logit-space mix of Elo and market)
    tr = [r for r in rows if r["period"] == "train" and r["commence"] >= BURN_IN]

    def ll_of(rs, f):
        return sum(-math.log(max(f(r) if r["dog_won"] else 1 - f(r), 1e-9)) for r in rs) / len(rs)

    def blend(w):
        return lambda r: 1 / (1 + math.exp(-((1 - w) * logit(r["mkt_dog"]) + w * logit(r["elo_dog"]))))
    w_best = min((ll_of(tr, blend(w / 20)), w / 20) for w in range(0, 21))[1]

    def metrics(rs, label):
        out = []
        for name, f in (("market (FD no-vig at entry)", lambda r: r["mkt_dog"]), ("Elo", lambda r: r["elo_dog"]),
                        (f"blend (Elo weight {w_best:.2f})", blend(w_best))):
            brier = sum((f(r) - r["dog_won"]) ** 2 for r in rs) / len(rs)
            out.append([label, name, len(rs), f"{ll_of(rs, f):.4f}", f"{brier:.4f}",
                        f"{100 * sum(f(r) for r in rs) / len(rs):.1f}%", f"{100 * sum(r['dog_won'] for r in rs) / len(rs):.1f}%"])
        return out

    te = [r for r in rows if r["period"] == "test"]
    te_cov = [r for r in te if r["n_dog"] >= 5 and r["n_fav"] >= 5]
    mt = metrics(tr, "train longshots") + metrics(te, "test longshots (all)") + metrics(te_cov, "test, both players 5+ prior matches")

    # Elo almost always rates these dogs far above the market (thin history pulls everyone toward 50%), so bucket by
    # Elo's dog probability in terciles, with the cut points taken from the training longshots only.
    q = sorted(r["elo_dog"] for r in tr)
    c1, c2 = q[len(q) // 3], q[2 * len(q) // 3]

    def bucket(r):
        return "Elo low third" if r["elo_dog"] < c1 else "Elo middle third" if r["elo_dog"] < c2 else "Elo top third"
    bt = []
    for label, rs in (("train", tr), ("test", te), ("test, 5+ prior matches", te_cov)):
        for b in ("Elo low third", "Elo middle third", "Elo top third"):
            g = [r for r in rs if bucket(r) == b]
            if not g:
                continue
            wins = sum(r["dog_won"] for r in g)
            roi = sum((r["dog_dec"] - 1) if r["dog_won"] else -1 for r in g) / len(g)
            bt.append([label, b, len(g), wins, f"{100 * wins / len(g):.1f}%", f"{100 * sum(r['mkt_dog'] for r in g) / len(g):.1f}%",
                       f"{100 * sum(r['elo_dog'] for r in g) / len(g):.1f}%", f"{100 * roi:+.1f}%"])
    cov = defaultdict(int)
    for r in te:
        m = min(r["n_dog"], r["n_fav"])
        cov["0" if m == 0 else "1-4" if m < 5 else "5-9" if m < 10 else "10+"] += 1

    md = "## 5. Elo rating from results\n\n"
    md += (f"{len(ms)} singles results from cached fixtures, {ms[0]['t'][:10]} to {ms[-1]['t'][:10]} "
           f"({src['settled']} from settled odds, {src['next_round']} inferred from the next round). "
           f"Tuned on {n_train} results from {BURN_IN} to {SPLIT}: K={k0}, newcomer boost {boost}, tier start gap x{gap}. "
           "No surface (not in the fixtures). Men and women rated separately.\n\n")
    md += "### Probability accuracy for the longshot matches (lower is better)\n\n"
    md += md_table(["set", "model", "n", "log loss", "Brier", "avg dog prob", "dog actual win rate"], mt)
    md += "\n### Paper ROI on the dog (FanDuel entry price) by Elo dog probability (terciles cut on training longshots)\n\n"
    md += md_table(["period", "bucket", "n", "dog wins", "win rate", "market no-vig", "Elo", "flat ROI"], bt)
    md += "\n### Coverage in the test set (fewer prior matches of the two players)\n\n"
    md += md_table(["prior matches", "test longshots"], [[k, cov[k]] for k in ("0", "1-4", "5-9", "10+")])
    open(os.path.join(OUT, "elo.md"), "w", encoding="utf-8").write(md)
    with open(os.path.join(OUT, "elo_longshots.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    print(md)


if __name__ == "__main__":
    main()
