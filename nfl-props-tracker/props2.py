"""Props model v2: builds on props.py (v1) with

 1. usage features from play-by-play + snap counts: snap share, route proxy
    (snap share x team dropbacks), targets per route, carry share, red-zone and
    goal-line touches
 2. injury / depth chart / inactive handling: own status, depth rank, games missed,
    and "vacated" target / carry / red-zone share from teammates listed Out or Doubtful
 3. game script and pace: implied points, spread, total, team plays per game,
    pass rate over expected, opponent plays allowed
 4. better outcome distributions: negative binomial for counts, an empirical ratio
    distribution conditioned on projection size AND position for yardage
 5. a second stage that models the gap between the model and the consensus market
    line (trained only on earlier seasons' props)
Walk-forward everywhere: a season is only ever predicted by models trained on earlier seasons.

  python props2.py --odds data/odds/live_<stamp>.csv   score live props with v2
"""
import argparse, glob, os, sys, warnings
import numpy as np
import pandas as pd
from scipy.stats import nbinom, poisson
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import LogisticRegression

warnings.filterwarnings("ignore")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import props as P

NV = os.path.join(HERE, "data", "nv")
REL = "https://github.com/nflverse/nflverse-data/releases/download"
YEARS = range(P.FIRST, P.CUR + 1)

def fetch(refresh=False):
    import urllib.request
    os.makedirs(NV, exist_ok=True)
    for y in YEARS:
        for f in (f"pbp/play_by_play_{y}.parquet", f"snap_counts/snap_counts_{y}.csv",
                  f"injuries/injuries_{y}.csv", f"depth_charts/depth_charts_{y}.csv"):
            p = os.path.join(NV, os.path.basename(f))
            if not os.path.exists(p) or (refresh and y == P.CUR):
                urllib.request.urlretrieve(f"{REL}/{f}", p)

# ------------------------------------------------------------------ raw usage tables
def pbp_usage():
    cols = ["game_id", "posteam", "defteam", "play_type", "qb_dropback", "yardline_100",
            "receiver_player_id", "rusher_player_id", "pass_oe"]
    parts = []
    for y in YEARS:
        p = pd.read_parquet(os.path.join(NV, f"play_by_play_{y}.parquet"), columns=cols)
        parts.append(p[p.play_type.isin(["pass", "run"])])
    p = pd.concat(parts)
    team = p.groupby(["game_id", "posteam"]).agg(
        t_plays=("play_type", "size"), t_dropbacks=("qb_dropback", "sum"),
        t_rushes=("play_type", lambda s: (s == "run").sum()), t_proe=("pass_oe", "mean"),
        t_rz_plays=("yardline_100", lambda s: (s <= 20).sum())).reset_index().rename(columns={"posteam": "team"})
    rz = p[p.yardline_100 <= 20]
    gl = p[p.yardline_100 <= 5]
    def cnt(df, col, name):
        return df.dropna(subset=[col]).groupby(["game_id", col]).size().rename(name).reset_index().rename(columns={col: "player_id"})
    pl = cnt(rz, "receiver_player_id", "rz_targets").merge(cnt(rz, "rusher_player_id", "rz_carries"), how="outer")
    pl = pl.merge(cnt(gl, "rusher_player_id", "gl_carries"), how="outer").merge(cnt(gl, "receiver_player_id", "gl_targets"), how="outer")
    return team, pl.fillna(0)

def snaps():
    s = pd.concat(pd.read_csv(os.path.join(NV, f"snap_counts_{y}.csv"),
                              usecols=["game_id", "player", "team", "offense_pct"]) for y in YEARS)
    s["key"] = s.player.map(P.norm)
    return s.drop(columns="player").drop_duplicates(["game_id", "team", "key"])

def injuries():
    i = pd.concat(pd.read_csv(os.path.join(NV, f"injuries_{y}.csv"),
                              usecols=["season", "week", "team", "gsis_id", "report_status", "game_type"]) for y in YEARS)
    i = i.rename(columns={"gsis_id": "player_id"}).drop_duplicates(["season", "week", "team", "player_id"], keep="last")
    return i

def depth():
    out = []
    for y in YEARS:
        p = os.path.join(NV, f"depth_charts_{y}.csv")
        h = pd.read_csv(p, nrows=1).columns
        if "depth_team" in h:  # weekly format (through 2024)
            d = pd.read_csv(p, usecols=["season", "week", "club_code", "gsis_id", "position", "depth_team", "formation"])
            d = d[(d.formation == "Offense") & d.position.isin(["QB", "RB", "WR", "TE"])]
            d = d.rename(columns={"club_code": "team", "gsis_id": "player_id", "depth_team": "depth_rank"})
            d["depth_rank"] = pd.to_numeric(d.depth_rank, errors="coerce")
            out.append(d.groupby(["season", "week", "team", "player_id"]).depth_rank.min().reset_index())
        else:  # timestamped snapshots (2025+): use the last snapshot before each game
            d = pd.read_csv(p, usecols=["dt", "team", "gsis_id", "pos_abb", "pos_rank"])
            d = d[d.pos_abb.isin(["QB", "RB", "WR", "TE"])]
            d["date"] = pd.to_datetime(d.dt).dt.tz_localize(None).dt.normalize()
            d = d.sort_values("dt").groupby(["date", "team", "gsis_id"]).pos_rank.min().reset_index()
            g = pd.read_csv(os.path.join(HERE, "data", "games.csv"), usecols=["season", "week", "gameday", "home_team", "away_team"])
            g = g[g.season == y]
            gt = pd.concat([g.rename(columns={"home_team": "team"})[["season", "week", "gameday", "team"]],
                            g.rename(columns={"away_team": "team"})[["season", "week", "gameday", "team"]]])
            gt["date"] = pd.to_datetime(gt.gameday)
            rows = []
            for t, dt_ in d.groupby("team"):
                snaps_ = sorted(dt_.date.unique())
                for r in gt[gt.team == t].itertuples():
                    prior = [s for s in snaps_ if s < r.date]
                    if not prior:
                        continue
                    x = dt_[dt_.date == prior[-1]]
                    rows.append(pd.DataFrame({"season": r.season, "week": r.week, "team": t,
                                              "player_id": x.gsis_id.values, "depth_rank": x.pos_rank.values}))
            if rows:
                out.append(pd.concat(rows))
    return pd.concat(out)

# ------------------------------------------------------------------ features v2
NEW_TRACK = ["snap_pct", "route_proxy", "tprr", "carry_share", "rz_targets", "rz_carries",
             "gl_carries", "rz_share", "t_plays", "t_dropbacks", "t_proe"]

def features_v2(stats, ctx):
    d = P.features(stats, ctx)  # v1 features + upcoming rows
    team, pl = pbp_usage()
    s = snaps()
    d["key"] = d.player_display_name.map(P.norm)
    d = d.merge(pl, on=["game_id", "player_id"], how="left")
    d = d.merge(team, on=["game_id", "team"], how="left")
    d = d.merge(s, on=["game_id", "team", "key"], how="left")
    played = d.is_future == 0
    for c in ["rz_targets", "rz_carries", "gl_carries", "gl_targets"]:
        d.loc[played, c] = d.loc[played, c].fillna(0)
    d["snap_pct"] = d.offense_pct
    d["route_proxy"] = d.snap_pct * d.t_dropbacks
    d["tprr"] = d.targets / d.route_proxy.where(d.route_proxy > 0)
    d["carry_share"] = d.carries / d.t_rushes.where(d.t_rushes > 0)
    d["rz_share"] = (d.rz_targets + d.rz_carries) / d.t_rz_plays.where(d.t_rz_plays > 0)
    d.loc[~played, NEW_TRACK] = np.nan

    d = d.sort_values(["player_id", "season", "week"]).reset_index(drop=True)
    grp = d.groupby("player_id")
    for c in NEW_TRACK:
        prev = grp[c].shift(1)
        d[f"{c}_ewm"] = prev.groupby(d.player_id).transform(lambda x: x.ewm(halflife=4, ignore_na=True).mean())
        d[f"{c}_l3"] = prev.groupby(d.player_id).transform(lambda x: x.rolling(3, 1).mean())
    d["snap_trend"] = d.snap_pct_l3 - d.snap_pct_ewm

    # opponent pace: plays the defense faced
    tg = team.merge(ctx[["game_id", "team", "opponent_team", "season", "week"]], on=["game_id", "team"])
    tg = tg.sort_values(["season", "week"])
    tg["opp_plays_allowed"] = tg.groupby("opponent_team").t_plays.transform(lambda x: x.shift(1).ewm(halflife=6).mean())
    last_opp = tg.groupby("opponent_team").t_plays.agg(lambda x: x.ewm(halflife=6).mean().iloc[-1]).rename("opp_plays_allowed_latest")
    d = d.merge(tg[["game_id", "opponent_team", "opp_plays_allowed"]].drop_duplicates(["game_id", "opponent_team"]),
                on=["game_id", "opponent_team"], how="left")
    fut = d.is_future == 1
    d.loc[fut, "opp_plays_allowed"] = d.loc[fut, "opponent_team"].map(last_opp).values

    # injuries / depth / absences
    inj = injuries()
    d = d.merge(inj[["season", "week", "team", "player_id", "report_status"]].rename(columns={"report_status": "status"}),
                on=["season", "week", "team", "player_id"], how="left")
    if "report_status" in d:
        d["status"] = d.status.fillna(d.report_status)
    d["questionable"] = (d.status == "Questionable").astype(int)
    dep = depth()
    d = d.merge(dep, on=["season", "week", "team", "player_id"], how="left")
    # games missed since last appearance (team games in between)
    d["team_game_no"] = d.groupby(["team", "season"]).week.rank(method="dense")
    d["games_missed"] = (d.groupby(["player_id", "season"]).week.diff() - 1).clip(lower=0).fillna(0)

    # vacated usage: teammates listed Out/Doubtful this week, weighted by the share they
    # carried through their most recent game
    d["t"] = d.season * 100 + d.week
    post = d[d.is_future == 0][["player_id", "t", "target_share", "carries", "t_rushes", "rz_share"]].copy()
    post["carry_share_g"] = post.carries / post.t_rushes.where(post.t_rushes > 0)
    post = post.sort_values(["player_id", "t"])
    for c, src in (("ts", "target_share"), ("cs", "carry_share_g"), ("rs", "rz_share")):
        post[c] = post.groupby("player_id")[src].transform(lambda x: x.fillna(0).ewm(halflife=4).mean())
    out = inj[inj.report_status.isin(["Out", "Doubtful"])][["season", "week", "team", "player_id"]].copy()
    out["t"] = out.season * 100 + out.week
    out = pd.merge_asof(out.sort_values("t"), post[["player_id", "t", "ts", "cs", "rs"]].sort_values("t"),
                        on="t", by="player_id", allow_exact_matches=False)
    vac = out.groupby(["season", "week", "team"])[["ts", "cs", "rs"]].sum()
    vac.columns = ["vac_target_share", "vac_carry_share", "vac_rz_share"]
    d = d.merge(vac.reset_index(), on=["season", "week", "team"], how="left")
    d[["vac_target_share", "vac_carry_share", "vac_rz_share"]] = d[["vac_target_share", "vac_carry_share", "vac_rz_share"]].fillna(0)
    # a player can't vacate his own share
    own_out = d.status.isin(["Out", "Doubtful"])
    d.loc[own_out, ["vac_target_share", "vac_carry_share", "vac_rz_share"]] = 0
    d["out"] = own_out.astype(int)
    return d

FEATS2 = (P.FEATS + [f"{c}_{k}" for c in NEW_TRACK for k in ("ewm", "l3")]
          + ["snap_trend", "opp_plays_allowed", "questionable", "depth_rank", "games_missed",
             "vac_target_share", "vac_carry_share", "vac_rz_share"])

# ------------------------------------------------------------------ stage 1 model v2
COUNT = {"pass_att", "pass_cmp", "rush_att", "rec"}
RARE = {"pass_tds", "anytime_td"}

class PropModel2(P.PropModel):
    def eligible(self, d):
        e = super().eligible(d)
        return e[e.out == 0] if "out" in e else e

    def _gbm(self, tr):
        return HistGradientBoostingRegressor(loss="poisson", max_iter=400, learning_rate=0.04,
                                             max_leaf_nodes=20, min_samples_leaf=60, l2_regularization=1.0,
                                             random_state=0).fit(tr[FEATS2], tr[self.stat].clip(lower=0))

    def fit(self, tr, calib):
        cm = self._gbm(tr)
        cp = cm.predict(calib[FEATS2]); y = calib[self.stat].values
        self.cpred, self.ratios = cp, y / np.maximum(cp, 1e-6)
        self.cpos = calib.position.values
        self.cbins = np.quantile(cp, np.linspace(0, 1, 9))
        if self.market in COUNT:  # negative binomial dispersion: var = mu + mu^2 / r
            mu = np.maximum(cp, 0.1)
            excess = ((y - mu) ** 2 - mu).sum() / (mu ** 2).sum()
            self.r = 1 / max(excess, 1e-3)
        self.gbm = self._gbm(pd.concat([tr, calib]))
        return self

    def predict(self, d):
        return self.gbm.predict(d[FEATS2])

    def p_over(self, mean, line, pos=None):
        mean, line = np.atleast_1d(mean).astype(float), np.atleast_1d(line).astype(float)
        if self.market in RARE:
            return poisson.sf(np.floor(line), np.maximum(mean, 1e-6))
        if self.market in COUNT:
            mu = np.maximum(mean, 0.05); r = self.r
            return nbinom.sf(np.floor(line), r, r / (r + mu))
        pos = np.atleast_1d(pos) if pos is not None else np.array([None] * len(mean))
        b = np.clip(np.searchsorted(self.cbins, mean) - 1, 0, len(self.cbins) - 2)
        out = []
        for m, l, bi, ps in zip(mean, line, b, pos):
            mask = (self.cpred >= self.cbins[bi]) & (self.cpred <= self.cbins[bi + 1])
            if ps is not None and (mask & (self.cpos == ps)).sum() >= 150:
                mask &= self.cpos == ps
            out.append(float((self.ratios[mask] * m > l).mean()))
        return np.array(out)

# ------------------------------------------------------------------ stage 2: gap to market
def logit(p):
    p = np.clip(p, 1e-3, 1 - 1e-3); return np.log(p / (1 - p))

S2 = ["l_mkt", "l_gap", "z_gap", "vac_target_share", "vac_carry_share", "vac_rz_share",
      "questionable", "dr1", "snap_trend", "games_missed"]

def stage2_frame(df):
    x = pd.DataFrame(index=df.index)
    x["l_mkt"] = logit(df.p_mkt); x["l_gap"] = logit(df.p_s1) - x.l_mkt
    x["z_gap"] = (df.proj - df.line) / np.sqrt(np.maximum(df.proj, 1))
    for c in ["vac_target_share", "vac_carry_share", "vac_rz_share", "questionable", "snap_trend", "games_missed"]:
        x[c] = df[c].fillna(0)
    x["dr1"] = (df.depth_rank == 1).astype(int)
    return x

class Stage2:
    def fit(self, df):
        y = (df.actual > df.line).astype(int)
        self.m = LogisticRegression(C=0.5, max_iter=2000).fit(stage2_frame(df)[S2], y)
        return self
    def predict(self, df):
        return self.m.predict_proba(stage2_frame(df)[S2])[:, 1]

# ------------------------------------------------------------------ live scan with v2
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--odds", required=True, help="odds CSV from fetch_odds.py live")
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args()
    P.fetch(a.refresh); fetch(a.refresh)
    d = features_v2(P.load_stats(), P.game_context())
    hist, fut = d[d.is_future == 0], d[d.is_future == 1]
    fut = fut[~fut.status.isin(["Out", "Doubtful"])]
    bets = pd.read_csv(os.path.join(HERE, "props_v2_bets.csv"))  # past props with stage-1 probs, from backtest_v2.py
    od = pd.read_csv(a.odds)
    od = od[od.under_med.notna()]
    if "commence" in od:
        last = pd.to_datetime(fut.gameday).max() + pd.Timedelta(days=1)
        od = od[pd.to_datetime(od.commence).dt.tz_localize(None) <= last]
    od["key"] = od.player.map(P.norm)
    out = []
    for mk in P.MARKETS:
        m = PropModel2(mk); e = m.eligible(hist)
        m.fit(e[e.season < P.CUR], e[e.season == P.CUR])
        cand = m.eligible(fut)
        cand = cand[~((cand.position == "QB") & (cand.attempts_ewm < 20))]
        oc = ["key", "player", "market", "line", "over_med", "under_med", "over_best", "under_best"]
        j = od[od.market == mk][oc].merge(cand, on="key")
        tr = bets[(bets.market == mk) & (bets.actual != bets.line)]
        if j.empty or len(tr) < 300:
            continue
        po = j.over_med.map(P.american_to_prob); pu = j.under_med.map(P.american_to_prob)
        r = j[["player", "position", "team", "market", "line", "over_med", "under_med", "over_best", "under_best",
               "vac_target_share", "vac_carry_share", "vac_rz_share", "questionable", "depth_rank", "snap_trend",
               "games_missed"]].copy()
        r["proj"] = m.predict(j)
        r["p_s1"] = m.p_over(r.proj.values, j.line.values, j.position.values)
        r["p_mkt"] = (po / (po + pu)).values
        r["p_v2"] = Stage2().fit(tr).predict(r)
        out.append(r)
    r = pd.concat(out, ignore_index=True)
    over = r.p_v2 >= r.p_mkt
    r["side"] = np.where(over, "Over", "Under")
    r["edge"] = np.where(over, r.p_v2 - r.p_mkt, r.p_mkt - r.p_v2)
    price = np.where(over, r.over_best, r.under_best).astype(float)
    pwin = np.where(over, r.p_v2, 1 - r.p_v2)
    r["best_price"] = price
    r["ev_best"] = pwin * np.where(price < 0, 100 / np.abs(price), price / 100) - (1 - pwin)
    # only props where v2 showed a profit at typical prices in the 2024-26 walk-forward backtest
    PICK_MARKETS = ["rec", "rush_yds", "rush_att", "pass_att"]
    r["pick"] = (r.edge >= 0.03) & (r.edge < 0.15) & r.market.isin(PICK_MARKETS)
    r = r.sort_values(["pick", "edge"], ascending=False)
    path = os.path.join(HERE, "props_v2_edges.csv")
    r.round(4).to_csv(path, index=False)
    show = r[r.pick][["player", "team", "market", "side", "line", "proj", "p_v2", "p_mkt", "edge", "best_price", "ev_best", "questionable"]]
    print(f"{len(r)} props scored, {len(show)} picks (edge 3-15%) -> {path}\n")
    print(show.round(3).head(40).to_string(index=False))

if __name__ == "__main__":
    main()
