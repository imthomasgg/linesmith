"""Backtest v3 (injury-volume recalibration) against v2 on identical props, 2024-2026.

v3 changes: vacated carries/targets of Out/Doubtful players are handed to healthy teammates at the
same position (in proportion to their own shares, capped), last-game snap share and usage are
features, and the stage-2 'vacated volume' adjustment is dropped.

Both models are refit here season-by-season (stage 1 trained on < S-1, calibrated on S-1; stage 2
trained on earlier seasons' props only), so the comparison is like for like.

  python backtest_v3.py
"""
import glob, os, sys
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import props as P, props2 as Q, props3 as R
from backtest_props import load_lines
from backtest_v2 import grade
from scan_live import payout, PICK_MARKETS

KEEP = ["game_id", "player", "position", "vac_target_share", "vac_carry_share", "vac_rz_share", "questionable",
        "depth_rank", "snap_trend", "games_missed", "inherit_carry_share", "inherit_target_share"]

def big(df):
    """Spots where an injury hands this player meaningful volume."""
    return (df.inherit_carry_share >= 0.10) | (df.inherit_target_share >= 0.05)

def fd_lines(lines):
    fd = pd.concat(pd.read_csv(f) for f in glob.glob(os.path.join(HERE, "data", "odds", "hist_20??_fanduel.csv")))
    fd = fd.merge(lines[["event_id", "game_id", "season"]].drop_duplicates(), on="event_id")
    fd["key"] = fd.player.map(P.norm)
    fd = fd.dropna(subset=["over", "under"]).drop_duplicates(["game_id", "market", "key", "line"])
    cons = lines[lines.under_med.notna()].copy()
    po, pu = cons.over_med.map(P.american_to_prob), cons.under_med.map(P.american_to_prob)
    cons["p_mkt"] = po / (po + pu)
    return fd.merge(cons[["game_id", "market", "key", "line", "p_mkt"]].rename(columns={"line": "c_line"}),
                    on=["game_id", "market", "key"])

def main():
    cache = "/tmp/feat_v3.pkl"
    d = pd.read_pickle(cache) if os.path.exists(cache) else R.features_v3(P.load_stats(), P.game_context())
    d = R.add_adjusted(d)  # apply share caps
    hist = d[d.is_future == 0].copy()
    lines = load_lines()
    fd = fd_lines(lines)

    cons_rows, fd_rows, mae_rows = [], [], []
    for S in sorted(lines.season.unique()):
        ls = lines[lines.season == S]
        for mk in P.MARKETS:
            m2, m3 = Q.PropModel2(mk), R.PropModel3(mk)
            e = m2.eligible(hist)
            tr, ca = e[e.season < S - 1], e[e.season == S - 1]
            m2.fit(tr, ca); m3.fit(tr, ca)
            cand = e[e.season == S]
            cand = cand[~((cand.position == "QB") & (cand.attempts_ewm < 20))]
            if S >= 2024:  # projection error on every eligible player-game
                y = cand[m2.stat].values
                mae_rows.append(pd.DataFrame({"season": S, "market": mk, "big": big(cand).values,
                                              "err_v2": np.abs(m2.predict(cand) - y), "err_v3": np.abs(m3.predict(cand) - y),
                                              "bias_v2": m2.predict(cand) - y, "bias_v3": m3.predict(cand) - y}))
            # consensus lines
            lc = ["game_id", "key", "player", "line", "over_med", "under_med", "over_best", "under_best"]
            j = ls[ls.market == mk][lc].merge(cand, on=["game_id", "key"])
            if not j.empty:
                r = j[KEEP + ["line", "over_med", "under_med", "over_best", "under_best"]].copy()
                po = j.over_med.map(P.american_to_prob)
                pu = j.under_med.map(lambda x: P.american_to_prob(x) if pd.notna(x) else np.nan)
                r["p_mkt"] = np.where(pu.notna(), po / (po + pu), po / 1.07)
                r["season"], r["market"], r["actual"] = S, mk, j[m2.stat].values
                for tag, m in (("v2", m2), ("v3", m3)):
                    r[f"proj_{tag}"] = m.predict(j)
                    r[f"p_s1_{tag}"] = m.p_over(r[f"proj_{tag}"].values, j.line.values, j.position.values)
                cons_rows.append(r)
            # FanDuel lines
            jf = fd[(fd.season == S) & (fd.market == mk)].drop(columns="season").merge(cand, on=["game_id", "key"])
            if not jf.empty:
                f = jf[KEEP + ["line", "c_line", "over", "under"]].copy()
                f["season"], f["market"], f["actual"] = S, mk, jf[m2.stat].values
                for tag, m in (("v2", m2), ("v3", m3)):
                    proj = m.predict(jf)
                    p_fd = m.p_over(proj, jf.line.values, jf.position.values)
                    p_c = m.p_over(proj, jf.c_line.values, jf.position.values)
                    f[f"proj_{tag}"], f[f"p_s1_{tag}"] = proj, p_fd
                    f[f"p_mkt_{tag}"] = np.clip(jf.p_mkt.values + (p_fd - p_c), 0.02, 0.98)
                fd_rows.append(f)
        print("done", S, flush=True)

    c = pd.concat(cons_rows, ignore_index=True)
    c = c[c.under_med.notna()].reset_index(drop=True)
    fdr = pd.concat(fd_rows, ignore_index=True)
    mae = pd.concat(mae_rows, ignore_index=True)

    # ---- stage 2 per model, trained on earlier seasons only
    def s2_frame(df, tag, pm="p_mkt"):
        x = df.copy(); x["proj"], x["p_s1"], x["p_mkt"] = df[f"proj_{tag}"], df[f"p_s1_{tag}"], df[pm]
        return x
    for col in ("p_v2", "p_v3"):
        c[col] = np.nan; fdr[col] = np.nan
    for S in (2024, 2025, 2026):
        for mk in P.MARKETS:
            tr = c[(c.season < S) & (c.market == mk) & (c.actual != c.line)]
            if len(tr) < 300:
                continue
            for tag, S2c in (("v2", Q.Stage2), ("v3", R.Stage2v3)):
                s2 = S2c().fit(s2_frame(tr, tag))
                te = (c.season == S) & (c.market == mk)
                if te.any():
                    c.loc[te, f"p_{tag}"] = s2.predict(s2_frame(c[te], tag))
                tf = (fdr.season == S) & (fdr.market == mk)
                if tf.any():
                    fdr.loc[tf, f"p_{tag}"] = s2.predict(s2_frame(fdr[tf], tag, f"p_mkt_{tag}"))
    c.to_csv(os.path.join(HERE, "props_v3_bets.csv"), index=False)

    # ---- 1. projection error
    def mae_tab(g):
        return pd.Series({"player_games": len(g), "mae_v2": g.err_v2.mean(), "mae_v3": g.err_v3.mean(),
                          "bias_v2": g.bias_v2.mean(), "bias_v3": g.bias_v3.mean()})
    proj = pd.concat([mae.groupby("market").apply(mae_tab).assign(subset="all"),
                      mae[mae.big].groupby("market").apply(mae_tab).assign(subset="big injury spots")]).reset_index()

    # ---- 2. consensus-line accuracy and betting, identical props
    t = c[c.p_v2.notna() & c.p_v3.notna() & (c.actual != c.line)].copy()
    t["big"] = big(t)
    def acc(g):
        yy = (g.actual > g.line).astype(float)
        ll = lambda p: -np.mean(yy * np.log(np.clip(p, 1e-4, 1)) + (1 - yy) * np.log(np.clip(1 - p, 1e-4, 1)))
        return pd.Series({"props": len(g), "brier_market": ((g.p_mkt - yy) ** 2).mean(),
                          "brier_v2": ((g.p_v2 - yy) ** 2).mean(), "brier_v3": ((g.p_v3 - yy) ** 2).mean(),
                          "logloss_market": ll(g.p_mkt), "logloss_v2": ll(g.p_v2), "logloss_v3": ll(g.p_v3)})
    accuracy = pd.concat([t.groupby("market").apply(acc).assign(subset="all"),
                          pd.DataFrame([acc(t)], index=["ALL"]).assign(subset="all"),
                          pd.DataFrame([acc(t[t.big])], index=["ALL"]).assign(subset="big injury spots")]).reset_index()

    def bet_tab(df, label, lo=0.03, hi=0.15):
        out = []
        for tag in ("v2", "v3"):
            g = grade(df, f"p_{tag}"); g["market"] = df.market
            b = g[(g.edge >= lo) & (g.edge < hi) & g.profit_med.notna()]
            for mk, x in [("ALL", b)] + list(b.groupby("market")):
                w, l = (x.result > 0).sum(), (x.result < 0).sum()
                out.append(dict(subset=label, model=tag, market=mk, bets=len(x), win_pct=w / max(w + l, 1),
                                roi_med=x.profit_med.mean(), unders=(x.side == "under").mean()))
        return pd.DataFrame(out)
    bets = pd.concat([bet_tab(t, "all"), bet_tab(t[t.big], "big injury spots")])

    # ---- 3. FanDuel, scanner rules
    def fd_grade(df, tag):
        p = df[f"p_{tag}"]
        ev_o = p * payout(df.over) - (1 - p); ev_u = (1 - p) * payout(df.under) - p
        over = ev_o >= ev_u
        x = pd.DataFrame({"market": df.market, "ev": np.where(over, ev_o, ev_u),
                          "edge": np.where(over, p - df[f"p_mkt_{tag}"], df[f"p_mkt_{tag}"] - p),
                          "big": big(df)}, index=df.index)
        x["result"] = np.sign(df.actual - df.line) * np.where(over, 1, -1)
        price = np.where(over, df.over, df.under)
        x["profit"] = np.where(x.result > 0, payout(price), np.where(x.result < 0, -1.0, 0.0))
        return x[(x.edge > 0) & (x.edge < 0.15)]
    ff = fdr[fdr.p_v2.notna() & fdr.p_v3.notna()]
    fdo = []
    for tag in ("v2", "v3"):
        g = fd_grade(ff, tag)
        for lab, mask in (("EV>=3%, pick markets", (g.ev >= 0.03) & g.market.isin(PICK_MARKETS)),
                          ("EV>=0%, pick markets (tracker rule)", (g.ev >= 0) & g.market.isin(PICK_MARKETS)),
                          ("EV>=3%, all markets", g.ev >= 0.03),
                          ("EV>=3%, big injury spots, all markets", (g.ev >= 0.03) & g.big)):
            b = g[mask]; w, l = (b.result > 0).sum(), (b.result < 0).sum()
            fdo.append(dict(model=tag, rule=lab, bets=len(b), win_pct=w / max(w + l, 1), roi=b.profit.mean()))
    fdo = pd.DataFrame(fdo)

    pd.set_option("display.width", 220); pd.set_option("display.max_rows", 200)
    r4 = lambda x: x.round(4).to_string(index=False)
    print("\nProjection error, 2024-26:\n", r4(proj))
    print("\nAccuracy on identical consensus props:\n", r4(accuracy))
    print("\nBets 3-15% edge vs consensus:\n", r4(bets))
    print("\nFanDuel rules:\n", r4(fdo))
    with pd.ExcelWriter(os.path.join(HERE, "props_v3_backtest.xlsx")) as xw:
        proj.to_excel(xw, sheet_name="projection_error", index=False)
        accuracy.to_excel(xw, sheet_name="accuracy", index=False)
        bets.to_excel(xw, sheet_name="bets_consensus", index=False)
        fdo.to_excel(xw, sheet_name="fanduel", index=False)

if __name__ == "__main__":
    main()
