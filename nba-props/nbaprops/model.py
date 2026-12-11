"""Version 1 model: projected minutes x per-minute rates, turned into a full count distribution.

Everything that is *fit* (priors, regression weights, dispersion, residuals, hyperparameters) is fit on training
seasons only; see fit(). Features are as-of by construction (features.py), so they can be built once.
"""
import itertools
import numpy as np
import pandas as pd
from scipy import optimize, special, stats

from . import features as F

POS_GROUP = {"PG": "G", "SG": "G", "G": "G", "SF": "F", "PF": "F", "F": "F", "C": "C", "FC": "C", "GF": "F"}
NQ = 40           # minutes quantiles per player-game
KMAX_3PM, KMAX_AST, NMAX_3PA = 15, 25, 30


# ---------- per-minute rates with an early-season blend and shrinkage ----------

def add_rate_sums(p, h_rate, season_decay, h_pct):
    """EW sums for rates (half-life h_rate games) and for shooting (half-life h_pct games, much slower)."""
    p = p.copy()
    p["usg_poss"] = p.fga + 0.44 * p.fta + p.tov
    S = F.ew_sums(p, "pid", ["min", "fg3a", "ast", "usg_poss"], 0.5 ** (1 / h_rate), season_decay)
    for c in S: p[c] = S[c]
    S2 = F.ew_sums(p, "pid", ["fg3m", "fg3a", "ftm", "fta"], 0.5 ** (1 / h_pct), 0.85)
    for c in S2: p[c + "_slow"] = S2[c]
    p["pos_group"] = p.pos.map(POS_GROUP).fillna("F")
    return p


def rate_estimates(p, prior, K3, KA):
    """Shrunk per-minute rates. prior: dict pos_group -> (fg3a_per_min, ast_per_min)."""
    pr3 = p.pos_group.map({g: v[0] for g, v in prior["rate"].items()})
    pra = p.pos_group.map({g: v[1] for g, v in prior["rate"].items()})
    p["r3a"] = (p.S_fg3a + K3 * pr3) / (p.S_min + K3)
    p["rast"] = (p.S_ast + KA * pra) / (p.S_min + KA)
    p["usg_rate"] = (p.S_usg_poss + 10 * prior["usg"]) / (p.S_min + 10)
    p["ftpct"] = (p.S_ftm_slow + 40 * 0.77) / (p.S_fta_slow + 40)
    return p


def shooting_prior(p, coef):
    """League prior for a player's 3P% from his FT% and how often he shoots 3s (both strong, known signals)."""
    x = np.column_stack([np.ones(len(p)), p.ftpct - 0.77, np.log(p.r3a.clip(1e-3)) - np.log(0.12)])
    return special.expit(x @ coef)


def fit_shooting_prior(t):
    """Logistic fit of 3P% on FT% and 3PA rate, weighted by attempts, on training rows."""
    t = t[(t.fg3a > 0) & t.ftpct.notna() & t.r3a.notna()]
    x = np.column_stack([np.ones(len(t)), t.ftpct - 0.77, np.log(t.r3a.clip(1e-3)) - np.log(0.12)])
    m, n = t.fg3m.to_numpy(), t.fg3a.to_numpy()
    def nll(b):
        q = special.expit(x @ b)
        return -(m * np.log(q) + (n - m) * np.log1p(-q)).sum()
    return optimize.minimize(nll, np.array([-0.6, 1.0, 0.1]), method="BFGS").x


def fg3pct_estimate(p, coef, kappa):
    p0 = shooting_prior(p, coef)
    p["p3_prior"] = p0
    p["p3"] = (p.S_fg3m_slow + kappa * p0) / (p.S_fg3a_slow + kappa)
    p["p3_conc"] = p.S_fg3a_slow + kappa          # how sure we are about p3 (beta concentration)
    return p


# ---------- Poisson regression with an offset, for matchup / teammate adjustments ----------

GLM_3PA = ["log_pace", "log_opp_fg3a", "freed_usg_share", "b2b", "home"]
GLM_AST = ["log_pace", "log_opp_ast", "freed_ast_pm", "freed_usg_share", "b2b", "home"]


def glm_design(p):
    p = p.copy()
    p["log_pace"] = np.log(p.pace_factor.fillna(1))
    p["log_opp_fg3a"] = np.log(p.opp_fg3a_factor.fillna(1))
    p["log_opp_ast"] = np.log(p.opp_ast_factor.fillna(1))
    p["freed_usg_share"] = p.freed_usg_share.fillna(0).clip(-0.5, 0.8)
    p["freed_ast_pm"] = (p.freed_ast.fillna(0) / 48).clip(-0.5, 0.8)
    return p


def fit_poisson_offset(y, X, offset):
    def f(b):
        eta = offset + X @ b
        mu = np.exp(eta)
        return (mu - y * eta).sum(), X.T @ (mu - y)
    return optimize.minimize(f, np.zeros(X.shape[1]), jac=True, method="L-BFGS-B").x


def nb_dispersion(y, mu):
    """Method-of-moments NB size phi: Var = mu + mu^2/phi. Large phi = Poisson."""
    excess = ((y - mu) ** 2 - mu).sum() / (mu ** 2).sum()
    return 1 / excess if excess > 1e-4 else 1e4


# ---------- minutes ----------

MIN_FEATS = ["min_l3", "min_l5", "min_l10", "min_season_f", "min_lastszn_f", "early", "starter_l5", "started_last",
             "freed_min", "abs_exp_margin", "b2b", "pf_per_min_l10", "long_absence", "no_lastszn"]


def minutes_design(p):
    p = p.copy()
    p["min_season_f"] = p.min_season.fillna(p.min_l10)
    p["no_lastszn"] = p.min_lastszn.isna().astype(int)
    p["min_lastszn_f"] = p.min_lastszn.fillna(p.min_l10)
    p["early"] = 1 / (1 + p.n_season)               # lets last season matter more early on
    p["long_absence"] = (p.days_since_played > 10).astype(int)
    for c in ["starter_l5", "started_last", "pf_per_min_l10", "abs_exp_margin", "b2b", "freed_min"]:
        p[c] = p[c].fillna(p[c].median() if p[c].notna().any() else 0)
    p["freed_min"] = p.freed_min.clip(-40, 60)
    return p


def fit_minutes(t):
    from sklearn.linear_model import HuberRegressor
    X = t[MIN_FEATS].to_numpy(float); y = t["min"].to_numpy(float)
    # interactions: early-season blend of last season vs this season, starters and margin
    X = np.column_stack([X, X[:, 5] * (X[:, 4] - X[:, 3]), X[:, 6] * X[:, 9]])
    reg = HuberRegressor(alpha=1e-4, max_iter=500).fit(X, y)
    pred = reg.predict(X)
    resid = y - pred
    bins = np.quantile(pred, np.linspace(0, 1, 11)); bins[0], bins[-1] = -np.inf, np.inf
    qs = (np.arange(NQ) + 0.5) / NQ
    rq = np.array([np.quantile(resid[(pred >= bins[i]) & (pred < bins[i + 1])], qs) for i in range(10)])
    return {"reg": reg, "bins": bins, "resid_q": rq}


def predict_minutes(m, d):
    X = d[MIN_FEATS].to_numpy(float)
    X = np.column_stack([X, X[:, 5] * (X[:, 4] - X[:, 3]), X[:, 6] * X[:, 9]])
    pred = m["reg"].predict(X)
    b = np.clip(np.searchsorted(m["bins"], pred, side="right") - 1, 0, 9)
    grid = np.clip(pred[:, None] + m["resid_q"][b], 0.5, 53)      # NQ equally likely minutes values
    return pred, grid


# ---------- count distributions ----------

def nb_pmf(k, mu, phi):
    """NB pmf with mean mu, size phi; broadcasting."""
    p = phi / (phi + mu)
    return stats.nbinom.pmf(k, phi, p)


def dist_3pm(min_grid, r3a, mult3, phi3, p3, conc):
    """P(3PM = k), k = 0..KMAX_3PM, per row. Attempts NB around minutes x rate; makes beta-binomial."""
    R = len(r3a)
    n = np.arange(NMAX_3PA + 1); k = np.arange(KMAX_3PM + 1)
    mu = min_grid * (r3a * mult3)[:, None]                                  # R x Q
    Pn = nb_pmf(n[None, None, :], mu[:, :, None], phi3).mean(axis=1)        # R x N  (average over minutes)
    Pn[:, -1] += 1 - Pn.sum(1)                                              # tail mass into the last bin
    a = (p3 * conc)[:, None, None]; b = ((1 - p3) * conc)[:, None, None]
    BB = stats.betabinom.pmf(k[None, None, :], n[None, :, None], a, b)      # R x N x K
    return np.einsum("rn,rnk->rk", Pn, BB)


def dist_ast(min_grid, rast, multa, phia):
    k = np.arange(KMAX_AST + 1)
    mu = min_grid * (rast * multa)[:, None]
    P = nb_pmf(k[None, None, :], mu[:, :, None], phia).mean(axis=1)
    P[:, -1] += 1 - P.sum(1)
    return P


def p_at_least(P, line):
    """P(X >= line) for half-point lines (e.g. 2.5 -> P(X >= 3)) or integer rungs."""
    k = int(np.floor(line)) + (0 if float(line).is_integer() else 1)
    return P[:, k:].sum(1)


# ---------- fit / predict ----------

DEFAULT_GRID = {"h_rate": [8, 15, 30, 60], "season_decay": [0.3, 0.6, 0.85], "h_pct": [400, 1000, 3000],
                "K3": [3, 10, 30, 100], "KA": [10, 30, 100], "kappa": [100, 250, 500]}


def prepare(p):
    p = F.player_history(p)
    p = F.team_context(p)
    p = F.teammate_availability(p)
    return p


def fit(base, train_seasons, tune_seasons, grid=DEFAULT_GRID, verbose=False):
    """base: prepare()d table. Hyperparameters chosen by out-of-sample likelihood on tune_seasons (which must be
    inside train_seasons); weights then refit on all train_seasons. Nothing from later seasons is touched."""
    train_seasons, tune_seasons = set(train_seasons), set(tune_seasons)
    best = {}
    # 1) rate half-life, season decay and K: Poisson likelihood of attempts/assists given actual minutes
    for target, Kname in (("fg3a", "K3"), ("ast", "KA")):
        scores = {}
        for h, sd, K in itertools.product(grid["h_rate"], grid["season_decay"], grid[Kname]):
            d = add_rate_sums(base, h, sd, 400)
            tr = d[d.season.isin(train_seasons - tune_seasons) & d.played]
            prior = _priors(tr)
            d = rate_estimates(d, prior, K, K)
            v = d[d.season.isin(tune_seasons) & d.played & (d.S_min > 0)]
            mu = v["min"] * (v.r3a if target == "fg3a" else v.rast)
            scores[(h, sd, K)] = (mu - v[target] * np.log(mu.clip(1e-9))).mean()
        b = min(scores, key=scores.get)
        best[target] = b
        if verbose: print(target, "best (half-life, season_decay, K):", b, round(scores[b], 5))
    # 2) shooting: half-life and prior strength by binomial likelihood
    scores = {}
    for hp, kap in itertools.product(grid["h_pct"], grid["kappa"]):
        d = add_rate_sums(base, best["fg3a"][0], best["fg3a"][1], hp)
        tr = d[d.season.isin(train_seasons - tune_seasons) & d.played]
        d = rate_estimates(d, _priors(tr), best["fg3a"][2], best["ast"][2])
        coef = fit_shooting_prior(d[d.season.isin(train_seasons - tune_seasons) & d.played])
        d = fg3pct_estimate(d, coef, kap)
        v = d[d.season.isin(tune_seasons) & d.played & (d.fg3a > 0)]
        scores[(hp, kap)] = -(v.fg3m * np.log(v.p3) + (v.fg3a - v.fg3m) * np.log1p(-v.p3)).sum() / v.fg3a.sum()
    best["pct"] = min(scores, key=scores.get)
    if verbose: print("3P% best (half-life, kappa):", best["pct"], round(scores[best["pct"]], 5))
    return refit(base, train_seasons, best)


def _priors(tr):
    rate = {g: (x.fg3a.sum() / x["min"].sum(), x.ast.sum() / x["min"].sum()) for g, x in tr.groupby("pos_group")}
    usg = (tr.fga + 0.44 * tr.fta + tr.tov).sum() / tr["min"].sum()
    return {"rate": rate, "usg": usg}


def build(base, hp, prior, coef):
    d = add_rate_sums(base, hp["fg3a"][0], hp["fg3a"][1], hp["pct"][0])
    if hp["ast"][:2] != hp["fg3a"][:2]:
        da = add_rate_sums(base, hp["ast"][0], hp["ast"][1], hp["pct"][0])
        d["S_ast"], d["S_min_ast"] = da.S_ast, da.S_min
    else:
        d["S_min_ast"] = d.S_min
    d = rate_estimates(d, prior, hp["fg3a"][2], hp["ast"][2])
    pra = d.pos_group.map({g: v[1] for g, v in prior["rate"].items()})
    d["rast"] = (d.S_ast + hp["ast"][2] * pra) / (d.S_min_ast + hp["ast"][2])
    if coef is not None:
        d = fg3pct_estimate(d, coef, hp["pct"][1])
    return glm_design(minutes_design(d))


def refit(base, train_seasons, hp):
    d0 = add_rate_sums(base, hp["fg3a"][0], hp["fg3a"][1], hp["pct"][0])
    tr0 = d0[d0.season.isin(train_seasons) & d0.played]
    prior = _priors(tr0)
    d = build(base, hp, prior, None)
    tr = d[d.season.isin(train_seasons) & d.played & (d.S_min > 0) & d.min_l10.notna()]
    coef = fit_shooting_prior(tr)
    d = fg3pct_estimate(d, coef, hp["pct"][1])
    tr = d[d.season.isin(train_seasons) & d.played & (d.S_min > 0) & d.min_l10.notna()]
    X3, XA = tr[GLM_3PA].to_numpy(float), tr[GLM_AST].to_numpy(float)
    b3 = fit_poisson_offset(tr.fg3a.to_numpy(float), X3, np.log(tr["min"] * tr.r3a))
    ba = fit_poisson_offset(tr.ast.to_numpy(float), XA, np.log(tr["min"] * tr.rast))
    mu3 = tr["min"] * tr.r3a * np.exp(X3 @ b3); mua = tr["min"] * tr.rast * np.exp(XA @ ba)
    mins = fit_minutes(tr)
    return {"hp": hp, "prior": prior, "coef": coef, "b3": b3, "ba": ba,
            "phi3": nb_dispersion(tr.fg3a.to_numpy(float), mu3.to_numpy()),
            "phia": nb_dispersion(tr.ast.to_numpy(float), mua.to_numpy()),
            "minutes": mins, "train_seasons": sorted(train_seasons)}


def predict(model, base, rows):
    """rows: boolean mask over base (player-games to price). Returns the rows with means and full pmfs."""
    d = build(base, model["hp"], model["prior"], model["coef"])
    d = d[rows & (d.S_min > 0) & d.min_l10.notna()].copy()
    m_pred, grid = predict_minutes(model["minutes"], d)
    d["min_pred"] = m_pred
    mult3 = np.exp(d[GLM_3PA].to_numpy(float) @ model["b3"])
    multa = np.exp(d[GLM_AST].to_numpy(float) @ model["ba"])
    P3, PA = [], []
    for i in range(0, len(d), 2000):
        s = slice(i, i + 2000)
        P3.append(dist_3pm(grid[s], d.r3a.to_numpy()[s], mult3[s], model["phi3"], d.p3.to_numpy()[s],
                           d.p3_conc.to_numpy()[s]))
        PA.append(dist_ast(grid[s], d.rast.to_numpy()[s], multa[s], model["phia"]))
    P3, PA = np.vstack(P3), np.vstack(PA)
    d["mean_3pm"] = P3 @ np.arange(P3.shape[1]); d["mean_ast"] = PA @ np.arange(PA.shape[1])
    return d, P3, PA
