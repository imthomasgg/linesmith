"""Experiment log row 9: paper test of the 3s main-line market blend, settings frozen Dec 12 2026.

  python paper.py [--no-refresh]

Refreshes the 2026-27 hoopR box scores, rebuilds the feature table, prices every 3s main line in the paper odds
(games from Dec 11 2026, pulled on Thomas's PC by paper_pull.py) with the frozen model_for_2027, and grades the
frozen rule. Nothing here is tuned: the settings below are fixed until the season-end verdict.
Writes <data>/paper/paper_bets.csv and paper_summary.json.
"""
import os, sys, glob, json, pickle, urllib.request
sys.path.insert(0, os.path.dirname(__file__))
import numpy as np, pandas as pd
from nbaprops import model as M, odds as O, grade as G
from nbaprops.data import load_box
from nbaprops.injury import load_reports
import run_grade as R

DATA, MODELS = R.DATA, R.MODELS
FROZEN = {"stat": "3pm", "kind": "main", "blend_w": 0.25, "min_edge": 0.06, "cap": 0.12, "model": "model_for_2027.pkl",
          "start": "2026-12-11"}
# Row 13 (frozen Dec 12 2026): calibration layer fit on 2023-24..2025-26, per side; edge/cap picked on those seasons
CALIB = {"Over": (-0.05485869, 0.41794803, 0.50811200), "Under": (0.05485875, 0.41791773, 0.50811863),
         "min_edge": 0.08, "cap": 0.12}


def _logit(p):
    p = np.clip(p, 1e-4, 1 - 1e-4); return np.log(p / (1 - p))


def calibrated(o):
    o = o.copy()
    for side in ("Over", "Under"):
        a, b, c = CALIB[side]
        m = (o.side == side) & o.p_fair.notna()
        o.loc[m, "p_model"] = 1 / (1 + np.exp(-(a + b * _logit(o.loc[m, "p_model"]) + c * _logit(o.loc[m, "p_fair"]))))
    o["ev_best"] = o.p_model * o.best_dec - 1; o["ev_med"] = o.p_model * o.med_dec - 1
    return o


VARIANTS = {
    "blend25": {"label": "25% model blend (row 9)", "prob": lambda o: R.blended(o, FROZEN["blend_w"]),
                "min_edge": FROZEN["min_edge"], "cap": FROZEN["cap"], "bets": "paper_bets.csv", "summary": "paper_summary.json"},
    "calib": {"label": "Calibration layer (row 13)", "prob": calibrated, "min_edge": CALIB["min_edge"], "cap": CALIB["cap"],
              "bets": "paper_bets_calib.csv", "summary": "paper_summary_calib.json"},
}
HOOPR = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download/{tag}/{name}"


def refresh_box(year=2027, only_missing=False):
    os.makedirs(os.path.join(DATA, "hoopr"), exist_ok=True)
    for tag, name in (("espn_nba_player_boxscores", f"player_box_{year}.parquet"),
                      ("espn_nba_team_boxscores", f"team_box_{year}.parquet")):
        dst = os.path.join(DATA, "hoopr", name)
        if only_missing and os.path.exists(dst):
            continue
        urllib.request.urlretrieve(HOOPR.format(tag=tag, name=name), dst + ".tmp")
        pd.read_parquet(dst + ".tmp")            # must parse before it replaces the old file
        os.replace(dst + ".tmp", dst)


def main(refresh=None):
    if refresh is None:
        refresh = "--no-refresh" not in sys.argv
    if refresh:
        refresh_box()
    box = load_box(range(2017, 2028))
    print("box scores through", box.date.max(), flush=True)
    base = M.prepare(box)
    files = sorted(glob.glob(os.path.join(DATA, "paper", "paper_props_r*.csv.gz")))
    if not files:
        print("no paper odds yet"); return {"bets": 0, "note": "no paper odds yet"}
    props = O.load_props(files)
    props = O.match(props, base)
    props = props.dropna(subset=["game_id", "pid"])
    props["game_id"] = props.game_id.astype(int); props["pid"] = props.pid.astype(int)
    props["season"] = props.game_id.map(base.drop_duplicates("game_id").set_index("game_id").season)
    props = props[props.et_date >= FROZEN["start"]]
    if props.empty:     # odds pulled for games the box scores don't have yet (hoopR lags about a day)
        print("paper odds waiting on box scores"); return {"bets": 0, "note": "paper odds waiting on box scores"}
    rep = load_reports(os.path.join(DATA, "injury", "injury_reports.jsonl"))
    built = R.build_season(2027, base, rep, props)
    if built is None:
        print("no paper games with injury reports yet"); return {"bets": 0, "note": "no paper games with injury reports yet"}
    o, elig, actual, cf, info = built
    out = os.path.join(DATA, "paper"); os.makedirs(out, exist_ok=True)
    who = base.drop_duplicates(["game_id", "pid"]).set_index(["game_id", "pid"])[["name", "team", "opp"]]
    res = {}
    for v, cfg in VARIANTS.items():
        x = G.select(cfg["prob"](o), FROZEN["kind"], cfg["min_edge"], cfg["cap"], elig)
        x = x[x.stat == FROZEN["stat"]]
        b = G.settle(x, actual, cf)
        # staking comparison only (the test itself is graded at 1u flat): quarter Kelly on a fixed 100u bankroll,
        # sized from the bet-time probability, and from the closing fair probability (hindsight, not bettable)
        for col, p in (("kelly_bet_u", b.p_model), ("kelly_close_u", b.p_close)):
            b[col.replace("_u", "_stake")] = 25 * np.clip((p * b.best_dec - 1) / (b.best_dec - 1), 0, None)
            b[col] = b[col.replace("_u", "_stake")] * b.pnl_best
        b = b.drop(columns=["team"]).join(who, on=["game_id", "pid"])   # team id -> abbreviations for the dashboard
        b.to_csv(os.path.join(out, cfg["bets"]), index=False)
        s = {"variant": v, "label": cfg["label"], "games_priced": int(o.game_id.nunique()),
             "last_game": str(pd.to_datetime(b.date).max().date()) if len(b) else None,
             "bets": int(len(b)), "flat_units": float(b.pnl_best.sum()),
             "kelly_bet_units": float(b.kelly_bet_u.sum()), "kelly_close_units": float(b.kelly_close_u.sum()), **info}
        if len(b) >= 2:
            per, pooled = G.summarize(b)
            s.update({k: float(v) for k, v in pooled.items()})
            if b.date.nunique() < 10:     # z bootstraps whole game dates: meaningless with only a few dates
                s["se"] = s["z"] = None
        json.dump(s, open(os.path.join(out, cfg["summary"]), "w"), indent=1, default=str)
        print(json.dumps(s, default=str))
        res[v] = s
    return res

if __name__ == "__main__":
    main()
