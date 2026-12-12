"""As-of features: every value for a player-game uses only games before that game's date.

Exponentially weighted (EW) sums carry a player's history across seasons. Each earlier game is down-weighted by
`decay` per game played since, and by an extra `season_decay` at each new season. This is the plan's early-season
blend: with few games this season, last season still carries weight; as games pile up it fades.
"""
import numpy as np
import pandas as pd


def ew_sums(df, key, cols, decay, season_decay, order=("date", "game_id")):
    """Prior-only EW sums of `cols` per `key`, rows where the col is NaN (DNP) are skipped.
    Returns DataFrame of S_<col> aligned to df.index (value before the row's own game)."""
    d = df.sort_values([key, *order])
    k = d[key].to_numpy(); s = d["season"].to_numpy()
    X = d[list(cols)].to_numpy(dtype=float)
    played = ~np.isnan(X[:, 0])
    out = np.zeros_like(X)
    acc = np.zeros(X.shape[1]); last_k = None; last_s = None
    for i in range(len(d)):
        if k[i] != last_k:
            acc[:] = 0.0; last_k = k[i]; last_s = s[i]
        elif s[i] != last_s:
            acc *= season_decay; last_s = s[i]
        out[i] = acc
        if played[i]:
            acc = acc * decay + np.nan_to_num(X[i])
    return pd.DataFrame(out, index=d.index, columns=["S_" + c for c in cols]).reindex(df.index)


def rolling_prior(df, key, col, n, order=("date", "game_id")):
    """Mean of the last n non-NaN values before each row (same key, any season)."""
    d = df.sort_values([key, *order])
    r = (d.groupby(key)[col].transform(lambda x: x.shift(1).rolling(n, min_periods=1).mean()))
    # rolling over NaN rows (DNPs) counts them as missing: use a played-only series then forward-fill
    return r.reindex(df.index)


def player_history(p):
    """Basic per-player prior features: recent minutes, games this season, starter rate, last season averages."""
    p = p.copy()
    p = p.sort_values(["pid", "date", "game_id"])
    g = p.groupby("pid")
    pl = p[p.played].copy()
    gp = pl.groupby("pid")
    for n in (3, 5, 10):
        pl[f"min_l{n}"] = gp["min"].transform(lambda x: x.shift(1).rolling(n, min_periods=1).mean())
    pl["starter_l5"] = gp["starter"].transform(lambda x: x.astype(float).shift(1).rolling(5, min_periods=1).mean())
    pl["started_last"] = gp["starter"].shift(1).astype(float)
    pl["pf_per_min_l10"] = (gp["pf"].transform(lambda x: x.shift(1).rolling(10, min_periods=1).sum())
                            / gp["min"].transform(lambda x: x.shift(1).rolling(10, min_periods=1).sum()))
    pl["last_played"] = gp["date"].shift(1)
    cols = ["min_l3", "min_l5", "min_l10", "starter_l5", "started_last", "pf_per_min_l10", "last_played"]
    # carry played-game features onto every row (DNP rows get the latest prior values)
    p = p.drop(columns=[c for c in cols if c in p]).merge(pl[cols], left_index=True, right_index=True, how="left")
    p[cols] = p.groupby("pid")[cols].ffill()
    # season-to-date and last-season averages (prior only)
    ps = p.groupby(["pid", "season"])
    p["n_season"] = ps["played"].transform(lambda x: x.shift(1).fillna(False).astype(int).cumsum())
    p["min_season"] = ps["min"].transform(lambda x: x.shift(1).expanding().mean())
    full = p.groupby(["pid", "season"]).agg(min_lastszn=("min", "mean"), gp_lastszn=("played", "sum")).reset_index()
    full["season"] += 1
    p = p.merge(full, on=["pid", "season"], how="left")
    p["days_since_played"] = (p["date"] - p["last_played"]).dt.days
    return p


def team_context(p, half_life=15):
    """Pace, ratings and what opponents allow, as of each team-game. Adds columns to the player table."""
    from .data import team_games
    g = team_games(p).sort_values(["date", "game_id"]).reset_index(drop=True)
    g["n_ot"] = np.clip(np.round((g.t_min - 240) / 25), 0, None)
    g["gmin"] = 48 + 5 * g.n_ot
    g["pace48"] = (g.t_poss + g.o_poss) / 2 * 48 / g.gmin
    g["net100"] = (g.t_pts - g.o_pts) / ((g.t_poss + g.o_poss) / 2) * 100
    g["fg3a_allowed100"] = g.o_fg3a / g.o_poss * 100
    g["fg3pct_allowed"] = g.o_fg3m / g.o_fg3a
    g["ast_allowed100"] = g.o_ast / g.o_poss * 100
    g["fg3a100"] = g.t_fg3a / g.t_poss * 100
    g["ast100"] = g.t_ast / g.t_poss * 100
    d = 0.5 ** (1 / half_life)
    cols = ["pace48", "net100", "fg3a_allowed100", "ast_allowed100", "fg3a100", "ast100"]
    S = ew_sums(g.assign(one=1.0), "tid", cols + ["o_fg3m", "o_fg3a", "one"], d, 0.35)
    for c in cols:
        g["ew_" + c] = S["S_" + c] / S["S_one"]
    g["ew_o_fg3m"], g["ew_o_fg3a"], g["ew_n"] = S["S_o_fg3m"], S["S_o_fg3a"], S["S_one"]
    # league averages to date (prior days only), per season
    lg = g.groupby(["season", "date"])[cols].mean().groupby(level=0).transform(lambda x: x.shift(1).expanding().mean())
    lg.columns = ["lg_" + c for c in cols]
    g = g.merge(lg.reset_index(), on=["season", "date"], how="left")
    # first day of a season: use previous season's mean
    prev = g.groupby("season")[cols].mean(); prev.index += 1; prev.columns = ["lg_" + c for c in cols]
    for c in prev.columns:
        g[c] = g[c].fillna(g.season.map(prev[c]))
    # days of rest
    g = g.sort_values(["tid", "date"])
    g["rest_days"] = g.groupby("tid")["date"].diff().dt.days
    g["b2b"] = (g.rest_days == 1).astype(int)
    keep = ["game_id", "tid", "rest_days", "b2b", "ew_n"] + ["ew_" + c for c in cols] + ["lg_" + c for c in cols] + ["ew_o_fg3m", "ew_o_fg3a"]
    T = g[keep]
    O = T[["game_id", "tid"] + [c for c in keep if c.startswith("ew_")] + ["b2b"]].rename(
        columns={"tid": "oid", **{c: "opp_" + c for c in keep if c.startswith("ew_")}, "b2b": "opp_b2b"})
    p = p.merge(T, on=["game_id", "tid"], how="left").merge(O, on=["game_id", "oid"], how="left")
    # derived matchup features (shrunk toward league when the sample is small)
    w = p.opp_ew_n / (p.opp_ew_n + 5)
    p["opp_fg3a_factor"] = 1 + w * (p.opp_ew_fg3a_allowed100 / p.lg_fg3a_allowed100 - 1)
    p["opp_ast_factor"] = 1 + w * (p.opp_ew_ast_allowed100 / p.lg_ast_allowed100 - 1)
    wt = p.ew_n / (p.ew_n + 5)
    team_pace = p.lg_pace48 + wt * (p.ew_pace48 - p.lg_pace48)
    opp_pace = p.lg_pace48 + w * (p.opp_ew_pace48 - p.lg_pace48)
    p["pace_factor"] = (team_pace + opp_pace) / 2 / p.lg_pace48
    lg_fg3pct = 0.36
    p["opp_fg3pct_allowed"] = (p.opp_ew_o_fg3m + 300 * lg_fg3pct) / (p.opp_ew_o_fg3a + 300)
    net_t = wt * p.ew_net100.fillna(0); net_o = w * p.opp_ew_net100.fillna(0)
    p["exp_margin"] = (net_t - net_o) * p.pace_factor * p.lg_pace48 / 100 + np.where(p.home == 1, 2.5, -2.5)
    p["abs_exp_margin"] = p.exp_margin.abs()
    return p


def teammate_availability(p, window=10, tonight_in=None):
    """Minutes, usage and assists freed up by teammates who are out tonight, net of who was already out lately.

    For each team-game: freed_X = sum over teammates j of X_j * (share_j - in_j), where share_j is the fraction of
    the team's last `window` games that j played, in_j is the chance j plays tonight as known before the game
    (available x his recent rate of playing when available), and X_j is j's recent per-game value.
    The focal player's own term is removed. Teammates long out (share ~ 0) add nothing; a teammate returning from a
    long absence counts negative (he takes minutes back).

    Tonight's `in_j` must be known before the game: in backtests of graded seasons it comes from the official
    injury report at bet time (`tonight_in`: DataFrame game_id, tid, pid, p_in with the chance each listed player
    plays); for fitting on training seasons the box score is used. Players in `tonight_in` who never dressed for
    the game are added as roster rows (they matter only through their history).
    """
    p = p.copy()
    p["usg_poss"] = p.fga + 0.44 * p.fta + p.tov
    roster = p[["game_id", "date", "season", "tid", "pid", "played", "min", "usg_poss", "ast"]].copy()
    roster["dressed"] = True
    if tonight_in is not None:
        gd = roster[["game_id", "date", "season"]].drop_duplicates("game_id")
        extra = tonight_in.merge(roster[["game_id", "pid"]], on=["game_id", "pid"], how="left", indicator=True)
        extra = extra[extra._merge == "left_only"][["game_id", "tid", "pid"]].merge(gd, on="game_id")
        extra = extra.assign(played=False, min=np.nan, usg_poss=np.nan, ast=np.nan, dressed=False)
        roster = pd.concat([roster, extra[roster.columns]], ignore_index=True)
    out = []
    for tid, t in roster.groupby("tid"):
        games = t[["game_id", "date"]].drop_duplicates().sort_values(["date", "game_id"]).reset_index(drop=True)
        gi = {g: i for i, g in enumerate(games.game_id)}
        pids = t.pid.unique(); pj = {x: j for j, x in enumerate(pids)}
        G, J = len(games), len(pids)
        PL = np.zeros((G, J)); M = np.full((G, J), np.nan); U = np.full((G, J), np.nan); A = np.full((G, J), np.nan)
        r, c = t.game_id.map(gi).to_numpy(), t.pid.map(pj).to_numpy()
        PL[r, c] = t.played.to_numpy(float); M[r, c] = t["min"]; U[r, c] = t.usg_poss; A[r, c] = t.ast
        DR = np.zeros((G, J)); DR[r, c] = t.dressed.to_numpy(float)
        # chance he plays if available = share of his last `window` dressed games he played (1 with no history)
        PD = np.ones((G, J))
        for j in range(J):
            idx = np.where(DR[:, j] > 0)[0]
            if len(idx) == 0: continue
            csp = np.concatenate([[0], np.cumsum(PL[idx, j])])
            pos = np.searchsorted(idx, np.arange(G), side="left"); lo_ = np.maximum(pos - window, 0)
            with np.errstate(invalid="ignore", divide="ignore"):
                PD[:, j] = np.where(pos > 0, (csp[pos] - csp[lo_]) / np.maximum(pos - lo_, 1), 1.0)
        # tonight: in = available x plays-if-available. Available = dressed (training) or, for graded games,
        # the injury report's chance by status (tonight_in), so the same definition is used in both.
        IN = DR * PD
        if tonight_in is not None:
            ti = tonight_in[(tonight_in.tid == tid) & tonight_in.game_id.isin(gi) & tonight_in.pid.isin(pj)]
            rr_, cc_ = ti.game_id.map(gi).to_numpy(), ti.pid.map(pj).to_numpy()
            IN[rr_, cc_] = ti.p_in.to_numpy(float) * PD[rr_, cc_]
        # per-player recent per-game values from his last `window` games played (prior), ffilled across gaps
        def recent(V):
            R = np.full((G, J), np.nan)
            for j in range(J):
                idx = np.where(~np.isnan(V[:, j]))[0]
                if len(idx) == 0: continue
                vals = V[idx, j]
                cs = np.concatenate([[0], np.cumsum(vals)])
                for a, gidx in enumerate(idx):
                    pass
                # value before game g = mean of last `window` played games with index < g
                pos = np.searchsorted(idx, np.arange(G), side="left")       # number of played games before g
                lo = np.maximum(pos - window, 0)
                with np.errstate(invalid="ignore", divide="ignore"):
                    R[:, j] = np.where(pos > 0, (cs[pos] - cs[lo]) / (pos - lo), np.nan)
            return R
        RM, RU, RA = recent(M), recent(U), recent(A)
        # share of the team's last `window` games each player played (prior)
        cs = np.vstack([np.zeros(J), np.cumsum(PL, axis=0)])
        gidx = np.arange(G); lo = np.maximum(gidx - window, 0)
        SH = (cs[gidx] - cs[lo]) / np.maximum(gidx - lo, 1)[:, None]
        SH[0] = 0
        D = SH - IN                         # share - in (tonight's expected availability)
        Dm, Du, Da = np.nan_to_num(RM) * D, np.nan_to_num(RU) * D, np.nan_to_num(RA) * D
        tot_m, tot_u, tot_a = Dm.sum(1), Du.sum(1), Da.sum(1)
        # team recent usage total (for a share)
        team_u = np.nansum(np.where(SH > 0, np.nan_to_num(RU) * SH, 0), axis=1)
        sub = t[["game_id", "pid"]].copy()
        rr, cc = sub.game_id.map(gi).to_numpy(), sub.pid.map(pj).to_numpy()
        sub["freed_min"] = tot_m[rr] - Dm[rr, cc]
        sub["freed_usg"] = tot_u[rr] - Du[rr, cc]
        sub["freed_ast"] = tot_a[rr] - Da[rr, cc]
        sub["team_usg_recent"] = team_u[rr]
        out.append(sub)
    f = pd.concat(out)
    p = p.merge(f, on=["game_id", "pid"], how="left")
    p["freed_usg_share"] = p.freed_usg / p.team_usg_recent.replace(0, np.nan)
    return p
