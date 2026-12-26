# NBA 3s and assists props

Research code for the locked plan "NBA 3s & Assists Props Model: Locked Methodology and Pre-Registration"
(Claude Doc, signed off Dec 11 2026). On the server the daily paper test runs
(`server_paper.py`, 9:30 AM Eastern, with the frozen model), and the late-scratch check reads the NBA's injury report with
`nbaprops/injury.py`. Nothing here bets.

- `nbaprops/data.py`: hoopR (ESPN) box scores, regular season, 2016-17 on.
- `nbaprops/features.py`: as-of features (recent minutes, early-season blend, pace, matchup, teammates out).
- `nbaprops/model.py`: version 1 model. Projected minutes (with an empirical spread) x per-minute 3PA and assist
  rates, shrunk 3P% with an FT%-based prior, matchup/teammate adjustments by Poisson regression, and an exact
  count distribution for each player-game (averaged over 40 minutes quantiles instead of 20,000 random draws:
  same distribution, no simulation noise).
- `tests/test_model.py`: plain-script tests (`python nba-props/tests/test_model.py`).

Data lives outside the repo (`NBA_DATA`, default `/mnt/project-files/nba-props/data`): `hoopr/` parquet files;
odds and NBA-site pulls from Thomas's PC (`full_pull.py`, `nba_stats_pull.py` in the project files).

Fitting is walk-forward: `fit(base, train_seasons, tune_seasons)` only sees seasons before the one being graded.
