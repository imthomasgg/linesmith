"""Load hoopR (ESPN) box scores into one tidy player-game table with team context.

Regular season only. A row = a player who appeared on a game's box score (dressed). Players who were inactive
don't appear at all; `played` is False for dressed players who didn't play (DNP).
"""
import os, glob
import numpy as np
import pandas as pd

DATA = os.environ.get("NBA_DATA", "/mnt/project-files/nba-props/data")
SEASON_LABEL = {y: f"{y-1}-{str(y)[2:]}" for y in range(2010, 2040)}   # hoopR 2024 -> "2023-24"

PCOLS = {"game_id": "game_id", "season": "season", "game_date": "date", "game_date_time": "tip",
         "athlete_id": "pid", "athlete_display_name": "name", "team_id": "tid", "opponent_team_id": "oid",
         "team_abbreviation": "team", "opponent_team_abbreviation": "opp", "team_display_name": "team_full",
         "opponent_team_display_name": "opp_full", "home_away": "home_away",
         "minutes": "min", "field_goals_made": "fgm", "field_goals_attempted": "fga",
         "three_point_field_goals_made": "fg3m", "three_point_field_goals_attempted": "fg3a",
         "free_throws_made": "ftm", "free_throws_attempted": "fta", "offensive_rebounds": "oreb",
         "assists": "ast", "turnovers": "tov", "fouls": "pf", "points": "pts", "starter": "starter",
         "did_not_play": "dnp", "athlete_position_abbreviation": "pos"}
TCOLS = {"game_id": "game_id", "team_id": "tid", "field_goals_made": "t_fgm", "field_goals_attempted": "t_fga",
         "three_point_field_goals_made": "t_fg3m", "three_point_field_goals_attempted": "t_fg3a",
         "free_throws_attempted": "t_fta", "offensive_rebounds": "t_oreb", "total_turnovers": "t_tov",
         "assists": "t_ast", "team_score": "t_pts", "opponent_team_score": "o_pts"}


def load_box(seasons=None, data=DATA):
    """seasons: hoopR season years (ending year, e.g. 2024 = 2023-24). Returns player-game DataFrame."""
    files = sorted(glob.glob(os.path.join(data, "hoopr", "player_box_*.parquet")))
    years = [int(f[-12:-8]) for f in files]
    if seasons is not None:
        years = [y for y in years if y in set(seasons)]
    P, T = [], []
    for y in years:
        p = pd.read_parquet(os.path.join(data, "hoopr", f"player_box_{y}.parquet"))
        t = pd.read_parquet(os.path.join(data, "hoopr", f"team_box_{y}.parquet"))
        P.append(p[p.season_type == 2][list(PCOLS)].rename(columns=PCOLS))
        T.append(t[t.season_type == 2][list(TCOLS)].rename(columns=TCOLS))
    p, t = pd.concat(P, ignore_index=True), pd.concat(T, ignore_index=True)
    p["date"] = pd.to_datetime(p["date"])
    for c in ["min", "fgm", "fga", "fg3m", "fg3a", "ftm", "fta", "oreb", "ast", "tov", "pf", "pts"]:
        p[c] = pd.to_numeric(p[c], errors="coerce")
    # drop All-Star and other exhibition games filed as regular season: those "teams" play 1 game, real ones dozens
    ng = p.groupby(["season", "tid"]).game_id.nunique()
    real = set(ng[ng >= 0.5 * ng.groupby(level=0).transform("median")].index)
    keep = p.groupby("game_id").apply(lambda x: all((s_, t_) in real for s_, t_ in zip(x.season, x.tid)), include_groups=False)
    p = p[p.game_id.isin(keep[keep].index)]
    p["dnp"] = p["dnp"].fillna(False).astype(bool)
    p["played"] = (~p["dnp"]) & (p["min"].fillna(0) > 0)
    p.loc[~p.played, ["min", "fgm", "fga", "fg3m", "fg3a", "ftm", "fta", "oreb", "ast", "tov", "pf", "pts"]] = np.nan
    p["starter"] = p["starter"].fillna(False).astype(bool) & p["played"]
    p["home"] = (p["home_away"] == "home").astype(int)
    p = p.drop_duplicates(["game_id", "pid"])

    # team totals and the opponent's, per game
    t = t.drop_duplicates(["game_id", "tid"])
    t["t_poss"] = t.t_fga + 0.44 * t.t_fta - t.t_oreb + t.t_tov
    # team minutes from the box (240 + 25 per OT); players' minutes summed is the most reliable source
    tm = p.groupby(["game_id", "tid"])["min"].sum().rename("t_min").reset_index()
    t = t.merge(tm, on=["game_id", "tid"], how="left")
    o = t.rename(columns={c: "o" + c[1:] for c in t.columns if c.startswith("t_")}).rename(columns={"tid": "oid"})
    o = o[["game_id", "oid", "o_fga", "o_fg3a", "o_fg3m", "o_fta", "o_oreb", "o_tov", "o_ast", "o_poss"]]
    g = t.merge(o, on="game_id")
    g = g[g.tid != g.oid]
    p = p.merge(g, on=["game_id", "tid"], how="left", suffixes=("", "_g"))
    p = p.drop(columns=[c for c in p.columns if c.endswith("_g")])
    p["season_label"] = p.season.map(SEASON_LABEL)
    return p.sort_values(["date", "game_id", "tid", "pid"]).reset_index(drop=True)


def team_games(p):
    """One row per team-game with pace and ratings inputs, in date order."""
    cols = ["game_id", "season", "date", "tid", "oid", "home", "t_pts", "o_pts", "t_poss", "o_poss",
            "t_fga", "t_fg3a", "t_fg3m", "t_ast", "o_fga", "o_fg3a", "o_fg3m", "o_ast", "t_min", "t_tov", "t_fta"]
    g = p.groupby(["game_id", "tid"], as_index=False).first()[cols]
    return g.sort_values(["date", "game_id", "tid"]).reset_index(drop=True)
