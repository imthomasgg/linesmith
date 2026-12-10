"""Props model v3: v2 plus a recalibrated reaction to injury news.

 1. Redistribute vacated volume: when players are listed Out/Doubtful, their recent carry and
    target shares are handed to healthy teammates AT THE SAME POSITION in proportion to those
    teammates' own recent shares. That gives each player an injury-adjusted share, and from it
    expected carries / targets / yards using team volume and the player's own efficiency.
    The gradient-boosted model learns from past injury games how much of that really transfers.
 2. Recency: last-game snap share, carries and targets as extra inputs (on top of 3-game and
    exponentially weighted averages), so a role change shows up after one week.
 3. Stage 2 no longer uses the raw vacated-share inputs (the "overs hit less" adjustment that came
    from ~55 games); it sees only the market, the model's gap to it, and status/depth flags.
"""
import os, sys
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import LogisticRegression

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import props as P, props2 as Q

def features_v3(stats, ctx, d=None):
    d = Q.features_v2(stats, ctx) if d is None else d.copy()
    d["t"] = d.season * 100 + d.week
    grp = d.sort_values(["player_id", "t"]).groupby("player_id")
    d = d.sort_values(["player_id", "t"]).reset_index(drop=True)
    grp = d.groupby("player_id")
    for c in ["snap_pct", "carries", "targets", "carry_share", "target_share"]:
        d[f"{c}_last"] = grp[c].shift(1)

    # --- each Out/Doubtful player's share going into the week, by position
    inj = Q.injuries()
    pos = d.groupby("player_id").position.last()
    out = inj[inj.report_status.isin(["Out", "Doubtful"])][["season", "week", "team", "player_id"]].copy()
    out["position"] = out.player_id.map(pos)
    out = out[out.position.isin(["RB", "WR", "TE", "QB"])]
    out["t"] = out.season * 100 + out.week
    post = d[d.is_future == 0][["player_id", "t", "target_share", "carry_share"]].sort_values(["player_id", "t"])
    for c in ["target_share", "carry_share"]:
        post[c + "_post"] = post.groupby("player_id")[c].transform(lambda x: x.fillna(0).ewm(halflife=3).mean())
    out = pd.merge_asof(out.sort_values("t"), post[["player_id", "t", "target_share_post", "carry_share_post"]].sort_values("t"),
                        on="t", by="player_id", allow_exact_matches=False)
    vac = out.groupby(["season", "week", "team", "position"])[["target_share_post", "carry_share_post"]].sum().reset_index()
    vac.columns = ["season", "week", "team", "position", "vac_tgt_pos", "vac_car_pos"]
    d = d.merge(vac, on=["season", "week", "team", "position"], how="left")
    d[["vac_tgt_pos", "vac_car_pos"]] = d[["vac_tgt_pos", "vac_car_pos"]].fillna(0)

    # --- hand it to healthy same-position teammates in proportion to their own shares
    healthy = d.out == 0
    cs, ts = d.carry_share_ewm.fillna(0).clip(lower=0.01), d.target_share_ewm.fillna(0).clip(lower=0.005)
    key = [d.season, d.week, d.team, d.position]
    d["_cs"], d["_ts"] = cs.where(healthy, 0), ts.where(healthy, 0)
    tot_cs = d.groupby(["season", "week", "team", "position"])._cs.transform("sum")
    tot_ts = d.groupby(["season", "week", "team", "position"])._ts.transform("sum")
    d["inherit_carry_share"] = np.where(healthy, d.vac_car_pos * d._cs / tot_cs.replace(0, np.nan), 0)
    d["inherit_target_share"] = np.where(healthy, d.vac_tgt_pos * d._ts / tot_ts.replace(0, np.nan), 0)
    d[["inherit_carry_share", "inherit_target_share"]] = d[["inherit_carry_share", "inherit_target_share"]].fillna(0)
    return add_adjusted(d).drop(columns=["_cs", "_ts"])

def add_adjusted(d):
    """Injury-adjusted volume: current share plus inherited share, capped at realistic maxima."""
    d["adj_carry_share"] = (d.carry_share_ewm.fillna(0) + d.inherit_carry_share).clip(upper=0.85)
    d["adj_target_share"] = (d.target_share_ewm.fillna(0) + d.inherit_target_share).clip(upper=0.40)
    team_rush = (d.t_plays_ewm - d.t_dropbacks_ewm).clip(lower=10)
    team_pass = d.t_dropbacks_ewm.clip(lower=15)
    ypc = (d.rushing_yards_ewm / d.carries_ewm.where(d.carries_ewm > 0.5)).clip(2, 7).fillna(4.2)
    ypt = (d.receiving_yards_ewm / d.targets_ewm.where(d.targets_ewm > 0.5)).clip(3, 14).fillna(7.5)
    cr = (d.receptions_ewm / d.targets_ewm.where(d.targets_ewm > 0.5)).clip(0.3, 0.95).fillna(0.65)
    d["adj_carries"] = d.adj_carry_share * team_rush
    d["adj_rush_yds"] = d.adj_carries * ypc
    d["adj_targets"] = d.adj_target_share * team_pass * 0.88
    d["adj_rec"] = d.adj_targets * cr
    d["adj_rec_yds"] = d.adj_targets * ypt
    d["adj_rush_rec_yds"] = d.adj_rush_yds + d.adj_rec_yds
    return d

def big_injury_spot(d):
    """Player inherits >=10% carry share or >=5% target share from Out/Doubtful teammates."""
    return ((d.inherit_carry_share >= 0.10) | (d.inherit_target_share >= 0.05)).values

NEW3 = (["snap_pct_last", "carries_last", "targets_last", "carry_share_last", "target_share_last",
         "vac_tgt_pos", "vac_car_pos", "inherit_carry_share", "inherit_target_share", "adj_carry_share",
         "adj_target_share", "adj_carries", "adj_rush_yds", "adj_targets", "adj_rec", "adj_rec_yds", "adj_rush_rec_yds"])
FEATS3 = Q.FEATS2 + NEW3

class PropModel3(Q.PropModel2):
    def _gbm(self, tr):
        return HistGradientBoostingRegressor(loss="poisson", max_iter=400, learning_rate=0.04,
                                             max_leaf_nodes=20, min_samples_leaf=60, l2_regularization=1.0,
                                             random_state=0).fit(tr[FEATS3], tr[self.stat].clip(lower=0))

    def fit(self, tr, calib):
        # same as v2 but with FEATS3
        cm = self._gbm(tr)
        cp = cm.predict(calib[FEATS3]); y = calib[self.stat].values
        self.cpred, self.ratios = cp, y / np.maximum(cp, 1e-6)
        self.cpos = calib.position.values
        self.cbins = np.quantile(cp, np.linspace(0, 1, 9))
        if self.market in Q.COUNT:
            mu = np.maximum(cp, 0.1)
            self.r = 1 / max(((y - mu) ** 2 - mu).sum() / (mu ** 2).sum(), 1e-3)
        self.gbm = self._gbm(pd.concat([tr, calib]))
        return self

    def predict(self, d):
        return self.gbm.predict(d[FEATS3])

S2_3 = ["l_mkt", "l_gap", "z_gap", "questionable", "dr1", "games_missed"]

class Stage2v3(Q.Stage2):
    def fit(self, df):
        y = (df.actual > df.line).astype(int)
        self.m = LogisticRegression(C=0.5, max_iter=2000).fit(Q.stage2_frame(df)[S2_3], y)
        return self
    def predict(self, df):
        return self.m.predict_proba(Q.stage2_frame(df)[S2_3])[:, 1]
