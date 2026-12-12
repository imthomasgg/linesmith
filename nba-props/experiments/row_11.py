"""Row 11: wider 3P% kappa grid + minutes shrink toward last-10, both picked on the two seasons before each graded season."""
import os, sys, pickle, json, numpy as np, pandas as pd
sys.path.insert(0, '/home/user/linesmith/nba-props')
os.environ["NBA_MODELS"] = "/home/user/exp/models11"
SRC = "/mnt/project-files/nba-props/models"
os.makedirs("/home/user/exp/models11", exist_ok=True)
from nbaprops import model as M
base = pd.read_pickle(os.path.join(SRC, "base.pkl"))
import shutil; shutil.copy(os.path.join(SRC, "base.pkl"), "/home/user/exp/models11/base.pkl") if not os.path.exists("/home/user/exp/models11/base.pkl") else None
KAPPAS = [250, 500, 1000, 2000, 4000]; LAMS = [1, 0.85, 0.7, 0.55]
LAM = {"v": 1.0}
_orig = M.predict_minutes
def pm(m, d):
    pred, grid = _orig(m, d)
    l10 = d.min_l10.to_numpy(float)
    new = LAM["v"] * pred + (1 - LAM["v"]) * np.where(np.isnan(l10), pred, l10)
    return new, np.clip(grid + (new - pred)[:, None], 0.5, 53)
M.predict_minutes = pm
chosen = json.load(open("/home/user/exp/chosen11.json")) if os.path.exists("/home/user/exp/chosen11.json") else {}
for S in (2024, 2025, 2026):
    if str(S) in chosen: continue
    old = pickle.load(open(os.path.join(SRC, f"model_for_{S}.pkl"), "rb")); hp = old["hp"]
    train, tune = set(range(2017, S)), {S - 2, S - 1}
    d = M.add_rate_sums(base, hp["fg3a"][0], hp["fg3a"][1], hp["pct"][0])
    tr = d[d.season.isin(train - tune) & d.played]
    d = M.rate_estimates(d, M._priors(tr), hp["fg3a"][2], hp["ast"][2])
    coef = M.fit_shooting_prior(d[d.season.isin(train - tune) & d.played])
    sc = {}
    for kap in KAPPAS:
        e = M.fg3pct_estimate(d.copy(), coef, kap)
        v = e[e.season.isin(tune) & e.played & (e.fg3a > 0)]
        sc[kap] = float(-(v.fg3m * np.log(v.p3) + (v.fg3a - v.fg3m) * np.log1p(-v.p3)).sum() / v.fg3a.sum())
    kap = min(sc, key=sc.get)
    # minutes lambda: minutes error on the tune seasons with the old model's minutes fit
    dd = M.build(base, hp, old["prior"], old["coef"])
    v = dd[dd.season.isin(tune) & dd.played & (dd.S_min > 0) & dd.min_l10.notna()]
    pred, _ = _orig(old["minutes"], v)
    ms = {l: float(np.mean((v["min"].to_numpy() - (l * pred + (1 - l) * v.min_l10.to_numpy())) ** 2)) for l in LAMS}
    lam = min(ms, key=ms.get)
    hp2 = dict(hp); hp2["pct"] = (hp["pct"][0], kap)
    m = M.refit(base, train, hp2); m["minutes_lambda"] = lam
    pickle.dump(m, open(f"/home/user/exp/models11/model_for_{S}.pkl", "wb"))
    chosen[str(S)] = {"kappa_scores": sc, "kappa": kap, "lambda_mse": ms, "lambda": lam}
    json.dump(chosen, open("/home/user/exp/chosen11.json", "w"), indent=1)
    print(S, chosen[str(S)], flush=True)
# price the graded seasons with the new models and grade 3s mains
import run_grade as R
from nbaprops import grade as G
from nbaprops.injury import load_reports
rep = load_reports(os.path.join(R.DATA, "injury", "injury_reports.jsonl"))
props = pd.read_parquet(os.path.join(R.DATA, "odds", "props_matched.parquet"))
props = props[props.stat == "3pm"].dropna(subset=["game_id", "pid"])
props["game_id"] = props.game_id.astype(int); props["pid"] = props.pid.astype(int)
props["season"] = props.game_id.map(base.drop_duplicates("game_id").set_index("game_id").season)
built = {}
for S in (2024, 2025, 2026):
    LAM["v"] = chosen[str(S)]["lambda"]
    p = f"/home/user/exp/built11_{S}.pkl"
    if os.path.exists(p):
        o, elig, actual, cf_args, info = pickle.load(open(p, "rb"))
    else:
        cap = {}
        orig_cf = G.close_fair; G.close_fair = lambda df, nv, phi: cap.setdefault("a", (df, nv, phi))
        try:
            o, elig, actual, _, info = R.build_season(S, base, rep, props)
        finally:
            G.close_fair = orig_cf
        cf_args = cap["a"]
        o = o[(o.stat == "3pm") & (o.kind == "main")]
        pickle.dump((o, elig, actual, cf_args, info), open(p, "wb"))
    built[S] = (o, elig, actual, G.close_fair(*cf_args), info)
    print("built", S, flush=True)
res, ch, gb = R.grade_built(built)
g = gb[("3pm", "main")]
g.to_csv("/home/user/exp/bets_row11.csv", index=False); pd.DataFrame(ch).to_csv("/home/user/exp/thr_row11.csv", index=False)
for per, pooled in res:
    print(per.round(4).to_string()); print(pooled.drop("play_type").astype(float).round(4).to_string())
