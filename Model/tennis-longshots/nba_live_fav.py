"""Paper log: live NBA favourites priced 10%+ above Kalshi's fair value at FanDuel / DraftKings / Fanatics
(Thomas, 2026-12-11). Paper only: no bets. view() feeds /api/nba.

STOPPED 2027-01-01 (Thomas, "Stop it"): nothing starts it any more. At the checkpoint its 139 settled bets were +30.9
units (+22% ROI), but only 10% of the prices were still offered at the next poll, against a bar of 60%. On 3 of the 54
DraftKings and Fanatics bets the price was 10% off when it was read; the rest compared an old price with a newer Kalshi
one. FanDuel's were off on 54 of 85, and about 3 in 4 such prices were gone within 50 seconds, so polling faster would not
have helped. The results stay on the page and in the totals, and nba_live_props.py still uses the helpers below.

Since 2026-12-22 (Thomas) a new play is also sent to the live plays' own Discord channel (nba_live_alerts.py) once this
market is on the alert list; the rule, the log and the pass bar below are unchanged by it. Off since 2026-12-28 (Thomas;
nba_live_alerts.SIDES_OFF): too few were still up a minute later. The log goes on as before.

Research (research/nba_live/REPORT.md): Odds API historical live snapshots vs Kalshi in-play prices, ~585 games.
Live favourites with a 10%+ edge vs Kalshi, quote 60 s old or newer: FanDuel +16.9% (157 bets), DraftKings +15.7%
(114), Fanatics +18.3% (107). It was the best of 555 slices tested and historical quotes may not have been
bettable, so this log is the real test.

RULE (locked 2026-12-11, do not tune):
- Poll The Odds API live NBA moneylines (us, h2h, bookmakers fanduel,draftkings,fanatics = 1 credit a call)
  every 60 s while a game is in progress; every 10 min otherwise, to find the night's games.
- Live = 10+ min after the Odds API commence_time and the Kalshi KXNBAGAME market still open.
- Kalshi fair for a team = mid of the best yes bid / ask on its market when the spread is 3c or less; if both
  team markets qualify, the average of the team's mid and 1 - the other team's mid. No qualifying quote = skip.
- Favourite = the team Kalshi has at 50% to 98%.
- A book's quote counts only if its last_update is 60 s old or newer at the poll.
- Edge = Kalshi fair x the book's decimal price - 1. Qualifies at 10%+.
- If more than one of the three books qualifies at that poll, log only the best price (highest decimal; ties go
  FanDuel, DraftKings, Fanatics).
- One bet per game and team: the first poll where it qualifies. Flat 1 unit at that price, settled on the Kalshi
  market result.
- Recorded for the pass bar, not part of the rule: that book's price at the next poll (still offered = same or better
  and fresh) and Kalshi's fair 5 min after logging.

PASS BAR (locked 2026-12-11):
- Checkpoint Jan 1 2027 (about 3 weeks). Pass if all hold: 40+ settled bets, ROI above 0, average edge vs Kalshi
  5 min later still +5% or more, and 60%+ of bets still offered at the next poll.
- 40 bets is a weak test (true +17% ROI shows as positive ~90% of the time, a true 0% ~50%), so a pass means
  keep going to 100 bets before any real money; ROI below 0 at the checkpoint means stop.
- Credit guard: stop polling if the key drops under 100,000 credits. Since 2026-12-25 (Thomas) it starts again by
  itself once the key is back at 200,000 or more: until then only the free events list is asked, every 10 minutes."""
import csv, json, math, os, re, sys, threading, time, traceback, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone, timedelta

import nba_live_alerts as A

HERE = os.path.dirname(os.path.abspath(__file__))
TRACK = os.path.join(HERE, "tracking")
CSV = os.path.join(TRACK, "nba_live_fav.csv")
POLLS = os.path.join(TRACK, "nba_live_fav_polls.jsonl")
STATE = os.path.join(TRACK, "nba_live_fav_state.json")
LOG = os.path.join(TRACK, "nba_live_fav.log")
KALSHI = "https://api.elections.kalshi.com/trade-api/v2"
ODDS = "https://api.the-odds-api.com/v4/sports/basketball_nba/odds"
BOOKS = ["fanduel", "draftkings", "fanatics"]          # order = tie-break
EDGE, MAX_AGE, MAX_SPREAD, LIVE_AFTER = 0.10, 60, 0.03, 600
FAV_LO, FAV_HI = 0.50, 0.98
FAST, SLOW, MIN_CREDITS, RESUME_CREDITS = 60, 600, 100000, 200000
EVENTS = "https://api.the-odds-api.com/v4/sports/basketball_nba/events"  # free
TRACKER, MARKET = "NBA live favourites", "In-game moneyline"   # as on the CLV tab and the Discord alert list
OFF = "2027-01-01"   # the day Thomas stopped this log; view() tells the page
MON = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
NICK = {"ATL": "hawks", "BOS": "celtics", "BKN": "nets", "CHA": "hornets", "CHI": "bulls", "CLE": "cavaliers",
        "DAL": "mavericks", "DEN": "nuggets", "DET": "pistons", "GSW": "warriors", "HOU": "rockets", "IND": "pacers",
        "LAC": "clippers", "LAL": "lakers", "MEM": "grizzlies", "MIA": "heat", "MIL": "bucks", "MIN": "timberwolves",
        "NOP": "pelicans", "NYK": "knicks", "OKC": "thunder", "ORL": "magic", "PHI": "76ers", "PHX": "suns",
        "POR": "blazers", "SAC": "kings", "SAS": "spurs", "TOR": "raptors", "UTA": "jazz", "WAS": "wizards"}
CODE = {v: k for k, v in NICK.items()}
COLS = ["logged_at", "event", "tip", "min_in", "team", "opponent", "market", "book", "american", "decimal",
        "kalshi_fair", "edge", "quote_age_s", "kalshi_bid", "kalshi_ask", "other_books",
        "next_poll_at", "next_american", "next_age_s", "still_offered", "kalshi_fair_5m", "edge_5m",
        "result", "pl"]


def log(s):
    os.makedirs(TRACK, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {s}\n")


def http(url, want_headers=False):
    for i in range(4):
        try:
            req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "linesmith-paper"})
            with urllib.request.urlopen(req, timeout=30) as r:
                body = json.load(r)
                return (body, dict(r.headers)) if want_headers else body
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                time.sleep(5 * (i + 1)); continue
            log(f"HTTP {e.code} {url.split('?')[0]}"); break
        except Exception as e:
            log(re.sub(r"apiKey=[^&\s'\"]*", "apiKey=***", f"{type(e).__name__}: {e} {url.split('?')[0]}")); time.sleep(3)  # no key in logs
    else:  # busy or unreachable every time: say so, or a feed that is down leaves no trace (self-audit 2026-12-21)
        log(f"gave up after 4 tries {url.split('?')[0]}")
    return (None, {}) if want_headers else None


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def iso(u):
    return datetime.fromtimestamp(u, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def nick(name):
    return (str(name).split() or [""])[-1].lower()


AHEAD, AHEAD_SAID = 600, {}  # quote_age(): seconds ahead a price's time may be; (log, book) -> when it was last named


def quote_age(m, b, now, say=None):
    """Seconds since a book's price was read: the market's last_update, else the book's. None when there is none, it isn't
    a time, or it is more than AHEAD seconds from now: such a quote is never fresh enough for the rule. A time ahead of ours
    used to count as read this second (one that lost its zone lands 5 hours ahead on the server), so a dead price could be
    logged and alerted (self-audit 2026-12-29; the scanner's quote_time() does the same). The log (`say`: the caller's own)
    says so once an hour a book."""
    try:
        age = int(now - ts(m.get("last_update") or b.get("last_update")))
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None
    if age >= -AHEAD:
        return max(0, age)
    say, book = say or log, b.get("key")
    if now - AHEAD_SAID.get((say, book), -1e18) >= 3600:
        AHEAD_SAID[say, book] = now
        say(f"{book}'s live prices carry a time that cannot be right: none of them counts as fresh")
    return None


def american(v):
    """An American price as a number, or None when it isn't one (text, 0, under 100 either way, nan)."""
    try:
        v = float(v)
    except (TypeError, ValueError, OverflowError):
        return None
    return v if 100 <= abs(v) < 1e6 else None


def dec(am):
    am = float(am)
    return 1 + (am / 100 if am > 0 else 100 / -am)


def et_date(u):
    """US Eastern calendar date (Kalshi's event date) without zoneinfo: EDT 2nd Sun Mar - 1st Sun Nov."""
    d = datetime.fromtimestamp(u, timezone.utc)
    y = d.year
    m3 = datetime(y, 3, 8, tzinfo=timezone.utc); dst0 = m3 + timedelta(days=(6 - m3.weekday()) % 7, hours=7)
    n1 = datetime(y, 11, 1, tzinfo=timezone.utc); dst1 = n1 + timedelta(days=(6 - n1.weekday()) % 7, hours=6)
    return d - timedelta(hours=4 if dst0 <= d < dst1 else 5)


DAY_ENDS = 3  # Eastern hour the dashboard's day rolls over, as on the Stale lines tab: late games finish after midnight


def bet_day(u):
    """The dashboard's day for a time: its Eastern date, except that midnight to 3 AM still counts as the day before."""
    return (et_date(u) - timedelta(hours=DAY_ENDS)).date()  # wall-clock hours, so a DST night still rolls over at 3 AM


def day_of(r):
    """The dashboard day a bet counts on: the day its game started (bet_day of the tip), "" without a tip."""
    try:
        return bet_day(ts(r["tip"])).isoformat()
    except (KeyError, TypeError, ValueError, AttributeError):
        return ""


def today(rows, now=None):
    """Today's bets for the dashboard's Today box (Thomas, 2026-12-19): record, units and ROI on the settled ones,
    plus open and void counts. Today runs to 3 AM Eastern and a bet counts on the day its game started (day_of)."""
    day = bet_day(time.time() if now is None else now)
    t = [r for r in rows if day_of(r) == day.isoformat()]
    s = [r for r in t if r["result"] in ("won", "lost")]
    pl = sum(_f(r["pl"]) or 0 for r in s)
    return {"label": f"{day:%a %b} {day.day}", "day": day.isoformat(), "bets": len(t), "settled": len(s),
            "w": sum(r["result"] == "won" for r in s), "units": round(pl, 2),
            "roi": round(100 * pl / len(s), 1) if s else None,
            "open": sum(r["result"] == "" for r in t), "void": sum(r["result"] == "void" for r in t)}


def curve(rows):
    """P/L of every settled bet (won or lost), oldest first, for the page's Cumulative units chart. The page gets
    only the newest rows, so a chart summed from them leaves out the oldest bets and stops matching Units."""
    s = sorted((r for r in rows if r["result"] in ("won", "lost")), key=lambda r: r["logged_at"])
    return [round(_f(r["pl"]) or 0, 4) for r in s]


def next_check(r, max_age=MAX_AGE):
    """What the poll after a bet found at that book: "up" (same line, same price or better, in a quote max_age s old or
    newer), "worse" (a worse price), "old" (no worse, but the quote is too old to tell), "gone" (no quote) or "" (no
    poll yet). The American prices are compared as quoted: until 2026-12-21 the new price was compared with the decimal
    column, which is rounded to 4 places (-110 is 1.9091 there, 1.90909 unrounded), so about a quarter of all prices
    read as worse when they had not moved."""
    if r["next_poll_at"] == "":
        return ""
    if r["next_american"] == "":
        return "gone"
    if dec(r["next_american"]) < dec(r["american"]):
        return "worse"
    return "up" if r["next_age_s"] != "" and float(r["next_age_s"]) <= max_age else "old"


def fix_flags(rows):
    """Put right the still_offered flags the rounding above got wrong, from the logged prices. Returns how many."""
    n = 0
    for r in rows:
        ok = "1" if next_check(r) == "up" else "0"
        if r["next_poll_at"] != "" and r["still_offered"] != ok:
            r["still_offered"] = ok; n += 1
    return n


def event_ticker(away, home, tip):
    d = et_date(tip)
    return f"KXNBAGAME-{d:%y}{MON[d.month - 1]}{d:%d}{away}{home}"


def odds_key():
    k = os.environ.get("ODDS_API_KEY")
    if not k:
        p = os.path.expanduser("~/.config/nfl/odds_api_key")
        k = open(p).read().strip() if os.path.exists(p) else None
    return k


# ---------------------------------------------------------------- pure rule
def kalshi_fair(mk, team, other):
    """mk: {code: {"bid": float|None, "ask": float|None}}. Returns (fair, bid, ask) for team or None."""
    def mid(c):
        q = mk.get(c) or {}
        b, a = q.get("bid"), q.get("ask")
        if b is None or a is None or a <= 0 or b <= 0 or a - b > MAX_SPREAD + 1e-9 or a < b:
            return None
        return (a + b) / 2
    m1, m2 = mid(team), mid(other)
    vals = [v for v in (m1, None if m2 is None else 1 - m2) if v is not None]
    if not vals:
        return None
    q = mk.get(team) or {}
    return sum(vals) / len(vals), q.get("bid"), q.get("ask")


def pick(fair, quotes):
    """quotes: {book: (american, age_s)} for the favourite. Best qualifying quote as (book, american, decimal, edge)."""
    best = None
    for b in BOOKS:
        q = quotes.get(b)
        if not q or q[0] is None or q[1] is None or q[1] > MAX_AGE:
            continue
        d = dec(q[0]); e = fair * d - 1
        if e >= EDGE - 1e-12 and (best is None or d > best[2] + 1e-12):
            best = (b, q[0], d, e)
    return best


# ---------------------------------------------------------------- state / csv
def load_rows():
    if not os.path.exists(CSV):
        return []
    with open(CSV, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def save_rows(rows):
    os.makedirs(TRACK, exist_ok=True)
    tmp = CSV + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, COLS); w.writeheader(); w.writerows(rows)
    os.replace(tmp, CSV)


def load_state():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except Exception:
        return {"credits": None, "last_poll": 0, "polls": 0, "stopped": ""}


def save_state(s):
    os.makedirs(TRACK, exist_ok=True)
    tmp = STATE + ".tmp"
    json.dump(s, open(tmp, "w", encoding="utf-8")); os.replace(tmp, STATE)


# ---------------------------------------------------------------- Kalshi
LEFT_OUT = [-1e18]  # when the log last said a Kalshi market was left out


def listed(d):
    """The markets of a Kalshi answer that can be read: objects with a ticker. None when Kalshi didn't answer, or when not
    one market of the answer reads. One broken entry used to end the poll, and the alerts, for every game, as in the odds
    feed until the day before (self-audit 2026-12-25)."""
    if not isinstance(d, dict):
        return None
    S, all_ = A._stale(), d.get("markets") or []
    if not isinstance(all_, list):
        return None
    good = [m for m in S.dicts(all_) if m.get("ticker") and S.plain(m["ticker"])]
    if all_ and len(good) < len(all_) and time.time() - LEFT_OUT[0] >= 3600:  # asked every minute: one line an hour
        LEFT_OUT[0] = time.time()
        log(f"Kalshi: {len(all_) - len(good)} market(s) left out, not readable")
    return good if good or not all_ else None


def kalshi_markets(event):
    """{team code: quote} of one game, {} when Kalshi lists none, None when it didn't answer."""
    mk = listed(http(f"{KALSHI}/markets?event_ticker={event}&limit=10"))
    if mk is None:
        return None
    out = {}
    for m in mk:
        def f(k):
            try:
                v = float(m.get(k))
                return v if v > 0 else None
            except (TypeError, ValueError, OverflowError):
                return None
        code = m["ticker"].rsplit("-", 1)[-1]
        out[code] = {"ticker": m["ticker"], "bid": f("yes_bid_dollars"), "ask": f("yes_ask_dollars"),
                     "status": m.get("status"), "result": m.get("result") or ""}
    return out


def kalshi_result(ticker):
    d = http(f"{KALSHI}/markets/{ticker}")
    m = d.get("market") if isinstance(d, dict) else None
    if not isinstance(m, dict):
        return None
    return m.get("result") if m.get("result") in ("yes", "no") else None


# ---------------------------------------------------------------- one poll
def credits_left(hdr):
    """The key's credits left from an answer's headers, None when they don't say: "nan" is under no limit, so with it the
    credit guard would be off."""
    for k, v in (hdr or {}).items():
        if k.lower() == "x-requests-remaining":
            try:
                return float(v) if math.isfinite(float(v)) else None
            except (TypeError, ValueError):
                return None
    return None


def resumed(st, http, log):
    """A log its credit guard stopped: True, and it is on again, once the key has RESUME_CREDITS (Thomas, 2026-12-25:
    "Restart on their own"). One low answer used to stop it, and its alerts, for good. A stop of another kind stays."""
    if not str(st["stopped"]).startswith("credit guard") or not odds_key():
        return False
    left = credits_left(http(f"{EVENTS}?{urllib.parse.urlencode({'apiKey': odds_key()})}", want_headers=True)[1])
    if left is None or left < RESUME_CREDITS:
        return False
    st["stopped"], st["credits"] = "", left
    log(f"credits are back, {left:.0f} left: running again")
    return True


def poll(now=None):
    """One Odds API call + Kalshi quotes for live games. Returns seconds until the next poll."""
    st = load_state()
    if st.get("stopped") and not resumed(st, http, log):
        return SLOW
    k = odds_key()
    if not k:
        log("no ODDS_API_KEY"); return SLOW
    q = urllib.parse.urlencode({"apiKey": k, "regions": "us", "markets": "h2h", "oddsFormat": "american",
                                "bookmakers": ",".join(BOOKS), "includeLinks": "true"})
    d, hdr = http(f"{ODDS}?{q}", want_headers=True)
    now = now or time.time()
    st.setdefault("last_ok", st.get("last_poll") or 0)  # a state file from before last_ok: its last poll came through
    st["polls"] = st.get("polls", 0) + 1; st["last_poll"] = now
    left = credits_left(hdr)
    if left is not None:
        st["credits"] = left
    if st.get("credits") is not None and st["credits"] < MIN_CREDITS:
        st["stopped"] = f"credit guard: {st['credits']:.0f} left"; log(st["stopped"])
    save_state(st)  # before anything below can fail (self-audit 2026-12-24)
    S = A._stale()
    d = S.usable(d, "basketball_nba/odds")  # without the games that won't read: one used to end every poll, for every game
    if d is None:
        return FAST
    rows = load_rows()
    have = {(r["event"], r["team"]) for r in rows}
    changed, any_live, next_tip, missed = False, False, None, False
    for e in d:
        tip = ts(e["commence_time"])
        if now < tip + LIVE_AFTER:
            next_tip = tip if next_tip is None else min(next_tip, tip)
            continue
        if now > tip + 5 * 3600:
            continue
        home, away = CODE.get(nick(e["home_team"])), CODE.get(nick(e["away_team"]))
        if not home or not away:
            continue
        ev = event_ticker(away, home, tip)
        mk = kalshi_markets(ev)
        missed = missed or mk is None
        if not mk or all(m["status"] not in ("active", "open") for m in mk.values()):
            continue
        any_live = True
        names = {nick(e["home_team"]): home, nick(e["away_team"]): away}
        quotes, links, new = {home: {}, away: {}}, {}, []
        for b in S.dicts(e.get("bookmakers")):
            if b.get("key") not in BOOKS:
                continue
            for m in S.dicts(b.get("markets")):
                if m.get("key") != "h2h":
                    continue
                age = quote_age(m, b, now)
                for o in S.dicts(m.get("outcomes")):
                    c, px = names.get(nick(o.get("name", ""))), american(o.get("price"))
                    if c and px is not None:
                        quotes[c][b["key"]] = (px, age)
                        links[(b["key"], c)] = o.get("link") or m.get("link") or b.get("link") or ""
        fair = {c: kalshi_fair(mk, c, away if c == home else home) for c in (home, away)}
        with open(POLLS, "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": int(now), "ev": ev, "tip": int(tip),
                                "k": {c: (None if fair[c] is None else round(fair[c][0], 4)) for c in fair},
                                "q": quotes}, separators=(",", ":")) + "\n")
        # follow-ups for bets already logged in this game
        for r in rows:
            if r["event"] != ev:
                continue
            t0 = ts(r["logged_at"])
            if r["next_poll_at"] == "" and now >= t0 + 45:
                nq = quotes.get(r["team"], {}).get(r["book"])
                r["next_poll_at"] = iso(now)
                r["next_american"] = "" if not nq else int(nq[0])
                r["next_age_s"] = "" if not nq or nq[1] is None else nq[1]
                r["still_offered"] = "1" if next_check(r) == "up" else "0"
                changed = True
            if r["kalshi_fair_5m"] == "" and now >= t0 + 300 and fair.get(r["team"]):
                f5 = fair[r["team"]][0]
                r["kalshi_fair_5m"] = round(f5, 4); r["edge_5m"] = round(f5 * float(r["decimal"]) - 1, 4)
                changed = True
        # the rule
        for c in (home, away):
            if fair[c] is None or (ev, c) in have:
                continue
            fv, bid, ask = fair[c]
            if not (FAV_LO <= fv <= FAV_HI):
                continue
            best = pick(fv, quotes[c])
            if not best:
                continue
            book, am, dd, edge = best
            others = ";".join(f"{b}:{int(quotes[c][b][0]) if b in quotes[c] else ''}@{quotes[c][b][1] if b in quotes[c] else ''}s"
                              for b in BOOKS if b != book)
            rows.append({"logged_at": iso(now), "event": ev, "tip": iso(tip), "min_in": round((now - tip) / 60),
                         "team": c, "opponent": away if c == home else home, "market": mk[c]["ticker"] if c in mk else f"{ev}-{c}",
                         "book": book, "american": int(am), "decimal": round(dd, 4), "kalshi_fair": round(fv, 4),
                         "edge": round(edge, 4), "quote_age_s": quotes[c][book][1], "kalshi_bid": bid, "kalshi_ask": ask,
                         "other_books": others, "next_poll_at": "", "next_american": "", "next_age_s": "",
                         "still_offered": "", "kalshi_fair_5m": "", "edge_5m": "", "result": "", "pl": ""})
            have.add((ev, c)); changed = True
            new.append(dict(rows[-1], pick=f"{c} ML", matchup=f"{away} @ {home}", market_name=MARKET, bar=EDGE,
                            link=links.get((book, c), "")))
            log(f"BET {ev} {c} {book} {int(am)} fair {fv:.3f} edge {edge:+.1%}")
        if new:   # saved first, so a play is never sent twice
            save_rows(rows)
            up = A.still_up(rows)
            A.alert(TRACKER, [dict(p, up_pct=up) for p in new], log)
    # settle
    for r in rows:
        if r["result"] == "" and r["market"] and now > ts(r["tip"]) + 2 * 3600:
            res = kalshi_result(r["market"])
            if res:
                won = res == "yes"
                r["result"] = "won" if won else "lost"
                r["pl"] = round(float(r["decimal"]) - 1 if won else -1.0, 4)
                changed = True
    if changed:
        save_rows(rows)
    if not missed:
        st["last_ok"] = now  # a whole poll came through: the page and deploy/health.py go by it (self-audit 2026-12-24)
    save_state(st)
    if any_live:
        return FAST
    if next_tip is not None:
        return max(FAST, min(SLOW, next_tip + LIVE_AFTER - now))
    return SLOW


def loop():
    while True:
        try:
            wait = poll()
        except Exception:
            log("poll error: " + traceback.format_exc().strip().splitlines()[-1]); wait = FAST
        time.sleep(wait)


def start():
    os.makedirs(TRACK, exist_ok=True)
    log("start")
    rows = load_rows(); n = fix_flags(rows)
    if n:
        save_rows(rows); log(f"still_offered put right on {n} bets (rounded price)")
    threading.Thread(target=loop, daemon=True, name="nba_live_fav").start()


# ---------------------------------------------------------------- dashboard
def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def view():
    rows = load_rows(); st = load_state()
    s = [r for r in rows if r["result"] in ("won", "lost")]
    pl = sum(_f(r["pl"]) for r in s)
    e5 = [_f(r["edge_5m"]) for r in rows if _f(r["edge_5m"]) is not None]
    so = [r for r in rows if r["still_offered"] in ("0", "1")]
    by = {b: sum(1 for r in rows if r["book"] == b) for b in BOOKS}
    return {"running": False, "stopped": "Stopped", "off": OFF, "polls": st.get("polls", 0),
            "bets": len(rows), "open": len(rows) - len(s), "settled": len(s),
            "w": sum(r["result"] == "won" for r in s), "units": round(pl, 2),
            "roi": round(100 * pl / len(s), 1) if s else None,
            "avg_edge": round(100 * sum(_f(r["edge"]) for r in rows) / len(rows), 1) if rows else None,
            "avg_edge_5m": round(100 * sum(e5) / len(e5), 1) if e5 else None,
            "still_offered_pct": round(100 * sum(r["still_offered"] == "1" for r in so) / len(so)) if so else None,
            "by_book": by, "checkpoint": "2027-01-01", "today": today(rows), "curve": curve(rows),
            "rows": [dict(r, day=day_of(r)) for r in rows[::-1][:200]]}


if __name__ == "__main__":
    if "--poll" in sys.argv:
        print("next poll in", poll()); print(json.dumps(view())[:3000])
    else:
        start()
        while True:
            time.sleep(3600)
