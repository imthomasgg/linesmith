"""Real-line backtest: props model v2 vs v1, season-by-season walk-forward.

Stage 1 (v2 projection) for season S: trained on seasons < S-1, distribution calibrated on S-1.
Stage 2 (gap to market) for season S: trained on props from earlier seasons only, so it is
tested on 2024-2026 (2023 has no earlier props to learn from).

  python backtest_v2.py   (run backtest_props.py first: it produces the v1 results it compares to)
"""
import os, sys
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import props as P, props2 as Q
from backtest_props import load_lines

def pay(o):
    o = np.asarray(o, float); return np.where(o < 0, 100 / np.abs(o), o / 100)

def grade(df, pcol):
    """Pick the side the probability favours vs the market; return per-bet result and profit."""
    over = df[pcol] >= df.p_mkt
    edge = np.where(over, df[pcol] - df.p_mkt, df.p_mkt - df[pcol])
    res = np.sign(df.actual - df.line) * np.where(over, 1, -1)
    out = pd.DataFrame({"edge": edge, "result": res, "side": np.where(over, "over", "under")}, index=df.index)
    for k in ("med", "best"):
        price = np.where(over, df[f"over_{k}"], df[f"under_{k}"]).astype(float)
        out[f"profit_{k}"] = np.where(res > 0, pay(price), np.where(res < 0, -1.0, 0.0))
        out.loc[np.isnan(price), f"profit_{k}"] = np.nan
    return out

def summarize(df, pcol, label, lo=0.03, hi=0.15):
    g = grade(df, pcol); g["market"] = df.market; g["season"] = df.season
    b = g[(g.edge >= lo) & (g.edge < hi) & g.profit_med.notna()]
    def agg(x):
        w, l = (x.result > 0).sum(), (x.result < 0).sum()
        return pd.Series({"bets": len(x), "win_pct": w / max(w + l, 1),
                          "roi_med": x.profit_med.mean(), "roi_best": x.profit_best.mean()})
    by_m = b.groupby("market").apply(agg); by_m["model"] = label
    by_s = b.groupby("season").apply(agg); by_s["model"] = label
    tot = agg(b).to_frame().T; tot["model"] = label
    return by_m, by_s, tot

def main():
    stats, ctx = P.load_stats(), P.game_context()
    cache = "/tmp/feat_v2.pkl"
    d = pd.read_pickle(cache) if os.path.exists(cache) else Q.features_v2(stats, ctx)
    hist = d[d.is_future == 0].copy()
    lines = load_lines()

    # ---- stage 1 walk-forward on every season with props
    rows = []
    for S in sorted(lines.season.unique()):
        ls = lines[lines.season == S]
        for mk in P.MARKETS:
            m = Q.PropModel2(mk)
            e = m.eligible(hist)
            tr, ca = e[e.season < S - 1], e[e.season == S - 1]
            m.fit(tr, ca)
            cand = e[e.season == S]
            cand = cand[~((cand.position == "QB") & (cand.attempts_ewm < 20))]
            lc = ["game_id", "key", "player", "line", "over_med", "under_med", "over_best", "under_best"]
            j = ls[ls.market == mk][lc].merge(cand, on=["game_id", "key"])
            if j.empty:
                continue
            proj = m.predict(j)
            p = m.p_over(proj, j.line.values, j.position.values)
            po = j.over_med.map(P.american_to_prob)
            pu = j.under_med.map(lambda x: P.american_to_prob(x) if pd.notna(x) else np.nan)
            r = j[["game_id", "player", "line", "over_med", "under_med", "over_best", "under_best",
                   "vac_target_share", "vac_carry_share", "vac_rz_share", "questionable", "depth_rank",
                   "snap_trend", "games_missed"]].copy()
            r["season"], r["market"], r["proj"], r["p_s1"] = S, mk, proj, p
            r["p_mkt"] = np.where(pu.notna(), po / (po + pu), po / 1.07)
            r["actual"] = j[m.stat].values
            rows.append(r)
    r = pd.concat(rows, ignore_index=True)
    r = r[r.under_med.notna()]  # two-sided props only (needed for a fair market probability)

    # ---- stage 2: learn the gap to the market from earlier seasons' props, per market
    r["p_v2"] = np.nan
    for S in sorted(r.season.unique()):
        for mk in r.market.unique():
            tr = r[(r.season < S) & (r.market == mk) & (r.actual != r.line)]
            te = (r.season == S) & (r.market == mk)
            if len(tr) < 300 or not te.any():
                continue
            r.loc[te, "p_v2"] = Q.Stage2().fit(tr).predict(r[te])

    # ---- v1 probabilities on the same props
    v1 = pd.read_csv(os.path.join(HERE, "props_realline_bets.csv"))[["game_id", "player", "market", "p_model"]]
    r = r.merge(v1.rename(columns={"p_model": "p_v1"}), on=["game_id", "player", "market"], how="left")
    r.to_csv(os.path.join(HERE, "props_v2_bets.csv"), index=False)

    # ---- compare on identical rows: 2024-2026, all three probabilities present
    c = r[r.p_v2.notna() & r.p_v1.notna() & (r.actual != r.line)].copy()
    y = (c.actual > c.line).astype(float)
    acc = []
    for mk, g in c.groupby("market"):
        yy = (g.actual > g.line).astype(float)
        ll = lambda p: -np.mean(yy * np.log(np.clip(p, 1e-4, 1)) + (1 - yy) * np.log(np.clip(1 - p, 1e-4, 1)))
        acc.append(dict(market=mk, n=len(g),
                        brier_market=((g.p_mkt - yy) ** 2).mean(), brier_v1=((g.p_v1 - yy) ** 2).mean(),
                        brier_v2_stage1=((g.p_s1 - yy) ** 2).mean(), brier_v2=((g.p_v2 - yy) ** 2).mean(),
                        logloss_market=ll(g.p_mkt), logloss_v2=ll(g.p_v2)))
    acc = pd.DataFrame(acc)

    parts = [summarize(c, col, lab) for col, lab in (("p_v1", "v1"), ("p_s1", "v2 stage 1"), ("p_v2", "v2"))]
    by_m = pd.concat([p[0] for p in parts]).reset_index()
    by_s = pd.concat([p[1] for p in parts]).reset_index()
    tot = pd.concat([p[2] for p in parts])

    # calibration of v2 (2024-26): predicted vs actual over rate by bin
    c["bin"] = pd.cut(c.p_v2, [0, .35, .4, .45, .5, .55, .6, .65, 1])
    cal = c.groupby("bin").agg(n=("p_v2", "size"), predicted=("p_v2", "mean"),
                               actual=("actual", lambda a: (a > c.loc[a.index, "line"]).mean()))

    # edge thresholds for v2
    thr = []
    for lo in (0.02, 0.03, 0.05, 0.08):
        g = grade(c, "p_v2"); b = g[(g.edge >= lo) & g.profit_med.notna()]
        w, l = (b.result > 0).sum(), (b.result < 0).sum()
        thr.append(dict(min_edge=lo, bets=len(b), win_pct=w / max(w + l, 1), roi_med=b.profit_med.mean(),
                        roi_best=b.profit_best.mean(), share_unders=(b.side == "under").mean()))
    thr = pd.DataFrame(thr)

    pd.set_option("display.width", 220)
    f = lambda x: x.round(4).to_string(index=False)
    print("\nAccuracy on identical props 2024-26 (lower is better):\n", f(acc))
    print("\nBets with 3-15% edge, by market:\n", f(by_m))
    print("\nBy season:\n", f(by_s))
    print("\nTotals:\n", f(tot))
    print("\nv2 calibration:\n", cal.round(3).to_string())
    print("\nv2 by minimum edge:\n", f(thr))
    with pd.ExcelWriter(os.path.join(HERE, "props_v2_backtest.xlsx")) as xw:
        acc.to_excel(xw, sheet_name="accuracy", index=False); by_m.to_excel(xw, sheet_name="by_market", index=False)
        by_s.to_excel(xw, sheet_name="by_season", index=False); tot.to_excel(xw, sheet_name="totals", index=False)
        cal.reset_index().astype({"bin": str}).to_excel(xw, sheet_name="calibration", index=False); thr.to_excel(xw, sheet_name="edge_thresholds", index=False)

if __name__ == "__main__":
    main()
