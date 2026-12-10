# Tennis longshot warning-sign tracker (paper only)

Two scripts:

- **`lowtier.py`: ITF** on OddsPapi (your key is in `oddspapi_key.txt`). Live scans skip Challenger and WTA 125
  since 2026-12-10 (they lost the most in the tier split); backtests still cover them.
- **`longshots.py`: ATP/WTA tour** on The Odds API and ESPN.

## lowtier.py (Challenger / WTA 125 / ITF)

```
python lowtier.py run                 # scan + grade every 12 hours (Ctrl+C stops)
python lowtier.py scan                # one scan now (~3 of your 250 monthly requests)
python lowtier.py grade               # grade finished matches (free)
python lowtier.py add "Favourite Name" "Dog Name" 650 "2026-12-08 10:00"
                                      # log an ITF longshot you saw on FanDuel (your local time)
python lowtier.py backtest --days 30  # replay the last 30 days from free price history
python lowtier.py report              # live results by flag   (add --backtest for the backtest)
python lowtier.py quota               # OddsPapi requests used this month
```

- **Budget:** the free plan has 250 requests a month. A scan uses about 3 (one fixtures list plus
  one per 5 tournaments), so 2 scans a day is about 180 a month. Grading and backtests use the free
  historical-odds endpoint (one call every 5 seconds), so they cost nothing. Scans stop on their own
  when fewer than 20 requests are left.
- **Grading:** FanDuel's opening and closing prices, Pinnacle's closing fair price and the winner
  all come from the price history after the match.
- **ITF:** OddsPapi lists ITF matches with times and results but currently no odds, so the scanner
  can't find ITF longshots by itself. Use `add` for those; the flags still work because the
  players' ITF match history is there. Matches it can't find on OddsPapi are logged with a note and
  need grading by hand.
- **Flags:** played_yesterday, long_match_3d (2.5 h+), heavy_week (5+ matches in 7 days),
  doubles_3d, deep_run_8d (semi-final or better at another event in the last 8 days), travel
  (continent change within 5 days, Challenger only), cancelled_8d. At grading it adds dog_steamed and
  (fd_dog_above_fair was dropped on 2026-12-10: it lost in every tier.) Retirements aren't flagged here: that needs a paid score call per match.
- **Backtest:** `--days 30` needs about 4 requests plus roughly 2 to 3 hours of free history calls
  for Challenger. It resumes if interrupted. Useful to see whether any flag means anything before
  waiting months for live results.
- **Files:** `tracking/lowtier.csv` (live log) and `tracking/lowtier_backtest.csv`.

## longshots.py (ATP / WTA tour)

Logs every FanDuel tennis match where the underdog is +500 or longer, checks the favourite for public
warning signs, and later grades a notional 1-unit bet on the dog. Nothing here is a bet recommendation:
the point is to find out, over a few hundred matches, whether any flag actually makes favourites lose
more often than the closing price says.

### Run it (Windows, same setup as the NFL tracker)

Needs only Python 3.12+ (no extra packages) and the `ODDS_API_KEY` you already set with `setx`.

```
python longshots.py run            # scan every 15 min, grade finished matches every hour (Ctrl+C stops)
python longshots.py scan           # one scan now
python longshots.py grade          # grade finished matches
python longshots.py report         # results by flag
python longshots.py flags          # what each flag means
```

Options: `--min-dog 400` to widen the net, `--hours 24` to only look at matches starting soon,
`--every 30` for fewer scans.

**Credits:** about 1 Odds API credit per active tennis tournament per scan (FanDuel, Pinnacle and
Betfair in one request). With 4 tournaments on and a scan every 15 minutes that is ~400 credits a day,
so use `--every 30` or `--every 60` if credits are tight. The tour is in its off-season until late
December, so expect "No active tennis tournaments" until then.

### What it checks

On the favourite (and the dog, for contrast), from ESPN's public results:

| flag | meaning |
|---|---|
| played_yesterday | a singles or doubles match in the 30 hours before |
| long_match_3d | a deciding-set match (or 30+ games) in the last 3 days |
| heavy_week | 4+ matches, singles plus doubles, in 7 days |
| doubles_3d | played doubles in the last 3 days |
| retired_30d | retired mid-match in the last 30 days |
| walkover_30d | gave a walkover in the last 30 days |
| travel | last match was on another continent within 5 days |
| won_title_last_week | won a final in the last 9 days |
| bigger_event_next_week | a Slam / 1000 / Finals starts within 10 days and this event isn't one |

From the odds:

| flag | meaning |
|---|---|
| dog_steamed | FanDuel's dog price shortened by 2+ implied-probability points since first seen |

### Limits

- ESPN covers ATP and WTA tour events (plus some WTA 125s), not Challengers or ITFs. If the favourite
  has no ESPN history the row says so and is reported separately, rather than counted as "no flags".
- Social media, injury news and live in-match signs aren't automated. Add them by hand in the `notes`
  column if you want to track them.
- "Bigger event next week" is based on the event calendar, not entry lists, so it's a rough proxy.
- Retirements are graded with `RETIRE_RULE = "one_set"` (bet stands if a set was completed, else void).
  Walkovers are void. Check FanDuel's house rules for your state and change the setting at the top of
  `longshots.py` if they differ.
- `dog_steamed` beats the closing line by construction, so judge it on dog win % against the closing
  price, not on CLV.

### Files

- `tracking/longshots.csv`: one row per match: prices when logged and at the last scan, flags, result,
  paper profit, closing-line value.
- `tracking/prices.csv`: every FanDuel price seen, for line-movement history.

## fd_kalshi_paper.py (buy the Kalshi dog after FanDuel moves, paper only)

Runs hourly from the dashboard. ATP tour matches (Kalshi series `KXATPMATCH`) log rule A only, from 2026-12-10 on:
ATP was the only tier where rule A held out of sample. Challenger and ITF (rules A and B) were switched off on
2026-12-10 after failing testing; their earlier rows stay in the CSV. Output:
`tracking/fd_kalshi_paper.csv` (the `tier` column separates them).
