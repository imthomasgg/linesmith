"""Plain-script tests (run: python nba-props/tests/test_model.py). Synthetic data only, no files needed."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np, pandas as pd
from nbaprops import features as F, model as M


def test_ew_sums_prior_only_and_season_decay():
    df = pd.DataFrame({"pid": [1, 1, 1, 1], "season": [2023, 2023, 2024, 2024],
                       "date": pd.to_datetime(["2023-01-01", "2023-01-03", "2023-11-01", "2023-11-03"]),
                       "game_id": [1, 2, 3, 4], "x": [2.0, np.nan, 4.0, 1.0]})
    S = F.ew_sums(df, "pid", ["x"], decay=0.5, season_decay=0.1)["S_x"].tolist()
    assert S[0] == 0                       # nothing known before the first game
    assert S[1] == 2.0                     # own game never included
    assert abs(S[2] - 0.2) < 1e-12         # DNP skipped, then season decay 0.1
    assert abs(S[3] - (0.2 * 0.5 + 4)) < 1e-12


def test_pmfs_sum_to_one_and_lines():
    grid = np.full((3, M.NQ), 30.0)
    P3 = M.dist_3pm(grid, np.array([0.2, 0.05, 0.3]), np.ones(3), 50.0, np.array([0.38, 0.3, 0.4]), np.array([300., 300., 300.]))
    PA = M.dist_ast(grid, np.array([0.2, 0.05, 0.3]), np.ones(3), 40.0)
    assert np.allclose(P3.sum(1), 1) and np.allclose(PA.sum(1), 1)
    # mean 3PM ~ minutes * rate * pct
    assert abs(P3[0] @ np.arange(P3.shape[1]) - 30 * 0.2 * 0.38) < 0.05
    assert np.allclose(M.p_at_least(P3, 2.5), P3[:, 3:].sum(1))
    assert np.allclose(M.p_at_least(P3, 3), P3[:, 3:].sum(1))
    assert np.all(np.diff([M.p_at_least(PA, k)[0] for k in range(1, 10)]) <= 0)


def test_teammate_availability_freed_minutes():
    # team 1: A and B play 10 games, then B is out in game 11. A should see ~B's minutes freed in game 11.
    # B is inactive (not on the box) in game 10: A sees B's minutes freed. A dressed-but-unused B is not
    # knowable before the game, so it frees nothing.
    def rows(dnp_dressed):
        out = []
        for g in range(11):
            for pid, mins in ((1, 30.0), (2, 25.0)):
                if pid == 2 and g == 10 and not dnp_dressed:
                    continue
                played = not (pid == 2 and g == 10)
                out.append(dict(game_id=g, date=pd.Timestamp("2024-01-01") + pd.Timedelta(days=g), season=2024, tid=1,
                                pid=pid, played=played, min=mins if played else np.nan, fga=10.0 if played else np.nan,
                                fta=2.0 if played else np.nan, tov=1.0 if played else np.nan, ast=3.0 if played else np.nan))
        return pd.DataFrame(out)
    a = F.teammate_availability(rows(False)).query("pid == 1").set_index("game_id")
    assert abs(a.loc[10, "freed_min"] - 25.0) < 1e-9
    assert abs(a.loc[5, "freed_min"]) < 1e-9
    b = F.teammate_availability(rows(True)).query("pid == 1").set_index("game_id")
    assert abs(b.loc[10, "freed_min"]) < 1e-9
    # injury report says questionable (55%): half-ish freed
    ti = pd.DataFrame([dict(game_id=10, tid=1, pid=2, p_in=0.55)])
    c = F.teammate_availability(rows(False), tonight_in=ti).query("pid == 1").set_index("game_id")
    assert abs(c.loc[10, "freed_min"] - 25.0 * 0.45) < 1e-9


if __name__ == "__main__":
    for name, f in list(globals().items()):
        if name.startswith("test_"):
            f(); print("ok", name)
