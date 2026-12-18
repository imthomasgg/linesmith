"""NFL player props model.

Projects each player's stat line for upcoming games and turns it into an
over/under probability for any prop line.

Markets: pass_yds, pass_att, pass_cmp, pass_tds, rush_yds, rush_att,
         rec, rec_yds, rush_rec_yds, anytime_td

Run:
  python props.py                      backtest report + this week's projections
  python props.py --refresh            re-download data first
  python props.py --lines lines.csv    score your own prop lines
       lines.csv columns: player,market,line[,over_odds,under_odds]

Data: nflverse weekly player stats (2018+), injury reports, and game lines
(spread/total -> team implied points) from data/games.csv.
"""
import argparse, glob, os, urllib.request, warnings
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

warnings.filterwarnings("ignore")
HERE = os.path.dirname(os.path.abspath(__file__))
PDIR = os.path.join(HERE, "data", "players")
REL = "https://github.com/nflverse/nflverse-data/releases/download"
FIRST, CUR = 2018, 2026

# market -> (stat column, eligible positions, volume column used to decide who "has a prop")
MARKETS = {
    "pass_yds": ("passing_yards", {"QB"}, "attempts", 20),
    "pass_att": ("attempts", {"QB"}, "attempts", 20),
    "pass_cmp": ("completions", {"QB"}, "attempts", 20),
    "pass_tds": ("passing_tds", {"QB"}, "attempts", 20),
    "rush_yds": ("rushing_yards", {"QB", "RB", "WR"}, "carries", 6),
    "rush_att": ("carries", {"RB"}, "carries", 6),
    "rec": ("receptions", {"RB", "WR", "TE"}, "targets", 3),
    "rec_yds": ("receiving_yards", {"RB", "WR", "TE"}, "targets", 3),
    "rush_rec_yds": ("rush_rec_yds", {"RB"}, "touches", 8),
    "anytime_td": ("tds", {"RB", "WR", "TE"}, "touches", 4),
}
BASE = ["attempts", "completions", "passing_yards", "passing_tds", "passing_air_yards",
        "carries", "rushing_yards", "rushing_tds", "targets", "receptions", "receiving_yards",
        "receiving_tds", "receiving_air_yards", "target_share", "air_yards_share"]

# ------------------------------------------------------------------ data
def download(url, path, timeout=120):
    """urlretrieve with a timeout (a stalled download would otherwise hang the dashboard's scan or grader for good),
    moved into place only once complete, so a failed download never leaves a cut-off file that looks done."""
    with urllib.request.urlopen(url, timeout=timeout) as r:
        body = r.read()  # raises if the connection drops before Content-Length
    with open(path + ".part", "wb") as f:
        f.write(body)
    os.replace(path + ".part", path)

def fetch(refresh):
    os.makedirs(PDIR, exist_ok=True)
    for y in range(FIRST, CUR + 1):
        p = os.path.join(PDIR, f"stats_player_week_{y}.csv")
        if refresh and y == CUR or not os.path.exists(p):
            download(f"{REL}/stats_player/stats_player_week_{y}.csv", p)
    p = os.path.join(PDIR, f"injuries_{CUR}.csv")
    if refresh or not os.path.exists(p):
        download(f"{REL}/injuries/injuries_{CUR}.csv", p)
    g = os.path.join(HERE, "data", "games.csv")
    if refresh or not os.path.exists(g):
        download(
            "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv", g)

def load_stats():
    cols = ["player_id", "player_display_name", "position", "season", "week", "season_type",
            "game_id", "team", "opponent_team"] + BASE
    fs = sorted(glob.glob(os.path.join(PDIR, "stats_player_week_*.csv")))
    d = pd.concat(pd.read_csv(f, usecols=cols, low_memory=False) for f in fs)
    d = d[d.position.isin(["QB", "RB", "WR", "TE"])]
    d[BASE] = d[BASE].fillna(0)
    d["rush_rec_yds"] = d.rushing_yards + d.receiving_yards
    d["tds"] = d.rushing_tds + d.receiving_tds
    d["touches"] = d.carries + d.targets
    return d

def game_context():
    g = pd.read_csv(os.path.join(HERE, "data", "games.csv"))
    g = g[g.season >= FIRST]
    rows = []
    for side, opp, sgn in (("home", "away", 1), ("away", "home", -1)):
        x = pd.DataFrame({"game_id": g.game_id, "season": g.season, "week": g.week,
                          "gameday": g.gameday, "team": g[f"{side}_team"],
                          "opponent_team": g[f"{opp}_team"], "home": int(side == "home"),
                          "spread": sgn * g.spread_line, "total_line": g.total_line,
                          "played": g.result.notna(), "game_type": g.game_type,
                          "qb_name": g[f"{side}_qb_name"]})
        x["implied_pts"] = x.total_line / 2 + x.spread / 2
        rows.append(x)
    return pd.concat(rows)

# ------------------------------------------------------------------ features
TRACK = ["attempts", "completions", "passing_yards", "passing_tds", "carries", "rushing_yards",
         "targets", "receptions", "receiving_yards", "tds", "touches", "rush_rec_yds",
         "target_share", "air_yards_share", "receiving_air_yards", "passing_air_yards"]

def features(stats, ctx):
    """One row per player x game (played + upcoming), all features use prior games only."""
    # attach upcoming games: each player's latest team gets that team's unplayed games
    last = stats.sort_values(["season", "week"]).groupby("player_id").tail(1)
    last = last[last.season == CUR]
    # only players who appeared in one of their team's last 2 games
    tw = stats[stats.season == CUR].groupby("team").week.apply(lambda w: sorted(w.unique())[-2:])
    last = last[[w in tw[t] or p == "QB" for w, t, p in zip(last.week, last.team, last.position)]]
    last = last[["player_id", "player_display_name", "position", "team"]]
    up = ctx[~ctx.played & (ctx.season == CUR)]
    up = up[up.week == up.week.min()]
    fut = last.merge(up[["game_id", "season", "week", "team", "opponent_team", "qb_name"]], on="team")
    # QBs: keep only the projected starter listed on the schedule
    fut = fut[(fut.position != "QB") | (fut.player_display_name == fut.qb_name)].drop(columns="qb_name")
    d = pd.concat([stats, fut], ignore_index=True)
    d = d.merge(ctx[["game_id", "team", "home", "spread", "total_line", "implied_pts", "gameday"]],
                on=["game_id", "team"], how="left")
    d = d.sort_values(["player_id", "season", "week"]).reset_index(drop=True)

    grp = d.groupby("player_id")
    for c in TRACK:
        prev = grp[c].shift(1)
        d[f"{c}_ewm"] = prev.groupby(d.player_id).transform(lambda s: s.ewm(halflife=4).mean())
        d[f"{c}_l3"] = prev.groupby(d.player_id).transform(lambda s: s.rolling(3, 1).mean())
    d["n_prev"] = grp.cumcount()
    d["n_prev_season"] = d.groupby(["player_id", "season"]).cumcount()
    d["new_team"] = (grp.team.shift(1) != d.team).astype(int) * (d.n_prev > 0)

    # opponent defense: stat allowed to each position group per game, EWMA, vs league avg
    played = d[d.game_id.isin(stats.game_id)]
    allowed = (played.groupby(["opponent_team", "position", "season", "week"])
               [["passing_yards", "rushing_yards", "receiving_yards", "receptions", "tds", "attempts"]]
               .sum().reset_index().sort_values(["season", "week"]))
    for c in ["passing_yards", "rushing_yards", "receiving_yards", "receptions", "tds", "attempts"]:
        allowed[f"opp_{c}"] = (allowed.groupby(["opponent_team", "position"])[c]
                               .transform(lambda s: s.shift(1).ewm(halflife=6).mean()))
        lg = allowed.groupby(["position", "season"])[c].transform("mean")
        allowed[f"opp_{c}"] = allowed[f"opp_{c}"] / lg
    # future weeks need the latest defensive value: forward-fill onto upcoming rows
    oc = [c for c in allowed.columns if c.startswith("opp_")]
    keyed = allowed[["opponent_team", "position", "season", "week"] + oc]
    # latest value including the most recent game, for upcoming weeks
    latest = []
    for (o, p), s in allowed.groupby(["opponent_team", "position"]):
        row = {"opponent_team": o, "position": p}
        for c in ["passing_yards", "rushing_yards", "receiving_yards", "receptions", "tds", "attempts"]:
            lg = allowed[(allowed.position == p) & (allowed.season == CUR)][c].mean()
            row[f"opp_{c}"] = s[c].ewm(halflife=6).mean().iloc[-1] / lg
        latest.append(row)
    latest = pd.DataFrame(latest)
    d = d.merge(keyed, on=["opponent_team", "position", "season", "week"], how="left")
    fut_mask = ~d.game_id.isin(stats.game_id)
    fill = d.loc[fut_mask, ["opponent_team", "position"]].merge(latest, how="left")
    for c in oc:
        d.loc[fut_mask, c] = fill[c].values
    d["is_future"] = fut_mask.astype(int)
    return d

FEATS = (["home", "spread", "total_line", "implied_pts", "n_prev", "n_prev_season", "new_team",
          "opp_passing_yards", "opp_rushing_yards", "opp_receiving_yards", "opp_receptions",
          "opp_tds", "opp_attempts"] + [f"{c}_{k}" for c in TRACK for k in ("ewm", "l3")])

# ------------------------------------------------------------------ model
class PropModel:
    """Gradient boosting (Poisson loss) for the mean; empirical ratio distribution from a
    held-out season for the shape (skew, zero games, boom weeks)."""
    def __init__(self, market):
        self.market = market
        self.stat, self.pos, self.vol, self.minvol = MARKETS[market]

    def eligible(self, d):
        regular = (d[f"{self.vol}_ewm"] >= self.minvol) & (d.n_prev >= 2)
        # listed starting QB for an upcoming game is always projected (thin history -> low confidence)
        new_qb = (d.get("is_future", 0) == 1) & (d.position == "QB") & (self.vol == "attempts")
        return d[d.position.isin(self.pos) & (regular | new_qb) & d.implied_pts.notna()]

    def _gbm(self, tr):
        return HistGradientBoostingRegressor(loss="poisson", max_iter=300, learning_rate=0.05,
                                             max_leaf_nodes=15, min_samples_leaf=50,
                                             random_state=0).fit(tr[FEATS], tr[self.stat].clip(lower=0))

    def fit(self, tr, calib):
        calib_model = self._gbm(tr)
        cp = calib_model.predict(calib[FEATS])
        self.ratios = (calib[self.stat].values / np.maximum(cp, 1e-6))
        self.cbins = np.quantile(cp, np.linspace(0, 1, 6))
        self.cpred = cp
        self.gbm = self._gbm(pd.concat([tr, calib]))
        return self

    def predict(self, d):
        return self.gbm.predict(d[FEATS])

    def p_over(self, mean, line):
        """P(stat > line) by scaling the held-out ratio distribution of similar projections."""
        mean, line = np.atleast_1d(mean), np.atleast_1d(line)
        if self.market in ("pass_tds", "anytime_td"):  # rare counts: Poisson fits well
            from scipy.stats import poisson
            return poisson.sf(np.floor(line), np.maximum(mean, 1e-6))
        b = np.clip(np.searchsorted(self.cbins, mean) - 1, 0, len(self.cbins) - 2)
        out = []
        for m, l, bi in zip(mean, line, b):
            mask = (self.cpred >= self.cbins[bi]) & (self.cpred <= self.cbins[bi + 1])
            sims = self.ratios[mask] * m
            if self.market in ("pass_tds", "anytime_td", "rec", "pass_att", "pass_cmp", "rush_att"):
                sims = np.round(sims)  # integer stats
            out.append(float((sims > l).mean()))
        return np.array(out)

# ------------------------------------------------------------------ evaluation
def backtest(d, test_seasons=(2025, 2026)):
    """Train <= 2023, calibrate on 2024, test on 2025-26. No historical prop lines are
    available for free, so the line is a proxy: the player's recent average rounded to .5
    (books shade from roughly this). Real lines are sharper, so treat hit rates as optimistic."""
    hist = d[d.is_future == 0]
    rep = []
    for mk in MARKETS:
        m = PropModel(mk)
        e = m.eligible(hist)
        tr = e[e.season <= 2023]; ca = e[e.season == 2024]; te = e[e.season.isin(test_seasons)]
        m.fit(tr, ca)
        pred = m.predict(te)
        y = te[m.stat].values
        naive = te[f"{m.stat}_ewm"].values
        if mk == "anytime_td":
            line = np.full(len(te), 0.5)
        else:
            line = np.floor(naive) + 0.5
        p = m.p_over(pred, line)
        pn = m.p_over(np.maximum(naive, 1e-3), line)  # same shape, naive mean
        over = y > line
        # calibration: in games where the model says 60%+ over/under, how often was it right?
        conf = np.abs(p - 0.5) >= 0.10
        side_right = np.where(p > 0.5, over, ~over)
        row = dict(market=mk, n=len(te),
                   mae_model=round(np.mean(np.abs(pred - y)), 2),
                   mae_recent_avg=round(np.mean(np.abs(naive - y)), 2),
                   brier_model=round(np.mean((p - over) ** 2), 4),
                   brier_recent_avg=round(np.mean((pn - over) ** 2), 4),
                   conf_picks=int(conf.sum()),
                   conf_said=round(float(np.mean(np.maximum(p, 1 - p)[conf])), 3) if conf.any() else None,
                   conf_actual=round(float(side_right[conf].mean()), 3) if conf.any() else None)
        rep.append(row)
    return pd.DataFrame(rep)

# ------------------------------------------------------------------ live scan
SHRINK = {"pass_yds": 0.7, "pass_att": 0.7, "pass_cmp": 0.7, "pass_tds": 0.8}  # QB overconfidence fix

def norm(n):
    import re
    n = re.sub(r"[^a-z ]", "", str(n).lower())
    return re.sub(r" (jr|sr|ii|iii|iv)$", "", n).strip()

def payout(o):
    return np.where(o < 0, 100 / -o, o / 100)

def scan(path, fut, models, min_edge=0.03):
    """Score every prop in an odds snapshot: model prob vs vig-free market prob, EV at best price."""
    od = pd.read_csv(path)
    if "commence" in od:  # only games in the week being projected
        last = pd.to_datetime(fut.gameday).max() + pd.Timedelta(days=1)
        od = od[pd.to_datetime(od.commence).dt.tz_localize(None) <= last]
    fut = fut.assign(key=fut.player_display_name.map(norm))
    rows = []
    for r in od.itertuples():
        m = models.get(r.market)
        row = fut[fut.key == norm(r.player)]
        if m is None or row.empty:
            continue
        row = row.iloc[[0]]
        if m.eligible(row).empty:
            continue  # position / usage the model wasn't trained on
        if row.position.iloc[0] == "QB" and m.vol == "attempts" and row.attempts_ewm.iloc[0] < 20:
            continue  # backup / new starter: too little history to trust
        mean = float(m.predict(row)[0])
        p = float(m.p_over(mean, r.line)[0])
        p = 0.5 + SHRINK.get(r.market, 1.0) * (p - 0.5)
        po = american_to_prob(r.over_med)
        if pd.isna(r.under_med):   # one-sided (anytime TD longshots): assume ~7% hold
            mkt = po / 1.07
        else:
            pu = american_to_prob(r.under_med); mkt = po / (po + pu)
        for side, pm, pmk, best in (("Over", p, mkt, r.over_best), ("Under", 1 - p, 1 - mkt, r.under_best)):
            if pd.isna(best):
                continue
            ev = pm * float(payout(np.array(best))) - (1 - pm)
            rows.append(dict(player=r.player, pos=row.position.iloc[0], team=row.team.iloc[0],
                             market=r.market, side=side if r.market != "anytime_td" else ("Yes" if side == "Over" else "No"),
                             line=r.line, proj=round(mean, 1), model_p=round(pm, 3), market_p=round(pmk, 3),
                             edge=round(pm - pmk, 3), best_price=int(best), ev=round(ev, 3),
                             questionable=row.report_status.iloc[0] == "Questionable"))
    res = pd.DataFrame(rows).sort_values("ev", ascending=False)
    out = os.path.join(HERE, "props_edges.csv")
    # an edge this large vs a sharp market usually means the model is missing news (role change,
    # teammate injury), not that the book is wrong
    res["suspect"] = res.edge > 0.15
    # the only slice that held up on real 2023-26 lines: model-backed unders, 5-15% edge,
    # receiving / rushing yardage and receptions (see backtest_props.py and README)
    res["strategy_pick"] = ((res.side == "Under") & res.market.isin(["rec", "rec_yds", "rush_yds", "rush_rec_yds"])
                            & (res.edge >= 0.05) & (res.edge < 0.15))
    res.to_csv(out, index=False)
    top = res[res.strategy_pick]
    print(f"\nScored {len(res)//2} props; {len(top)} strategy picks (model-backed unders) -> {out}\n")
    print(top.head(30).to_string(index=False))
    return res

# ------------------------------------------------------------------ main
def american_to_prob(o):
    o = float(o)
    return -o / (-o + 100) if o < 0 else 100 / (o + 100)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--lines", help="CSV of prop lines to score")
    ap.add_argument("--skip-backtest", action="store_true")
    ap.add_argument("--odds", help="odds snapshot CSV from fetch_odds.py (market,player,line,over_med,under_med,over_best,under_best)")
    a = ap.parse_args()
    fetch(a.refresh)
    stats, ctx = load_stats(), game_context()
    d = features(stats, ctx)

    if not a.skip_backtest:
        rep = backtest(d)
        print("\nBacktest: trained through 2023, calibrated on 2024, tested on 2025-2026")
        print("Lower MAE/Brier is better. Proxy line = player's recent average rounded to .5"
              " (no free historical prop lines).\nconf_* = games where model said >=60% on one side:"
              " what it said on average vs how often that side actually hit.\n")
        print(rep.to_string(index=False))
        rep.to_csv(os.path.join(HERE, "props_backtest.csv"), index=False)

    # injuries for the upcoming week
    inj = pd.read_csv(os.path.join(PDIR, f"injuries_{CUR}.csv"))
    fut = d[d.is_future == 1]
    wk = int(fut.week.min())
    inj = inj[inj.week == wk][["gsis_id", "report_status"]].rename(columns={"gsis_id": "player_id"})
    fut = fut.merge(inj, on="player_id", how="left")
    fut = fut[~fut.report_status.isin(["Out", "Doubtful"])]
    hist = d[d.is_future == 0]

    proj = fut[["player_display_name", "position", "team", "opponent_team", "gameday",
                "report_status"]].copy()
    models = {}
    for mk in MARKETS:
        m = PropModel(mk)
        e = m.eligible(hist)
        m.fit(e[e.season < CUR - 1], e[e.season >= CUR - 1])
        models[mk] = m
        el = m.eligible(fut)
        proj.loc[el.index, mk] = m.predict(el)
    proj["anytime_td_%"] = 100 * (1 - np.exp(-proj.pop("anytime_td")))
    proj = proj.dropna(subset=[c for c in proj.columns if c in MARKETS or c == "anytime_td_%"],
                       how="all").round(1)
    proj = proj.sort_values(["gameday", "team", "position"])
    out = os.path.join(HERE, f"props_projections_wk{wk}.csv")
    proj.to_csv(out, index=False)
    print(f"\nWeek {wk} projections ({len(proj)} players, Out/Doubtful removed) -> {out}")
    print(proj.head(25).to_string(index=False))

    if a.odds:
        scan(a.odds, fut, models)

    if a.lines:
        lines = pd.read_csv(a.lines)
        res = []
        for r in lines.itertuples():
            row = fut[fut.player_display_name.str.lower() == str(r.player).lower()]
            if row.empty:
                res.append(dict(player=r.player, market=r.market, line=r.line, note="no player match"))
                continue
            m = models[r.market]
            mean = m.predict(row.iloc[[0]])[0]
            p = m.p_over(mean, r.line)[0]
            rec = dict(player=r.player, market=r.market, line=r.line, projection=round(mean, 1),
                       p_over=round(p, 3))
            if hasattr(r, "over_odds") and not pd.isna(r.over_odds):
                po, pu = american_to_prob(r.over_odds), american_to_prob(r.under_odds)
                rec["edge_over"] = round(p - po / (po + pu), 3)
                rec["edge_under"] = round((1 - p) - pu / (po + pu), 3)
            res.append(rec)
        res = pd.DataFrame(res)
        print("\nYour lines:\n", res.to_string(index=False))
        res.to_csv(os.path.join(HERE, "props_scored_lines.csv"), index=False)

if __name__ == "__main__":
    main()
