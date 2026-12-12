"""Turn model distributions + historical odds into bets, then grade them exactly as the locked plan says.

Bet snapshot = 60 min before tip; close = last snapshot before tip. Flat 1u per bet (ladders: 1u per rung) at the
best price across books; the median book's price is graded too. Void if the player doesn't play.
"""
import numpy as np
import pandas as pd

from .odds import consensus_line, nb_fair_ladder

MAIN_EDGES = [0.02, 0.03, 0.04, 0.05, 0.06, 0.08]
LADDER_EDGES = [0.05, 0.08, 0.10, 0.15, 0.20]
CAPS = [0.08, 0.12, 0.15, 0.20, None]


def model_prob(P, side, point):
    """P(over point) from a pmf row (half-point lines; integer rung k given as point k-0.5)."""
    k = int(np.floor(point)) + 1
    po = P[k:].sum()
    return po if side == "Over" else 1 - po


def offers(df, preds, nv, phi_mkt):
    """All priced offers at the bet snapshot with model prob, no-vig fair prob, best/median price.
    preds: dict (game_id, pid) -> {"3pm": pmf, "ast": pmf}. phi_mkt: {"3pm": phi, "ast": phi} for ladder fair."""
    b = df[(df.snap == "bet") & df.game_id.notna() & df.pid.notna()]
    grp = ["game_id", "pid", "stat", "kind", "side", "point"]
    o = b.groupby(grp).agg(best_dec=("dec", "max"), med_dec=("dec", "median"), n_books=("book", "nunique"),
                           best_book=("book", lambda s: s.iloc[np.argmax(b.loc[s.index, "dec"].to_numpy())])).reset_index()
    o = o[[(g, p) in preds for g, p in zip(o.game_id, o.pid)]]
    o["p_model"] = [model_prob(preds[(g, p)][s], sd, pt) for g, p, s, sd, pt in zip(o.game_id, o.pid, o.stat, o.side, o.point)]
    # fair (no-vig) prob: mains from the same point; ladders and missing points from the consensus main line via NB
    nvb = nv[nv.snap == "bet"]
    o = o.merge(nvb[["game_id", "pid", "stat", "point", "p_over_nv", "nv_source"]], on=["game_id", "pid", "stat", "point"], how="left")
    cons = consensus_line(nvb).set_index(["game_id", "pid", "stat"])[["point", "p_over_nv"]]
    fair = []
    for r in o.itertuples():
        if r.kind == "main" and not np.isnan(r.p_over_nv):
            po = r.p_over_nv
        else:
            key = (r.game_id, r.pid, r.stat)
            if key not in cons.index:
                fair.append(np.nan); continue
            line, q = cons.loc[key]
            po = nb_fair_ladder(line, q, phi_mkt[r.stat], [int(np.floor(r.point)) + 1])[0]
        fair.append(po if r.side == "Over" else 1 - po)
    o["p_fair"] = fair
    o["ev_best"] = o.p_model * o.best_dec - 1
    o["ev_med"] = o.p_model * o.med_dec - 1
    o["playable_to_dec"] = (1 + 0) / o.p_model      # refined per threshold in select()
    return o


def close_fair(df, nv, phi_mkt):
    """Fair prob of each (game, pid, stat, side, point) at the close, for CLV."""
    c = nv[nv.snap == "close"]
    cons = consensus_line(c).set_index(["game_id", "pid", "stat"])[["point", "p_over_nv"]]
    same = c.set_index(["game_id", "pid", "stat", "point"]).p_over_nv
    def f(g, p, s, side, point):
        key = (g, p, s, point)
        if key in same.index:
            po = same.loc[key]
            po = po.iloc[0] if hasattr(po, "iloc") else po
        elif (g, p, s) in cons.index:
            line, q = cons.loc[(g, p, s)]
            po = nb_fair_ladder(line, q, phi_mkt[s], [int(np.floor(point)) + 1])[0]
        else:
            return np.nan
        return po if side == "Over" else 1 - po
    return f


def select(o, kind, min_edge, cap, elig):
    """Bets for one play type. elig: set of (game_id, pid) passing the player guardrails."""
    x = o[(o.kind == kind) & (o.n_books >= 2)].copy()
    x = x[np.array([(g, p) in elig for g, p in zip(x.game_id, x.pid)], dtype=bool)]
    x = x[x.p_fair.notna()]
    if cap is not None:
        x = x[(x.p_model - x.p_fair).abs() <= cap]
    x = x[x.ev_best >= min_edge]
    if kind == "main":
        # one side per player per stat: the best EV offer; max 3u per game
        x = x.sort_values("ev_best", ascending=False).drop_duplicates(["game_id", "pid", "stat"])
        x = x.groupby("game_id").head(3)
        x["units_live"] = 1.0
    else:
        x = x[x.side == "Over"]
        x = x.sort_values("ev_best", ascending=False).groupby(["game_id", "pid", "stat"]).head(3)
        x = x.sort_values(["game_id", "pid", "stat", "point"])
        x["rung"] = x.groupby(["game_id", "pid", "stat"]).cumcount() + 1
        x["units_live"] = x.rung.map({1: 0.5, 2: 0.25, 3: 0.2})
        # exposure cap: 1.5u of ladders per team per game (live units), highest EV kept
        x = x.sort_values("ev_best", ascending=False)
        x["cum"] = x.groupby(["game_id", "team"])["units_live"].cumsum() if "team" in x else x.groupby("game_id")["units_live"].cumsum()
        x = x[x.cum <= 1.5 + 1e-9].drop(columns="cum")
    x["playable_to_dec"] = (1 + min_edge) / x.p_model
    return x


def settle(bets, actual, cf):
    """actual: dict (game_id, pid) -> {"3pm": n, "ast": n} for players who played. cf: close_fair function."""
    b = bets.copy()
    y = [actual.get((g, p), {}).get(s) for g, p, s in zip(b.game_id, b.pid, b.stat)]
    b["y"] = y
    b = b[b.y.notna()].copy()                                   # did not play -> void
    k = np.floor(b.point) + 1
    over = b.y >= k
    b["win"] = np.where(b.side == "Over", over, ~over).astype(int)
    b["pnl_best"] = np.where(b.win == 1, b.best_dec - 1, -1.0)
    b["pnl_med"] = np.where(b.win == 1, b.med_dec - 1, -1.0)
    b["p_close"] = [cf(g, p, s, sd, pt) for g, p, s, sd, pt in zip(b.game_id, b.pid, b.stat, b.side, b.point)]
    b["clv"] = b.p_close * b.best_dec - 1                       # EV of our price at the closing fair prob
    return b


def summarize(b, dates=None, n_boot=2000, seed=0):
    """Per-season and pooled metrics; z = pooled ROI / bootstrap SE resampling whole game dates."""
    def one(x):
        r = {"bets": len(x), "win_rate": x.win.mean(), "roi_best": x.pnl_best.mean(), "roi_med": x.pnl_med.mean(),
             "avg_clv": x.clv.mean(), "beat_close": (x.clv > 0).mean(),
             "logloss_model": -np.mean(np.where(x.win == 1, np.log(x.p_model), np.log(1 - x.p_model))),
             "logloss_market": -np.mean(np.where(x.win == 1, np.log(x.p_fair), np.log(1 - x.p_fair)))}
        return pd.Series(r)
    per = b.groupby("season").apply(one, include_groups=False)
    pooled = one(b)
    rng = np.random.default_rng(seed)
    d = b.groupby("date").pnl_best.agg(["sum", "size"])
    S, N = d["sum"].to_numpy(), d["size"].to_numpy()
    idx = rng.integers(0, len(d), (n_boot, len(d)))
    boots = S[idx].sum(1) / N[idx].sum(1)
    pooled["se"] = boots.std()
    pooled["z"] = pooled.roi_best / pooled.se if pooled.se > 0 else np.nan
    return per, pooled
