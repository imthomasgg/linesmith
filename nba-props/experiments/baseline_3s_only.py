import sys, pickle, numpy as np, pandas as pd
sys.path.insert(0, '/home/user/linesmith/nba-props')
import run_grade as R
from nbaprops import grade as G
built = {}
for s in (2024, 2025, 2026):
    o, elig, actual, cf_args, info = pickle.load(open(f'/home/user/nba_cache/built_{s}_on.pkl', 'rb'))
    built[s] = (o[(o.stat == '3pm') & (o.kind == 'main')], elig, actual, G.close_fair(*cf_args), info)
res, ch, gb = R.grade_built(built)
for per, pooled in res:
    print(per.round(4).to_string()); print(pooled.drop("play_type").astype(float).round(4).to_string())
print(pd.DataFrame(ch).to_string())
