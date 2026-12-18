"""Plain-script test (run: python nba-props/tests/test_paper_nightly.py): the nightly scoring step of the 3s paper test
(paper.main, as server_paper.py runs it) on a small made-up season, with the frozen model_for_2027.pkl and the pinned
packages. Catches a package bump or a code change that breaks loading the frozen model or scoring. No network."""
import os, sys, csv, gzip, json, pickle, tempfile, warnings
HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
TMP = tempfile.TemporaryDirectory()
os.environ["NBA_DATA"] = TMP.name
os.environ["NBA_MODELS"] = os.path.join(HERE, "frozen")
sys.path.insert(0, HERE)
import numpy as np, pandas as pd
import paper

HOME, AWAY = ("MIA", "Miami Heat"), ("BOS", "Boston Celtics")
NAMES = {HOME: ["Jimmy Butler", "Tyler Herro", "Bam Adebayo", "Duncan Robinson", "Kevin Love", "Josh Richardson"],
         AWAY: ["Jayson Tatum", "Jaylen Brown", "Derrick White", "Jrue Holiday", "Al Horford", "Sam Hauser"]}
MINS = [36, 33, 30, 27, 22, 18]


def box_scores():
    rng = np.random.default_rng(1)
    for season, start, n in ((2026, "2025-11-01", 60), (2027, "2026-11-01", 22)):
        P, T = [], []
        for g in range(n):
            gid, day = season * 1000 + g, pd.Timestamp(start) + pd.Timedelta(days=2 * g)
            for (team, opp) in ((HOME, AWAY), (AWAY, HOME)):
                tot = dict.fromkeys(["fgm", "fga", "fg3m", "fg3a", "fta", "ast", "pts"], 0)
                for j, (name, m) in enumerate(zip(NAMES[team], MINS)):
                    fg3a = int(rng.poisson(m * 0.2)); fg3m = int(rng.binomial(fg3a, 0.37)); fga = int(m * 0.4) + fg3a // 2
                    fgm, ast = int(fga * 0.47), int(rng.poisson(m * 0.1))
                    P.append(dict(game_id=gid, season=season, season_type=2, game_date=day,
                                  game_date_time=(day + pd.Timedelta(hours=24)).tz_localize("UTC"),   # 7 PM Eastern
                                  athlete_id=(1 if team == HOME else 2) * 100 + j, athlete_display_name=name,
                                  team_id=1 if team == HOME else 2, opponent_team_id=2 if team == HOME else 1,
                                  team_abbreviation=team[0], opponent_team_abbreviation=opp[0], team_display_name=team[1],
                                  opponent_team_display_name=opp[1], home_away="home" if team == HOME else "away",
                                  minutes=float(m), field_goals_made=fgm, field_goals_attempted=fga,
                                  three_point_field_goals_made=fg3m, three_point_field_goals_attempted=fg3a,
                                  free_throws_made=2, free_throws_attempted=3, offensive_rebounds=1, assists=ast, turnovers=1,
                                  fouls=2, points=2 * fgm + fg3m + 2, starter=j < 5, did_not_play=False,
                                  athlete_position_abbreviation=["PG", "SG", "C", "SF", "PF", "G"][j]))
                    for k, v in (("fgm", fgm), ("fga", fga), ("fg3m", fg3m), ("fg3a", fg3a), ("fta", 3), ("ast", ast),
                                 ("pts", 2 * fgm + fg3m + 2)):
                        tot[k] += v
                T.append(dict(game_id=gid, team_id=1 if team == HOME else 2, season_type=2, field_goals_made=tot["fgm"],
                              field_goals_attempted=tot["fga"], three_point_field_goals_made=tot["fg3m"],
                              three_point_field_goals_attempted=tot["fg3a"], free_throws_attempted=tot["fta"],
                              offensive_rebounds=6, total_turnovers=6, assists=tot["ast"], team_score=tot["pts"],
                              opponent_team_score=0))
        os.makedirs(os.path.join(TMP.name, "hoopr"), exist_ok=True)
        pd.DataFrame(P).to_parquet(os.path.join(TMP.name, "hoopr", f"player_box_{season}.parquet"))
        pd.DataFrame(T).to_parquet(os.path.join(TMP.name, "hoopr", f"team_box_{season}.parquet"))
        yield pd.DataFrame(P)


def odds_and_reports(p27):
    """Two books post every player's 3s at 1.5, Over +150 / Under -190, 60 and 5 minutes before the 7 PM start; one
    injury report per game day at 5:30 PM (a Heat bench player Questionable, so the day has a report)."""
    games = p27[p27.game_date >= "2026-12-11"].drop_duplicates("game_id")
    os.makedirs(os.path.join(TMP.name, "paper")); os.makedirs(os.path.join(TMP.name, "injury"))
    with gzip.open(os.path.join(TMP.name, "paper", "paper_props_r1.csv.gz"), "wt", newline="") as f, \
            open(os.path.join(TMP.name, "injury", "injury_reports.jsonl"), "w") as rep:
        w = csv.writer(f)
        w.writerow(["event_id", "slate", "commence", "home", "away", "snap", "snap_time", "book", "market", "player", "side",
                    "point", "price"])
        for g in games.itertuples():
            tip = g.game_date + pd.Timedelta(hours=24)
            for snap, mins in (("bet", 60), ("close", 5)):
                for book in ("pinnacle", "fanduel"):
                    for name in NAMES[HOME] + NAMES[AWAY]:
                        for side, price in (("Over", 150), ("Under", -190)):
                            w.writerow([f"e{g.game_id}", str(g.game_date.date()), f"{tip:%Y-%m-%dT%H:%M:%SZ}", HOME[1], AWAY[1],
                                        snap, f"{tip - pd.Timedelta(minutes=mins):%Y-%m-%dT%H:%M:%SZ}", book, "player_threes",
                                        name, side, 1.5, price])
            text = (f"Injury Report: {g.game_date:%m/%d/%y} 05:30 PM\n"
                    f"{g.game_date:%m/%d/%Y} 07:00 (ET) BOS@MIA Miami Heat Richardson, Josh Questionable Injury/Illness - Knee")
            rep.write(json.dumps({"date": str(g.game_date.date()), "slot_et": "17:30", "url": "x", "pages": [text]}) + "\n")
    return games


def test_frozen_model_loads_on_pinned_packages():
    with warnings.catch_warnings():
        warnings.simplefilter("error")      # sklearn warns when the pickle was made by another version
        with open(os.path.join(HERE, "frozen", "model_for_2027.pkl"), "rb") as f:
            m = pickle.load(f)
    from nbaprops import model as M
    assert m["minutes"]["reg"].n_features_in_ == len(M.MIN_FEATS) + 2      # the frozen regressor matches the features


def test_nightly_scoring_runs_and_grades():
    p27 = list(box_scores())[-1]
    games = odds_and_reports(p27)
    res = paper.main(refresh=False)
    assert set(res) == {"blend25", "calib"}, res
    s = res["blend25"]
    assert s["games_with_report"] == len(games) and s["bets"] > 0, s
    b = pd.read_csv(os.path.join(TMP.name, "paper", "paper_bets.csv"))
    assert len(b) == s["bets"] and b.name.notna().all()
    assert "Josh Richardson" not in set(b.name)                     # Questionable at the bet time: no bet
    assert ((b.y >= 2) == (b.side == "Over")).eq(b.win == 1).all()   # 1.5 line graded from the box score
    assert np.allclose(b.pnl_best, np.where(b.win == 1, b.best_dec - 1, -1))
    assert abs(s["flat_units"] - b.pnl_best.sum()) < 1e-9


if __name__ == "__main__":
    try:
        for name, f in list(globals().items()):
            if name.startswith("test_"):
                f(); print("ok", name)
    finally:
        TMP.cleanup()
