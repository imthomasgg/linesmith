# NFL betting model (v1)

`python model.py` (add `--refresh` to re-download data) prints a walk-forward backtest and
writes `picks_upcoming.csv` for the next ~8 days of games. Needs `pandas`, `numpy`, `scikit-learn`.

## How it works
- **Data:** nflverse `games.csv` (2002 to now): scores, closing spread/total/moneyline and odds, starting QBs, rest, roof, weather.
- **Team strength:** 538-style Elo with margin-of-victory and offseason regression, plus exponentially weighted points for/against (half-life 6 games).
- **Adjustments:** rest difference, backup-QB flag (starter with 0-1 of the team's last 8 starts), division game, neutral site, playoffs; dome, wind, cold for totals.
- **Market blend:** ridge regression predicts margin and total without seeing the line, then blends with the market line. The blend weight is fit on past seasons (currently 15% model for spreads, 21% for totals). Edge = blended projection vs the line, converted to a cover/over probability.
- **Moneyline:** win probability from a logistic fit on projected margin, compared to the vig-free market price.

## Backtest (2010 to Week 13 2026, each season trained only on prior seasons)
| Market | Min edge | Bets | Record | Win % | ROI |
|---|---|---|---|---|---|
| Spread | 3% | 304 | 167-130 | 56.2% | +9.0% |
| Spread | all games | 4,543 | 2258-2169 | 51.0% | -0.8% |
| Total | 5% | 211 | 111-98 | 53.1% | +3.5% |
| Total | 3% | 1,006 | 503-495 | 50.4% | -2.0% |
| Moneyline | 5% | 159 | 92-65 | 58.6% | +12.0% |

Break-even at -110 is 52.4%. The spread result is about 1.3 standard errors above break-even, so it is encouraging but not proof, and 2025-26 were losing seasons. Treat this as a baseline.

## Known gaps / next upgrades
1. Play-by-play efficiency (EPA/play, success rate) instead of points, from nflverse pbp.
2. Injuries beyond QB, and QB quality rather than just a backup flag.
3. Opening vs closing line (bet early, measure closing-line value).
4. Bet sizing (fractional Kelly) and a weekly bet log.

---

# Player props model (`props.py`)

```
python props.py                          # backtest + this week's projections
python props.py --refresh                # re-download stats, injuries, schedule first
python props.py --skip-backtest --lines my_lines.csv   # score prop lines you paste in
```
`my_lines.csv` columns: `player,market,line,over_odds,under_odds` (see `lines_example.csv`, which uses made-up lines).
Markets: `pass_yds pass_att pass_cmp pass_tds rush_yds rush_att rec rec_yds rush_rec_yds anytime_td`.
Needs pandas, numpy, scikit-learn, scipy.

## How it works
- **Data:** nflverse weekly player stats 2018 to now, the weekly injury report, and game lines.
- **Features (prior games only):** each player's recent volume and production (exponentially weighted and last 3 games) for attempts, targets, carries, target share, air-yards share, yards, TDs; how much the opponent has allowed to that position vs league average; the team's implied points (from spread and total), spread, home/away; new-team flag.
- **Projection:** one gradient-boosted model per market (Poisson loss) predicts the player's mean.
- **Over/under probability:** the projection is spread over the real distribution of outcomes for similar projections in a held-out season (captures blowups, early exits, zero games). Passing TDs and anytime TD use a Poisson distribution.
- **Who gets projected:** players active in one of their team's last 2 games with meaningful volume; Out/Doubtful players removed; Questionable flagged. QBs: only the starter listed on the schedule.

## Backtest (trained through 2023, calibrated on 2024, tested on 2025 and 2026)
No free source has historical prop lines, so the test uses a stand-in line (the player's recent average rounded to .5). Real book lines are sharper, so this measures whether the model beats a simple average, not profit.

| Market | Avg error, model | Avg error, recent avg | Brier, model | Brier, recent avg | When model said 60%+: said / actual |
|---|---|---|---|---|---|
| Pass yds | 65.4 | 66.4 | 0.2445 | 0.2494 | 69% / 63% |
| Pass TDs | 0.93 | 0.96 | 0.2363 | 0.2483 | 70% / 65% |
| Rush yds | 25.1 | 25.7 | 0.2397 | 0.2470 | 67% / 65% |
| Receptions | 1.65 | 1.68 | 0.2377 | 0.2432 | 64% / 66% |
| Rec yds | 23.3 | 23.6 | 0.2378 | 0.2408 | 67% / 65% |
| Anytime TD | 0.46 | 0.47 | 0.1929 | 0.2025 | 76% / 75% |
Full table in `props_backtest.csv`.

The model beats the recent-average baseline in every market. Receiving and rushing probabilities are well calibrated. **QB markets are overconfident by about 5-6 points**, so mentally shrink those probabilities toward 50%.

## Known gaps / next upgrades
1. Live prop lines: plug in an odds feed (e.g. The Odds API, free key) to scan every prop automatically.
2. Teammate injuries: when a WR1 or RB1 is out, the others' volume should rise. Not modeled yet.
3. New or backup starting QBs have thin history and are projected poorly. Skip their props.
4. Play-by-play inputs (snap share, routes run, red-zone usage) would sharpen volume projections.

---

# Real-line backtest (`backtest_props.py`) and live odds (`fetch_odds.py`)

`python fetch_odds.py live` pulls current props (all US books, consensus line, median and best price).
`python fetch_odds.py history 2023 2024 2025 2026` pulls lines ~1 hour before kickoff for past games (about 100 credits per game).
`python props.py --skip-backtest --odds data/odds/live_<stamp>.csv` scores them and writes `props_edges.csv`.
The API key is read from `ODDS_API_KEY` or `~/.config/nfl/odds_api_key`. It is never written to the project.

## Results on 71,514 real props, 853 games, 2023 to Week 12 2026 (walk-forward)
- **The market's probabilities beat the model's in every prop type** (Brier score, e.g. rec yds 0.250 market vs 0.259 model). Blending the model into the market line barely improves on the market alone.
- **Betting every model edge loses money:** about -3% to -6% ROI at the median book price, roughly break-even at the best price across 9 books.
- **Overs are a bad bet across the board** (about -10% ROI blind). Unders lose only about -2.5% blind, and break even with line shopping.
- **The one slice that held up:** model-backed **unders** with a 5-15% edge on receptions, receiving yards, rushing yards and rush+rec yards. That's 5,290 bets: rec +1.2% / +5.0% (median / best price), rush yds +4.2% / +6.6%, rec yds -0.6% / +1.3%. 2023 lost money and 2024-26 were positive at best price.
- I picked that slice after seeing the results, so it is optimistic. Treat it as a hypothesis to paper-trade, not a proven edge.

`props_edges.csv` marks these as `strategy_pick`. Edges above 15% are marked `suspect` (usually missing news).

## What would most likely add a real edge
1. Bet earlier: pull opening lines (Tuesday to Wednesday) and test whether the model beats where the line closes.
2. Teammate-injury and role-change adjustments (the biggest misses are RB/WR role changes the market already knows about).
3. Line shopping: most of the gap between median and best price is real money if you have several sportsbook accounts.

---

# Props model v2 (`props2.py`, `backtest_v2.py`, `clv.py`)

Run order: `backtest_props.py` (v1 baseline) → `backtest_v2.py` → `clv.py`. Live: `python fetch_odds.py live` then `python props2.py --odds data/odds/live_<stamp>.csv` → `props_v2_edges.csv` (`pick` = edge 3-15% in receptions, rushing yards, rush attempts, pass attempts).

What v2 adds: (1) a second stage that models the gap to the consensus market line, trained only on earlier seasons' props; (2) snap share, a route proxy (snap share × team dropbacks), targets per route, carry share, red-zone and goal-line touches from play-by-play; (3) injury status, depth chart rank, games missed, and vacated target/carry/red-zone share from teammates listed Out or Doubtful; (4) team pace, pass rate over expected and opponent plays allowed, on top of spread/total/implied points; (5) negative binomial distributions for counts and position-specific outcome distributions for yardage; (6) a 48-hours-before vs 1-hour-before closing-line-value test; (7) season-by-season walk-forward evaluation with calibration.

## Results, identical props 2024 to Week 12 2026 (bets with 3-15% edge)
| Prop | v1 bets / win / ROI typical / ROI best | v2 bets / win / ROI typical / ROI best |
|---|---|---|
| Passing yards | 554 / 48.6% / -9.0% / -7.8% | 299 / 51.8% / -2.8% / -1.5% |
| Rushing yards | 745 / 50.3% / -5.6% / -4.0% | 898 / 54.3% / +2.0% / +3.7% |
| Receptions | 3,635 / 51.2% / -4.5% / -0.9% | 2,602 / 56.5% / +0.9% / +4.5% |
| Receiving yards | 3,740 / 50.9% / -4.6% / -2.9% | 1,660 / 51.6% / -3.0% / -1.2% |
| All props | 11,426 / 51.0% / -4.4% / -1.9% | 6,765 / 53.9% / -0.4% / +2.2% |

By season (v2, all props): 2024 -2.3% / +0.9%, 2025 +3.1% / +5.8%, 2026 -2.5% / -0.7%.
Accuracy: v2 now matches the market (Brier rec 0.2446 vs market 0.2450, rush yds 0.2493 vs 0.2501, rec yds 0.2504 vs 0.2500, pass yds 0.2513 vs 0.2500). The v2 projection alone (no market input) is better than v1 but still behind the market.
Calibration: good between 40% and 60%. It is overconfident beyond 60% (says 68%, hits 54%), so don't trust its extreme numbers.
Closing-line value: v2 picks at lines 48h out beat the close only 48% of the time (average +0.2 points), so there is no reliable early-line edge yet. At a 5%+ edge, early bets returned +0.4% typical / +2.4% best price.
About 80% of v2's picks are unders.

---

# Real-time mispriced line scanner (`scan_live.py`)

`python scan_live.py` pulls every sportsbook's individual price for every prop, converts the v2 model's probability into fair American odds, and compares it to each book's implied probability. It ranks the offers by expected value and writes `props_live_scan.csv` (all offers) and appends new alerts to `props_live_alerts.csv`. `--watch 10` rescans every 10 minutes and prints only new alerts. Options: `--min-ev 0.04`, `--books` (default `fanduel`; `all` for every book; fair odds always come from the all-book consensus), `--all-markets` (include props that didn't backtest well), `--alt-lines` (alternate lines; their fair odds are extrapolated and untested). About 100 credits per game per scan.

Defaults: main lines only, receptions / rushing yards / rush attempts / pass attempts, EV of at least 3%, and the model's edge over the consensus no-vig line between 0 and 15%.

---

# Injury-volume recalibration (`props3.py`, `backtest_v3.py`)

v3 hands the share of each Out/Doubtful player to healthy teammates at the same position (in proportion to their own shares; carry share capped at 85%, target share at 40%), adds last-game snap share and usage, and drops the stage-2 "vacated volume" adjustment. Backtested against v2 on identical props, 2024 to Week 12 2026 (`props_v3_backtest.xlsx`).

- Big injury spots (player inherits >=10% carry share or >=5% target share; 1,322 props): v3 fixed v2's low projections (rushing yards bias -7.7 to -6.7, pass yards -29 to -9) and matched the market's accuracy (Brier 0.2478 vs v2 0.2505, market 0.2477). Neither model beat the market there.
- Overall: no improvement. FanDuel scanner rule (EV>=3%, pick markets) v2 +0.2% ROI on 1,789 bets, v3 -0.6% on 1,544.
- The useful finding: v2's FanDuel plays in big injury spots went 46.9% / -10.9% ROI (175 bets); everything else went 54.4% / +1.3% (1,614 bets). The market prices injury news faster and better than the model.

Live change: the scanner and tracker keep v2 but skip any prop flagged `injury_boost` (props3.big_injury_spot).

---

# Testing rules borrowed from the NBA model (`testbar.py`, `backtest_rules.py`, `props4.py`, `rules.json`)

- **Test log** (`tracking/experiments.csv`): every idea, failures included. A play type goes live only if it made money in every held-out season it has data for (at least two, 30+ bets each), at consensus prices and again at FanDuel's own prices. The evidence bar rises with the number of ideas tried: z needed = sqrt(2 ln N), about 2.6 after 30 tests. Clearing it marks a rule "proven".
- **Per-prop minimum EV, rotated**: each season's threshold is chosen on the other seasons, then graded on that season.
- **Per-game cap** (1, 2, 3 plays): lowered ROI in every version, so it is off (`max_per_game: null`).
- **Early-season blending** (`props4.py`, `backtest_v4.py`): this season's average blended with last season's, fast for usage (snap, target and carry share), slow for efficiency (yards per carry, catch rate, TD rate). No gain: Brier 0.2482 vs v2 0.2481; weeks 1-6 ROI -2.7% vs v2 -2.6%. Not adopted.
- **Result (2024 to Week 12 2026)**: no play type passes. QB props (pass attempts, completions, yards) made money in both held-out seasons at consensus prices (+6.3%, 528 bets) but lost at FanDuel's prices (-1.7%, 484 bets). The old 4-market rule failed 2024 and 2026.
- **Live**: the tracker labels each +EV prop `play` (play type listed in `rules.json` `markets`, currently none) or `paper` (everything else, logged to build a live record). Each play shows **Playable to**, the worst FanDuel price still at the minimum EV, and after kickoff **beat_close / clv_pct** against the last FanDuel price seen before the game.
