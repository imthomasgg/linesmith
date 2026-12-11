"""Walk-forward fits: one model per graded season, each fit only on earlier seasons (hoopR season years)."""
import os, sys, pickle, time
sys.path.insert(0, os.path.dirname(__file__))
from nbaprops.data import load_box
from nbaprops import model as M

OUT = os.environ.get("NBA_MODELS", "/mnt/project-files/nba-props/models")
if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    import pandas as pd
    bp = os.path.join(OUT, "base.pkl")
    if os.path.exists(bp):
        base = pd.read_pickle(bp)
    else:
        base = M.prepare(load_box(range(2017, 2028))); base.to_pickle(bp)
    tests = [int(a) for a in sys.argv[1:] if a.isdigit()] or [2024, 2025, 2026, 2027]   # 2023-24 .. 2026-27 (sealed)
    for test in tests:
        t = time.time()
        prev = os.path.join(OUT, f"model_for_{test}.pkl")
        if "--retune" not in sys.argv and os.path.exists(prev):
            # tuned rate/shooting settings depend only on box-score rates, so a feature fix elsewhere keeps them
            hp = pickle.load(open(prev, "rb"))["hp"]
            m = M.refit(base, set(range(2017, test)), hp)
        else:
            m = M.fit(base, range(2017, test), [test - 2, test - 1], verbose=True)
        m.pop("minutes_debug", None)
        pickle.dump(m, open(os.path.join(OUT, f"model_for_{test}.pkl"), "wb"))
        print("fit for", test, "on", m["train_seasons"], f"{time.time()-t:.0f}s", flush=True)
