"""v2 + early-season blending (the NBA model's "lean on last season, shift toward this season").

For each stat, the projection input is   (n * this_season_avg + k * last_season_avg) / (n + k)
where n = games played this season before the game. k is small for stable usage numbers (they
switch to this season's role fast) and large for noisy efficiency numbers (yards per carry, catch
rate, TD rate), which take many games to mean anything.
"""
import os, sys
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import props2 as Q

# (name, numerator column, denominator column or None for per-game, k)
BLEND = [("snap_pct", "snap_pct", None, 1.5), ("target_share", "target_share", None, 1.5),
         ("carry_share", "carry_share", None, 1.5), ("attempts", "attempts", None, 1.5),
         ("carries", "carries", None, 2.0), ("targets", "targets", None, 2.0),
         ("ypc", "rushing_yards", "carries", 8.0), ("ypt", "receiving_yards", "targets", 6.0),
         ("catch_rate", "receptions", "targets", 6.0), ("ypa", "passing_yards", "attempts", 5.0),
         ("cmp_pct", "completions", "attempts", 5.0), ("pass_td_rate", "passing_tds", "attempts", 10.0),
         ("td_per_touch", "tds", "touches", 12.0)]

def add_blends(d):
    d = d.sort_values(["player_id", "season", "week"]).reset_index(drop=True)
    g = d.groupby(["player_id", "season"])
    played = d.is_future.eq(0).astype(float)
    n = g.cumcount().astype(float)  # games earlier this season
    cols = sorted({c for _, a, b, _ in BLEND for c in (a, b) if c})
    cur, prior = {}, {}
    tot = d.groupby(["player_id", "season"])[cols].sum(min_count=1)
    gp = d[d.is_future == 0].groupby(["player_id", "season"]).size().rename("gp")
    last = tot.join(gp).reset_index(); last["season"] += 1
    last = d[["player_id", "season"]].merge(last, on=["player_id", "season"], how="left")
    for c in cols:
        cur[c] = g[c].cumsum() - d[c].fillna(0)  # sum before this game
        prior[c] = last[c]
    for name, a, b, k in BLEND:
        if b is None:
            c_avg = cur[a] / n.replace(0, np.nan)
            p_avg = prior[a] / last.gp
        else:
            c_avg = cur[a] / cur[b].where(cur[b] > 0)
            p_avg = prior[a] / prior[b].where(prior[b] > 0)
            k = k * (1 if b != "attempts" else 1)
        nn = n if b is None else n  # games as the unit of evidence
        both = (nn * c_avg.fillna(0) + k * p_avg.fillna(0)) / (nn * c_avg.notna() + k * p_avg.notna()).replace(0, np.nan)
        d[f"bl_{name}"] = both
    d["bl_rush_yds"] = d.bl_carries * d.bl_ypc
    d["bl_rec"] = d.bl_targets * d.bl_catch_rate
    d["bl_rec_yds"] = d.bl_targets * d.bl_ypt
    d["bl_pass_yds"] = d.bl_attempts * d.bl_ypa
    d["bl_season_games"] = n
    return d

NEW4 = [f"bl_{b[0]}" for b in BLEND] + ["bl_rush_yds", "bl_rec", "bl_rec_yds", "bl_pass_yds", "bl_season_games"]
FEATS4 = Q.FEATS2 + NEW4

class PropModel4(Q.PropModel2):
    def _gbm(self, tr):
        return HistGradientBoostingRegressor(loss="poisson", max_iter=400, learning_rate=0.04,
                                             max_leaf_nodes=20, min_samples_leaf=60, l2_regularization=1.0,
                                             random_state=0).fit(tr[FEATS4], tr[self.stat].clip(lower=0))
    def fit(self, tr, calib):
        cm = self._gbm(tr)
        cp = cm.predict(calib[FEATS4]); y = calib[self.stat].values
        self.cpred, self.ratios = cp, y / np.maximum(cp, 1e-6)
        self.cpos = calib.position.values
        self.cbins = np.quantile(cp, np.linspace(0, 1, 9))
        if self.market in Q.COUNT:
            mu = np.maximum(cp, 0.1)
            self.r = 1 / max(((y - mu) ** 2 - mu).sum() / (mu ** 2).sum(), 1e-3)
        self.gbm = self._gbm(pd.concat([tr, calib]))
        return self
    def predict(self, d):
        return self.gbm.predict(d[FEATS4])
