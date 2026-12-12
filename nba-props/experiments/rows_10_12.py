import os, sys, pickle, json, numpy as np, pandas as pd
sys.path.insert(0, '/home/user/linesmith/nba-props')
import run_grade as R
from nbaprops import grade as G
from sklearn.linear_model import LogisticRegression
L = lambda p: np.log(np.clip(p, 1e-4, 1 - 1e-4) / (1 - np.clip(p, 1e-4, 1 - 1e-4)))
built = {}
for s in (2024, 2025, 2026):
    o, elig, actual, cf_args, info = pickle.load(open(f'/home/user/nba_cache/built_{s}_on.pkl', 'rb'))
    o = o[(o.stat == '3pm') & (o.kind == 'main')].copy()
    o['y'] = [actual.get((g, p), {}).get('3pm') for g, p in zip(o.game_id, o.pid)]
    built[s] = [o, elig, actual, G.close_fair(*cf_args), info]
    print(s, len(o), flush=True)
base = pd.read_pickle(os.path.join(R.MODELS, "base.pkl"))[["game_id", "pid", "n_season"]]
nseason = {(g, p): n for g, p, n in zip(base.game_id, base.pid, base.n_season)}
rows = []
def summ(test, res):
    for per, pooled in res:
        rows.append({"test": test, **{k: (float(v) if k != 'play_type' else v) for k, v in pooled.items()},
                     **{f"roi_best_{k}": float(v) for k, v in per.roi_best.items()}})
# row 12: skip first 10 games
b12 = {s: [o, {gp for gp in elig if nseason.get(gp, 0) >= 10}, a, cf, i] for s, (o, elig, a, cf, i) in built.items()}
res, ch, gb = R.grade_built(b12); summ("row12 skip first 10 games", res)
pd.DataFrame(ch).to_csv('/home/user/exp/thr_row12.csv', index=False)
gb[('3pm', 'main')].to_csv('/home/user/exp/bets_row12.csv', index=False)
print(rows[-1], flush=True)
# row 10: calibration layer, fit per side on the other two seasons
b10 = {}
coefs = []
for s in built:
    o = built[s][0].copy()
    train = pd.concat([built[t][0] for t in built if t != s])
    train = train[train.y.notna() & train.p_fair.notna()]
    for side in ("Over", "Under"):
        t = train[train.side == side]
        k = np.floor(t.point) + 1
        w = np.where(side == "Over", t.y >= k, t.y < k).astype(int)
        X = np.column_stack([L(t.p_model), L(t.p_fair)])
        lr = LogisticRegression(C=1e6, max_iter=1000).fit(X, w)
        coefs.append({"graded": s, "side": side, "a": lr.intercept_[0], "b_model": lr.coef_[0][0], "c_market": lr.coef_[0][1], "n": len(t)})
        m = (o.side == side) & o.p_fair.notna()
        o.loc[m, "p_model"] = lr.predict_proba(np.column_stack([L(o.loc[m, "p_model"]), L(o.loc[m, "p_fair"])]))[:, 1]
    o["ev_best"] = o.p_model * o.best_dec - 1; o["ev_med"] = o.p_model * o.med_dec - 1
    b10[s] = [o] + built[s][1:]
print(pd.DataFrame(coefs).round(3).to_string(), flush=True)
pd.DataFrame(coefs).to_csv('/home/user/exp/calib_coefs.csv', index=False)
res, ch, gb = R.grade_built(b10); summ("row10 calibration layer", res)
pd.DataFrame(ch).to_csv('/home/user/exp/thr_row10.csv', index=False)
gb[('3pm', 'main')].to_csv('/home/user/exp/bets_row10.csv', index=False)
for test, g in (("row10", gb[('3pm','main')]),):
    ll = lambda p, w: -np.mean(np.where(w == 1, np.log(p), np.log(1 - p)))
    print(test, "logloss on bets", round(ll(g.p_model, g.win), 4), "market", round(ll(g.p_fair, g.win), 4))
pd.DataFrame(rows).to_csv('/home/user/exp/rows_10_12.csv', index=False)
print(pd.DataFrame(rows).round(4).to_string())
