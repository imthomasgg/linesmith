# Live NFL player props backtest (2026-12-25, test and report only, nothing live changed)

**Verdict: no edge. Live FanDuel, DraftKings and Fanatics props priced 10%+ above Kalshi's live price lost 4.4% over 2,948 bets in 225 games (95% range -11.0% to +2.5%). The same test on NBA props made 7.4%. Not worth a paper log or alerts.**

## What was tested
- Every 2026 game from Sep 9 to Dec 24 (225 games). In-game prices every 10 minutes from the Odds API history: passing, rushing and receiving yards and receptions, main and alternate lines.
- Fair price: Kalshi's live price for the same player and the same line, spread 4c or less, between 20c and 80c.
- A bet = a FanDuel, DraftKings or Fanatics price, 60 s old or newer, that beats Kalshi's fair price by 10%+. One bet per game, player, stat and side, the first time it qualifies. Flat 1 unit, graded on Kalshi's result.
- The rule was copied from the NBA test and written down before any result was seen. As in the NBA test, the headline drops bets where the player's stat had just changed, because the sportsbook's price was behind the play.

## Results
| Rule | Bets | Win % | ROI | 95% range | Units |
|---|---|---|---|---|---|
| **Edge 10%+, stale prices dropped (headline)** | 2,948 | 26.8 | **-4.4%** | -11.0 to +2.5 | -129 |
| Edge 10%+, everything | 3,086 | 27.7 | -1.7% | -8.2 to +5.1 | -52 |
| Edge 5%+, stale prices dropped | 4,997 | 33.6 | -3.8% | -7.9 to +0.4 | -189 |
| Control: random live quote, any edge | 12,848 | 46.2 | -8.7% | -10.0 to -7.3 | -1,114 |

Prices above Kalshi's do lose less than random ones, but not by enough to beat the sportsbook's cut.

By slice, edge 10%+, before dropping stale prices (each is one cut of many):

| Slice | Bets | ROI | 95% range |
|---|---|---|---|
| FanDuel | 1,847 | -12.4% | -21.3 to -3.1 |
| DraftKings | 1,825 | -2.9% | -11.5 to +6.2 |
| Fanatics | 919 | +1.1% | -11.4 to +14.4 |
| Main lines | 465 | -4.5% | -15.9 to +6.7 |
| Alternate lines | 2,837 | -1.4% | -8.4 to +6.1 |
| Passing yards | 234 | +2.1% | -18.7 to +24.0 |
| Rushing yards | 707 | -5.9% | -17.0 to +5.7 |
| Receiving yards | 1,051 | +2.4% | -9.6 to +14.8 |
| Receptions | 1,094 | -3.7% | -13.3 to +6.4 |
| Weeks 1-8 | 1,614 | -0.2% | -9.2 to +9.1 |
| Weeks 9-16 | 1,472 | -3.2% | -12.8 to +6.6 |

No slice has a range above zero.

## Could it be luck?
- An edge as big as the NBA one (+7.4%) is outside the headline range, so it is unlikely to be hiding here. A small edge of 1 or 2% can't be ruled out.
- 225 games is the whole season so far. Bets in one game move together, so the ranges come from resampling whole games.

## Why the paper edge isn't real
- **Kalshi is accurate overall:** in the 20-80c range the Over won 0.2 points more often than Kalshi's price said (range -1.2 to +1.6, about 200,000 samples).
- **But it is wrong when it disagrees this much with the sportsbooks:** on these bets Kalshi implied 32.9% wins and they won 27.7%.
- **Part of it is Kalshi being late:** the average edge was 20.7% at the bet, about 14% a minute later and 8.5% five minutes later.

## Without Kalshi: sportsbooks against each other
- FanDuel, DraftKings or Fanatics priced 5%+ above three or more other books: -7.6% on 1,519 bets (-14.1 to -0.9). At 10%+: -10.4% on 635 bets.
- FanDuel and DraftKings are equally accurate in-game. BetMGM, Fanatics and ESPN Bet are the slowest to move. Pinnacle's in-game prices are frozen.
- **One lead, not a finding:** when FanDuel and DraftKings were both fresh and another sportsbook (mostly BetRivers, Hard Rock, ESPN Bet) paid 10%+ more than their average, that returned +32% (+11 to +54), but on only 144 bets in 83 games. It is the best of roughly 300 cuts, the 5%+ version made +7.1% with a range that includes zero (-4 to +19), and most of those prices were gone 10 minutes later. The 56 still on offer returned +9% (-19 to +39).

## How it was checked
- Two graders built separately from the written rule picked the same 3,087 bets, with the same line and the same result on every one (one was a void).
- Kalshi's results matched the official box score on every graded bet, and on all but 1 of 63,899 lines.
- 25 bets from the first 21 games were checked by hand against the raw files, all correct.

## Limits
- Whether a price could really be bet is unknown. If anything, that would make real results worse than these.
- Snapshots are 10 minutes apart (5 in the NBA test), so quick openings are missed.
- For games before November, lines the sportsbooks priced as near-certain or as long shots were skipped to save download time. A check on 40 games showed this misses none of the bets.

## Cost and files
- 356,482 odds credits (cap 360,000), plus 1,492 for the first data check. 1.66 million were left when the pull finished.
- `bets.csv` has every 10%+ bet. `results/` has the full tables. Raw data is in `data/`. Scripts are in the repo under `research/nfl_live_props/` (they expect the raw data in `/home/user/work/nfl`). The first data check is `DATA_CHECK.md`.
