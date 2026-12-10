"""Research only: Elo seeded from the Sackmann archive (2023 to June 2026), continued on OddsPapi results from Oct 1,
then checked against the FanDuel market on the backtest longshots. Writes out/elo_seeded.md and
out/elo_seeded_longshots.csv. Does not touch lowtier.py, the tracking logs or the dashboard.

  python analysis/elo_seeded.py            # downloads the archive files once (about 60 MB), then runs

Archive: huggingface.co/datasets/Aneeshers/tennis-sackmann-archive (copy of Jeff Sackmann's tennis_atp / tennis_wta,
CC BY-NC-SA 4.0). Files go to analysis/data/sackmann/.

Method
- Phase 1 (archive): every singles match 2023-01 to 2026-06 at tour, Challenger/WTA 125, qualifying and ITF level,
  men and women separately, walkovers dropped. Everyone starts at 1500. K = c * 250 / (n + 5) ** 0.4, where n is
  the player's matches so far (FiveThirtyEight-style, so new players move fast and established ones slowly).
- Phase 2 (OddsPapi, from 2026-10-01): same results as analysis/elo.py (build_matches), same K rule, players matched
  to the archive by name (accents, case and word order ignored). A player not in the archive starts at a percentile
  of the archive ratings of players at that tier in 2026 (tuned).
- Tuning (c and the newcomer percentile) uses log loss on OddsPapi results from 2026-10-15 to 2026-11-15 only; the
  longshot results are reported for 2026-11-15 onward, as in elo.py. Ratings used for a match are always from before it.
"""
import csv, math, os, sys, time, urllib.request
from collections import defaultdict

from common import OUT, HERE, backtest_rows, band, fixtures, hist_cache, md_table
import elo as base  # existing unseeded model: build_matches, run, pkey, logit, SPLIT, BURN_IN, START

DATA = os.path.join(HERE, "data", "sackmann")
SRC = "https://huggingface.co/datasets/Aneeshers/tennis-sackmann-archive/resolve/main/"
YEARS = (2023, 2024, 2025, 2026)
KINDS = {"M": ("atp/atp_matches_{y}.csv", "atp/atp_matches_qual_chall_{y}.csv", "atp/atp_matches_futures_{y}.csv"),
         "W": ("wta/wta_matches_{y}.csv", "wta/wta_matches_qual_itf_{y}.csv")}
ROUND = {"Q1": 0, "Q2": 1, "Q3": 2, "Q4": 3, "ER": 4, "R128": 5, "R64": 6, "R32": 7, "R16": 8, "RR": 8, "QF": 9,
         "SF": 10, "BR": 11, "F": 12}
# OddsPapi category -> archive tourney_level values whose 2026 players set the newcomer start rating
TIER_LEVELS = {"ITF Men": {"15", "25"}, "ITF Women": {"15", "35", "50", "75", "100"}, "Challenger": {"C"},
               "WTA 125K": {"C"}, "ATP": {"A", "G", "M", "F"}, "WTA": {"P", "PM", "I", "G", "F"},
               "UTR Men": {"15"}, "UTR Women": {"15"}}


def download():
    os.makedirs(DATA, exist_ok=True)
    for g, pats in KINDS.items():
        for y in YEARS:
            for p in pats:
                rel = p.format(y=y)
                dst = os.path.join(DATA, os.path.basename(rel))
                if os.path.exists(dst) and os.path.getsize(dst) > 0:
                    continue
                print(f"  downloading {rel}", flush=True)
                req = urllib.request.Request(SRC + rel, headers={"User-Agent": "tennis-longshots research"})
                with urllib.request.urlopen(req, timeout=120) as r:
                    data = r.read()
                open(dst + ".part", "wb").write(data)
                os.replace(dst + ".part", dst)


def load_archive():
    """Archive singles matches in play order: dicts with g, a (winner key), b (loser key), date, level."""
    ms = []
    for g, pats in KINDS.items():
        for y in YEARS:
            for p in pats:
                fn = os.path.join(DATA, os.path.basename(p.format(y=y)))
                for r in csv.DictReader(open(fn, encoding="utf-8", errors="replace")):
                    sc = (r.get("score") or "").upper()
                    if not sc or "W/O" in sc or "WALKOVER" in sc or "DEF" in sc:
                        continue
                    a, b = base.pkey(r.get("winner_name") or ""), base.pkey(r.get("loser_name") or "")
                    if not a or not b or a == b:
                        continue
                    try:
                        num = int(r.get("match_num") or 0)
                    except ValueError:
                        num = 0
                    ms.append({"g": g, "a": a, "b": b, "date": r["tourney_date"], "level": r.get("tourney_level", ""),
                               "o": (r["tourney_date"], r.get("tourney_id", ""), ROUND.get(r.get("round"), 6), num)})
    ms.sort(key=lambda m: m["o"])
    return ms


def kf(c, n):
    return c * 250 / (n + 5) ** 0.4


def seed(arch, c):
    R, N = {}, defaultdict(int)
    tier_pool = defaultdict(set)  # tourney_level -> players seen in 2026
    for m in arch:
        ka, kb = (m["g"], m["a"]), (m["g"], m["b"])
        ra, rb = R.setdefault(ka, 1500.0), R.setdefault(kb, 1500.0)
        pa = 1 / (1 + 10 ** ((rb - ra) / 400))
        R[ka] += kf(c, N[ka]) * (1 - pa)
        R[kb] -= kf(c, N[kb]) * (1 - pa)
        N[ka] += 1; N[kb] += 1
        if m["date"] >= "20260101":
            tier_pool[(m["g"], m["level"])].update((ka, kb))
    return R, N, tier_pool


def starts(R, tier_pool, pct):
    out = {}
    for cat, levels in TIER_LEVELS.items():
        g = "W" if ("Women" in cat or "WTA" in cat) else "M"
        vals = sorted({R[k] for lv in levels for k in tier_pool.get((g, lv), ())})
        out[cat] = vals[int(len(vals) * pct / 100)] if vals else 1500.0
    return out


def run(ms, R0, N0, start, c, record=None):
    R, N = dict(R0), defaultdict(int, N0)
    ll, n_ll, all_ll, n_all = 0.0, 0, 0.0, 0
    for m in ms:
        ka, kb = (m["g"], m["a"]), (m["g"], m["b"])
        for k in (ka, kb):
            if k not in R:
                R[k] = start.get(m["cat"], 1500.0)
        pa = 1 / (1 + 10 ** ((R[kb] - R[ka]) / 400))
        if record is not None:
            for i in m["ids"]:
                record[i] = (pa, N[ka], N[kb], m["a"])
        p = pa if m["w"] == 0 else 1 - pa
        if base.BURN_IN <= m["t"] < base.SPLIT:
            ll -= math.log(max(p, 1e-9)); n_ll += 1
        if m["t"] >= base.SPLIT:
            all_ll -= math.log(max(p, 1e-9)); n_all += 1
        s = 1.0 if m["w"] == 0 else 0.0
        R[ka] += kf(c, N[ka]) * (s - pa)
        R[kb] -= kf(c, N[kb]) * (s - pa)
        N[ka] += 1; N[kb] += 1
    return ll / max(n_ll, 1), n_ll, all_ll / max(n_all, 1), n_all


def longshot_rows(pre):
    H, FX = hist_cache(), fixtures()
    rows = {}
    for r in backtest_rows():
        h = H.get(r["match_id"]) or {}
        e = h.get("entry")
        if r["match_id"] not in pre or not e or None in e:
            continue
        dog = 0 if e[0] > e[1] else 1
        pa, na, nb, a_key = pre[r["match_id"]]
        if base.pkey(FX[r["match_id"]].get("participant1Name")) != a_key:
            pa, na, nb = 1 - pa, nb, na
        rows[r["match_id"]] = {"match_id": r["match_id"], "commence": r["commence"], "tier": r["tier"],
                               "band": band(r["dog_price"]), "dog_dec": e[dog], "dog_won": r["result"] == "dog_won",
                               "elo_dog": pa if dog == 0 else 1 - pa, "mkt_dog": (1 / e[dog]) / (1 / e[0] + 1 / e[1]),
                               "n_dog": na if dog == 0 else nb, "n_fav": nb if dog == 0 else na,
                               "period": "test" if r["commence"] >= base.SPLIT else "train"}
    return rows


def ll_of(rs, f):
    return sum(-math.log(max(f(r) if r["dog_won"] else 1 - f(r), 1e-9)) for r in rs) / len(rs)


def blend(w):
    return lambda r: 1 / (1 + math.exp(-((1 - w) * base.logit(r["mkt_dog"]) + w * base.logit(r["elo_dog"]))))


def roi(g):
    return sum((r["dog_dec"] - 1) if r["dog_won"] else -1 for r in g) / len(g) if g else 0.0


def main():
    t0 = time.time()
    download()
    arch = load_archive()
    print(f"archive: {len(arch)} singles matches, {arch[0]['date']} to {arch[-1]['date']} ({time.time() - t0:.0f}s)")
    ms = base.build_matches()
    print(f"OddsPapi: {len(ms)} singles results, {ms[0]['t'][:10]} to {ms[-1]['t'][:10]}")

    # unseeded reference: elo.py's own tuned model, scored on the same test matches
    best0 = min((base.run(ms, k0, bo, gp)[0], k0, bo, gp) for k0 in (16, 24, 32, 48, 64) for bo in (0, 1, 2, 4) for gp in (0, 1, 2))
    pre0 = {}
    base.run(ms, *best0[1:], record=pre0)
    ll0_test = sum(-math.log(max((pre0[m["id"]][0] if m["w"] == 0 else 1 - pre0[m["id"]][0]), 1e-9))
                   for m in ms if m["t"] >= base.SPLIT) / max(1, sum(m["t"] >= base.SPLIT for m in ms))

    grid = []
    seeds = {}
    for c in (0.6, 0.8, 1.0, 1.3, 1.6):
        seeds[c] = seed(arch, c)
        R, N, pool = seeds[c]
        for pct in (10, 25, 40, 50):
            st = starts(R, pool, pct)
            ll, n_tr, ll_te, n_te = run(ms, R, N, st, c)
            grid.append((ll, c, pct, n_tr, ll_te, n_te))
    grid.sort()
    ll, c, pct, n_tr, ll_te, n_te = grid[0]
    R, N, pool = seeds[c]
    st = starts(R, pool, pct)
    print(f"best: c={c}, newcomer percentile {pct}, train log loss {ll:.4f} (n={n_tr}); test log loss {ll_te:.4f} (n={n_te})")

    # how many OddsPapi players the archive knows
    seen_p, known = set(), set()
    for m in ms:
        for k in ((m["g"], m["a"]), (m["g"], m["b"])):
            seen_p.add((m["cat"], k))
            if k in R:
                known.add((m["cat"], k))
    cov_cat = defaultdict(lambda: [0, 0])
    for cat, k in seen_p:
        cov_cat[cat][1] += 1
        cov_cat[cat][0] += (cat, k) in known

    pre = {}
    run(ms, R, N, st, c, record=pre)
    rows = longshot_rows(pre)
    rows0 = longshot_rows(pre0)
    ids = [i for i in rows if i in rows0]
    tr = [rows[i] for i in ids if rows[i]["period"] == "train" and rows[i]["commence"] >= base.BURN_IN]
    te = [rows[i] for i in ids if rows[i]["period"] == "test"]
    te_cov = [r for r in te if r["n_dog"] >= 20 and r["n_fav"] >= 20]
    w_best = min((ll_of(tr, blend(w / 20)), w / 20) for w in range(0, 21))[1]

    def metrics(rs, label):
        out = []
        r0 = [rows0[r["match_id"]] for r in rs]
        for name, f, src in (("market (FD no-vig at entry)", lambda r: r["mkt_dog"], rs),
                             ("Elo, unseeded (elo.py)", lambda r: r["elo_dog"], r0),
                             ("Elo, seeded", lambda r: r["elo_dog"], rs),
                             (f"blend market + seeded Elo (Elo weight {w_best:.2f})", blend(w_best), rs)):
            out.append([label, name, len(src), f"{ll_of(src, f):.4f}", f"{sum((f(r) - r['dog_won']) ** 2 for r in src) / len(src):.4f}",
                        f"{100 * sum(f(r) for r in src) / len(src):.1f}%", f"{100 * sum(r['dog_won'] for r in src) / len(src):.1f}%"])
        return out

    mt = metrics(tr, "train longshots") + metrics(te, "test longshots") + metrics(te_cov, "test, both players 20+ rated matches")

    # Where Elo disagrees with the market: bucket by logit(Elo) - logit(market), cut points from training longshots.
    def edge(r):
        return base.logit(r["elo_dog"]) - base.logit(r["mkt_dog"])
    q = sorted(edge(r) for r in tr)
    c1, c2 = q[len(q) // 3], q[2 * len(q) // 3]
    names = ("Elo below market (low third)", "middle third", "Elo above market (top third)")

    def bucket(r):
        return names[0] if edge(r) < c1 else names[1] if edge(r) < c2 else names[2]
    bt = []
    for label, rs in (("train", tr), ("test", te), ("test, 20+ rated", te_cov)):
        for b in names:
            g = [r for r in rs if bucket(r) == b]
            if g:
                wins = sum(r["dog_won"] for r in g)
                bt.append([label, b, len(g), wins, f"{100 * wins / len(g):.1f}%", f"{100 * sum(r['mkt_dog'] for r in g) / len(g):.1f}%",
                           f"{100 * sum(r['elo_dog'] for r in g) / len(g):.1f}%", f"{100 * roi(g):+.1f}%"])
    # Elo says the dog is at least 1.5x as likely as the market does (the bet a model like this would suggest)
    pk = []
    for label, rs in (("train", tr), ("test", te)):
        for mult in (1.5, 2.0):
            g = [r for r in rs if r["elo_dog"] >= mult * r["mkt_dog"]]
            if g:
                pk.append([label, f"Elo >= {mult}x market", len(g), sum(r["dog_won"] for r in g),
                           f"{100 * sum(r['dog_won'] for r in g) / len(g):.1f}%", f"{100 * sum(r['mkt_dog'] for r in g) / len(g):.1f}%",
                           f"{100 * roi(g):+.1f}%"])
    covn = defaultdict(int)
    for r in te:
        m = min(r["n_dog"], r["n_fav"])
        covn["0" if m == 0 else "1-4" if m < 5 else "5-19" if m < 20 else "20+"] += 1

    md = "## Elo seeded from the Sackmann archive (research only, not used for picks)\n\n"
    md += (f"Archive: {len(arch)} singles matches, {arch[0]['date'][:4]}-{arch[0]['date'][4:6]} to {arch[-1]['date'][:4]}-{arch[-1]['date'][4:6]} "
           f"(tour, Challenger/WTA 125, qualifying, ITF). OddsPapi: {len(ms)} results from {ms[0]['t'][:10]} to {ms[-1]['t'][:10]}. "
           f"Tuned on OddsPapi results {base.BURN_IN} to {base.SPLIT}: K = {c} x 250/(n+5)^0.4, newcomers start at the "
           f"{pct}th percentile of 2026 archive ratings for their tier.\n\n")
    md += (f"All OddsPapi results from {base.SPLIT} on (n={n_te}): log loss seeded {ll_te:.4f} vs unseeded {ll0_test:.4f} "
           "(coin flip is 0.6931).\n\n")
    md += "### OddsPapi players found in the archive\n\n"
    md += md_table(["tier", "players", "in archive", "share"],
                   [[k, v[1], v[0], f"{100 * v[0] / v[1]:.0f}%"] for k, v in sorted(cov_cat.items(), key=lambda x: -x[1][1])])
    md += "\n### Probability accuracy on the longshot matches (lower is better)\n\n"
    md += md_table(["set", "model", "n", "log loss", "Brier", "avg dog prob", "dog actual win rate"], mt)
    md += "\n### Paper ROI on the dog (FanDuel entry price) by Elo vs market (terciles cut on training longshots)\n\n"
    md += md_table(["period", "bucket", "n", "dog wins", "win rate", "market no-vig", "Elo", "flat ROI"], bt)
    md += "\n### Paper ROI when Elo rates the dog well above the market\n\n"
    md += md_table(["period", "rule", "n", "dog wins", "win rate", "market no-vig", "flat ROI"], pk)
    md += "\n### Rated history in the test set (fewer of the two players)\n\n"
    md += md_table(["rated matches", "test longshots"], [[k, covn[k]] for k in ("0", "1-4", "5-19", "20+")])
    md += "\nTuning grid (top 5): " + "; ".join(f"c={g[1]} pct={g[2]} ll={g[0]:.4f}" for g in grid[:5]) + "\n"
    open(os.path.join(OUT, "elo_seeded.md"), "w", encoding="utf-8").write(md)
    with open(os.path.join(OUT, "elo_seeded_longshots.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(next(iter(rows.values())).keys())); w.writeheader(); w.writerows(rows.values())
    print(md)
    print(f"done in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    sys.exit(main())
