# Are live NBA lines soft? (test and report only, nothing live changed)

**Verdict: yes. Live sportsbook moneylines are measurably softer than pregame ones, and the gap looks big enough to bet in places. But the historical data can't prove the prices were actually bettable, so treat this as a strong lead to paper-track, not a proven edge.**

## Test 1: are Kalshi's in-play prices calibrated? (1,808 games, Apr 2025 to Dec 10 2026)
Kalshi in-play prices, sampled every 5 minutes from tip to the final buzzer (54,495 samples), are close to perfectly calibrated:

| Favourite's live price | Samples | Avg price | Favourite actually won |
|---|---|---|---|
| 50-60c | 8,110 | 54.7% | 53.3% |
| 60-70c | 8,936 | 64.5% | 64.4% |
| 70-80c | 8,873 | 74.4% | 74.5% |
| 80-90c | 8,682 | 84.5% | 83.8% |
| 90-95c | 4,664 | 92.1% | 92.9% |
| 95-99c | 5,127 | 96.7% | 98.2% |

- Calibration slope 1.06 live (95% 0.99 to 1.13) vs 1.02 pregame, where 1.00 is perfect. It's the same in every quarter.
- Fading big swings (back the side that just dropped 15c+ in 5 min) loses: -3.8% after fees (95% -7.2% to -0.5%, 3,500 bets). Kalshi doesn't overreact to runs.
- The one small leftover: near-locks at 95-99c win ~1.5 points more often than priced, in both seasons. After Kalshi's fee and the 1c spread that's roughly break-even, so not worth chasing.
- **So Kalshi live is a sharp benchmark**, which is what test 2 needs.

## Test 2: live sportsbook prices vs Kalshi at the same moment
Odds API historical snapshots (US books, moneyline), every 5 minutes of every game night this season (Oct 3 to Dec 10) plus 30 sampled nights of 2025-26. Matched to the Kalshi price in the same 2 minutes: 81,301 live quotes over 585 games, and 49,635 pregame quotes (last 3 h before tip) as the control.

**Accuracy (Brier score, books with vig removed vs Kalshi, lower is better):**
- Pregame: books and Kalshi are tied (difference +0.0004, 95% -0.0006 to +0.0013).
- Live: books are clearly worse (difference +0.0034, 95% +0.0024 to +0.0043). Every book is worse live, and MyBookie (+0.0083) and Bovada (+0.0041) are the worst.

**How often a book's price beats Kalshi's fair price at all:** 5.4% of pregame quotes, 38% of live quotes. Books also charge more live (5.6-6.3% hold at DK/FD/MGM/Bovada vs about 4-4.5% pregame), but they move slower than Kalshi, and that lag is the soft spot.

**Paper bets: bet the book when Kalshi says it's +EV, first time per game/book/side, flat stakes:**

| Live, edge vs Kalshi | Bets (games) | Realized ROI | 95% range |
|---|---|---|---|
| 2%+ | 7,757 (572) | +2.8% | -1.8% to +7.9% |
| 5%+ | 6,475 (550) | +5.5% | -0.5% to +11.5% |
| 10%+ | 4,901 (517) | +11.4% | +3.3% to +19.9% |
| 10%+, quote updated in the last 60 s | 3,242 (472) | +8.5% | -1.1% to +17.4% |

The pregame version of the same rule finds very few bets (48 at 10%+, in 11 games) and is too noisy to read.

By book at 5%+: Bovada +10.6% (+4.5% to +18.0%) and MyBookie +9.9% (+2.9% to +15.2%) clear zero. DK +3.3%, FD +4.9%, MGM +1.8%, BetRivers +4.5%, Fanatics -0.8% and Caesars +1.7% don't.

## Caveats, honestly
1. **Bettable or not is unknown.** A snapshot shows the last posted price, not whether the book would have taken the bet. Live markets get suspended after scores and fouls. The offshore books' live quotes (BetOnline, BetUS, LowVig, Circa) had a median age of 5-6 minutes, so many were probably stale and locked. Keeping only quotes under 60 s old shrinks the edge, and the 95% ranges then include zero.
2. **Realized ROI is about half the edge Kalshi predicted** (+11% realized vs +23% predicted at the 10% threshold). That's consistent with part of the "edge" being prices you couldn't actually get.
3. **Bets aren't independent.** Several books are often stale on the same side of the same game. The ranges come from resampling whole games, which accounts for this, but the effective sample is ~500 games, not 5,000 bets.
4. **Several cuts were tried** (3 thresholds, 2 freshness filters, 12 books, 4 quarters), so one or two "significant" rows would show up by chance. The Brier result (test 2, accuracy) is the cleanest single finding because it's one pre-planned comparison.
5. Tip times are estimated from Kalshi trading activity (median within 3 min of schedule). Live samples start 10 min after the estimated tip, so pregame prices aren't counted as live.

## What would settle it
Paper-track live in real time: when a DK/FD/Bovada/MyBookie live price beats the Kalshi mid by 10%+, log whether the bet is actually offered at that price, then grade it. About 2-3 weeks of games would show whether the edge survives contact with real bet slips.

## Files and cost
- Odds API: 55,630 credits used (7,450 pilot + 48,180 season). About 4.6M credits remain.
- Scripts and Kalshi minute data are on branch `claude/project-thread-uvfqf5` under `research/nba_live/`. The raw odds CSVs (83 MB) are on the server in `~/nba_live_hist/`.
- Test 1 outputs: `t1_all.txt`, `t1_2025-26.txt`, `t1_2026-27.txt` in this folder.

## Follow-up: FanDuel only (with DraftKings for comparison)
| | FanDuel | DraftKings |
|---|---|---|
| Live quotes / median quote age | 9,791 / 16 s | 9,746 / 28 s |
| Live accuracy vs Kalshi (Brier, + = worse) | +0.0027 (+0.0016 to +0.0038) | +0.0024 (+0.0012 to +0.0035) |
| Pregame accuracy vs Kalshi | +0.0004 (tied) | +0.0002 (tied) |
| Live quotes beating Kalshi fair | 36% | 32.5% |
| Live edge 5%+: bets, ROI | 676, +4.9% (-3.2% to +15.4%) | 634, +3.3% (-4.1% to +12.5%) |
| Live edge 10%+: bets, ROI | 520, +8.6% (-2.0% to +18.6%) | 455, +10.6% (-2.6% to +25.7%) |
| Edge 10%+, quotes 60 s old or newer | 512, +7.9% (-3.0% to +21.1%) | +2.3% (-13.9% to +20.5%) |
| Edge 10%+, favourites (Kalshi 50%+) | 161, +19.1% (+4.4% to +32.4%) | 140, +16.4% (+4.5% to +32.7%) |
| Edge 10%+, underdogs | 359, +4.0% | +8.0% |
| Edge 10%+, longshots under 20% | 97, -31.8% | -15.3% |

FanDuel's live line is softer than Kalshi's, by about as much as DraftKings', and its edge holds up better with fresh quotes because its feed updates faster. No FanDuel threshold is clearly above zero overall. The one pattern that's positive on both books is live favourites with a 10%+ edge, but that's one slice out of many, so treat it as the first thing to paper-track.

## Follow-up: every slice tested, by book
Grid: 12 books plus all combined × live/pregame × quote age (any, 60 s or newer) × minimum edge vs Kalshi (2%, 5%, 10%) × bet type (all, favourite, dog, Kalshi win chance <20%, 20-50%, 50-80%, 80%+, and by quarter). **555 slices had 20+ bets. In 139 the 95% range is fully above zero (✔), and luck alone would give about 14. In 26 it's fully below (✘).** The slices reuse the same bets, so these aren't 139 independent wins. Full CSV: `~/nba_live_hist/grid.csv` on the server (script `research/nba_live/grid.py`).

**Live, 10%+ edge, any quote age (ROI per $1, bets in brackets)**
| Book | All | Fav | Dog | <20% | 20-50% | 50-80% | 80%+ |
|---|---|---|---|---|---|---|---|
| All books | +11.4% (4901) ✔ | +16.9% (1940) ✔ | +7.9% | -37.2% ✘ | +21.3% ✔ | +14.4% ✔ | +28.2% (348) ✔ |
| Bovada | +20.6% (449) ✔ | +22.0% ✔ | +19.5% | -43.4% | +29.2% ✔ | +17.2% ✔ | +42.1% ✔ |
| MyBookie | +17.6% (747) ✔ | +13.7% ✔ | +21.1% ✔ | +3.6% | +25.3% ✔ | +11.3% ✔ | +23.4% ✔ |
| LowVig | +14.6% (275) | +17.7% ✔ | +11.5% | n/a | +17.2% | +17.0% | n/a |
| BetUS | +14.5% (249) | +13.8% | +15.3% | n/a | +16.0% | +15.7% ✔ | n/a |
| Circa | +14.4% (88) | +22.2% | +5.1% | n/a | +13.6% | +24.0% | n/a |
| BetOnline | +11.9% (262) | +17.2% ✔ | +6.2% | n/a | +11.2% | +16.3% | n/a |
| BetMGM | +10.8% (448) | +12.6% | +9.9% | -16.4% | +20.6% ✔ | +9.5% | +25.3% ✔ |
| DraftKings | +10.6% (455) | +16.4% ✔ | +8.0% | -15.3% | +19.8% ✔ | +13.6% | +27.5% ✔ |
| BetRivers | +10.1% (423) | +25.6% ✔ | +2.2% | -67.5% ✘ | +18.4% | +23.9% ✔ | +34.4% ✔ |
| FanDuel | +8.6% (520) | +19.1% (161) ✔ | +4.0% | -31.8% | +17.2% ✔ | +15.3% ✔ | +35.5% ✔ |
| Caesars | +6.4% (515) | +10.3% ✔ | +3.8% | -64.0% ✘ | +28.4% ✔ | +5.8% | +26.2% ✔ |
| Fanatics | 0.0% (470) | +19.7% ✔ | -10.3% | -87.1% ✘ | +21.2% | +14.6% ✔ | +41.1% ✔ |

**Live favourites, 10%+ edge, quotes 60 s old or newer:** all books +18.6% (1,082) ✔, Bovada +27.1% ✔, BetRivers +24.0% ✔, MyBookie +19.2% ✔, Fanatics +18.3% ✔, FanDuel +16.9% (157) ✔, Caesars +16.6% ✔, DraftKings +15.7% ✔, BetMGM +12.7% (range includes zero). The offshore books had too few fresh quotes to test.

**Live favourites, all books, by edge:** 2%+ +6.5% ✔, 5%+ +9.3% ✔, 10%+ +16.9% ✔.
**By quarter (10%+):** every quarter is +10% to +14% across all books, and none stands out.
**Pregame:** too few bets to judge (most books under 20).

**Why favourites win and longshots lose:** test 1 found that Kalshi itself slightly underprices heavy in-game favourites and overprices longshots. So an "edge" on a longshot measured against Kalshi is partly fake, and an edge on a favourite is real lag plus a bit of extra value. Treat the longshot losses as a sign the benchmark has a slight tilt, not only that the books are sharp there.
