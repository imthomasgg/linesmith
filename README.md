# linesmith

NFL props tracker, tennis longshot trackers and the Kalshi paper tracker, plus the dashboard that runs them.
GitHub `main` is the source of truth. The server runs whatever is on `main`, once it passes the tests.

## Layout
- `nfl-props-tracker/`: `dashboard.py` (serves `app.html`, the one responsive page for desktop and phone, on 127.0.0.1:8050; NFL scan every 15 min, grader every 5 min, tennis jobs via `tennis.py`), models, backtests.
- `Model/tennis-longshots/`: `lowtier.py`, `longshots.py`, `kalshi_tracker.py`, `fd_kalshi_paper.py`, research in `analysis/`, tests in `tests/`.
  `tennis.py` finds it at `../Model/tennis-longshots`, so keep the two folders side by side.
- `stale-lines/`: `stale_lines.py`, the stale-line scanner (Pinnacle devigged for NBA/NFL/NHL/NCAAB game lines, FanDuel devigged for NBA props, vs FanDuel, DraftKings and Fanatics, every 5 min; plus a fast loop in its own thread: NBA/NFL/NHL/NCAAB game lines every 20 s while the sport has a game within 3 h, 30 s within 12 h, else 60 s, and props and the other sports' game lines every 60 s within 3 h of the start; back to 60 s game lines and 5-min everything else below 500k credits left; plays are only recommended at FanDuel, DraftKings and Fanatics). Alternate lines and team totals (alt spreads, alt totals, team totals, alt team totals) for NBA, NCAAB, NFL, NHL and college football: one per-event pull per game that Pinnacle and a target book already quote, every 5 min from 8 h before the start and every 60 s in the last hour (4 credits a game a pull, about 0.7-1.1M credits a month), priced off Pinnacle's alternate ladder and team totals, confirmed by Novig's alternate ladders, Circa's team totals or a source's main line at the same number; an alternate line is the same play as that side's main line; every 5 min only when the measured pace passes 4M credits a month (measured over 12 h or more). The Stale lines tab shows the account's measured credit pace (all processes on the key). Second sources: Betfair, Novig and Circa (game lines). Runs inside the dashboard; "Stale lines" tab.
  `kalshi_bot.py`: Kalshi paper bot on the same fair prices, plus its own Pinnacle pulls for college football, soccer, EuroLeague, UFC and tennis, and Pinnacle alternate lines for the full Kalshi spread and total ladders. Paper only.
  `kalshi_maker_paper.py`: Kalshi paper tracker (paper only, public GETs, no credentials). **Off unless `KALSHI_MAKER_ON=1` or the file `tracking/kalshi_maker_ON` exists** (4-week paper test started 2026-12-17); kill switch on top. When on ($1,000 paper bankroll, `KALSHI_MAKER_BANKROLL`; sizes scale at 100 contracts per $30k, so 3): every 10 min it rests paper maker bids, the NO longshot (`fav_maker_no`: NO bid at the best NO bid when the YES mid is 10c or less, one-off non-sports non-Election markets, no liquidity-reward program, scheduled close within 1 year; flags STOP if the loss rate is above 5% after 300 settled fills) and the weekly AAA gas ladder's 80-95c side 24-48 h before close (`gas_weekly`), filled only from later Kalshi trades through the bid; and every 60 s in US cash hours a taker rule on the Nasdaq-100 hourly ladder (`ndx_hourly`: Yahoo 1-min ^NDX/^VXN, driftless digital fair value, takes the ask up to its displayed size when 5c+ off). All graded from settlement. Runs inside the dashboard; `/api/kalshi_maker`.
  `clv.py`: CLV scorecard ("CLV" tab, `/api/clv`). Closing-line value of every play by market across the trackers (stale lines, late scratch, NBA 3s model, live favourites, spread fade); a market with 100+ plays with a close and an average CLV below 0 is flagged "losing to the close". Flag only, nothing is switched off. The Kalshi paper test is left out (its markets finish at the result).
  `weekly_report.py`: weekly Discord report, Mondays 9:30 AM Eastern (catch-up through Tuesday) for the Monday-Sunday week just ended: stale lines CLV first (avg CLV, beat the close, record, units, ROI, last 4 weeks, the CLV band, late-scratch alerts), best and worst markets by CLV (3+ plays with a close) plus any market losing to the close over 100+ plays, and the Kalshi paper test (day N of 28, P/L, each strategy, the Longshot NO stop check). Read-only. Webhook: `WEEKLY_WEBHOOK` or `~/.config/linesmith/weekly_webhook`, else the daily results webhook, else `DISCORD_WEBHOOK`. `python weekly_report.py --preview` prints it; `--send` posts it now.
  `late_scratch.py`: NBA late-scratch alerts. Watches ESPN's injury feed and the NBA's official report for a starter ruled out within 3 h of tip, projects which teammates gain (games without him), checks their overs at FanDuel, DraftKings and Fanatics for 15 min, and sends an amber Discord card for lines that haven't moved (none when he was already Doubtful: priced in). Logged and graded on their own ("Late scratch" under Stale lines): price at alert, close line and price, CLV % on every alert (FanDuel's devigged close, moved to our line when FanDuel's line moved), result. Backtest: `research/late_scratch/backtest.py` on the saved 3s/assists lines plus points/rebounds pulled for the scratch games (`pull_pts_reb.py`); its `summary.json` shows on the page.
- `deploy/`: server setup and automation.

Data (`tracking/`, `data/`, `analysis/out`, `analysis/data`, `analysis/ext`, `props_v2_bets.csv`) stays on the server and is never committed.

## How changes go live
1. Push to `main` (bug fixes directly after their tests pass; features through a pull request).
2. Every 2 minutes the server (`deploy/update.sh`) fetches `main`. A new commit is tested in a scratch copy (`deploy/test.sh`).
3. Pass: the live copy moves to it, and only what changed restarts (the dashboard waits for a running scan to finish; a change to the page alone (`app.html`) needs no restart). Fail: the old version keeps running and Discord gets one message.

## Server
- Hetzner CX33, Ubuntu 24.04, time zone America/New_York, reachable only over Tailscale (`https://linesmith.<tailnet>.ts.net`).
- Services: `linesmith` (dashboard), `kalshi-tracker`, `linesmith-rc` (Claude Remote Control).
  Timers: `linesmith-update` (2 min), `linesmith-health` (5 min, Healthchecks.io pings), `linesmith-backup` (4:15 AM).
- Keys live in `/etc/linesmith.env`: `ODDS_API_KEY`, `ODDSPAPI_KEY`, `DISCORD_WEBHOOK`, `HC_NFL`, `HC_TENNIS`, `HC_KALSHI`.
- First-time setup: create the server with `deploy/cloud-config.yaml`, then run `linesmith-finish` as root.

Useful commands: `systemctl status linesmith kalshi-tracker`, `journalctl -u linesmith -n 100`,
`cat /var/lib/linesmith/deploy.log`, `cat /var/lib/linesmith/last_test.log`.
Kalshi paper bot: `cd /srv/linesmith/stale-lines && runuser -u linesmith -- ../.venv/bin/python kalshi_bot.py pause|resume|status|reset` (reset needs the bot paused; it archives the order log to `tracking/kalshi_paper_archive/` so the paper bankroll starts again at $1,000).

`nfl-props-tracker/start_dashboard.ps1` and `SETUP_WINDOWS.md` are the old Windows PC launcher, kept for reference.
