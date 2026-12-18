# Live NBA player props backtest (2026-12-18, test and report only, nothing live changed)

**Verdict: there is a measurable edge on paper. Live FanDuel and DraftKings props priced 10%+ above Kalshi's live price returned +7.4% (95% range +3.3% to +11.4%) on 2,619 bets, +193 units in 39 days. It is smaller than the live moneyline result, it fades with fresher quotes, and whether the prices could actually be bet is still unknown. Worth a paper log, not real money.**

## What was tested
- 257 NBA games, Nov 8 to Dec 16, 2026. In-play prop snapshots every 5 minutes from the Odds API history (points, rebounds, assists, 3s; 10 books).
- Fair price: Kalshi's live player markets at the same moment, same player, same line. They trade heavily in-game (78% of their volume) and test as well calibrated: within about 1 point of actual results in every 10-cent band, over 490,000 samples.
- A bet = FanDuel or DraftKings live price that beats Kalshi's mid by the threshold. Kalshi spread 4c or less, book quote 60 s old or newer, the line not already decided. One bet per game, player, stat and side: the first time it qualifies. Flat 1 unit, graded on the final box score.
- Cleaning: bets are dropped when the player's stat changed between the book's last update and the snapshot (the book's price was simply behind), or when the play-by-play time near the snapshot was an estimate.
- Fanatics quotes almost no live props in this feed (1 line a snapshot), so it isn't tested. Pinnacle drops out after about 30 minutes. Novig's live quotes are too wide to use.

## Results
| Rule | Bets | Win % | ROI | 95% range | Units |
|---|---|---|---|---|---|
| Control: random live quote, any edge | 20,888 | 50.0 | -6.1% | -6.7 to -5.5 | -1,275 |
| Edge 5%+ vs Kalshi | 6,090 | 52.2 | +5.0% | +2.5 to +7.5 | +305 |
| Edge 10%+ vs Kalshi | 2,619 | 50.9 | +7.4% | +3.3 to +11.4 | +193 |
| Edge 10%+, and 2+ other books agree | 865 | 48.9 | +11.0% | +3.8 to +18.8 | +96 |
| Edge 10%+ vs Kalshi's worse side, not the mid | 1,831 | 51.9 | +12.1% | +7.1 to +17.1 | +221 |
| Other books' consensus only, no Kalshi, 10%+ | 2,937 | 43.9 | +4.4% | +0.5 to +8.3 | +130 |

Return rises step by step with the edge Kalshi shows, which is what a real signal looks like:

| Edge vs Kalshi | ROI |
|---|---|
| below -5% | -9.6% |
| -5% to 0% | -3.7% |
| 0% to 3% | -0.3% |
| 3% to 5% | +2.1% |
| 5% to 10% | +4.0% |
| 10% to 20% | +5.6% |
| 20%+ | +12.6% |

By slice, edge 10%+ (each is one cut of many, so read them as leads):
- **Book:** DraftKings +7.4% (1,673 bets), FanDuel +5.7% (1,258, range includes zero).
- **Side:** unders +9.5%, overs +5.9% (range touches zero).
- **Stat:** rebounds +8.3%, assists +8.3%, points +6.9%, 3s +6.3%. None stands apart.
- **Player on the bench at that moment:** +10.6%. On court: +5.8%.
- **Quarter:** second +16.9%, third +8.1%, first +1.0%, fourth +2.6%.
- **Per day at 10%+:** +5.2 units on average, 68% winning days, worst day -16, best +31.

## Caveats, honestly
1. **Bettable or not is unknown.** A snapshot is the last posted price. Live props are suspended after most plays. Realized return was about half of what the prices implied (+7.4% against +16.0%), the same pattern as live moneylines.
2. **Fresher quotes, smaller edge.** With book quotes 15 s old or newer the 10% rule returns +5.8% (+0.6 to +11.0) and the 5% rule +3.3%.
3. **The most recent games are weaker.** The 54 games from Dec 10 on have exact play-by-play times, and there the 10% rule returned +2.3% (-8.1 to +11.4). Before Dec 10 it was +8.4%. The last week of the sample is slightly negative. That may be noise from a small sample, or the earlier games may flatter the result.
4. **Only about half of FanDuel and DraftKings lines can be checked,** because Kalshi lists fixed ladders (points in steps of 5, rebounds and assists in steps of 2).
5. **Timing is coarse.** Snapshots are 5 minutes apart and Kalshi's history is by the minute, so a Kalshi price can be up to a minute older than the book's.
6. **Volume is not realistic by hand.** The 10% rule fires about 9 times a game, the 5% rule about 22.
7. **Bets inside one game move together.** The ranges come from resampling whole games, so the real sample is 257 games.

## What would settle it
A paper log like the live favourites one: same locked rule, logged in real time with whether the price was still there at the next check. About 130,000 credits a month (each game's props every 60 s during play). Kalshi's prices are free.

## Cost and files
- Odds API: 331,810 credits used (cap was 360,000). About 2.83M remained afterwards.
- Scripts: `research/nba_live_props/` in the repo. Results table: `results.csv` beside this report. Raw data (snapshots, Kalshi candles, play-by-play) stays in the session's work folder and can be rebuilt from the scripts.
