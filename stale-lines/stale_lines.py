"""Stale-line scanner (Thomas, 2026-12-13). Paper only: it flags prices, it never bets.

Idea: a sharp book's price, with the vig taken out, is the fair price. A US book still offering a better price than
that fair price has a stale line. Same line only (a spread or total at the same number, a prop at the same number).
- Game lines (NBA, NFL, NHL, NCAAB: moneyline, spread, total): fair = Pinnacle, devigged.
  Confirmation: Betfair Exchange, Novig and Circa (Circa added 2026-12-16), devigged the same way, where they quote
  the same line. Circa is a second source only: the fair price stays Pinnacle.
  Polymarket (GAME_WATCH, Thomas, 2026-12-20): a fourth check, shown on every game-line alert with a check or a cross,
  but watch only: it doesn't count toward the confirmation rule until its own record says so (CLV tab).
- More sports (Thomas, 2026-12-16), game lines only, same rules (MORE_SPORTS):
  college football (moneyline, spread, total), soccer (the big European leagues and cups, MLS) and ATP / WTA tennis
  (moneyline only: the US books quote nothing else in the Odds API's bulk feed). Soccer moneylines are 3-way:
  home / draw / away devigged together (power method); a draw loses a team pick. A league is only polled when its
  free events list has a game starting within MORE_HOURS, so quiet leagues cost nothing. Each row keeps its Odds API
  sport key (sport_key) for grading. Tennis is graded on sets from the scores feed; anything else is "no result".
- NBA props (3s, assists, points, rebounds), NHL props (shots on goal, points, assists, saves, blocked shots) and NFL
  props (pass / rush / rec yards, receptions, pass attempts, completions, pass TDs, rush+rec yards), main lines: fair = FanDuel, devigged (so props flag DraftKings, Fanatics and Caesars). Confirmation: Pinnacle and Novig.
- Devig = power method: fair % = implied % ^ k, with k picked so the two sides add up to 100%. It takes more of the
  vig off the longshot than a straight proportional split, which matters on moneylines (longshot bias). Two-way only.
- A flag needs at least one confirmation source quoting the same line (Thomas, 2026-12-15) and, since 2026-12-17,
  at least one of them showing +EV at the flagged price too (Thomas: "drop the disagree plays"). Each source is still
  shown with a check or a cross. Plays logged before that where every source disagreed are moved out of the log into
  DISAGREE_CSV (kept, not deleted) and left out of the board, alerts, results and the 9 AM message.
- Flag when EV = fair % x decimal price - 1 is at least MIN_EV (2% game lines, 3% props) and at most MAX_EV
  (bigger gaps are almost always a bad quote or a suspended market). Pre-game only.
- Every poll the fair price of each logged flag is refreshed until the start, so the last one is the sharp close.
  CLV = close fair % x the decimal price first flagged - 1. That is the honest test of whether flags are real.
- Results: each flag is graded 1 unit at the price first flagged. Game lines from the Odds API scores feed (matched by
  event id, 2 credits a sport a call); NBA props from ESPN's box score (a player who didn't play = void, stake back).
  Checked every GRADE_EVERY seconds while a flag's game started more than 2.5 hours ago and isn't graded yet.

Runs as two threads (start()) in the alert scanner's own service (scanner.py, linesmith-scanner; inside the
dashboard until 2026-12-18, where every dashboard restart stopped the alerts): the 5-minute poll (game lines all day, props for events that
start within PROPS_HOURS, the Kalshi bot, grading) and the fast loop (below). Costs (a bookmakers= list of up to 10 books bills as 1 region, 11-20 as 2):
3 credits a sport a poll for game lines (9 books), 4 credits an event a poll for props (8 books, 9 for the NBA; 10 or fewer = 1 region).
- Fast loop (Thomas, 2026-12-16): NBA, NFL, NHL and NCAAB game lines all day, against the same Pinnacle fair and
  the same confirmation sources. 9 books = 1 region: 3 credits a sport a call.
- Faster polling (Thomas, 2026-12-17): the fast loop runs in its own thread, so the 5-minute poll (props, the Kalshi bot)
  can't hold it up, and its cadence follows the clock. The Odds API refreshes pre-game lines every 60 s (moving toward
  40 s from 6 h before the start) and props every 60 s; polling faster than that only cuts the wait for its next
  refresh. Most stale flags, and the only significant CLV, came in the last hours before the start (research,
  2026-12-15), so:
  - game lines of the 4 main sports: every 20 s while the sport has a game within 3 h, 30 s within 12 h, else 60 s
    (FAST_TIERS; one call covers every game of the sport, so the cost is per sport, not per game);
  - props and the extra sports' game lines: every 60 s within HOT_HOURS (3 h) of the start, every 5 min before that;
    NBA props every 30 s since 2026-12-18 (PROP_EVERY: our own wait was the largest measured part of the lateness);
  - the 5-minute poll reuses what the fast loop pulled (no second pull of the same lines) and takes back anything the
    fast loop hasn't refreshed in FAST_STALE seconds;
  - fewer than CREDIT_FLOOR credits left: back to the old cadence (game lines 60 s, the rest every 5 min).
  About 2.0-2.2M credits a month for everything on the key (was about 1.1-1.3M); STATUS shows the measured rate
  (credits_day, credits_month) from the Odds API's x-requests-used header, every process on the key counted.
- Alternate lines and team totals (Thomas, 2026-12-18): alternate spreads, alternate totals, team totals and alternate
  team totals for NBA, NCAAB, NFL, NHL and college football (ALT_SPORTS), at the same target books, against Pinnacle's
  own alternate ladder and team totals, devigged the same way (an alternate line at Pinnacle's main number is priced
  from its main line). Confirmation: Novig's alternate ladders, Circa's team totals and the sources' main lines at the
  same number. Only the Odds API's per-event endpoint has these markets (4 credits an event a pull), so only games
  whose main lines Pinnacle and a target book already quote are pulled: every ALT_EVERY (5 min) from ALT_HOURS (8 h)
  before the start, every HOT_EVERY (60 s) in the last ALT_HOT_HOURS (1 h), lowest priority in the fast loop. Back to
  every 5 min when the measured pace passes ALT_CAP credits a month (over 12 h or more), off below CREDIT_FLOOR. About 0.7-1.1M credits a
  month on top of the rest (61 games a day with NCAAB). An alternate line is the same play as the main line of that
  side (one play per side per game), so a side already logged on its main line isn't logged again on an alternate.
- Live board (Thomas, 2026-12-23): only the first log of each play, at the book and number it was logged at. The same
  play at another book or number used to show too, tagged "already logged"; record() now leaves it off the board.
- Books (Thomas, 2026-12-16): plays are only recommended at the books in TARGETS, in both loops.
  The fast loop first also covered Caesars, BetMGM, Fliff and ESPN BET; plays it logged there are moved out of the
  log into OTHER_CSV (kept, not deleted) and left out of the board, alerts, results and the 9 AM message.
  Caesars (Odds API key williamhill_us) is a recommended book again from 2026-12-18 (Thomas has an account there):
  game lines, alternate lines, props and the dashboard. Its plays from before 2026-12-16 stay
  in OTHER_CSV. Costs no extra credits: still 1 region in every pull (8 books for game and alternate lines, 6 for
  props), and on 19 sampled per-event pulls (2026-12-18) Caesars returned no market the other books didn't.
- Lateness (Thomas, 2026-12-18): every alert logs how old its two prices were in the feed, how long since the
  previous pull of that game and how long the alert took to reach Discord (lateness.py, tracking/stale_lateness.csv).
  A measurement only.
- Discord alerts (Thomas, 2026-12-21): only plays on the alert list (clv.ALERTS, alert_markets.json) are sent: 100+ plays
  with a close and an average CLV of 0 or more, each side of a market on its own count (Thomas, 2027-01-02), added by the
  nightly self-audit. Every play is still logged, graded and on the board, so the rest keeps building toward the bar
  (alert()).
  Never the sides in SIDES_OFF (Thomas, 2026-12-28: NBA points, rebounds Overs, assists Overs, 3s Unders): logged, graded
  and on the board as before. That switch is here and not in the alert list, and it comes first.
- Markets switched off (Thomas, 2026-12-20): NCAAB alt spreads and alt team totals, NBA alt spreads, NFL moneylines
  and alt totals, NHL alt team totals (OFF_MARKETS). record() drops their flags, so they are never logged, alerted or
  shown on the board. Plays logged in them before are moved out of the log into OFF_CSV (kept, not deleted) and left
  out of the board, results, CLV tab, Kelly tracking and the daily and weekly reports.
  Not pulled either since 2026-12-21 (Thomas: "Stop pulling them"; the self-audit put them at about 8-14k credits a
  day), with two exceptions (pulled()): a game's off alternate ladder is still pulled while that game has a logged
  play on the same market (its main line moved off our number: the close comes from the ladder), and NFL moneylines
  are pulled while the Kalshi paper bot is running (bot_live(); paused by its kill file since 2026-12-17).
  Twenty more since 2026-12-28 (Thomas: "stop logging/remove every market with a negative ROI currently, regardless of
  how many plays it has"): every market with a negative ROI on the CLV tab that day, in four sports and five soccer
  leagues (listed with their records at OFF_MARKETS). A one-time cut, not a rule: nothing drops a market by itself. A pull
  with no market left isn't made: those leagues, and the NHL's game lines, all three of which are off.
- Daily results (Thomas, 2026-12-15; to the alerts channel since 2026-12-21): one Discord message at 9 AM Eastern with
  yesterday's plays, record, units and CLV (daily()), and since 2026-12-28 their graphic (results_card.py).
view() feeds /api/stale."""
import collections, csv, gzip, json, math, os, re, sys, threading, time, traceback, urllib.error, urllib.parse, urllib.request, zlib
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
TRACK = os.path.join(HERE, "tracking")
csv.field_size_limit(10_000_000)  # Python's 131,072 stops a log with one longer cell from loading at the next start
LOG_CSV = os.path.join(TRACK, "stale_flags.csv")
OTHER_CSV = os.path.join(TRACK, "stale_flags_other_books.csv")  # plays at books no longer recommended
DISAGREE_CSV = os.path.join(TRACK, "stale_flags_disagree.csv")  # plays every second sharp source disagreed with
OFF_CSV = os.path.join(TRACK, "stale_flags_off_markets.csv")  # plays in markets switched off since (OFF_MARKETS)
BOARD = os.path.join(TRACK, "stale_board.json")
LOG = os.path.join(TRACK, "stale_lines.log")
KELLY = os.path.join(TRACK, "stale_kelly.json")
API = "https://api.the-odds-api.com/v4/sports"

SPORTS = {"basketball_nba": "NBA", "americanfootball_nfl": "NFL", "icehockey_nhl": "NHL", "basketball_ncaab": "NCAAB"}
# More sports (Thomas, 2026-12-16). Value: (label, markets). Labels match kalshi_bot.EXTRA.
MORE_SPORTS = True
ML = ["h2h"]
MORE = {"americanfootball_ncaaf": ("NCAAF", ["h2h", "spreads", "totals"]),
        "soccer_epl": ("EPL", ML), "soccer_spain_la_liga": ("La Liga", ML), "soccer_italy_serie_a": ("Serie A", ML),
        "soccer_germany_bundesliga": ("Bundesliga", ML), "soccer_france_ligue_one": ("Ligue 1", ML),
        "soccer_uefa_champs_league": ("UCL", ML), "soccer_uefa_europa_league": ("UEL", ML),
        "soccer_uefa_europa_conference_league": ("UECL", ML), "soccer_efl_champ": ("EFL Champ", ML),
        "soccer_netherlands_eredivisie": ("Eredivisie", ML), "soccer_portugal_primeira_liga": ("Primeira Liga", ML),
        "soccer_usa_mls": ("MLS", ML), "soccer_fa_cup": ("FA Cup", ML), "soccer_spain_segunda_division": ("La Liga 2", ML),
        "soccer_germany_bundesliga2": ("Bundesliga 2", ML)}  # + the ATP / WTA tournaments on now (tennis_keys())
MORE_HOURS, MORE_CHECK = 36, 1800  # poll a league only with a game within 36 h; re-read its free events list every 30 min
MORE_EVENTS = {}  # sport key -> (checked at, [commence ts]) from the free events list
TENNIS = {"t": 0, "keys": []}
GAME_MARKETS = ["h2h", "spreads", "totals"]
PROP_MARKETS = ["player_threes", "player_assists", "player_points", "player_rebounds"]  # NBA
# Props by sport: Odds API markets (two-way Over/Under only), ESPN league path, and the ESPN box-score label for each
# market. NHL (Thomas, 2026-12-15): ESPN's "S" is shots on goal ("SOG" there is shootout goals); points = G + A.
PROPS = {
    "basketball_nba": {"sport": "NBA", "markets": PROP_MARKETS, "espn": "basketball/nba",
                       "stat": {"player_threes": "3PT", "player_assists": "AST", "player_points": "PTS",
                                "player_rebounds": "REB",  # and the combos of the paper log (paper_props.py)
                                "player_points_assists": "PTS+AST", "player_points_rebounds": "PTS+REB",
                                "player_rebounds_assists": "REB+AST"}},
    "icehockey_nhl": {"sport": "NHL", "espn": "hockey/nhl",
                      "markets": ["player_shots_on_goal", "player_points", "player_assists", "player_total_saves",
                                  "player_blocked_shots"],
                      "stat": {"player_shots_on_goal": "S", "player_points": "PTS", "player_assists": "A",
                               "player_total_saves": "SV", "player_blocked_shots": "BS"}},
    # NFL (Thomas, 2026-12-15). A player in the box score but missing from a group (no catches, no carries) had 0; so did
    # one who isn't in it at all but got on the field (took_field).
    "americanfootball_nfl": {"sport": "NFL", "espn": "football/nfl", "missing_zero": True,
                             "markets": ["player_pass_yds", "player_rush_yds", "player_reception_yds", "player_receptions",
                                         "player_pass_attempts", "player_pass_completions", "player_pass_tds",
                                         "player_rush_reception_yds"],
                             "stat": {"player_pass_yds": "passing.passingYards", "player_rush_yds": "rushing.rushingYards",
                                      "player_reception_yds": "receiving.receivingYards",
                                      "player_receptions": "receiving.receptions",
                                      "player_pass_attempts": "passing.passingAttempts",
                                      "player_pass_completions": "passing.completions",
                                      "player_pass_tds": "passing.passingTouchdowns",
                                      "player_rush_reception_yds": "RUSHREC"}},
}
TARGETS = ["fanduel", "draftkings", "fanatics", "williamhill_us"]  # Thomas: the first three 2026-12-13, Caesars 2026-12-18
GAME_SHARP, GAME_CONFIRM = "pinnacle", ["betfair_ex_eu", "novig", "circasports"]  # Circa: Thomas, 2026-12-16
# Polymarket as a fourth check on game lines (Thomas, 2026-12-20), watch only: every game-line alert shows it with a
# check or a cross and its reading is logged in "confirm", but agree() leaves it out, so it adds and removes no alert
# until its live record says it should (the CLV tab splits game-line plays by its view; see clv.polymarket()).
# Backtest (research thread 2026-12-20, 2,940 games' moneylines, Sep to Dec 2026): as accurate as Pinnacle against
# results; in the last 45 min Pinnacle moved toward it more than the reverse (29% vs 11% of the gap); Pinnacle alerts
# it agreed with beat the close 89% of the time vs 79% for the rest (57 vs 489 alerts). Its prices come from the Odds
# API like every other book's (one more book on the list, still one region, no extra credits). Read only: nothing here
# talks to Polymarket itself, and no order is ever placed anywhere.
GAME_WATCH = ["polymarket"]
WATCH_SINCE = "2026-12-20T18:00:00Z"  # plays first logged before this have no Polymarket reading
FAST = True  # fast loop for game lines (Thomas, 2026-12-16), its own thread with the hot props (2026-12-17)
FAST_EVERY = 60  # slowest game-line cadence of the fast loop (and its whole cadence with few credits left)
FAST_TIERS = [(3, 20), (12, 30)]  # hours to a sport's next start -> seconds between its game-line pulls (Thomas, 2026-12-17)
HOT_HOURS, HOT_EVERY = 3, 60  # props and the extra sports' game lines: every 60 s within 3 h of the start
# Hot props of these sports faster than HOT_EVERY (Thomas, 2026-12-18). The first night of the lateness measure
# (lateness.py, 12 prop alerts): the fair price was about 9 s old and the alert took 0.2 s, but the previous pull was
# 60 s back, so our own wait was the largest part of a typical 43 s; 5 of the first 10 alerted lines were gone by the
# next pull. 30 s halves that wait. Not lower: the feed itself only looks at a book's props once a minute, so a
# faster pull mostly re-reads the same prices. NBA only (86% of the plays): about 150k credits a month more
# (4 credits a pull, 180 more pulls a game); NHL and NFL props would add about 290k.
PROP_EVERY = {"basketball_nba": 30}
FAST_TICK = 2       # the fast loop wakes this often and pulls whatever is due
QUICK = (2, 15)     # tries and seconds a try in the fast loop: its pulls run one after another, so one the feed never answers
                    # held every other alert for up to 99 s (3 tries of 30 s, self-audit 2026-12-27); a pull that fails
                    # is asked for again when it is next due (20 s to 5 min)
FAST_PASS = 10      # a pass stops starting pulls after this long, to refresh the board and status
FAST_STALE = 180    # the 5-minute poll takes back what the fast loop hasn't refreshed in this long
CREDIT_FLOOR = 500_000  # fewer credits left than this: the old cadence (game lines 60 s, props and extra sports 5 min)
FAST_TARGETS = TARGETS  # Thomas, 2026-12-16: the same books as the 5-minute poll (was Fanatics + 4 slow books)
FAST_CONFIRM = GAME_CONFIRM
FAST_BOOKS = list(dict.fromkeys(FAST_TARGETS + [GAME_SHARP] + FAST_CONFIRM + GAME_WATCH))  # at most 10 = 1 region
ALL_TARGETS = list(dict.fromkeys(TARGETS + FAST_TARGETS))  # the only books a play is recommended at
PROP_SHARP, PROP_CONFIRM = "fanduel", ["pinnacle", "novig"]
# Paper only (Thomas, 2026-12-29; paper_props.py): these books ride in every prop pull, 8 books in all, so still one region
# and no extra credits. Never flagged, alerted or logged here: what was pulled goes in the queue PAPER, for that file's
# own thread. ESPN BET is theScore Bet now; the Odds API kept the key.
PAPER_BOOKS = ["betrivers", "espnbet"]
PROP_BOOKS = list(dict.fromkeys(TARGETS + [PROP_SHARP] + PROP_CONFIRM + PAPER_BOOKS))  # at most 10 = 1 region
# Also paper only (Thomas, 2027-01-01; paper_sharp_tag.py): ProphetX, for the sharp average that file tags each new NBA prop
# with. It backs no play. NBA prop pulls only (prop_books()): a pull is billed by the markets it returns, and NHL blocked
# shots come from ProphetX alone, so there it cost a credit a pull for nothing (4 instead of 3, measured the same day).
TAG_BOOKS = ["prophetx"]
PAPER_PROPS = True
PAPER_NFL_ALTS = True  # BetRivers NFL alternates, paper only, with pulls of their own (Thomas, 2026-12-31; paper_nfl_alts.py)
PAPER_CORNERS = True  # soccer total corners at FanDuel and BetRivers, the same way (Thomas, 2027-01-01; paper_corners.py)
PAPER = collections.deque(maxlen=500)  # (event, sport, quotes, pulled at); the oldest drop out if nothing takes them
SHARP_TAG = True  # the sharp-average tag on NBA props, tracking only (Thomas, 2027-01-01; paper_sharp_tag.py)
TAGS = collections.deque(maxlen=500)  # (a newly logged NBA prop's row, the quotes it came from, pulled at), for that tag
# Variance / mean of each prop stat (negative binomial; Poisson at 1). It moves a prop's close from the sharp's line to
# ours once the sharp has moved off our number. NBA: the median over 2024-25 and 2025-26 player-seasons, games of 20+
# minutes (hoopR box scores): points are overdispersed, the count stats nearly Poisson. NFL: the median over
# 2024-25 regular-season player-seasons of 8+ games (nflverse weekly stats). NHL skaters: estimates, close to Poisson.
# NHL saves: 1.9, the median over 2025-26 goalie seasons counting every start (a saves bet stands once he starts,
# so pulled goalies count); full games alone give about 1.6.
PROP_DISP = {("NBA", "player_points"): 2.7, ("NBA", "player_rebounds"): 1.2, ("NBA", "player_assists"): 1.15,
             ("NBA", "player_threes"): 1.1,
             # the combos (paper_props.py): 212 player-seasons of 2026-27 so far, scaled to the two-season figures above
             ("NBA", "player_points_assists"): 2.5, ("NBA", "player_points_rebounds"): 2.6,
             ("NBA", "player_rebounds_assists"): 1.35,
             ("NFL", "player_pass_yds"): 24.0, ("NFL", "player_pass_attempts"): 2.5, ("NFL", "player_pass_completions"): 1.8,
             ("NFL", "player_pass_tds"): 1.0, ("NFL", "player_rush_yds"): 18.0, ("NFL", "player_reception_yds"): 20.0,
             ("NFL", "player_receptions"): 1.1, ("NFL", "player_rush_reception_yds"): 20.0,
             ("NHL", "player_shots_on_goal"): 1.1, ("NHL", "player_points"): 1.0, ("NHL", "player_assists"): 1.0,
             ("NHL", "player_total_saves"): 1.9, ("NHL", "player_blocked_shots"): 1.2}
# Markets switched off (Thomas, 2026-12-20, after the Dec 19-20 results): (sport label, Odds API market). Never flagged,
# logged, alerted or shown on the board. Plays logged in them before are moved out of the log into OFF_CSV (Thomas:
# "remove those plays from the log and history"; kept there, not deleted). Not pulled since 2026-12-21 (Thomas: "Stop
# pulling them"), except where something still reads them (pulled()): a game's alternate ladder while it has a logged
# play on that market (the close), the main sports' game lines while the Kalshi paper bot runs.
# The second group: every market with a negative ROI on the CLV tab on 2026-12-28 (Thomas: "regardless of how many plays
# it has"), each with its graded plays, ROI and average CLV that day. All had under 100 plays, so any of them can be bad
# luck, and several beat the close: only Thomas brings one back, and its plays are in OFF_CSV.
OFF_MARKETS = {("NCAAB", "alternate_spreads"), ("NCAAB", "alternate_team_totals"), ("NBA", "alternate_spreads"),
               ("NFL", "h2h"), ("NFL", "alternate_totals"), ("NHL", "alternate_team_totals"),
               ("NFL", "player_receptions"),         # 63, -2.8%, +5.2%
               ("NFL", "alternate_spreads"),         # 11, -13.0%, +1.7%
               ("NFL", "player_pass_tds"),           # 8, -42.3%, +3.9%
               ("NFL", "alternate_team_totals"),     # 7, -37.7%, +0.2%
               ("NFL", "player_reception_yds"),      # 3, -33.7%, -3.4%
               ("NFL", "player_rush_yds"),           # 1, -100.0%, +3.3%
               ("NHL", "alternate_spreads"),         # 38, -3.4%, +2.1%
               ("NHL", "player_shots_on_goal"),      # 23, -19.6%, +2.9%
               ("NHL", "spreads"),                   # 7, -22.1%, +1.2%
               ("NHL", "h2h"),                       # 5, -17.2%, +2.6%
               ("NHL", "totals"),                    # 5, -17.0%, +3.6%
               ("NHL", "alternate_totals"),          # 2, -26.5%, +2.5%
               ("NBA", "alternate_totals"),          # 26, -5.0%, +1.1%
               ("NCAAF", "h2h"),                     # 6, -42.3%, -2.0%
               ("NCAAF", "alternate_team_totals"),   # 4, -100.0%, -4.2%
               ("EFL Champ", "h2h"),                 # 4, -61.1%, -0.4%
               ("EPL", "h2h"),                       # 3, -34.9%, +3.2%
               ("Serie A", "h2h"),                   # 2, -100.0%, +11.5%
               ("Bundesliga", "h2h"),                # 1, -100.0%, +5.4%
               ("La Liga 2", "h2h")}                 # 1, -100.0%, -11.9%
# Sides without Discord alerts, whatever the alert list says: (market, side; as the CLV tab names them) -> the first day of
# games without them. Still logged, graded and on the board. Thomas's calls only (2026-12-28), never the nightly
# self-audit's: it adds to the alert list, which can't bring a side back. A market with both sides here stays on that
# list, which also says since when its past plays were alerted. Record, ROI and average CLV of Dec 13-27:
SIDES_OFF = {("NBA Rebounds", "Over"): "2026-12-28",   # 61-61, -1.0%, +0.7%
             ("NBA Points", "Over"): "2026-12-28",     # 45-43, +0.8%, +0.9%
             ("NBA Assists", "Over"): "2026-12-28",    # 42-37, +4.2%, +1.3%
             ("NBA 3s made", "Under"): "2026-12-28",   # 64-63, -8.5%, +3.0%
             ("NBA Points", "Under"): "2026-12-28"}    # 90-84, +1.6%, +3.4%
MIN_EV = {"game": 0.02, "prop": 0.03}
# Top plays filter (Thomas, 2026-12-21): with the live trackers the models flag 300+ plays a day, too many to bet by
# hand. A backtest of this log (Dec 13-20, 681 graded plays; files in the project folder trim-plays/) found EV at the
# first flag of 5%+ the best cut: about 20 plays a day of 89, +29.3u at +18.7% ROI vs +67.3u at +9.9% for every play,
# average CLV +4.6% vs +2.5%, 84% beat the close vs 76%, and it held on Dec 17-20 alone. Plays at or above TOP_EV get a
# filter on the Logged stale lines tab with their own results (top_view()). The paper test counts plays whose game
# starts on TOP_SINCE or later (the dashboard day); the days before are the backtest and are shown apart. A filter only:
# the alerts, the log and every other total are unchanged.
TOP_EV, TOP_SINCE = 5.0, "2026-12-21"
MAX_EV = 0.25
MAX_POINT = 2000          # skip a quote with a line beyond this: no market here comes near it (passing yards: under 400)
MAX_OVERROUND = 1.12      # skip a sharp market whose two sides add up to more than this (bad quote)
SHARP_MAX_AGE = 3600      # skip a sharp quote not updated in the last hour
# A second source's quote older than this backs no play (Thomas, 2026-12-22; it had no limit). They are normally read
# within the minute: of about 8,500 markets at Betfair, Novig, Circa and Pinnacle (props) in 110 snapshots of Dec
# 15-21 none was over 4 minutes old. A quote past 10 means that book's feed has stopped, and its old price could make
# a bad play look like value. No play is lost while the feeds work.
CONFIRM_MAX_AGE = 600
BOOK_MAX_AGE = 600        # and the sportsbook's own price: an older one, or one without a time, is no play (Thomas, 2026-12-30)
EVERY, PROPS_HOURS = 300, 8.0  # props: from 8 h before tip (Thomas, 2026-12-14)
GRADE_EVERY, GRADE_AFTER, GIVE_UP = 1800, 2.5 * 3600, 4 * 86400  # grade checks; wait after start; stop trying after
ESPN_HOSTS = ["https://site.web.api.espn.com", "https://site.api.espn.com"]
NAMES = {"pinnacle": "Pinnacle", "betfair_ex_eu": "Betfair", "novig": "Novig", "fanduel": "FanDuel",
         "draftkings": "DraftKings", "betmgm": "BetMGM", "williamhill_us": "Caesars", "espnbet": "theScore Bet",
         "fanatics": "Fanatics", "hardrockbet": "Hard Rock", "betrivers": "BetRivers", "ballybet": "Bally Bet",
         "betparx": "betPARX", "fliff": "Fliff", "circasports": "Circa",
         "polymarket": "Polymarket"}
MKT = {"player_pass_yds": "Pass yds", "player_rush_yds": "Rush yds", "player_reception_yds": "Rec yds",
       "player_receptions": "Receptions", "player_pass_attempts": "Pass att", "player_pass_completions": "Completions",
       "player_pass_tds": "Pass TDs", "player_rush_reception_yds": "Rush+rec yds",
       "player_shots_on_goal": "Shots on goal", "player_total_saves": "Saves", "player_blocked_shots": "Blocked shots",
       "h2h": "Moneyline", "spreads": "Spread", "totals": "Total", "player_threes": "3s made",
       "player_assists": "Assists", "player_points": "Points", "player_rebounds": "Rebounds",
       "alternate_spreads": "Alt spread", "alternate_totals": "Alt total", "team_totals": "Team total",
       "alternate_team_totals": "Alt team total"}
COLS = ["id", "sport", "sport_key", "kind", "event_id", "game", "commence", "market", "player", "pick", "point", "book",
        "price", "fair", "ev", "confirm", "first_seen", "last_seen", "polls", "best_price", "best_ev",
        "close_fair", "close_at", "clv", "result", "actual", "profit", "graded_at", "link", "close_point"]
KALSHI_BOT = True  # run the Kalshi paper bot after each poll (paper only, see kalshi_bot.py)
SHADOW_PIN = True  # log Pinnacle-priced prop flags plus random controls (paper only, see shadow_pin.py)
NEW = []  # plays logged for the first time this poll: each gets a phone alert
STATUS = {"last_poll": None, "last_feed": None, "error": None, "credits_left": None, "credits_used_poll": 0,
          "last_fast": None, "fast_error": None, "credits_used_fast": 0, "fast_mode": None, "fast_plan": {},
          "credits_day": None, "credits_month": None, "credits_window_h": None}
BOARDS = {"main": [], "fast": []}  # the latest flags of each loop; the board file shows both
LOCK = threading.RLock()  # the two loops share the log, NEW, the boards and the board file
FAST_CACHE = {}  # ("game", sport key) / ("prop", event id) -> (pulled at, [(event, sport, kind, quotes)]), fast loop
FAST_LAST = {}   # same keys -> last pull attempt (the fast loop's schedule)
FAST_BOARD = {}  # same keys -> that pull's flags; BOARDS["fast"] is all of them
EVENTS = {}      # props sport key -> (read at, the free events list), shared by both loops
GAMES = {}       # game-line sport key -> (pulled at, [(event, quotes)]): the latest pull of either loop (alt lines use it)
LAST_PULL = {}   # (event id, feed) -> when record() last saw that event in a pull of that feed (game / prop / alt): lateness.py
# Alternate lines and team totals (Thomas, 2026-12-18), per event, from the fast loop
ALT = True
ALT_SPORTS = ["basketball_nba", "basketball_ncaab", "americanfootball_nfl", "icehockey_nhl", "americanfootball_ncaaf"]
ALT_MARKETS = ["alternate_spreads", "alternate_totals", "team_totals", "alternate_team_totals"]
ALT_MAIN = {"alternate_spreads": "spreads", "alternate_totals": "totals", "alternate_team_totals": "team_totals"}
MAIN_ALT = {v: k for k, v in ALT_MAIN.items()}
LADDER_MIN = 3  # lines of its own the sharp must quote for game_close() to read a slope from them
TEAM_MARKETS = ("team_totals", "alternate_team_totals")  # the team goes in the player slot of the key
ALT_HOURS, ALT_EVERY, ALT_HOT_HOURS = 8, 300, 1  # from 8 h out every 5 min; last hour every HOT_EVERY (60 s)
ALT_CAP = 4_000_000  # measured pace (all processes) above this many credits a month: alternate lines every 5 min only
ALT_CAP_HOURS = 12   # ... once the pace is measured over at least this long (the credit floor still applies before)
# ... except from noon on Dec 31 to the end of Jan 2, midnight Eastern (Thomas, 2026-12-31: "Make alt lines refresh every
# minute tonight", and for the paper logs' own pulls, which the same cap pauses: "Lift the pause"; then, for Jan 1 too: "Yes
# both"; and on Jan 1 for Saturday, Jan 2): one-off pulls made the pace, 309k credits on the night of Dec 30, 72k at 5:46 PM
# on Dec 31 and 111k on Jan 1, and they are out of its 24 hours by then. The credit floor still applies.
ALT_UNCAPPED = ("2026-12-31T17:00:00Z", "2027-01-03T05:00:00Z")
_TL = threading.local()  # credits used by this thread's current poll; quick: the fast loop's thread (QUICK)
CREDITS = os.path.join(TRACK, "odds_credits.json")  # [(time, x-requests-used)] samples, account-wide
METER = {"samples": None}
METER_EVERY, METER_KEEP = 300, 2 * 86400
_MLOCK = threading.Lock()
# Credits this process's own pulls took since the last "poll:" line, by loop. The log used to show the 5-minute poll's only
# (the fast loop's just on a pass with a flag, the paper logs' never), so a burst on the key couldn't be told from the
# scanner's own use: three checks on 2026-12-31 compared it with a log that left most of that use out (self-audit 2027-01-01)
OWN = {"poll": 0, "fast": 0, "paper": 0}


def log(s):
    try:
        os.makedirs(TRACK, exist_ok=True)
        with open(LOG, "a", encoding="utf-8", errors="backslashreplace") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {s}\n")
    except OSError:  # a full disk costs the line, not the alert being sent (self-audit 2026-12-23)
        pass


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def no_key(text):
    """An error message with any apiKey= value or Discord webhook token masked: a malformed URL's error quotes the whole
    URL (self-audit 2026-12-21), and the logs go into the nightly backup."""
    return re.sub(r"webhooks/[^\s'\"]*", "webhooks/***", re.sub(r"apiKey=[^&\s'\"]*", "apiKey=***", str(text)))


def get(path, **params):
    """GET from the Odds API; returns parsed JSON or None. Records credits left from the response headers.
    Asks for gzip (self-audit 2026-12-21): the JSON comes down about 10x smaller, so each pull, and the alert
    waiting on it, finishes sooner. An answer that isn't gzipped is read as before.
    STATUS["last_feed"] is the time of the last odds answer that came through (health.py checks it: the loops keep
    their own clocks fresh even while every pull fails)."""
    params["apiKey"] = os.environ.get("ODDS_API_KEY", "")
    url, busy = f"{API}/{path}?{urllib.parse.urlencode(params)}", None
    tries, wait = QUICK if getattr(_TL, "quick", False) else (3, 30)
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "linesmith", "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req, timeout=wait) as r:
                left, last, used = (r.headers.get(h) for h in ("x-requests-remaining", "x-requests-last",
                                                                "x-requests-used"))
                if left is not None:
                    STATUS["credits_left"] = int(float(left))
                if last is not None:
                    _TL.used = getattr(_TL, "used", 0) + int(float(last))
                    with _MLOCK:
                        OWN["paper" if getattr(_TL, "paper", False) else "fast" if getattr(_TL, "quick", False) else "poll"] += int(float(last))
                if used is not None:
                    meter(int(float(used)))
                raw = r.read()
                if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                got = usable(json.loads(raw), path)
                if got is not None and path.endswith("/odds") and not getattr(_TL, "paper", False):
                    STATUS["last_feed"] = iso(time.time())
                return got
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                busy = e.code
                if i < tries - 1:
                    time.sleep(3 * (i + 1))
                continue
            log(f"HTTP {e.code} {path}"); return None
        except Exception as e:
            log(no_key(f"{type(e).__name__}: {e} {path}"))
            if i < tries - 1:
                time.sleep(3)
    if busy:
        log(f"HTTP {busy} {path}: gave up after {tries} tries")
    return None


def plain(s, most=200, link=False):
    """True for text the logs and the alerts can hold: a string of at most `most` characters that writes as UTF-8, without
    a [text](address) or, unless it is meant to be a link, a web address: Discord would show both as links. Half an emoji in a name (JSON allows it) made every
    save_log() fail, and with it every alert, until a restart (self-audit 2026-12-23)."""
    if not isinstance(s, str) or len(s) > most or "](" in s or ("://" in s and not link):
        return False
    try:
        return s.isascii() or bool(s.encode("utf-8"))
    except UnicodeEncodeError:
        return False


def dicts(x):
    """The entries of a feed list that are objects; none when it isn't a list."""
    return [i for i in x if isinstance(i, dict)] if isinstance(x, list) else []


UNREAD = {}  # path -> when the log last said a game of it was left out (usable())


def usable(got, path):
    """The answer without the games that can't be read: no id or team names (plain()), or a start time that isn't one.
    One such game used to end the whole 5-minute poll, every time, for as long as it was in the feed (self-audit 2026-12-22).
    When not one game of the answer reads, the pull failed (None), so the page and the health check show it: an empty
    list would look like a day without games. Other answers (sports, scores) pass as they are."""
    if not got or not path.endswith(("/odds", "/events")):
        return got

    def reads(e):
        try:
            return all(plain(e[k]) and e[k] for k in ("id", "home_team", "away_team")) \
                and plain(e.get("sport_key") or "") and 0 < ts(e["commence_time"]) < 4e9  # to 2096: S.et() ends at 9999
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError):
            return False

    good = [e for e in (got if isinstance(got, list) else [got]) if reads(e)]
    bad = (len(got) if isinstance(got, list) else 1) - len(good)
    if bad and time.time() - UNREAD.get(path, -1e18) >= 3600:  # the loops ask again every 20 s: one line an hour
        UNREAD[path] = time.time()
        log(f"{path}: {bad} game(s) left out, no readable start time or teams")
    if not good:
        return None
    return good if isinstance(got, list) else good[0]


def credits_used(w):
    """Credits used over the samples [(time, x-requests-used)]. The count can dip a little between two answers (18 on
    2026-12-22); only a fall to under half is the monthly reset. Any dip used to count as one: that night's added the
    whole month's 2.67M to the day, so the pace read 85M a month and ALT_CAP held the alternate lines at one pull
    every 5 minutes for a day (self-audit 2026-12-23)."""
    n, top = 0, w[0][1]
    for _, u in w[1:]:
        if u < top / 2:
            n, top = n + u, u
        elif u > top:
            n, top = n + u - top, u
    return n


def meter(used, now=None):
    """Account-wide credit use (x-requests-used counts every process on the key): one sample every METER_EVERY
    seconds, kept 2 days in CREDITS. STATUS gets the rate over the last 24 h (from 1 h of samples) and x 30.4 days."""
    now = now or time.time()
    with _MLOCK:
        s = METER["samples"]
        if s is None:
            try:
                with open(CREDITS, encoding="utf-8") as f:
                    s = [tuple(x) for x in json.load(f)]
            except (OSError, ValueError, TypeError):
                s = []
            METER["samples"] = s
        if s and now - s[-1][0] < METER_EVERY:
            return
        s.append((now, used))
        s[:] = [x for x in s if x[0] >= now - METER_KEEP]
        w = [x for x in s if x[0] >= now - 86400 - METER_EVERY]
        span = now - w[0][0]
        if span >= 3600:
            day = credits_used(w) * 86400 / span
            STATUS.update(credits_day=round(day), credits_month=round(day * 30.4), credits_window_h=round(span / 3600, 1))
        try:
            os.makedirs(os.path.dirname(CREDITS), exist_ok=True)
            with open(CREDITS + ".tmp", "w", encoding="utf-8") as f:
                json.dump(s, f)
            os.replace(CREDITS + ".tmp", CREDITS)
        except OSError as e:
            log(f"credit meter: {e}")


def saver():
    """True with fewer than CREDIT_FLOOR credits left on the key: the fast loop drops back to the old cadence."""
    left = STATUS.get("credits_left")
    return left is not None and left < CREDIT_FLOOR


# ---------------------------------------------------------------- pricing
def dec(a):
    return 1 + (a / 100 if a > 0 else 100 / -a)


def imp(a):
    return 1 / dec(a)


def amer(p):
    """Fair probability -> American odds."""
    return round(-100 * p / (1 - p)) if p > 0.5 else round(100 * (1 - p) / p)


def playable(fair, kind):
    """Worst American price that still clears the flag bar (MIN_EV) for a fair probability; worse than this, skip it."""
    import math
    d = (1 + MIN_EV[kind]) / fair
    return math.ceil(100 * (d - 1) - 1e-9) if d >= 2 else math.ceil(-100 / (d - 1) - 1e-9)


MAX_PRICE = 1e6  # an American price past this either way is a broken number: a big enough one makes a fair chance of exactly
AHEAD = 600      # 100%, which amer() can't write, and ended every poll while it was in the feed (self-audit 2026-12-28)


def quote_time(m, b):
    """When the feed last saw a book's market. 0 (never fresh: the age limits drop it) when it gives no time, or one
    more than AHEAD seconds from now: both used to count as brand new, so a feed that had stopped could back a play. The
    log says so once an hour a book (self-audit 2026-12-28). A time that won't read raises, and quotes() skips the market."""
    at = m.get("last_update") or b.get("last_update")
    up = ts(at) if at else 0
    now = time.time()
    if 0 < up <= now + AHEAD:
        return up
    if now - OLD_SOURCE.get((b["key"], "time"), -1e18) >= 3600:
        OLD_SOURCE[(b["key"], "time")] = now
        log(f"{NAMES.get(b['key'], b['key'])}'s prices carry {'no time' if not at else 'a time that cannot be right'}: "
            "they back no play until they do")
    return 0


def quotes(ev, kind, markets=MKT):
    """{book: {key: (price, updated_ts)}} plus each book's moneyline names. key = (market, player, name, point).
    markets: the ones to read, any other is left out."""
    out, links, pages = {}, {}, {}
    for b in dicts(ev.get("bookmakers")):  # an entry of the wrong shape is skipped (self-audit 2026-12-23): one null
        if not plain(b.get("key")):         # bookmaker or market used to end the whole poll, like a broken game did
            continue
        q = out.setdefault(b["key"], {})
        if b.get("link"):
            pages[b["key"]] = b["link"]
        for m in dicts(b.get("markets")):
            if not plain(m.get("key")) or m["key"] not in markets:  # also a market nobody asked for: a play on a prop that
                continue                                       # grade() has no stat for ended the grading (2026-12-28)
            # a broken quote (a price of 0 or under 100 either way, a point or price that isn't a number, no name, a
            # time that won't read) is skipped: one such quote from any book used to stop the scan of its whole
            # sport, every pull, with the health check still green (self-audit 2026-12-21). So is a point past
            # MAX_POINT: p_over() counts up to the line, so one absurd line held both loops for good (2026-12-22)
            try:
                up = quote_time(m, b)
            except (TypeError, ValueError, AttributeError, OverflowError):
                continue
            for o in dicts(m.get("outcomes")):
                try:
                    pt = o.get("point")
                    pt = None if pt is None or m["key"] == "h2h" else round(float(pt), 1)
                    price = None if o.get("price") is None else float(o["price"])
                except (TypeError, ValueError, AttributeError, OverflowError):
                    continue
                if (price is None or not 100 <= abs(price) <= MAX_PRICE or not plain(o.get("name"))  # also drops nan, inf
                        or (m["key"] != "h2h" if pt is None else not abs(pt) <= MAX_POINT)):  # no line: it can't be bet, and
                    continue                                       # writing its card lost every alert beside it (2026-12-28)
                player = ""
                if kind == "prop" or m["key"] in TEAM_MARKETS:
                    player = o.get("description")
                    if not player or not plain(player):  # nobody's line: it can't be bet or graded
                        continue
                q[(m["key"], player, o["name"], pt)] = (price, up)
                if o.get("link"):
                    links[(b["key"], (m["key"], player, o["name"], pt))] = o["link"]
    out["_links"], out["_pages"] = links, pages  # bet slip link per outcome; the game's page per book (fallback)
    return out


def devig_n(ps):
    """Power devig of an n-way market: fair % of each side, from implied %s that add up to over 100%."""
    if sum(ps) <= 1:
        return [p / sum(ps) for p in ps]
    lo, hi = 1.0, 3.0
    for _ in range(60):
        k = (lo + hi) / 2
        lo, hi = (k, hi) if sum(p ** k for p in ps) > 1 else (lo, k)
    return [p ** ((lo + hi) / 2) for p in ps]


def opposite(q, key):
    mkt, player, name, pt = key
    if mkt == "h2h":
        others = [k for k in q if k[0] == "h2h" and k[2] != name]
        return others[0] if len(others) == 1 else None
    if mkt in ("spreads", "alternate_spreads"):
        others = [k for k in q if k[0] == mkt and k[2] != name and k[3] == (None if pt is None else round(-pt, 1))]
        return others[0] if len(others) == 1 else None
    flip = {"Over": "Under", "Under": "Over"}.get(name)
    return (mkt, player, flip, pt) if flip else None


def fair(q, key, now=None, max_age=SHARP_MAX_AGE):
    """Devigged probability of `key` from one book's quotes, or None. An alternate line the book doesn't quote as an
    alternate is priced from its main line at the same number. now: skip quotes older than max_age seconds."""
    f = fair1(q, key, now, max_age)
    if f is None and key[0] in ALT_MAIN and q:
        f = fair1(q, main_key(key), now, max_age)
    return f


def main_key(key):
    return (ALT_MAIN.get(key[0], key[0]),) + tuple(key[1:])


def fair1(q, key, now=None, max_age=SHARP_MAX_AGE):
    if not q or key not in q:
        return None
    if key[0] == "h2h" and any(k[0] == "h2h" and k[2] == "Draw" for k in q):  # soccer: 3-way moneyline
        three = [k for k in q if k[0] == "h2h"]
        if len(three) != 3:
            return None
        imps = [imp(q[k][0]) for k in three]
        if not (0.98 <= sum(imps) <= MAX_OVERROUND):
            return None
        if now is not None and now - min(q[k][1] for k in three) > max_age:
            return None
        return devig_n(imps)[three.index(key)]
    o = opposite(q, key)
    if o is None or o not in q:
        return None
    a, b = imp(q[key][0]), imp(q[o][0])
    if a + b > MAX_OVERROUND or a + b < 0.98:
        return None
    if now is not None and now - min(q[key][1], q[o][1]) > max_age:
        return None
    return devig(a, b)


def p_over(mu, line, phi):
    """P(stat > line) for a count with mean mu and variance phi * mu (negative binomial; Poisson when phi <= 1).
    A whole-number line gives P(over | no push), as a devigged two-way price does."""
    import math
    k = math.floor(line)
    if phi <= 1.0001:
        pm, step = math.exp(-mu), lambda j, pm: pm * mu / (j + 1)
    else:
        p, r = 1 / phi, mu / (phi - 1)
        pm, step = p ** r, lambda j, pm: pm * (j + r) / (j + 1) * (1 - p)
    cdf = 0.0
    for j in range(k + 1):
        cdf += pm
        if j < k:
            pm = step(j, pm)
    over = max(0.0, 1 - cdf)
    if line == k:  # push possible: cdf includes P(X = k) = pm
        return over / max(1e-12, 1 - pm)
    return over


def shift_fair(p0, l0, l1, phi):
    """Fair chance of over l1, given a fair chance p0 of over l0 for the same player and stat: the mean that prices
    l0 at p0 (variance phi x mean), read at l1. None at the extremes."""
    if l0 == l1:
        return p0
    if not 0.002 < p0 < 0.998:
        return None
    lo, hi = 1e-3, max(150.0, 3 * max(l0, l1) + 10)
    for _ in range(80):  # P(over l0) rises with the mean: bisect for the mean that prices l0 at p0
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if p_over(mid, l0, phi) < p0 else (lo, mid)
    return p_over((lo + hi) / 2, l1, phi)


def prop_close(q, key, sport):
    """(fair chance of a prop pick, the sharp's line it was read at) once the sharp no longer quotes our number: its
    nearest two-way line for the same player and stat, moved to ours (shift_fair). (None, None) if there is none."""
    mkt, player, pick, pt = key
    phi = PROP_DISP.get((sport, mkt))
    if phi is None or pt is None or pick not in ("Over", "Under"):
        return None, None
    near = sorted((k for k in q or {} if k[0] == mkt and k[1] == player and k[2] == "Over" and k[3] is not None),
                  key=lambda k: (abs(k[3] - pt), k[3]))
    for k in near:
        f = fair1(q, k)
        if f is not None:
            o = shift_fair(f, k[3], pt, phi)
            return (None, None) if o is None else (o if pick == "Over" else 1 - o, k[3])
    return None, None


def ladder(q, key):
    """{line: fair chance of key's pick} over every two-way line one book quotes for the same market, main and
    alternate, on the same team. The extremes (under 2%, over 98%) are left out."""
    main = main_key(key)[0]
    out = {}
    for mkt in (MAIN_ALT.get(main), main):  # the main line last: it wins where both quote a number
        for k in q or {}:
            if k[0] == mkt and k[1:3] == key[1:3] and k[3] is not None:
                f = fair1(q, k)
                if f is not None and 0.02 < f < 0.98:
                    out[k[3]] = f
    return out


def game_close(q, key, sport):
    """(fair chance of a spread, total or team total, the sharp's line it was read at) once the sharp no longer quotes
    our number, main or alternate: its nearest line, moved to ours. (None, None) if it can't be.
    Pinnacle's ladder is only a few points wide each way and it quotes one team total, so a line move left our number
    out and the close stayed at the last price seen for it: 37 of 153 alternate plays by 2026-12-21, over 15 min and
    up to 7 h before the start, and on all 35 it still had lines for 3 min before the start ours was gone.
    How far to move it, on the probit scale: basketball spreads and totals by the slope of the sharp's own ladder;
    everything else (football's key numbers, hockey, team totals) by the gap the other books show between the two
    numbers, the median of those quoting both. Checked on 156 games (2026-12-12 to 20) by hiding lines Pinnacle did
    quote: see README."""
    from statistics import NormalDist, median
    if key[3] is None or main_key(key)[0] not in MAIN_ALT:
        return None, None
    pt, have, nd = key[3], ladder(q.get(GAME_SHARP), key), NormalDist()
    if not have:
        return None, None
    at = min(have, key=lambda x: (abs(x - pt), x))
    z = {x: nd.inv_cdf(f) for x, f in have.items()}
    move, mkt = None, main_key(key)[0]
    if sport in ("NBA", "NCAAB") and mkt != "team_totals" and len(have) >= LADDER_MIN:
        # no ties in basketball: -0.5 and +0.5 are the same bet, and -1 to +1 is worth about 0.8 of a point
        x = {p: p if mkt == "totals" else math.copysign(max(0.0, abs(p) - 0.6), p) for p in list(have) + [pt]}
        mx, mz = sum(x[p] for p in have) / len(have), sum(z.values()) / len(z)
        slope = sum((x[p] - mx) * (z[p] - mz) for p in have) / sum((x[p] - mx) ** 2 for p in have)
        if (slope < 0) == (key[2] == "Over"):  # more points make an over less likely, everything else more
            move = slope * (x[pt] - x[at])
    if move is None:
        gaps = [nd.inv_cdf(o[pt]) - nd.inv_cdf(o[at]) for o in (ladder(q.get(b), key) for b in ALL_TARGETS)
                if pt in o and at in o]
        if gaps:
            move = median(gaps)
    return (None, None) if move is None else (nd.cdf(z[at] + move), at)


def devig(a, b):
    """Power devig of a two-way market: returns fair % of side a. a, b = implied % of each side."""
    if a + b <= 1:
        return a / (a + b)
    lo, hi = 1.0, 3.0
    for _ in range(60):
        k = (lo + hi) / 2
        lo, hi = (k, hi) if a ** k + b ** k > 1 else (lo, k)
    return a ** ((lo + hi) / 2)


OLD_SOURCE = {}  # book -> when the log last said its prices are old, or carry no time that reads


def old_source(book, now):
    """One log line an hour for a second source whose prices are over CONFIRM_MAX_AGE old: plays only it would have
    backed are dropped, and that shouldn't happen unseen."""
    if now - OLD_SOURCE.get(book, -1e18) >= 3600:
        OLD_SOURCE[book] = now
        log(f"{NAMES.get(book, book)}'s prices are over {CONFIRM_MAX_AGE // 60} min old: not used as a second source until they move")


def old_book(book, now):
    """One log line an hour for a sportsbook whose plays are dropped because its prices are over BOOK_MAX_AGE old. The
    paper logs' drops have an hour and a line of their own, so they never use up the alerts'."""
    who = "paper" if getattr(_TL, "paper", False) else "target"
    if now - OLD_SOURCE.get((book, who), -1e18) >= 3600:
        OLD_SOURCE[(book, who)] = now
        log(("paper log: " if who == "paper" else "") + f"{NAMES.get(book, book)}'s own prices are over "
            f"{BOOK_MAX_AGE // 60} min old, or carry no time: no play at them until they move")


def scan_event(ev, kind, now, targets=None, conf=None, base=None, q=None):
    """Flags for one event: every target-book price that beats the sharp fair price by MIN_EV or more and was read in the
    last BOOK_MAX_AGE seconds (the paper logs too).
    base: the same game's main-line quotes; the sharp and confirmation books' main lines are added where this pull
    doesn't quote them (alternate lines at a main number). q: this event's quotes, if they have been read already."""
    q = quotes(ev, kind) if q is None else q
    sharp = PROP_SHARP if kind == "prop" else GAME_SHARP
    conf = conf or (PROP_CONFIRM if kind == "prop" else GAME_CONFIRM)
    watch = [] if kind == "prop" else [b for b in GAME_WATCH if b not in conf]  # shown, not counted (agree())
    for b in ([sharp] + list(conf) + watch) if base else []:
        for k, v in (base.get(b) or {}).items():
            q.setdefault(b, {}).setdefault(k, v)
    if sharp not in q:
        return [], q
    flags = []
    for book in targets or TARGETS:
        if book == sharp or book not in q:
            continue
        for key, (price, up) in q[book].items():
            f = fair(q[sharp], key, now)
            if f is None:
                continue
            e = f * dec(price) - 1
            if not (MIN_EV[kind] <= e <= MAX_EV):
                continue
            c = {}
            for cb in list(conf) + watch:
                cf = fair(q.get(cb), key, now, CONFIRM_MAX_AGE)
                if cf is not None:
                    c[cb] = round(100 * (cf * dec(price) - 1), 1)
                elif fair(q.get(cb), key) is not None:
                    old_source(cb, now)
            if agree(c) != "yes":  # needs a second sharp source quoting the same line (2026-12-15) that also
                continue            # shows +EV at this price (Thomas, 2026-12-17: drop the disagree plays)
            if now - up > BOOK_MAX_AGE:  # up is 0 without a time that can be right
                old_book(book, now)
                continue
            mkt, player, name, pt = key
            seen = [v[1] for v in (q[sharp].get(key), q[sharp].get(main_key(key))) if v and v[1]]  # the sharp's time
            flags.append({"key": key, "book": book, "price": price, "fair": f, "ev": e, "confirm": c,
                          "book_age": now - up if up else 0.0,
                          "sharp_age": now - (seen[0] if seen else now),
                          "market": mkt, "player": player, "pick": name, "point": pt,
                          "link": good_link(q["_links"].get((book, key))) or good_link(q["_pages"].get(book))})
    return flags, q


# ---------------------------------------------------------------- log
def play(r):
    """One play = one side of one market in one game (and one player for props), whatever the book or the number.
    Only the first time a play hits is logged (Thomas, 2026-12-13). An alternate line is the same play as the main
    line of that side (2026-12-18)."""
    return (r["event_id"], ALT_MAIN.get(r["market"], r["market"]), r.get("player", ""), r["pick"])


def dedupe(rows):
    """Keep the first flag of each play (earliest first_seen), drop repeats at other books or other numbers."""
    keep = {}
    for r in sorted(rows.values(), key=lambda r: r["first_seen"]):
        keep.setdefault(play(r), r)
    return {r["id"]: r for r in keep.values()}


def load_log():
    if not os.path.exists(LOG_CSV):
        return {}
    with open(LOG_CSV, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    retire([r for r in rows if r["book"] not in ALL_TARGETS])
    rows = [r for r in rows if r["book"] in ALL_TARGETS]
    off = lambda r: (r["sport"], r["market"]) in OFF_MARKETS
    retire([r for r in rows if off(r)], OFF_CSV)
    rows = [r for r in rows if not off(r)]
    ag = {r["id"]: agree(json.loads(r.get("confirm") or "{}")) for r in rows}
    retire([r for r in rows if ag[r["id"]] == "no"], DISAGREE_CSV)
    return dedupe({r["id"]: r for r in rows if ag[r["id"]] == "yes"})  # no second source: dropped


def retire(rows, path=None):
    """Plays at books no longer recommended go to OTHER_CSV, plays every second sharp source disagreed with to
    DISAGREE_CSV, plays in switched-off markets to OFF_CSV (merged by id), so the next save_log can't lose them."""
    path = path or OTHER_CSV
    if not rows:
        return
    old = {}
    if os.path.exists(path):
        with open(path, newline="", encoding="utf-8") as f:
            old = {r["id"]: r for r in csv.DictReader(f)}
    if all(r["id"] in old for r in rows):
        return
    old.update({r["id"]: r for r in rows})
    tmp = path + f".{os.getpid()}.{threading.get_ident()}.tmp"  # the dashboard's process reads the log too (view)
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        for r in sorted(old.values(), key=lambda r: r["first_seen"]):
            w.writerow({c: r.get(c, "") for c in COLS})
    os.replace(tmp, path)


def save_log(rows):
    with LOCK:  # both loops save; one at a time
        os.makedirs(TRACK, exist_ok=True)
        tmp = LOG_CSV + ".tmp"
        with open(tmp, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=COLS)
            w.writeheader()
            for r in sorted(rows.values(), key=lambda r: r["first_seen"]):
                w.writerow({c: r.get(c, "") for c in COLS})
        os.replace(tmp, LOG_CSV)


def fid(ev_id, book, key):
    mkt, player, name, pt = key
    return f"{ev_id}|{book}|{mkt}|{player}|{name}|{'' if pt is None else pt}"


def record(rows, ev, sport, kind, flags, q, now, sport_key="", feed=None):
    """Add or update this event's flags in the log; refresh the sharp fair (the close, once the game starts).
    feed: which pull this is ("game", "prop" or "alt"; kind if not given), for the lateness measure: a new play
    carries how old its two prices were and how long ago this event was last pulled (lateness.py)."""
    feed = feed or kind
    flags = [fl for fl in flags if (sport, fl["market"]) not in OFF_MARKETS]  # switched-off markets (OFF_MARKETS)
    prev = LAST_PULL.get((ev["id"], feed))
    LAST_PULL[(ev["id"], feed)] = now
    if len(LAST_PULL) > 5000:  # events long over
        for k in [k for k, t in LAST_PULL.items() if t < now - 12 * 3600]:
            del LAST_PULL[k]
    sharp = q.get(PROP_SHARP if kind == "prop" else GAME_SHARP, {})
    game = f"{ev['away_team']} @ {ev['home_team']}"
    board = []
    logged = {play(r) for r in rows.values() if r["event_id"] == ev["id"]}
    for fl in sorted(flags, key=lambda f: -f["ev"]):  # same play at several books in one poll: log the best price
        i = fid(ev["id"], fl["book"], fl["key"])
        r = rows.get(i)
        if r is None and play({"event_id": ev["id"], **fl}) in logged:  # already logged at another book or number:
            continue  # not logged again, and not on the board, which shows only the first log (Thomas, 2026-12-23)
        if r is None:
            r = rows[i] = {"id": i, "sport": sport, "sport_key": sport_key, "kind": kind, "event_id": ev["id"], "game": game,
                           "commence": ev["commence_time"], "market": fl["market"], "player": fl["player"],
                           "pick": fl["pick"], "point": "" if fl["point"] is None else fl["point"], "book": fl["book"],
                           "price": int(fl["price"]), "fair": round(fl["fair"], 4), "ev": round(100 * fl["ev"], 2),
                           "confirm": json.dumps(fl["confirm"]), "first_seen": iso(now), "polls": 0,
                           "best_price": int(fl["price"]), "best_ev": round(100 * fl["ev"], 2), "link": fl["link"]}
            logged.add(play(r))
            NEW.append(dict(r, fair_odds=amer(fl["fair"]), playable_to=playable(fl["fair"], kind), confirm=fl["confirm"],
                            late={"seen": now, "sharp_age": fl["sharp_age"], "book_age": fl["book_age"], "feed": feed,
                                  "gap": None if prev is None else now - prev,
                                  "loop": "fast" if threading.current_thread().name == "stale_lines_fast" else "main"}))
            if SHARP_TAG and kind == "prop" and sport == "NBA":
                TAGS.append((dict(r), q, now))
        r["last_seen"], r["polls"] = iso(now), int(r.get("polls") or 0) + 1
        if 100 * fl["ev"] > float(r["best_ev"]):
            r["best_price"], r["best_ev"] = int(fl["price"]), round(100 * fl["ev"], 2)
        board.append({**{k: v for k, v in fl.items() if k != "key"}, "sport": sport, "kind": kind, "game": game,
                      "commence": ev["commence_time"], "first_seen": r["first_seen"], "polls": r["polls"],
                      "fair_odds": amer(fl["fair"]), "playable_to": playable(fl["fair"], kind),
                      "ev": round(100 * fl["ev"], 2), "fair": round(100 * fl["fair"], 1),
                      "book_age": round(fl["book_age"] / 60), "sharp_age": round(fl["sharp_age"] / 60)})
    if ts(ev["commence_time"]) > now:  # pre-game: the latest sharp fair stands as the close until the start
        for r in rows.values():
            if r["event_id"] != ev["id"]:
                continue
            if r["commence"] != ev["commence_time"] and not r.get("result"):  # delayed or moved (self-audit 2026-12-21)
                r["commence"] = ev["commence_time"]
            pt = None if r["point"] in ("", None) else round(float(r["point"]), 1)
            key = (r["market"], r["player"], r["pick"], pt)
            f, at = fair(sharp, key), pt
            if f is None and key[0] in MAIN_ALT:  # the sharp moved its main line off our number: its alternate ladder
                f = fair1(sharp, (MAIN_ALT[key[0]],) + key[1:])  # still prices ours (else the close froze there)
            if f is None and kind == "prop" and r.get("kind") == "prop":  # FanDuel moved its prop line: its new line,
                f, at = prop_close(sharp, key, r["sport"])                # moved to our number
            if f is None and feed == "alt" and r.get("kind") == "game":  # off the sharp's ladder too: its nearest line,
                f, at = game_close(q, key, r["sport"])  # moved to ours. Only from a pull that has the ladder: a main-line
                # pull lacks it, and would write an estimate over the exact alternate price read seconds before
            if f is not None:
                r["close_fair"], r["close_at"] = round(f, 4), iso(now)
                r["close_point"] = "" if at is None else at
                r["clv"] = round(100 * (f * dec(float(r["price"])) - 1), 2)
    return board


# ---------------------------------------------------------------- grading
def espn(path, league="basketball/nba"):
    for h in list(ESPN_HOSTS):
        try:
            req = urllib.request.Request(h + f"/apis/site/v2/sports/{league}" + path, headers={"User-Agent": "Mozilla/5.0 (linesmith)"})
            with urllib.request.urlopen(req, timeout=30) as r:
                d = json.load(r)
            if h != ESPN_HOSTS[0]:
                ESPN_HOSTS.remove(h); ESPN_HOSTS.insert(0, h)
            return d
        except Exception as e:
            log(f"ESPN {type(e).__name__}: {e} {path.split('?')[0]}")
    return None


# Players the odds feed and ESPN spell differently: the feed's name (norm) -> ESPN's. These three were all of them on
# 2026-12-21, out of 252 NBA, 159 NHL and 109 NFL names checked; the log names the next one (find_player).
PLAYER_ALIAS = {"herb jones": "herbert jones", "ron holland": "ronald holland", "dmitry simashev": "dmitri simashev",
                # NFL players the books and ESPN name apart (the 240 games of Sep 9 to Dec 28, 2026)
                "zonovan knight": "bam knight", "hollywood brown": "marquise brown", "joshua palmer": "josh palmer",
                "matthew hibner": "matt hibner", "andrew ogletree": "drew ogletree", "gregory desrosiers": "greg desrosiers"}


def norm(name):
    import unicodedata
    n = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    n = "".join(c for c in n if c.isalnum() or c == " ")
    n = " ".join(w for w in n.split() if w not in ("jr", "sr", "ii", "iii", "iv"))
    return PLAYER_ALIAS.get(n, n)


def same_person(a, b):
    """Two names (norm) for one player: equal, or the same last name with one first name a longer form of the other
    ("Cam" and "Cameron"). Three letters at least, and never just a similar spelling: Jalen and Jaylin Williams share
    a team."""
    if a == b:
        return True
    (fa, _, la), (fb, _, lb) = a.partition(" "), b.partition(" ")
    short, long = sorted((fa, fb), key=len)
    return bool(la) and la == lb and len(short) >= 3 and long.startswith(short)


def find_player(b, name, sport="NBA"):
    """A player's stats in box(), or None if he isn't in it. NBA: without the exact name, the one player there who can
    only be him (same_person); not in the other sports, where a team can hold two such players (Vancouver's Elias
    Petterssons). Until 2026-12-21 only the exact name counted, and Herb Jones's plays were graded void in a game he
    played 22 minutes of. Not found, but someone with his last name played: the log says so, it may be him."""
    n = norm(name)
    if n in b:
        return b[n]
    near = [k for k in b if same_person(n, k)] if sport == "NBA" else []
    if len(near) == 1:
        return b[near[0]]
    kin = [k for k, v in b.items() if v and k.split()[-1:] == n.split()[-1:]]
    if kin:
        log(f"{sport} {name} is not in ESPN's box score; same last name there: {', '.join(sorted(kin))}")
    return None


def nick(team):
    return team.split()[-1].lower()


def safely(what, look, *a):
    """look(*a), an answer from outside that decides a grade, or None (and a line in the log) when it won't read. One
    such answer used to end the grading of every play after it, each time, and with it the 9 AM message (self-audit
    2026-12-26). None leaves the play open: asked again at the next grading, "no result" after GIVE_UP."""
    try:
        return look(*a)
    except Exception as e:
        log(f"{what} won't read: {type(e).__name__}: {str(e)[:200]}")
        return None


def final_score(e):
    """{team: score} of a finished game in the Odds API's scores answer."""
    sc = {x["name"]: float(x["score"]) for x in e["scores"]}
    if not all(math.isfinite(v) for v in sc.values()):
        raise ValueError(f"not a score: {sc}")
    return sc


def espn_game(away, home, commence, league):
    """The game on ESPN's scoreboard once it is final; None if it isn't final or isn't there."""
    day = datetime.fromtimestamp(ts(commence) - 8 * 3600, timezone.utc).strftime("%Y%m%d")  # US date of the game
    for e in dicts((espn(f"/scoreboard?dates={day}", league) or {}).get("events")):
        try:
            t = {c["homeAway"]: nick(c["team"]["displayName"]) for c in e["competitions"][0]["competitors"]}
        except (KeyError, IndexError, TypeError, AttributeError):
            continue  # another game that won't read
        if t.get("home") == nick(home) and t.get("away") == nick(away):
            return e if e["status"]["type"].get("completed") else None
    return None


NFL_CORE = "https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/"


def espn_core(url):
    """One answer of ESPN's other public feed (free), or None."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (linesmith)"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except Exception as e:
        log(f"ESPN {type(e).__name__}: {e} {url}")
        return None


def took_field(name, away, home, commence):
    """Did this NFL player get on the field? The box score leaves out everyone without a stat, so a receiver with no
    catch looks the same there as one who sat out. ESPN's game roster tells them apart: "valid" is true only for those
    who played (checked on 225 entries of two games, 2026-12-21). True, False, or None if ESPN didn't answer."""
    g = espn_game(away, home, commence, "football/nfl")
    if not g:
        return None
    n, seen, kin = norm(name), True, []
    for c in g["competitions"][0]["competitors"]:
        d = espn_core(f"{NFL_CORE}events/{g['id']}/competitions/{g['id']}/competitors/{c['team']['id']}/roster")
        if not (d or {}).get("entries"):
            seen = False
            continue
        for e in d["entries"]:
            if norm(e.get("displayName") or "") != n.partition(" ")[2]:  # the roster gives last names only
                continue
            ref = str((e.get("athlete") or {}).get("$ref") or "").split("?")[0].replace("http://", "https://")
            who = espn_core(ref) if ref.startswith(NFL_CORE) else None
            if not who:
                seen = False
            elif norm(who.get("fullName") or who.get("displayName") or "") == n:
                return e.get("valid") is True
            elif e.get("valid") is True:
                kin.append(str(who.get("fullName") or who.get("displayName")))
    if kin:
        log(f"NFL {name} is not on ESPN's game roster; same last name there: {', '.join(kin)}")
    return False if seen else None


def box(away, home, commence, league="basketball/nba"):
    """{normalized player: {stat label: value}} from ESPN once the game is final; None if not final or not found.
    A player listed as not playing gets {} (void). None too until both teams have a player with stats: with one half up,
    everyone on the other team would look as if they sat out, and a void is never looked at again (self-audit 2026-12-29)."""
    e = espn_game(away, home, commence, league)
    if e:
        s = espn(f"/summary?event={e['id']}", league)
        if not s:
            return None
        out, sides = {}, 0
        for team in s.get("boxscore", {}).get("players", []):
            sides += any(a.get("stats") and not a.get("didNotPlay")
                         for st in team.get("statistics", []) for a in st.get("athletes", []))
            for st in team.get("statistics", []):
                lab = [str(x).upper() for x in (st.get("labels") or st.get("names") or [])]
                for a in st.get("athletes", []):
                    v = a.get("stats") or []
                    nm = norm(a["athlete"]["displayName"])
                    if a.get("didNotPlay") or not v:
                        out.setdefault(nm, {}); continue
                    d = out.setdefault(nm, {})
                    for k, x in zip(lab, v):
                        try:
                            d[k] = float(str(x).split("-")[0])  # 3PT is "made-attempted"
                        except ValueError:
                            pass
                    for k, x in zip(st.get("keys") or [], v):  # also "group.key" (NFL: same label in several groups)
                        for kk, xx in zip(k.split("/"), str(x).split("/")):  # "completions/passingAttempts" = "23/38"
                            try:
                                d[f"{st.get('name')}.{kk}"] = float(xx)
                            except ValueError:
                                pass
                    if "PTS" not in d and "G" in d and "A" in d:  # NHL: points = goals + assists
                        d["PTS"] = d["G"] + d["A"]
                    if league == "basketball/nba":  # the combos
                        d.update({f"{a}+{b}": d[a] + d[b] for a, b in (("PTS", "AST"), ("PTS", "REB"), ("REB", "AST"))
                                  if a in d and b in d})
                    if "rushing.rushingYards" in d or "receiving.receivingYards" in d:  # NFL rush + rec yards
                        d["RUSHREC"] = d.get("rushing.rushingYards", 0.0) + d.get("receiving.receivingYards", 0.0)
        return out if sides > 1 else None  # final, but the box score isn't all up yet: not "nobody played"
    return None


def prop_cfg(sport):
    return next(c for c in PROPS.values() if c["sport"] == sport)


def settle(r, actual):
    """win/loss/push for one flag given the number that decides it (margin for spreads/moneyline, total, stat)."""
    pt = 0.0 if r["point"] in ("", None) else float(r["point"])
    if r["market"] == "h2h":
        x = actual
    elif r["market"] in ("spreads", "alternate_spreads"):
        x = actual + pt
    else:
        x = (actual - pt) * (1 if r["pick"] == "Over" else -1)
    return "win" if x > 0 else "loss" if x < 0 else "push"


# Props graded void before this are looked at once more (void_again): until 2026-12-21 a player the odds feed and ESPN
# spell differently, and an NFL player who played without recording a stat, were graded void as if they had sat out.
VOID_FIX = "2026-12-22T00:00:00Z"


def void_again(r):
    return r.get("result") == "void" and r.get("kind") == "prop" and (r.get("graded_at") or "") < VOID_FIX


def grade(rows, now=None, sport_scores=None):
    """Grade flags whose game should be over. Returns how many were graded."""
    now = now or time.time()
    todo = [r for r in rows.values() if (not r.get("result") or void_again(r)) and now - ts(r["commence"]) > GRADE_AFTER]
    if not todo:
        return 0
    scores, finals, boxes, fields, n = {}, {}, {}, {}, 0
    inv = {v: k for k, v in SPORTS.items()}
    for r in todo:
        res = actual = None
        if r["kind"] == "game":
            sk = r.get("sport_key") or inv.get(r["sport"])
            if sk and sk not in scores:
                d = get(f"{sk}/scores", daysFrom=3)
                scores[sk] = {e["id"]: e for e in dicts(d) if e.get("completed") and e.get("scores") and plain(e.get("id"))}
            e = scores.get(sk, {}).get(r["event_id"])
            if e:
                if r["event_id"] not in finals:
                    finals[r["event_id"]] = safely(f"the score of {r.get('game')}", final_score, e) or {}
                sc = finals[r["event_id"]]
                if sk.startswith("tennis_") and not (len(sc) == 2 and max(sc.values()) in (2, 3)
                                                     and min(sc.values()) < max(sc.values())):
                    sc = {}  # not a set score (or a retirement): no result rather than a guess
                if r["market"] in ("totals", "alternate_totals"):
                    actual = sum(sc.values()) if len(sc) == 2 else None  # one team's score is no total
                elif r["market"] in TEAM_MARKETS:
                    actual = sc.get(r["player"]) if len(sc) == 2 else None
                elif r["pick"] == "Draw" and len(sc) == 2:
                    actual = 0.0 if len(set(sc.values())) == 1 else 1.0
                    res = "win" if actual == 0 else "loss"
                elif r["pick"] in sc and len(sc) == 2:
                    actual = sc[r["pick"]] - sum(v for k, v in sc.items() if k != r["pick"])
                if actual is not None and res is None:
                    res = settle(r, actual)
                    if res == "push" and r["market"] == "h2h" and sk.startswith("soccer_"):
                        res = "loss"  # 3-way moneyline: a draw loses a team pick
        else:
            home, away = r["game"].split(" @ ")[1], r["game"].split(" @ ")[0]
            if r["event_id"] not in boxes:
                boxes[r["event_id"]] = safely(f"ESPN's box score of {r['game']}", box, away, home, r["commence"],
                                              prop_cfg(r["sport"])["espn"])
            b = boxes[r["event_id"]]
            stat = prop_cfg(r["sport"])["stat"].get(r["market"])
            if b is not None and stat:  # no stat for this market: "no result" in the end, and the rest is graded
                p, known = find_player(b, r["player"], r["sport"]), True
                if p is None and r["sport"] == "NFL":  # not in the box score: sat out, or played without a stat
                    who = (r["event_id"], r["player"])
                    if who not in fields:
                        fields[who] = safely(f"ESPN's roster of {r['game']}", took_field, r["player"], away, home,
                                             r["commence"])
                    p, known = {stat: 0.0} if fields[who] else None, fields[who] is not None
                if p and stat not in p and prop_cfg(r["sport"]).get("missing_zero"):
                    p = dict(p, **{stat: 0.0})
                if p and stat in p:
                    actual = p[stat]
                    res = settle(r, actual)
                elif known:  # else ESPN's game roster didn't answer: asked again at the next grading
                    res = "void"
        if res is None:
            if void_again(r):
                continue  # ESPN didn't answer: it stays void until it does
            if now - ts(r["commence"]) > GIVE_UP:
                res = "no result"
            else:
                continue
        r["result"], r["graded_at"] = res, iso(now)
        r["actual"] = "" if actual is None else actual
        r["profit"] = round(dec(float(r["price"])) - 1, 4) if res == "win" else -1.0 if res == "loss" else 0.0
        if res == "no result":
            r["profit"] = ""
        n += 1
    return n


# ---------------------------------------------------------------- alerts
def pick_text(r):
    pt = None if r.get("point") in ("", None) else float(r["point"])
    if r.get("player"):
        return f"{r['player']} {r['pick']} {pt:g} {MKT.get(r['market'], r['market'])}"
    if r["market"] in ("spreads", "alternate_spreads"):
        return f"{r['pick']} {pt:+g}"
    if r["market"] in ("totals", "alternate_totals"):
        return f"{r['pick']} {pt:g}"
    return f"{r['pick']} ML"


# Discord cards styled like the dashboard (app.html): amber for a live play, green / red for results.
AMBER, GREEN, RED, GREY = 0xFFB224, 0x3DDC8C, 0xFF5B6B, 0x5B5F68
FOOTER = {"text": "linesmith · stale lines · paper"}


def odds_txt(x):
    return f"{int(round(float(x))):+d}"


# Discord refuses a whole message (HTTP 400, every play in it) over one bad link or one character too many, so a link
# goes in only if it is a plain https address, and a message is cut before either limit (self-audit 2026-12-21).
LINK = re.compile(r'https://[^\s<>{}()\[\]"\\]{1,1500}')
MAX_EMBEDS, MAX_CHARS = 10, 5500  # Discord's limits: 10 embeds and 6,000 characters across them (500 spare)


# The books' own addresses. A link goes out in an alert that says to act fast, so one the feed points anywhere else is
# left off (self-audit 2026-12-23); the log names the address once, in case a book really moved to it.
LINK_HOSTS = ("fanduel.com", "draftkings.com", "caesars.com", "fanatics.com", "fanatics.onelink.me")
ONELINK_KEYS = {"deep_link_value", "deep_link_sub1", "af_force_deeplink", "pid"}  # all 109 logged by 2026-12-24
ODD_HOSTS = set()  # addresses the log has named


def good_link(u):
    """A bet-slip link if Discord will take it and it goes to a book's own address (LINK_HOSTS), else ""."""
    u = str(u or "").strip()
    if not LINK.fullmatch(u) or not plain(u, 2000, link=True):
        return ""
    try:
        host = urllib.parse.urlsplit(u).hostname or ""
    except ValueError:
        host = ""
    if host.endswith("onelink.me"):  # a link service that can send you on: only the parameters Fanatics links use (2026-12-24)
        more = [k for k, _ in urllib.parse.parse_qsl(u.partition("?")[2].partition("#")[0], keep_blank_values=True)
                if k not in ONELINK_KEYS]
        if "//" in urllib.parse.unquote(urllib.parse.unquote(u[8:])):
            more.append("another address inside")
        host += f" with {more[0]}" if more else ""
    if re.fullmatch(r"[a-z0-9.-]+", host) and any(host == h or host.endswith("." + h) for h in LINK_HOSTS):
        return u
    if host not in ODD_HOSTS and len(ODD_HOSTS) < 50:
        ODD_HOSTS.add(host)
        log(f"bet-slip links to {ascii(host)[:120]} left off: not a known sportsbook address (LINK_HOSTS)")
    return ""


def bet_link(r):
    """The play's bet-slip link, or "" (good_link)."""
    return good_link(r.get("link"))


def embed_chars(e):
    """The characters of one embed that count toward Discord's limit for the message."""
    n = lambda v: len(str(v or "").encode("utf-16-le")) // 2
    return (n(e.get("title")) + n(e.get("description")) + n((e.get("footer") or {}).get("text"))
            + n((e.get("author") or {}).get("name")) + sum(n(f["name"]) + n(f["value"]) for f in e.get("fields") or []))


def messages(plays, embed):
    """The plays cut into Discord messages: [(plays, their embeds)], each within MAX_EMBEDS and MAX_CHARS."""
    out, size = [], 0
    for r in plays:
        try:
            e = embed(r)
        except Exception as x:  # one card that can't be written costs that card, not the others (self-audit 2026-12-28)
            log(f"no card for {ascii(r.get('id'))[:200]}: {type(x).__name__}: {str(x)[:200]}")
            continue
        n = embed_chars(e)
        if not out or len(out[-1][0]) >= MAX_EMBEDS or size + n > MAX_CHARS:
            out.append(([], []))
            size = 0
        out[-1][0].append(r)
        out[-1][1].append(e)
        size += n
    return out


def alert_embed(r):
    """One Discord embed per play, laid out like the dashboard's live-board card: sport, market and start on top,
    the pick and price as the title (linked to the bet slip), book and game under it, then the numbers as chips."""
    from zoneinfo import ZoneInfo
    start = datetime.fromtimestamp(ts(r["commence"]), ZoneInfo("America/New_York")).strftime("%a %-I:%M %p ET")
    conf = " · ".join(f"{NAMES.get(b, b)} {'✓' if v > 0 else '✗'} {v:+g}%" for b, v in (r.get("confirm") or {}).items())
    fair, link = float(r["fair"]), bet_link(r)
    fields = [{"name": "EV", "value": f"`+{float(r['ev']):.1f}%`", "inline": True}]
    if r.get("playable_to") is not None:
        fields.append({"name": "Playable to", "value": f"`{odds_txt(r['playable_to'])}`", "inline": True})
    fields.append({"name": "Fair", "value": f"`{odds_txt(r['fair_odds'])}` ({100 * fair if fair <= 1 else fair:.1f}%)", "inline": True})
    fields.append({"name": "Second sharp source", "value": conf or "none", "inline": False})
    e = {"color": AMBER, "author": {"name": f"{r['sport']} · {MKT.get(r['market'], r['market'])} · {start}"},
         "title": f"{pick_text(r)}   {odds_txt(r['price'])}",
         "description": f"**{NAMES.get(r['book'], r['book'])}** · {r['game']}"
                        + (f"\n[Open bet slip ↗]({link})" if link else ""),
         "fields": fields, "footer": FOOTER}
    if link:
        e["url"] = link
    if r.get("first_seen"):
        e["timestamp"] = r["first_seen"]
    return e


def alert_text(r):
    """Short plain line for the push notification (embeds alone show no text there)."""
    return f"{pick_text(r)} {odds_txt(r['price'])} at {NAMES.get(r['book'], r['book'])} · EV +{float(r['ev']):.1f}%"


WEBHOOK_FILE = os.path.expanduser("~/.config/linesmith/stale_webhook")  # never in git


def webhook_file(path=None):
    try:
        with open(path or WEBHOOK_FILE, encoding="utf-8") as f:
            return f.read().strip() or None
    except OSError:
        return None


def alert_webhook():
    """The alerts channel: STALE_WEBHOOK, else the file WEBHOOK_FILE, else the server's DISCORD_WEBHOOK."""
    return os.environ.get("STALE_WEBHOOK") or webhook_file() or os.environ.get("DISCORD_WEBHOOK")


def market_name(r):
    """A play's market as the CLV tab and the alert list name it: sport and market label, e.g. "NBA Points"."""
    return f"{r['sport']} {MKT.get(r['market'], r['market'])}"


def side_off(r, day=None):
    """True for a play on a side Thomas turned the alerts off for (SIDES_OFF). With day (YYYY-MM-DD), whether it was off by
    that day's games."""
    import clv
    since = SIDES_OFF.get((market_name(r), clv.play_side(r)))
    return since is not None and (day is None or since <= day)


def alerts_now(r, on):
    """Whether a logged play goes to Discord by today's rules: its side of its market is on the alert list (on:
    clv.alerting()) and isn't off. alert() asks it for a new play, the Alerted tab for every past one."""
    import clv
    return clv.listed(on, "Stale lines", market_name(r), clv.play_side(r)) and not side_off(r)


def was_alerted(r, added):
    """Whether a logged play fit the alert rules (alert()) on the day of its game: its side of its market was on the alert
    list by then and wasn't off. added: clv.added()."""
    import clv
    day = bet_day(ts(r["commence"])).isoformat()
    return clv.since(added, "Stale lines", market_name(r), clv.play_side(r)) <= day and not side_off(r, day)


def alert(new):
    """Discord message for each newly logged play (Discord's phone app turns it into a push notification).
    Webhook: STALE_WEBHOOK from the environment, else the file WEBHOOK_FILE (one line, read at every alert, so it can be
    set without root or a restart), else the server's DISCORD_WEBHOOK.
    Only plays where a second sharp source agrees (shows +EV at this price) are sent (Thomas, 2026-12-16); since
    2026-12-17 the scanner doesn't flag the others at all, so this filter is only a guard.
    Only plays on the alert list are sent (Thomas, 2026-12-21: 100+ plays with a close and not losing to it, each side of
    a market by itself since 2027-01-02; clv.ALERTS, added to by the nightly self-audit). The rest are logged and graded
    as before, so they keep building toward it. An unreadable list sends nothing (and says so in the log), never
    everything. A side in SIDES_OFF is never sent, listed or not (Thomas, 2026-12-28)."""
    url = alert_webhook()
    new = [r for r in new or [] if agree(r.get("confirm")) == "yes"]
    if not url or not new:
        return
    try:
        import clv
        on = clv.alerting()
    except Exception as e:
        log(f"alert list unreadable, {len(new)} alert(s) not sent: {type(e).__name__}: {e}")
        return
    new = [r for r in new if alerts_now(r, on)]
    if not new:
        return
    new = sorted(new, key=lambda r: -float(r["ev"]))
    for part, cards in messages(new, alert_embed):
        head = (f"New stale line: {alert_text(part[0])}" if len(new) == 1
                else f"{len(new)} new stale lines: " + " | ".join(alert_text(r) for r in part))
        ok = post(url, {"content": head[:1900], "embeds": cards}, "alert failed")
        try:  # how late the alert was (a measurement only, lateness.py); it must never cost an alert
            import lateness
            lateness.sent(part, bool(ok), time.time())
        except Exception:
            log("lateness crashed: " + traceback.format_exc().replace("\n", " | "))


# ---------------------------------------------------------------- polling
def take_new():
    """The plays logged for the first time since the last call (both loops add to NEW): they get alerted once."""
    with LOCK:
        new = NEW[:]
        NEW.clear()
    return new


def fast_alive(now):
    """True if the fast loop is on and finished a pull within FAST_STALE seconds."""
    return FAST and bool(STATUS.get("last_fast")) and now - ts(STATUS["last_fast"]) <= FAST_STALE


def cached(key, now):
    """The fast loop's latest pull for this key, pre-game events only, if the fast loop is running and the pull is at
    most FAST_STALE old; else None (the 5-minute poll pulls it itself)."""
    c = FAST_CACHE.get(key)
    if c is None or not fast_alive(now) or now - c[0] > FAST_STALE:
        return None
    return [x for x in c[1] if ts(x[0]["commence_time"]) > now]


def events_list(sk, now, max_age=None):
    """The free events list of a props sport, read again when older than max_age (None: always)."""
    t, evs = EVENTS.get(sk, (0, None))
    if evs is None or max_age is None or now - t > max_age:
        got = get(f"{sk}/events")
        if got is not None:
            EVENTS[sk], evs = (now, got), got
    return evs


def poll(rows=None, now=None):
    """The 5-minute poll: game lines (the 4 main sports and the extra sports), props within PROPS_HOURS, then the
    Kalshi paper bot and the shadow test on everything scanned. What the fast loop pulled within FAST_STALE seconds
    (and already logged) is reused, not pulled again."""
    fixed = now is not None
    now = now or time.time()
    rows = load_log() if rows is None else rows
    _TL.used, board, errors, scanned = 0, [], [], []
    books = ",".join(dict.fromkeys(TARGETS + [GAME_SHARP] + GAME_CONFIRM + GAME_WATCH))

    def scan(evs, sport, sk):
        nonlocal board
        got = []
        t = now if fixed else time.time()  # the clock after the pull: a game that started meanwhile is in-play
        for ev in evs:
            if ts(ev["commence_time"]) <= t:
                continue  # in-play: not this scanner's job
            flags, q = scan_event(ev, "game", t)
            with LOCK:
                board += record(rows, ev, sport, "game", flags, q, t, sk)
            scanned.append((ev, sport, "game", q))
            got.append((ev, q))
        with LOCK:
            GAMES[sk] = (t, got)

    for sk, sport in SPORTS.items():
        got = cached(("game", sk), now)
        if got is not None:  # the fast loop pulled and logged these a moment ago
            scanned += got
            continue
        want = pulled(sport, GAME_MARKETS)
        if not want:  # all three switched off (the NHL's, 2026-12-28)
            continue
        evs = get(f"{sk}/odds", bookmakers=books, markets=",".join(want), oddsFormat="american", includeLinks="true")
        if evs is None:
            errors.append(f"{sport} game lines"); continue
        scan(evs, sport, sk)
    if MORE_SPORTS:
        for sk, (sport, mkts) in more_sports(now).items():
            want = pulled(sport, mkts)
            if not want or not more_due(sk, now):
                continue
            got = cached(("game", sk), now)
            if got is not None:
                scanned += got
                continue
            evs = get(f"{sk}/odds", bookmakers=books, markets=",".join(want), oddsFormat="american", includeLinks="true")
            if evs is None:
                errors.append(f"{sport} game lines"); continue
            scan(evs, sport, sk)
    for sk, cfg in PROPS.items():
        events = events_list(sk, now)  # free
        if events is None:
            errors.append(f"{cfg['sport']} events"); continue
        for e in events:
            start = ts(e["commence_time"])
            if not (now < start <= now + PROPS_HOURS * 3600):
                continue
            got = cached(("prop", e["id"]), now)
            if got is not None:
                scanned += got
                continue
            ev = get(f"{sk}/events/{e['id']}/odds", bookmakers=prop_books(cfg["sport"]), markets=",".join(pulled(cfg["sport"], cfg["markets"])),
                     oddsFormat="american", includeLinks="true")
            if not ev:  # no answer, or an empty one ({}), which used to end the whole poll (self-audit 2026-12-27)
                errors.append(f"props {e['away_team']} @ {e['home_team']}"); continue
            t = now if fixed else time.time()
            if ts(ev["commence_time"]) <= t:
                continue  # started while the poll ran: in-play prices
            flags, q = scan_event(ev, "prop", t)
            with LOCK:
                board += record(rows, ev, cfg["sport"], "prop", flags, q, t)
            scanned.append((ev, cfg["sport"], "prop", q))
            PAPER.append((ev, cfg["sport"], q, t))
    try:
        with LOCK:
            save_log(rows)
    finally:  # a save that fails (a full disk) doesn't cost the alert (self-audit 2026-12-23)
        alert(take_new())  # before the paper bot and the shadow test, which only read `scanned` (self-audit 2026-12-21)
    if KALSHI_BOT:
        try:  # Kalshi paper bot (Thomas, 2026-12-15): same fair prices, paper orders only (kalshi_bot.py)
            import kalshi_bot
            base = set(SPORTS.values())  # the bot pulls the extra sports itself (Pinnacle only)
            kalshi_bot.run([x for x in scanned if (x[2] == "game" and x[1] in base) or x[1] == "NBA"], now)
        except Exception:
            log("kalshi bot crashed: " + traceback.format_exc().replace("\n", " | "))
    if SHADOW_PIN:
        try:  # shadow test (Thomas, 2026-12-16): Pinnacle-fair prop flags vs random plays; own log, no alerts
            import shadow_pin
            shadow_pin.run(scanned, now)
        except Exception:
            log("shadow crashed: " + traceback.format_exc().replace("\n", " | "))
    board.sort(key=lambda b: -b["ev"])
    with LOCK:
        STATUS.update(last_poll=iso(now), error="; ".join(errors) or None, credits_used_poll=_TL.used)
        BOARDS["main"] = board
        write_board(now)
    with _MLOCK:
        own = dict(OWN)
        OWN.update(poll=0, fast=0, paper=0)
    log(f"poll: {len(board)} flags, {STATUS['credits_used_poll']} credits, {STATUS['credits_left']} left"
        f", all loops since the last poll {sum(own.values())} (fast {own['fast']}, paper {own['paper']})"
        + (f", failed: {STATUS['error']}" if errors else ""))
    return board


def game_every(starts, now):
    """Seconds between the fast loop's game-line pulls of one sport, from its next start (FAST_TIERS)."""
    nxt = min((s for s in starts if s > now), default=None)
    if nxt is not None and not saver():
        for hours, every in FAST_TIERS:
            if nxt - now <= hours * 3600:
                return every
    return FAST_EVERY


def hot(start, now):
    """True within HOT_HOURS of the start (and not short of credits): the fast loop pulls it every HOT_EVERY
    (props: PROP_EVERY for its sport)."""
    return FAST and not saver() and now < start <= now + HOT_HOURS * 3600


def fast_jobs(now, logged=()):
    """What the fast loop covers now, game lines of the 4 main sports first:
    [(key, sport label, kind, seconds between pulls, pull())]. logged: (event id, market) of the logged plays."""
    jobs = []
    for sk, sport in SPORTS.items():
        if not pulled(sport, GAME_MARKETS):  # all three switched off (the NHL's, 2026-12-28)
            continue
        starts = [ts(x[0]["commence_time"]) for x in (FAST_CACHE.get(("game", sk)) or (0, []))[1]]
        jobs.append((("game", sk), sport, "game", game_every(starts, now),
                     lambda sk=sk, sport=sport: get(f"{sk}/odds", bookmakers=",".join(FAST_BOOKS),
                                                    markets=",".join(pulled(sport, GAME_MARKETS)),
                                                    oddsFormat="american", includeLinks="true")))
    if not FAST or saver():
        return jobs
    for sk, cfg in PROPS.items():
        for e in (EVENTS.get(sk) or (0, []))[1] or []:  # read every 5 minutes by poll() (fast_poll if it stops)
            if hot(ts(e["commence_time"]), now):
                jobs.append((("prop", e["id"]), cfg["sport"], "prop", PROP_EVERY.get(sk, HOT_EVERY),
                             lambda sk=sk, e=e, cfg=cfg: get(f"{sk}/events/{e['id']}/odds", bookmakers=prop_books(cfg["sport"]),
                                                             markets=",".join(pulled(cfg["sport"], cfg["markets"])),
                                                             oddsFormat="american", includeLinks="true")))
    if MORE_SPORTS:  # leagues the 5-minute poll found with a game soon (its events lists, refreshed every MORE_CHECK)
        more = {**MORE, **tennis_labels(TENNIS["keys"])}
        for sk, (sport, mkts) in more.items():
            if pulled(sport, mkts) and any(hot(t, now) for t in (MORE_EVENTS.get(sk) or (0, None))[1] or []):
                jobs.append((("game", sk), sport, "game", HOT_EVERY,
                             lambda sk=sk, sport=sport, mkts=mkts: get(f"{sk}/odds", bookmakers=",".join(FAST_BOOKS),
                                                                       markets=",".join(pulled(sport, mkts)),
                                                                       oddsFormat="american", includeLinks="true")))
    if ALT:
        jobs += alt_jobs(now, logged)
    return jobs


def alt_capped(now=None):
    """True when the measured pace (every process on the key) is above ALT_CAP credits a month, measured over at least
    ALT_CAP_HOURS (a few hours that hold a one-off research pull read as a month's pace: 2026-12-17, 47.8k credits in
    one hour of a 4.8-hour window read as 10.3M a month against a usual 3.6-5.9k an hour). Not within ALT_UNCAPPED."""
    if ts(ALT_UNCAPPED[0]) <= (now or time.time()) < ts(ALT_UNCAPPED[1]):
        return False
    m, h = STATUS.get("credits_month"), STATUS.get("credits_window_h")
    return m is not None and h is not None and h >= ALT_CAP_HOURS and m > ALT_CAP


def bot_live():
    """True while the Kalshi paper bot trades after each poll (KALSHI_BOT on, no kill switch): it prices the main sports'
    game lines, so the switched-off ones are pulled then. Can't tell: True (pull as before)."""
    if not KALSHI_BOT:
        return False
    try:
        import kalshi_bot
        return not kalshi_bot.killed()
    except Exception:
        return True


def prop_books(sport):
    """The books of one prop pull, as the feed takes them: PROP_BOOKS, and TAG_BOOKS for the NBA."""
    return ",".join(PROP_BOOKS + (TAG_BOOKS if SHARP_TAG and sport == "NBA" else []))


def pulled(sport, markets, logged=(), event_id=None):
    """The markets of one pull, without the switched-off ones (OFF_MARKETS; Thomas, 2026-12-21: "Stop pulling them").
    Kept: an off alternate ladder of a game with a logged play on that market or its main line (`logged`: (event id,
    market) pairs; the close of a main-line play whose number the sharp moved off comes from the ladder), and the main
    sports' game lines while the Kalshi paper bot runs (bot_live(); it pulls the extra sports itself). Empty when nothing
    is left: the caller then makes no pull."""
    keep = lambda m: (event_id is not None and ((event_id, m) in logged or (event_id, ALT_MAIN.get(m, m)) in logged)) \
        or (m in GAME_MARKETS and sport in SPORTS.values() and bot_live())
    return [m for m in markets if (sport, m) not in OFF_MARKETS or keep(m)]


def alt_jobs(now, logged=()):
    """Alternate lines and team totals (Thomas, 2026-12-18): one per-event pull for each game within ALT_HOURS whose
    main lines Pinnacle and a target book quote in the latest game-line pull (no Pinnacle main line: no fair price
    for its alternates either, so no credits spent on it). The switched-off markets are left out (pulled()). A sport whose
    main lines are all off (the NHL's, 2026-12-28) has no such pull to go by: every game on its free events list."""
    jobs, hot_ok = [], not alt_capped(now)
    for sk in ALT_SPORTS:
        sport = SPORTS.get(sk) or MORE.get(sk, (sk,))[0]
        mains = pulled(sport, GAME_MARKETS)
        for ev, q in (GAMES.get(sk) or (0, []))[1] if mains else [(e, {}) for e in (EVENTS.get(sk) or (0, []))[1] or []]:
            start = ts(ev["commence_time"])
            if not (now < start <= now + ALT_HOURS * 3600):
                continue
            if mains and (not q.get(GAME_SHARP) or not any(q.get(b) for b in FAST_TARGETS)):
                continue
            every = HOT_EVERY if hot_ok and start - now <= ALT_HOT_HOURS * 3600 else ALT_EVERY
            mkts = ",".join(pulled(sport, ALT_MARKETS, logged, ev["id"]))
            if not mkts:
                continue
            jobs.append((start, (("alt", ev["id"]), sport, "alt", every,
                                 lambda sk=sk, ev=ev, mkts=mkts: get(f"{sk}/events/{ev['id']}/odds",
                                                                     bookmakers=",".join(FAST_BOOKS), markets=mkts,
                                                                     oddsFormat="american", includeLinks="true"))))
    return [j for _, j in sorted(jobs, key=lambda x: x[0])]  # the soonest start first


def main_quotes(sk, ev_id):
    """The main-line quotes of one game from the latest game-line pull of its sport ({} if none)."""
    return next((q for ev, q in (GAMES.get(sk) or (0, []))[1] if ev["id"] == ev_id), {})


def fast_poll(rows=None, now=None):
    """One pass of the fast loop: the jobs of fast_jobs() that are due, most urgent first (game lines of the 4 main
    sports before props), at FAST_TARGETS vs the same sharp fair and the same confirmation sources as poll(). Same log,
    same one-flag-per-play rule, same alerts; a new play is alerted as soon as its pull is scanned. A pass ends after
    FAST_PASS seconds so the board and status stay current. Returns the flags found this pass."""
    fixed = now is not None
    now = now or time.time()
    rows = load_log() if rows is None else rows
    _TL.used, board, errors, ran = 0, [], [], 0
    with LOCK:  # the log is shared with the 5-minute poll
        logged = {(r["event_id"], r["market"]) for r in rows.values()} if ALT and OFF_MARKETS else set()
    jobs = fast_jobs(now, logged)
    while True:
        t = now if fixed else time.time()
        due = next((j for j in jobs if t - FAST_LAST.get(j[0], -1e18) >= j[3] - 1), None)
        if due is None or t - now > FAST_PASS:
            behind(jobs, t)  # nothing due: it has caught up
            break
        key, sport, kind, every, pull = due
        FAST_LAST[key] = t
        ran += 1
        data = pull()
        if data is None:
            errors.append(f"{sport} fast {({'prop': 'props', 'alt': 'alt lines'}).get(kind, 'game lines')}"); continue
        t = now if fixed else time.time()  # after the pull: a game that started while it ran is in-play
        got, flags_all = [], []
        for ev in (data if kind == "game" else [data]):
            if not ev or ts(ev["commence_time"]) <= t:
                continue
            if kind == "prop":
                flags, q = scan_event(ev, "prop", t)
            elif kind == "alt":
                sk = ev.get("sport_key", "")
                flags, q = scan_event(ev, "game", t, FAST_TARGETS, FAST_CONFIRM, base=main_quotes(sk, ev["id"]))
            else:
                flags, q = scan_event(ev, "game", t, FAST_TARGETS, FAST_CONFIRM)
            with LOCK:
                flags_all += record(rows, ev, sport, "game" if kind == "alt" else kind, flags, q, t,
                                    key[1] if kind == "game" else ev.get("sport_key", "") if kind == "alt" else "",
                                    feed=kind)
            got.append((ev, sport, kind, q))
            if kind == "prop":
                PAPER.append((ev, sport, q, t))
        with LOCK:
            FAST_CACHE[key], FAST_BOARD[key] = (t, got), flags_all
            if kind == "game":
                GAMES[key[1]] = (t, [(ev, q) for ev, _, _, q in got])
        board += flags_all
        if NEW:  # a new play: log it and alert now, the rest of the pass can wait
            try:
                save_log(rows)
            finally:  # as in poll(): the alert goes out even if the save fails
                alert(take_new())
    if FAST and not saver():
        for sk in PROPS:  # free; normally the 5-minute poll has just read them
            if now - (EVENTS.get(sk) or (-1e18, None))[0] > 2 * EVERY:
                events_list(sk, now)
    if not ran:
        return board
    with LOCK:
        for k in [k for k, (t0, _) in FAST_CACHE.items() if k[0] in ("prop", "alt") and t0 < now - 6 * 3600]:
            FAST_CACHE.pop(k, None); FAST_BOARD.pop(k, None); FAST_LAST.pop(k, None)
        save_log(rows)
        BOARDS["fast"] = [b for k, v in FAST_BOARD.items()  # a job no longer pulled (or failing) drops off the board
                          if (now if fixed else time.time()) - FAST_CACHE.get(k, (-1e18,))[0]
                          <= (ALT_EVERY + 60 if k[0] == "alt" else FAST_STALE) for b in v]
        STATUS.update(last_fast=iso(now if fixed else time.time()), fast_error="; ".join(errors) or None,
                      credits_used_fast=_TL.used, fast_mode="saver" if saver() else "fast", fast_plan=plan(jobs))
        write_board(now)
    alert(take_new())
    if board or errors:
        log(f"fast: {len(board)} flags, {_TL.used} credits" + (f", failed: {'; '.join(errors)}" if errors else ""))
    return board


BEHIND = {"since": None, "said": -1e18}
BEHIND_FOR = 120  # seconds of passes cut off with pulls still due before the log says so (a start has them all due at once)


def behind(jobs, t):
    """The log line, once an hour, for a fast loop that can't keep its plan: every pull goes through this one thread, in
    order, so when a minute's pulls don't fit in the minute the last in the order (alternate lines, then the extra leagues,
    then props) are pulled late or not at all, and the plan on the page (fast_plan) still reads as if they were (self-audit
    2027-01-01; seen in a simulation, at about 1 s a pull on a full night, not yet on the server). jobs: this pass's."""
    late = [max(0, t - FAST_LAST[j[0]] - j[3]) for j in jobs if j[0] in FAST_LAST and t - FAST_LAST[j[0]] >= j[3] - 1]
    never = sum(1 for j in jobs if j[0] not in FAST_LAST)
    if not late and not never:
        BEHIND["since"] = None
        return
    if BEHIND["since"] is None:
        BEHIND["since"] = t
    if t - BEHIND["since"] >= BEHIND_FOR and t - BEHIND["said"] >= 3600:
        BEHIND["said"] = t
        log(f"fast: behind its plan for {round((t - BEHIND['since']) / 60)} min: "
            + ", ".join(x for x in (f"{len(late)} pull{'s' * (len(late) != 1)} overdue, the latest by {round(max(late))} s" if late else "",
                                    f"{never} not pulled once" if never else "") if x)
            + " (alternate lines wait first, then the extra leagues and props)")


def plan(jobs):
    """What the fast loop pulls now: seconds between game-line pulls of each main sport, and how many games' props
    and extra leagues it pulls every HOT_EVERY."""
    out = {sp: every for (kd, sk), sp, _, every, _ in jobs if kd == "game" and sk in SPORTS}
    out["props"] = sum(1 for (kd, _), *_ in jobs if kd == "prop")
    out["extra"] = sum(1 for (kd, sk), *_ in jobs if kd == "game" and sk not in SPORTS)
    out["alt"] = sum(1 for (kd, _), *_ in jobs if kd == "alt")
    out["alt_hot"] = sum(1 for (kd, _), _, _, every, _ in jobs if kd == "alt" and every == HOT_EVERY)
    return out


def write_board(now):
    """Board file = the latest flags of both loops, pre-game only; the same price at the same book shows once."""
    with LOCK:
        seen, board = set(), []
        for b in sorted(BOARDS["fast"] + BOARDS["main"], key=lambda b: -b["ev"]):
            k = (b["game"], b["book"], b["market"], b["player"], b["pick"], b["point"])
            if k in seen or ts(b["commence"]) <= now:
                continue
            seen.add(k); board.append(b)
        os.makedirs(TRACK, exist_ok=True)
        with open(BOARD + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"status": STATUS, "board": board}, f)
        os.replace(BOARD + ".tmp", BOARD)


def tennis_labels(keys):
    return {k: ("ATP" if k.startswith("tennis_atp_") else "WTA", ML) for k in keys}


def tennis_keys(now):
    """Odds API keys of the ATP / WTA tournaments on now (the sports list is free; refreshed hourly)."""
    if now - TENNIS["t"] > 3600:
        d = get("")  # /v4/sports
        if d is not None:
            TENNIS.update(t=now, keys=[s["key"] for s in dicts(d) if s.get("active") and not s.get("has_outrights")
                                       and plain(s.get("key")) and s["key"].startswith(("tennis_atp_", "tennis_wta_"))])
    return tennis_labels(TENNIS["keys"])


def more_sports(now):
    return {**MORE, **tennis_keys(now)}


def more_due(sk, now):
    """True if this league has a game starting within MORE_HOURS (its events list is free, checked every MORE_CHECK)."""
    t, starts = MORE_EVENTS.get(sk, (0, None))
    if starts is None or now - t >= MORE_CHECK:
        evs = get(f"{sk}/events")
        if evs is not None:
            starts, t = [ts(e["commence_time"]) for e in evs], now
            MORE_EVENTS[sk] = (t, starts)
    return any(now < s <= now + MORE_HOURS * 3600 for s in starts or [])


def grade_save(rows, now=None):
    """Grade on a copy of the log (the fast loop keeps adding to it; grading waits on the network), then save."""
    with LOCK:
        snap = dict(rows)
    g = grade(snap, now)
    if g:
        with LOCK:
            save_log(rows)
    return g


def loop(rows=None):
    """The 5-minute poll, grading and the 9 AM message. The fast loop runs beside it (fast_loop)."""
    rows = load_log() if rows is None else rows
    last_grade = 0
    while True:
        t0 = time.time()
        try:
            poll(rows)
        except Exception as e:
            STATUS["error"] = f"{type(e).__name__}: {e}"
            log("poll crashed: " + traceback.format_exc().replace("\n", " | "))
        if time.time() - last_grade > GRADE_EVERY:
            last_grade = time.time()
            try:
                g = grade_save(rows)
                if g:
                    log(f"graded {g}")
                with LOCK:
                    save_kelly(rows)
            except Exception:
                log("grade crashed: " + traceback.format_exc().replace("\n", " | "))
        try:
            daily(rows)
        except Exception:
            log("daily crashed: " + traceback.format_exc().replace("\n", " | "))
        time.sleep(max(30, EVERY - (time.time() - t0)))


def fast_loop(rows):
    """The fast loop: a pass every FAST_TICK seconds; each pass pulls only what is due (fast_jobs)."""
    _TL.quick = True
    while True:
        try:
            fast_poll(rows)
        except Exception as e:
            STATUS["fast_error"] = f"{type(e).__name__}: {e}"
            log("fast poll crashed: " + traceback.format_exc().replace("\n", " | "))
            time.sleep(10)
        time.sleep(FAST_TICK)


# ---------------------------------------------------------------- daily results message (Thomas, 2026-12-15)
DAILY_HOUR = 9  # Eastern; last night's games are graded by then (grading waits 2.5 h after each start)
DAILY_UNTIL = 12  # not after noon: a morning missed that long is skipped, not sent in the evening
DAILY_FILE = os.path.expanduser("~/.config/linesmith/stale_daily_webhook")  # never in git
DAILY_STATE = os.path.join(TRACK, "stale_daily_state.json")


def et(t):
    from zoneinfo import ZoneInfo
    return datetime.fromtimestamp(t, ZoneInfo("America/New_York"))


DAY_ENDS = 3  # Eastern hour the dashboard's day rolls over: late games finish after midnight (Thomas, 2026-12-19)


def bet_day(t):
    """The dashboard's day for a time: its Eastern date, except that midnight to 3 AM still counts as the day before."""
    from datetime import timedelta
    return (et(t) - timedelta(hours=DAY_ENDS)).date()  # wall-clock hours, so a DST night still rolls over at 3 AM


def band_bar(x, width=25):
    """Text version of the dashboard's confidence-band meter: ┃ is 0, ━ the 95% band, ● the mean."""
    m = max(abs(x["lo"]), abs(x["hi"]), 0.5) * 1.15
    pos = lambda v: max(0, min(width - 1, round((v / m + 1) / 2 * (width - 1))))
    bar = ["─"] * width
    for i in range(pos(x["lo"]), pos(x["hi"]) + 1):
        bar[i] = "━"
    bar[pos(0)] = "┃"
    bar[pos(x["mean"])] = "●"
    return "".join(bar)


def daily_payload(rows, day):
    """Results of the plays whose games started on `day` (the dashboard's day, bet_day: to 3 AM Eastern), plus all-time
    totals, as two Discord cards."""
    rs = sorted([r for r in rows.values() if bet_day(ts(r["commence"])) == day], key=lambda r: r["commence"])
    g = [r for r in rs if r.get("result") in ("win", "loss", "push")]
    s, tot = summarise(g), summarise([r for r in rows.values() if r.get("result") in ("win", "loss", "push")])
    sig = signal([r for r in rows.values() if ts(r["commence"]) <= time.time()])
    u = lambda x: f"{x:+.2f}u"
    rec = s["record"] if g else "0-0"
    head = f"Stale lines, {day:%a %b %-d}: {rec}, {u(s['units']) if g else '+0.00u'}" if rs else f"Stale lines, {day:%a %b %-d}: no plays"
    day_e = {"color": (GREEN if s["units"] > 0 else RED if s["units"] < 0 else AMBER) if g else GREY,
             "title": f"Daily results · {day:%a %b %-d}", "footer": FOOTER}
    if not rs:
        day_e["description"] = "No plays logged for yesterday's games."
    else:
        icon = {"win": "✅", "loss": "❌", "push": "➖", "void": "⚪", "no result": "⚪"}
        total = ("totals", "alternate_totals")  # "Over 8.5" says nothing without its game
        lines = [f"{icon.get(r.get('result'), '⏳')} **{pick_text(r)}** `{odds_txt(r['price'])}` {NAMES.get(r['book'], r['book'])}"
                 + (f" · {r['game']}" if r["market"] in total else "")
                 + (f" · `{float(r['profit']):+.2f}u`" if r.get("profit") not in ("", None) else "")
                 + (f" · CLV {float(r['clv']):+.1f}%" if r.get("clv") not in ("", None) else "") for r in rs[:25]]
        if len(rs) > 25:
            lines.append(f"…and {len(rs) - 25} more on the dashboard.")
        day_e["description"] = "\n".join(lines)[:4000]
        day_e["fields"] = [{"name": "Record", "value": f"`{rec}`", "inline": True},
                           {"name": "Units", "value": f"`{u(s['units']) if g else '+0.00u'}`", "inline": True},
                           {"name": "ROI", "value": f"`{s['roi']:+.1f}%`" if s["roi"] is not None else "–", "inline": True}]
        if s["avg_clv"] is not None:
            day_e["fields"] += [{"name": "Avg CLV", "value": f"`{s['avg_clv']:+.2f}%`", "inline": True},
                                {"name": "Beat the close", "value": f"`{s['beat_close']:.0f}%`", "inline": True}]
        if len(rs) > len(g):
            day_e["fields"].append({"name": "Not graded", "value": f"`{len(rs) - len(g)}`", "inline": True})
    c = sig.get("clv")
    all_e = {"color": AMBER, "title": "All time", "footer": FOOTER,
             "fields": [{"name": "Record", "value": f"`{tot['record'] if tot['graded'] else '0-0'}`", "inline": True},
                        {"name": "Units", "value": f"`{u(tot['units'])}`", "inline": True},
                        {"name": "ROI", "value": f"`{tot['roi']:+.1f}%`" if tot["roi"] is not None else "–", "inline": True}]}
    if c:
        all_e["fields"].append({"name": f"Is it a real edge yet? CLV {c['mean']:+.2f}% · {c['n']}/{sig['target']} flags",
                                "value": f"```{band_bar(c)}\n{c['lo']:+.2f}% to {c['hi']:+.2f}% (95% band)```", "inline": False})
    return {"content": head, "embeds": [day_e, all_e]}


BACKUPS = "/var/backups/linesmith"  # the nightly copy of the tracking data (deploy/backup.sh, 4:15 AM Eastern)
SCANS = os.path.join(os.path.dirname(HERE), "Model", "tennis-longshots", "tracking", "nba_live_props_polls")  # copied apart
LAST_WITH_SCANS = "tracking-2026-12-31.tgz"  # still held them, so it needs no copies apart, and the next is rightly far smaller
BACKUP_MAX_AGE = 24 * 3600  # checked from 9 AM to noon: last night's is under 8 h old, the one before over 28 h


def backup_problem(now, folder=None, server=None):
    """What is wrong with last night's backup, in a sentence, or None when it is fine: there, from last night, not half
    the size of the one before, and it unpacks in full with the play log in it, and every saved live scan has its copy.
    Nobody looked at it before the practice restore of 2026-12-22 (Thomas), so a night that failed would have gone
    unseen. Not checked off the server."""
    import tarfile
    folder = folder or BACKUPS
    size = lambda p: os.path.getsize(p) if os.path.exists(p) else 0
    try:
        have = sorted(n for n in os.listdir(folder) if n.startswith("tracking-") and n.endswith(".tgz"))
    except OSError as e:
        server = HERE.startswith("/srv/linesmith/") if server is None else server
        return f"The backup folder can't be read ({type(e).__name__})." if server else None
    if not have:
        return "There is no backup at all."
    try:
        path = os.path.join(folder, have[-1])
        st = os.stat(path)
        if now - st.st_mtime > BACKUP_MAX_AGE:
            return f"No backup was made last night. The newest is from {et(st.st_mtime):%a %b %-d}."
        if len(have) > 1 and have[-2] != LAST_WITH_SCANS and st.st_size < size(os.path.join(folder, have[-2])) / 2:
            return "Last night's backup is less than half the size of the one before."
        with gzip.open(path) as z:
            with tarfile.open(fileobj=z, mode="r|") as t:
                sizes = {m.name: m.size for m in t}
            while z.read(1 << 20):  # to the end, where gzip compares its checksum: a cut-off or damaged file fails
                pass
    except (OSError, EOFError, tarfile.TarError, zlib.error) as e:
        return f"Last night's backup can't be opened ({type(e).__name__})."
    if not sizes.get("stale-lines/tracking/stale_flags.csv"):
        return "Last night's backup doesn't have the play log in it."
    try:
        for n in sorted(os.listdir(SCANS)) if os.path.isdir(SCANS) and have[-1] != LAST_WITH_SCANS else []:
            p = os.path.join(SCANS, n)
            if n.endswith(".jsonl.gz") and os.path.getmtime(p) < st.st_mtime and size(os.path.join(folder, "live-scans", n)) < size(p):
                return f"Last night's backup missed the saved live scans of {n[:10]}."
    except OSError as e:  # never the whole 9 AM message for it
        return f"The saved live scans can't be checked ({type(e).__name__})."
    return None


def daily(rows, now=None):
    """Once a day at DAILY_HOUR Eastern: grade, then post yesterday's results to the daily webhook, or to the alerts
    channel without one (Thomas, 2026-12-21; until then it was never sent, no daily webhook was ever set). A problem
    with last night's backup is added on top."""
    from datetime import timedelta
    now = now or time.time()
    d = et(now)
    if not DAILY_HOUR <= d.hour < DAILY_UNTIL:
        return False
    try:
        with open(DAILY_STATE, encoding="utf-8") as f:
            last = json.load(f).get("sent")
    except (OSError, ValueError):
        last = None
    if last == d.date().isoformat():
        return False
    url = os.environ.get("STALE_DAILY_WEBHOOK") or webhook_file(DAILY_FILE) or alert_webhook()
    if not url:
        return False
    safely("yesterday's grading", grade_save, rows, now)  # the message, and its backup warning, go out regardless
    with LOCK:
        snap = dict(rows)
    day = d.date() - timedelta(days=1)
    msg, bad = daily_payload(snap, day), backup_problem(now)
    if bad:
        log(f"backup: {bad}")
        msg["embeds"].insert(0, {"color": RED, "title": "Backup problem", "footer": FOOTER,
                                 "description": f"{bad} Ask Claude to look at the nightly backup."})
    import results_card  # the graphic of the day (Thomas, 2026-12-27)
    png = results_card.attach(msg, lambda: results_card.stale(snap, day), log)
    if not post(url, msg, png=png):
        return False  # not marked sent: tried again at the next poll
    os.makedirs(TRACK, exist_ok=True)
    with open(DAILY_STATE, "w", encoding="utf-8") as f:
        json.dump({"sent": d.date().isoformat()}, f)
    log(f"daily results sent for {day}" + ("" if png else ", no graphic"))
    return True


# Discord: no message pings anyone. Messages carry outside text (team and player names, Kalshi series titles), and
# an "@everyone" or "@here" in one would ping the whole server (self-audit 2026-12-20).
NO_PINGS = {"parse": []}


def body(payload, png=None):
    """A webhook message as (bytes, content type): JSON, or a form with the JSON and the image (above the cards) with png."""
    data = json.dumps(payload).encode()
    if png is None:
        return data, "application/json"
    edge = os.urandom(16).hex()
    part = lambda head, what: f"--{edge}\r\nContent-Disposition: form-data; {head}\r\n\r\n".encode() + what + b"\r\n"
    return (part('name="payload_json"\r\nContent-Type: application/json', data)
            + part('name="files[0]"; filename="results.png"\r\nContent-Type: image/png', png)
            + f"--{edge}--\r\n".encode(), f"multipart/form-data; boundary={edge}")


def post(url, payload, what="discord post failed", png=None):
    """Send a Discord webhook message: a dict payload (content + embeds) or plain text, with an image if there is one (png,
    the daily results graphic; refused with it, 400 or 413: sent again without). Rate limited (429, nothing
    posted): wait as Discord asks (10 s at most) and send again, twice at most. Refused (400: Discord didn't like
    something in the cards, nothing posted): log what it said and send the text line without the cards, so the play
    still arrives. Any other error is not retried. True if Discord took it."""
    if isinstance(payload, str):
        payload = {"content": payload}
    payload = {**payload, "allowed_mentions": NO_PINGS}
    for i in range(3):
        try:
            data, kind = body(payload, png)
            req = urllib.request.Request(url, data=data, headers={"Content-Type": kind, "User-Agent": "linesmith-server"})
            urllib.request.urlopen(req, timeout=15 if png is None else 60).close()
            return True
        except Exception as e:
            if isinstance(e, urllib.error.HTTPError) and e.code == 429 and i < 2:
                try:
                    wait = float(json.loads(e.read())["retry_after"])
                except Exception:
                    wait = 2.0
                time.sleep(min(max(wait, 0.0), 10.0))
                continue
            if isinstance(e, urllib.error.HTTPError) and e.code in (400, 413) and png is not None and i < 2:
                log(f"{what}: Discord refused it with the graphic (HTTP {e.code}), sending it without")
                png = None
                continue
            if isinstance(e, urllib.error.HTTPError) and e.code == 400 and payload.get("embeds") \
                    and payload.get("content") and i < 2:
                try:
                    why = " ".join(e.read().decode("utf-8", "replace").split())[:500]
                except Exception:
                    why = ""
                log(f"{what}: Discord refused the cards (HTTP 400), sending the text only. It said: {why}")
                payload = {k: v for k, v in payload.items() if k != "embeds"}
                continue
            log(no_key(f"{what}: {type(e).__name__}: {e}"))
            return False


CLOSE_FIX = os.path.join(HERE, "close_fix.json")


def fix_closes(rows, path=None):
    """Put right the closes that froze when Pinnacle's lines moved off our number, before game_close() (2026-12-21): 19
    logged alternate plays, priced by game_close() from the Odds API's saved lines about 5 min before the start. The old
    values are in the file. Only a play whose close is still the frozen one is touched, so it runs once. Returns how
    many it changed; result, units and record stay as they are."""
    try:
        with open(path or CLOSE_FIX, encoding="utf-8") as f:
            todo = json.load(f)
    except (OSError, ValueError) as e:
        log(f"close_fix.json: {type(e).__name__}: {e}")
        return 0
    n = 0
    for i, c in todo.items():
        r = rows.get(i)
        if r is None or r.get("close_at") != c["was_at"]:
            continue
        r["close_fair"], r["close_at"], r["close_point"] = c["close_fair"], c["close_at"], c["close_point"]
        r["clv"] = round(100 * (c["close_fair"] * dec(float(r["price"])) - 1), 2)
        n += 1
    if n:
        log(f"closing prices put right on {n} alternate plays (close_fix.json)")
    return n


def start():
    if not os.environ.get("ODDS_API_KEY"):
        print("stale_lines: no ODDS_API_KEY, not started"); return
    log("start")
    rows = load_log()  # one log in memory, shared by both loops (LOCK)
    if fix_closes(rows):
        save_log(rows)
    threading.Thread(target=loop, args=(rows,), daemon=True, name="stale_lines").start()
    if FAST:
        threading.Thread(target=fast_loop, args=(rows,), daemon=True, name="stale_lines_fast").start()
    if PAPER_PROPS:
        try:  # its own thread, log and pulls (paper only, see paper_props.py)
            import paper_props
            paper_props.start()
        except Exception:
            log("paper props not started: " + traceback.format_exc().replace("\n", " | "))
    if PAPER_NFL_ALTS:
        try:  # the same for the BetRivers NFL alternates (paper_nfl_alts.py)
            import paper_nfl_alts
            paper_nfl_alts.start()
        except Exception:
            log("paper NFL alts not started: " + traceback.format_exc().replace("\n", " | "))
    if PAPER_CORNERS:
        try:  # and for soccer total corners (paper_corners.py)
            import paper_corners
            paper_corners.start()
        except Exception:
            log("paper corners not started: " + traceback.format_exc().replace("\n", " | "))
    if SHARP_TAG:
        try:  # and the sharp-average tag on the NBA props logged here (paper_sharp_tag.py)
            import paper_sharp_tag
            paper_sharp_tag.start()
        except Exception:
            log("sharp tag not started: " + traceback.format_exc().replace("\n", " | "))


# ---------------------------------------------------------------- dashboard
def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def play_clv(r):
    """A play's CLV % for the averages, or None: none before there is a close, and none for a void (the player sat or
    the game didn't happen: the bet never stood, so its CLV says nothing; Thomas, 2026-12-18)."""
    return None if r.get("result") == "void" else _f(r.get("clv"))


def agree(c):
    """'yes' if any confirmation source also shows +EV at this price, 'no' if they all show -EV, '' if none quote it.
    Watch-only books (GAME_WATCH: Polymarket) are shown on the alert but not counted here."""
    c = {b: v for b, v in (c or {}).items() if b not in GAME_WATCH}
    if not c:
        return ""
    return "yes" if any(v > 0 for v in c.values()) else "no"


SIGNAL_N = 250  # flags with a sharp close before CLV is judged (about 200-300 for significance)


def ci95(xs):
    """Mean and 95% confidence band (normal approximation, mean +/- 1.96 standard errors). None below 2 values."""
    n = len(xs)
    if n < 2:
        return None
    m = sum(xs) / n
    sd = (sum((x - m) ** 2 for x in xs) / (n - 1)) ** 0.5
    h = 1.96 * sd / n ** 0.5
    return {"n": n, "mean": round(m, 3), "lo": round(m - h, 3), "hi": round(m + h, 3)}


def signal(rs):
    """Running CLV and P/L tracker for the dashboard: is the edge real yet?"""
    clv = [c for c in (play_clv(r) for r in rs) if c is not None]
    pl = [100 * _f(r["profit"]) for r in rs if r.get("result") in ("win", "loss", "push") and _f(r.get("profit")) is not None]
    c, p = ci95(clv), ci95(pl)
    def verdict(x, need):
        if x is None:
            return "waiting"
        if x["lo"] > 0:
            return "positive" if x["n"] >= need else "positive_early"
        if x["hi"] < 0:
            return "negative"
        return "not_yet"
    return {"target": SIGNAL_N, "clv": c, "pl": p, "clv_verdict": verdict(c, SIGNAL_N),
            "pl_verdict": verdict(p, SIGNAL_N), "logged": len(rs)}


def summarise(rs):
    clv = [play_clv(r) for r in rs]
    clv = [c for c in clv if c is not None]
    life = [(ts(r["last_seen"]) - ts(r["first_seen"])) / 60 + EVERY / 60 for r in rs if r.get("last_seen")]
    life.sort()
    g = [r for r in rs if r.get("result") in ("win", "loss", "push")]
    w, l, p = (sum(r["result"] == k for r in g) for k in ("win", "loss", "push"))
    units = sum(_f(r["profit"]) or 0 for r in g)
    void = sum(r.get("result") in ("void", "no result") for r in rs)  # player sat, or no final score found: stake back
    return {"graded": len(g), "open": sum(not r.get("result") for r in rs), "void": void,
            "record": f"{w}-{l}" + (f"-{p}" if p else ""), "units": round(units, 2),
            "roi": round(100 * units / len(g), 1) if g else None, "n": len(rs), "avg_ev": round(sum(_f(r["ev"]) for r in rs) / len(rs), 2) if rs else None,
            "with_close": len(clv), "avg_clv": round(sum(clv) / len(clv), 2) if clv else None,
            "beat_close": round(100 * sum(c > 0 for c in clv) / len(clv), 1) if clv else None,
            "median_life": round(life[len(life) // 2]) if life else None}


def is_top(r):
    """A play in the top plays filter: EV at the first flag of TOP_EV % or more (Thomas, 2026-12-21)."""
    e = _f(r.get("ev"))
    return e is not None and e >= TOP_EV


def month_view(rows, day):
    """The Logged tab's units chart: this month's graded plays in start order. A play counts in the month of its
    dashboard day (bet_day), so the month runs to 3 AM Eastern on the 1st."""
    g = sorted((r for r in rows if r.get("result") in ("win", "loss", "push") and _f(r.get("profit")) is not None
                and bet_day(ts(r["commence"])).replace(day=1) == day.replace(day=1)), key=lambda r: r["commence"])
    return {"label": day.strftime("%B"), "profits": [round(_f(r["profit"]), 4) for r in g],
            "units": round(sum(_f(r["profit"]) for r in g), 2), "graded": len(g)}


def top_view(rows, now):
    """Figures for the top plays filter (TOP_EV): the paper test from TOP_SINCE (all of it, started games, today), the
    backtest days before TOP_SINCE, apart, and the chart: the whole month like the all-plays one (Thomas, 2026-12-21;
    it began on TOP_SINCE before, a Monday, so it read as the week), `backtest` of its plays from the backtest days."""
    from datetime import date
    since = date.fromisoformat(TOP_SINCE)
    day = bet_day(now)
    d = lambda r: bet_day(ts(r["commence"]))
    top = [r for r in rows if is_top(r)]
    test = [r for r in top if d(r) >= since]
    before = [r for r in top if d(r) < since and ts(r["commence"]) <= now]
    days = sorted({d(r) for r in before})
    return {"min_ev": TOP_EV, "since": TOP_SINCE, "logged_summary": summarise(test),
            "summary": summarise([r for r in test if ts(r["commence"]) <= now]),
            "today": dict(label=f"{day:%a %b} {day.day}", **summarise([r for r in test if d(r) == day])),
            "month": dict(month_view(top, day), backtest=month_view(before, day)["graded"]),
            "backtest": dict(summarise(before), first=days[0].isoformat() if days else None,
                             last=days[-1].isoformat() if days else None, days=len(days))}


# ---------------------------------------------------------------- Kelly tracking (background only, not on the page)
def kelly_frac(r):
    """Full-Kelly fraction of bankroll at the flagged price, with the devigged fair price as the win probability."""
    p, b = float(r["fair"]), dec(float(r["price"])) - 1
    return max(0.0, (p * b - (1 - p)) / b)


def kelly_summary(rows):
    """Flat 1u vs full / half / quarter Kelly on every graded play (Thomas, 2026-12-15: track, don't show yet).
    Fixed: stakes from a fixed 100u bankroll. Compounding: from 100u, in the order plays were flagged."""
    g = sorted([r for r in rows.values() if r.get("result") in ("win", "loss", "push")], key=lambda r: r["first_seen"])
    out = {"updated": iso(time.time()), "graded": len(g),
           "record": f"{sum(r['result'] == 'win' for r in g)}-{sum(r['result'] == 'loss' for r in g)}"
                     + (f"-{sum(r['result'] == 'push' for r in g)}" if any(r["result"] == "push" for r in g) else ""),
           "avg_full_kelly": round(sum(kelly_frac(r) for r in g) / len(g), 4) if g else None,
           "max_full_kelly": round(max(kelly_frac(r) for r in g), 4) if g else None, "sizing": {}, "by_market": {}}
    for name, mult in (("flat_1u", None), ("full_kelly", 1.0), ("half_kelly", 0.5), ("quarter_kelly", 0.25)):
        st = [1.0 if mult is None else mult * kelly_frac(r) * 100 for r in g]
        pl = sum(x * float(r["profit"]) for x, r in zip(st, g))
        bank = peak = 100.0; dd = 0.0
        for r in g:
            bank += (1.0 if mult is None else mult * kelly_frac(r) * bank) * float(r["profit"])
            peak = max(peak, bank); dd = max(dd, (peak - bank) / peak)
        out["sizing"][name] = {"staked": round(sum(st), 2), "pl": round(pl, 2),
                               "roi": round(100 * pl / sum(st), 2) if sum(st) else None,
                               "compound_end": round(bank, 2), "max_drawdown": round(100 * dd, 1)}
    for r in g:
        k = f"{r['sport']} {'props' if r['kind'] == 'prop' else 'games'}"
        m = out["by_market"].setdefault(k, {"n": 0, "flat_pl": 0.0, "quarter_staked": 0.0, "quarter_pl": 0.0})
        q = 0.25 * kelly_frac(r) * 100
        m["n"] += 1; m["flat_pl"] += float(r["profit"]); m["quarter_staked"] += q; m["quarter_pl"] += q * float(r["profit"])
    for m in out["by_market"].values():
        for k in ("flat_pl", "quarter_staked", "quarter_pl"):
            m[k] = round(m[k], 2)
    return out


def save_kelly(rows):
    os.makedirs(TRACK, exist_ok=True)
    with open(KELLY + ".tmp", "w", encoding="utf-8") as f:
        json.dump(kelly_summary(rows), f, indent=1)
    os.replace(KELLY + ".tmp", KELLY)


# What the Logged tab shows of a play (app.html, log()): the rest (ids, close times) stays out of the answer that tab
# reads every minute. RECENT is far above a season's plays (about 90 a day); past it the page says how many it leaves out.
RECENT, RECENT_COLS = 20000, ("first_seen", "commence", "sport", "game", "market", "player", "pick", "point", "book",
                              "price", "playable_to", "fair", "ev", "best_ev", "polls", "confirm", "close_fair", "clv",
                              "result", "actual", "profit", "link")


def view(now=None, recent=True):
    """Everything the stale-line tabs show. recent=False leaves out the list of logged plays, which only the Logged tab
    reads and which is 97% of the answer: the Live board asks every 20 s (self-audit 2026-12-22)."""
    now = now or time.time()
    b = {}
    if os.path.exists(BOARD):
        try:
            with open(BOARD, encoding="utf-8") as f:
                b = json.load(f)
        except Exception:
            b = {}
    st = b.get("status", {})
    last = max((ts(st[k]) for k in ("last_poll", "last_fast") if st.get(k)), default=None)
    fresh = last is not None and now - last < 2 * EVERY + 120
    board = [x for x in b.get("board", []) if ts(x["commence"]) > now and x["book"] in ALL_TARGETS] if fresh else []
    rows = list(load_log().values())
    for r in rows:
        r["confirm"] = json.loads(r["confirm"] or "{}") if isinstance(r.get("confirm"), str) else r.get("confirm")
        r["playable_to"] = playable(float(r["fair"]), r["kind"]) if _f(r.get("fair")) else None
    done = [r for r in rows if ts(r["commence"]) <= now]  # started: close is final
    groups = {}
    for r in done:
        groups.setdefault((r["sport"], MKT.get(r["market"], r["market"])), []).append(r)
    by_book = {}
    for r in done:
        by_book.setdefault(NAMES.get(r["book"], r["book"]), []).append(r)
    # Today and this month run to 3 AM Eastern (bet_day), so late games stay on the day they started
    day = bet_day(now)  # a play counts on the day its game started
    month = month_view(rows, day)
    today = dict(label=f"{day:%a %b} {day.day}", **summarise([r for r in rows if bet_day(ts(r["commence"])) == day]))
    import clv as C  # CLV by market, flagged once a market has C.FLAG_N plays with a close (Thomas, 2026-12-17)
    cs = lambda g: C.stats([play_clv(r) for r in g])
    try:  # how late the alerts are (Thomas, 2026-12-18)
        import lateness
        late = lateness.view(rows, now)
    except Exception as e:
        late = {"error": f"{type(e).__name__}: {e}"}
    return {"running": fresh, "lateness": late, "status": st, "board": board, "names": NAMES, "markets": MKT,
            "min_ev": {k: 100 * v for k, v in MIN_EV.items()}, "flag_n": C.FLAG_N,
            "summary": summarise(done), "logged_summary": summarise(rows), "signal": signal(done), "open": len(rows) - len(done),
            "by_market": sorted([dict(sport=s, market=m, clv=cs(g), **summarise(g)) for (s, m), g in groups.items()],
                                key=lambda x: (x["clv"]["status"] != "losing", -x["n"])),
            "by_book": sorted([dict(book=k, clv=cs(g), **summarise(g)) for k, g in by_book.items()], key=lambda x: -x["n"]),
            "top": top_view(rows, now),
            "logged": len(rows), "month": month, "today": today,
            **({"recent": [{k: r.get(k) for k in RECENT_COLS} for r in
                           sorted(rows, key=lambda r: r["first_seen"], reverse=True)[:RECENT]]} if recent else {})}


def main(args):
    if not os.environ.get("ODDS_API_KEY"):  # before the lock: held by a run that does nothing, it would keep the service out
        print("stale_lines: no ODDS_API_KEY, not started")
        return 1
    try:  # the scanner's own lock: this file run by hand beside the service would send every alert twice, and each would
        import scanner  # overwrite the other's log (self-audit 2026-12-28)
        held = scanner.acquire()
    except ImportError:  # Windows has no such lock, and no service
        held = True
    if held is None:
        print("stale_lines: the scanner service is running and holds the lock, not started")
        return 1
    if "--once" in args:  # one poll, print the board
        for x in poll():
            print(f"{x['sport']:5} {x['game'][:40]:40} {MKT[x['market']]:9} {x['player'][:18]:18} {x['pick']} "
                  f"{x['point'] if x['point'] is not None else ''} {NAMES.get(x['book'], x['book']):10} "
                  f"{x['price']:+.0f} fair {x['fair_odds']:+d} EV {x['ev']:.1f}% {x['confirm']}")
        print(STATUS)
    else:
        start()
        while True:
            time.sleep(3600)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
