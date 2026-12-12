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
    rep = load_reports(os.path.join(DATA, "injury", "injury_reports.jsonl"))
    built = R.build_season(2027, base, rep, props)
    if built is None:
        print("no paper games with injury reports yet"); return {"bets": 0, "note": "no paper games with injury reports yet"}
    o, elig, actual, cf, info = built
    x = G.select(R.blended(o, FROZEN["blend_w"]), FROZEN["kind"], FROZEN["min_edge"], FROZEN["cap"], elig)
    x = x[x.stat == FROZEN["stat"]]
    b = G.settle(x, actual, cf)
    # staking comparison only (the test itself is graded at 1u flat): quarter Kelly on a fixed 100u bankroll,
    # sized from the bet-time blend probability, and from the closing fair probability (hindsight, not bettable)
    for col, p in (("kelly_bet_u", b.p_model), ("kelly_close_u", b.p_close)):
        b[col.replace("_u", "_stake")] = 25 * np.clip((p * b.best_dec - 1) / (b.best_dec - 1), 0, None)
        b[col] = b[col.replace("_u", "_stake")] * b.pnl_best
    who = base.drop_duplicates(["game_id", "pid"]).set_index(["game_id", "pid"])[["name", "team", "opp"]]
    b = b.drop(columns=["team"]).join(who, on=["game_id", "pid"])   # team id -> abbreviations for the dashboard
    out = os.path.join(DATA, "paper"); os.makedirs(out, exist_ok=True)
    b.to_csv(os.path.join(out, "paper_bets.csv"), index=False)
    s = {"games_priced": int(o.game_id.nunique()), "last_game": str(pd.to_datetime(b.date).max().date()) if len(b) else None,
         "bets": int(len(b)), "flat_units": float(b.pnl_best.sum()),
         "kelly_bet_units": float(b.kelly_bet_u.sum()), "kelly_close_units": float(b.kelly_close_u.sum()), **info}
    if len(b) >= 2:
        per, pooled = G.summarize(b)
        s.update({k: float(v) for k, v in pooled.items()})
        s["logloss_market"] = float(pooled.logloss_market)
    json.dump(s, open(os.path.join(out, "paper_summary.json"), "w"), indent=1, default=str)
    print(json.dumps(s, default=str))
    return s


if __name__ == "__main__":
    main()
