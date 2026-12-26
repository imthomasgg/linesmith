"""NBA late-scratch prop alerts (Thomas, 2026-12-16). Paper only: it alerts and logs, it never bets.

Idea: when a regular starter is ruled out close to tip-off, his minutes, shots and assists go to teammates. Books take a
few minutes to move those teammates' prop lines; until they do, the overs are too low. Speed is the whole game.

1. Watch for news (every TICK seconds while an NBA game tips within WATCH_HOURS; every IDLE seconds otherwise, to keep
   the baseline current):
   - ESPN's injury feed (JSON, updated within minutes of news breaking): a player whose status turns "Out".
   - The NBA's official injury report (PDF every 15 minutes, Injury-Report_YYYY-MM-DD_HH_MMAM.pdf): a player turning
     "Out" on a team that was already listed earlier that day (a team's first submission is the baseline).
   The first look at each source after a start is the baseline, so injuries already known never fire; nor does ESPN
   turning him Out when the official report already had him Out for that game.
   A player who was already Doubtful (in either source; the report's status for that game counts for ESPN's news too)
   is logged but never alerted (SKIP_BEFORE): the market has priced him out.
2. Is he a starter? From ESPN box scores of his team's games this season: he started 5+ of the team's last 10 games,
   or averaged 26+ minutes in 3+ of them, and he played in at least one of the last 3. Anyone else is ignored.
3. Who benefits? For each rotation teammate and each market (points, rebounds, assists, 3s): his average in games
   without the starter minus games with him (this season and last, same team), shrunk toward a prior (the starter's
   average share-weighted by minutes, same position counted 1.5x) by n_without / (n_without + SHRINK).
   Projection = his last 20 games with the starter + that bump.
4. Check the lines: the event's props are fetched at once and every FOLLOW_EVERY seconds for FOLLOW_MIN minutes. An
   over at FanDuel, DraftKings, Fanatics or Caesars (stale_lines.TARGETS) is flagged when the bump is at least
   MIN_BUMP, the projection clears the line by MIN_EDGE, the price is MIN_PRICE or better, and the line has moved
   less than half the bump since the last snapshot before the news (the stale scanner's 5-minute props poll, or this
   module's own if that one is off).
5. Alert: one amber Discord card per play (teammate x market), at the book with the lowest line.
6. Log and grade: stale-lines/tracking/scratch_alerts.csv, its own category. Close = the same book's over line and
   price at the last snapshot before tip (FanDuel's if that book pulled it). Line CLV = close line - our line (an over
   gains when the line goes up). CLV % = fair chance of our over at the close x our price - 1. The fair chance is
   FanDuel's devigged close at our exact line when FanDuel still has it; otherwise FanDuel's devigged close at its own
   line, moved to ours with a negative binomial fitted to that line (variance/mean per stat in NB_DISP), marked
   "shifted"; otherwise the alert book's own close the same way. FanDuel's close line and fair chance are kept too, so
   CLV can be recomputed later. Graded from ESPN's box score like the stale-line props (didn't play = void).

Runs as one thread (start()) in the alert scanner's service (scanner.py), beside the stale scanner whose props polls it
reads from memory; view() feeds /api/scratch from the dashboard's process (status through STATUS). Odds API cost: 4 credits per fetch of
one game's props, about 60 per scratch followed; the injury and box score feeds are free.
"""
import csv, io, json, os, re, statistics, sys, threading, time, traceback, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import stale_lines as S

TRACK = os.path.join(HERE, "tracking")
CSV = os.path.join(TRACK, "scratch_alerts.csv")
STATE = os.path.join(TRACK, "scratch_state.json")
BOXDIR = os.path.join(TRACK, "scratch_box")
LOG = os.path.join(TRACK, "late_scratch.log")
DAILY_STATE = os.path.join(TRACK, "scratch_daily_state.json")
STATUS = os.path.join(TRACK, "late_scratch_status.json")  # ST, written by the loop for the dashboard (another process)
WEBHOOK_FILE = os.path.expanduser("~/.config/linesmith/scratch_webhook")  # optional own channel; else the stale one

TICK, IDLE = 45, 600              # seconds between injury checks: games soon / no game within WATCH_HOURS
WATCH_HOURS = 3.0                 # "late" = ruled out within this long before tip
FOLLOW_MIN, FOLLOW_EVERY = 15, 60  # after a scratch: fetch that game's props every minute for 15 minutes
BASE_EVERY = 300                  # own pre-news props snapshot if the stale scanner hasn't taken one this recently
PRE_MAX_AGE = 1800                # a pre-news snapshot older than this is no baseline
SCORE_EVERY = 600                 # ESPN scoreboard refresh
GRADE_EVERY = 1800
MARKETS = {"player_points": "PTS", "player_rebounds": "REB", "player_assists": "AST", "player_threes": "3PT"}
MIN_BUMP = {"PTS": 1.5, "REB": 0.8, "AST": 0.8, "3PT": 0.3}
MIN_EDGE = {"PTS": 1.5, "REB": 1.0, "AST": 0.8, "3PT": 0.4}
MIN_PRICE = -160
# No alerts when he was already Doubtful before being ruled out (Thomas, 2026-12-17): in the backtest those lost
# 4.3% to the close on 218 plays, the vig; the news was priced in. Still logged as a scratch seen.
SKIP_BEFORE = {"doubtful"}
SHRINK, PRIOR_SHARE = 6, 0.7      # with/without shrinkage; share of the starter's production the rotation absorbs
BOOKS = list(dict.fromkeys(S.TARGETS + [S.PROP_SHARP] + S.PROP_CONFIRM))
REPORT = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_{d}_{h:02d}_{m:02d}{ap}.pdf"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
COLS = ["id", "trigger_id", "event_id", "game", "commence", "team", "out_player", "source", "news_at", "market",
        "player", "pick", "point", "book", "price", "pre_point", "pre_at", "moved", "baseline", "bump", "projection",
        "edge", "n_without", "first_seen", "link", "close_point", "close_book", "close_at", "line_clv", "close_fair",
        "clv", "result", "actual", "profit", "graded_at",
        "close_price", "clv_how", "fd_close_point", "fd_close_fair", "before"]  # added 2026-12-17; older rows blank
# Variance / mean of a rotation player's game stat (hoopR box scores, 2024-25 and 2025-26, 20+ minutes, median over
# player-seasons): points are overdispersed, the count stats nearly Poisson. Used to move a fair chance between lines.
NB_DISP = {"PTS": 2.7, "REB": 1.2, "AST": 1.15, "3PT": 1.1}
ST = {"last_check": None, "espn": None, "nba_report": None, "error": None, "watching": [], "prewarm": None}
LOOP_HERE = False  # True in the process that runs loop() (the scanner service); elsewhere status() reads STATUS
HIST = {}      # odds event id -> [(t, {(book, pkey, market): (point, price, link)})], newest last
QUOTES_KEEP = 3600  # seconds before the start in which every snapshot keeps its full quotes (add_snap)
EVENTS = {}    # odds event id -> {"home", "away", "commence"}
_lock = threading.Lock()


def log(s):
    try:
        os.makedirs(TRACK, exist_ok=True)
        with open(LOG, "a", encoding="utf-8", errors="backslashreplace") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {s}\n")
    except OSError:  # a full disk costs the line, not the alert being sent (self-audit 2026-12-23)
        pass


ALIAS_K = {a.replace(" ", ""): b.replace(" ", "") for a, b in S.PLAYER_ALIAS.items()}


def pkey(name):
    """Letters-only player key from 'First Last' or 'Last, First' (the NBA report's style), under ESPN's spelling when
    the odds feed's differs (S.PLAYER_ALIAS: without it "Herb Jones" never got an alert, ESPN has Herbert Jones)."""
    import unicodedata
    if "," in name:
        last, first = name.split(",", 1)
        name = first + " " + last
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    name = re.sub(r"\b(Jr|Sr|II|III|IV)\b\.?", "", name)
    k = re.sub(r"[^a-z]", "", name.lower())
    return ALIAS_K.get(k, k)


def nick(team):
    return S.nick(team.replace("Trail Blazers", "Blazers"))


def season_of(t):
    d = S.et(t)
    return d.year + 1 if d.month >= 8 else d.year  # ESPN labels a season by the year it ends


# ---------------------------------------------------------------- state
def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = {}
    for k, v in (("espn", {}), ("report", {}), ("report_teams", {}), ("report_urls", []), ("triggers", []),
                 ("init", {})):
        s.setdefault(k, v)
    return s


def save_state(s):
    os.makedirs(TRACK, exist_ok=True)
    s["report_urls"] = s["report_urls"][-200:]
    s["triggers"] = s["triggers"][-300:]
    with open(STATE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(s, f)
    os.replace(STATE + ".tmp", STATE)


def save_status():
    """Write ST for the dashboard: the loop runs in the scanner's process (scanner.py), the page in the dashboard's."""
    os.makedirs(TRACK, exist_ok=True)
    with open(STATUS + ".tmp", "w", encoding="utf-8") as f:
        json.dump(ST, f)
    os.replace(STATUS + ".tmp", STATUS)


def status():
    """The loop's status: this process's ST when the loop runs here, else the copy it last wrote."""
    if LOOP_HERE:
        return ST
    try:
        with open(STATUS, encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = {}
    return {**ST, **st} if isinstance(st, dict) else dict(ST)


def load_rows():
    if not os.path.exists(CSV):
        return {}
    with open(CSV, newline="", encoding="utf-8") as f:
        return {r["id"]: r for r in csv.DictReader(f)}


def save_rows(rows):
    os.makedirs(TRACK, exist_ok=True)
    with open(CSV + ".tmp", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        for r in sorted(rows.values(), key=lambda r: r["first_seen"]):
            w.writerow({c: r.get(c, "") for c in COLS})
    os.replace(CSV + ".tmp", CSV)


# ---------------------------------------------------------------- schedule (ESPN scoreboard)
UNREAD = {}    # ESPN game id -> since when its entry won't read (scoreboard)
LEFT = []      # those left out for it in the last answer
BAD_MAX = 1800  # how long such a game may hold up the check for the others
BROKEN = (KeyError, IndexError, TypeError, ValueError, AttributeError, OverflowError)  # what an odd entry raises


def scoreboard(now, before=()):
    """Today's and tomorrow's (Eastern) games: [{espn_id, home, away, home_id, away_id, commence, state}]. One that won't
    read is taken from `before`, the last answer. Without a copy there the check fails and asks again at the next tick, so
    no news is passed over for one bad answer; after BAD_MAX the game is left out, and the page says so: it used to stop
    the check for every game for as long as it was listed (self-audit 2026-12-26). When not one game reads it always fails."""
    out, listed, read, bad, wait = [], 0, 0, set(), None
    LEFT.clear()
    for dd in (0, 1):
        day = (S.et(now) + timedelta(days=dd)).strftime("%Y%m%d")
        sb = S.espn(f"/scoreboard?dates={day}")
        for e in (sb or {}).get("events") or []:
            listed += 1
            try:
                c = {x["homeAway"]: x for x in e["competitions"][0]["competitors"]}
                if "home" not in c or "away" not in c:
                    read += 1
                    continue
                g = {"espn_id": e["id"], "home": c["home"]["team"]["displayName"], "away": c["away"]["team"]["displayName"],
                     "home_id": str(c["home"]["team"]["id"]), "away_id": str(c["away"]["team"]["id"]),
                     "commence": e.get("date"), "state": e.get("status", {}).get("type", {}).get("state", "")}
                S.ts(g["commence"])
                if not (S.plain(g["home"]) and S.plain(g["away"]) and g["home"].strip() and g["away"].strip()):
                    raise ValueError("team names")
            except BROKEN as err:
                eid = str(e.get("id") if isinstance(e, dict) else None)[:20]
                bad.add(eid)
                if eid not in UNREAD:
                    UNREAD[eid] = now
                    log(f"ESPN game {eid} not readable: {type(err).__name__}: {str(err)[:100]}")
                copy = next((x for x in before if str(x["espn_id"]) == eid), None)
                if copy:
                    out.append(copy)
                elif now - UNREAD[eid] < BAD_MAX:
                    wait = err
                else:
                    LEFT.append(eid)
                continue
            read += 1
            out.append(g)
    for eid in set(UNREAD) - bad:
        del UNREAD[eid]
    if wait:
        raise wait
    if listed and not read:
        raise ValueError(f"none of ESPN's {listed} games reads")
    return out


# ---------------------------------------------------------------- box score history (ESPN, cached on disk)
def _num(x):
    try:
        return float(str(x).split("-")[0])
    except ValueError:
        return None


def parse_box(summary):
    """ESPN summary -> {team_id: [{k, n, pos, st, dnp, MIN, PTS, REB, AST, 3PT}]}."""
    out = {}
    for team in (summary or {}).get("boxscore", {}).get("players", []):
        tid = str(team.get("team", {}).get("id", ""))
        rows = out.setdefault(tid, [])
        for st in team.get("statistics", [])[:1]:
            lab = [str(x).upper() for x in (st.get("labels") or st.get("names") or [])]
            for a in st.get("athletes", []):
                ath = a.get("athlete", {})
                r = {"k": pkey(ath.get("displayName", "")), "n": ath.get("displayName", ""),
                     "pos": (ath.get("position") or {}).get("abbreviation", ""), "st": bool(a.get("starter")),
                     "dnp": bool(a.get("didNotPlay")) or not a.get("stats")}
                for k, x in zip(lab, a.get("stats") or []):
                    if k in ("MIN", "PTS", "REB", "AST", "3PT"):
                        r[k] = _num(x)
                if not r.get("MIN"):
                    r["dnp"] = True
                rows.append(r)
    return out


def game_box(eid):
    """Compact box score of one finished ESPN game, from the disk cache or ESPN."""
    p = os.path.join(BOXDIR, f"{eid}.json")
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        pass
    s = S.espn(f"/summary?event={eid}")
    time.sleep(0.1)  # gentle on ESPN; only when it was asked
    if not s:
        return None
    b = parse_box(s)
    if not b:
        return None
    os.makedirs(BOXDIR, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(b, f)
    return b


def team_games(tid, now, seasons=None):
    """[{id, date, season, rows}] of a team's finished regular-season games, oldest first (current and last season)."""
    cur = season_of(now)
    out = []
    for yr in seasons or (cur - 1, cur):
        sch = S.espn(f"/teams/{tid}/schedule?season={yr}&seasontype=2")
        for e in (sch or {}).get("events", []):
            comp = (e.get("competitions") or [{}])[0]
            done = comp.get("status", {}).get("type", {}).get("completed")
            if not done or not e.get("date") or S.ts(e["date"]) > now:
                continue
            b = game_box(e["id"])
            if b and str(tid) in b:
                out.append({"id": e["id"], "date": e["date"], "season": yr, "rows": b[str(tid)]})
    return sorted(out, key=lambda g: g["date"])


def played(g, k):
    r = next((x for x in g["rows"] if x["k"] == k), None)
    return r if r and not r["dnp"] and (r.get("MIN") or 0) > 0 else None


def is_starter(games, k, season):
    """Regular starter on this team right now? (see the module notes). Returns (bool, why)."""
    cur = [g for g in games if g["season"] == season]
    last10, last3 = cur[-10:], cur[-3:]
    if not last10:
        return False, "no games this season"
    if not any(played(g, k) for g in last3):
        return False, "hasn't played in the team's last 3 games"
    p = [played(g, k) for g in last10]
    p = [x for x in p if x]
    starts = sum(x["st"] for x in p)
    mins = sum(x["MIN"] for x in p) / len(p) if p else 0
    if starts >= 5 or (len(p) >= 3 and mins >= 26):
        return True, f"started {starts} of the last {len(last10)}, {mins:.0f} min"
    return False, f"started {starts} of the last {len(last10)}, {mins:.0f} min"


def pos_group(p):
    return (p or "?")[0]


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def beneficiaries(games, out_k, season):
    """Teammates' projected bumps with the starter out. [{player, k, pos, n_with, n_without, min_with, min_without,
    stats: {stat: {base, bump, proj, with, without}}}], biggest points bump first."""
    seasons = {g["season"] for g in games if played(g, out_k)}
    pool = [g for g in games if g["season"] in seasons]
    cur = [g for g in games if g["season"] == season][-10:]
    out_rows = [played(g, out_k) for g in pool]
    out_rows = [r for r in out_rows if r][-20:]
    out_pos = pos_group(out_rows[-1]["pos"]) if out_rows else "?"
    cands = {}
    for g in cur:
        for r in g["rows"]:
            if r["k"] != out_k and played(g, r["k"]):
                cands.setdefault(r["k"], []).append(r)
    team = []
    for k, rs in cands.items():
        if len(rs) < 3 or mean([r["MIN"] for r in rs]) < 12:
            continue
        w = [(played(g, k), bool(played(g, out_k))) for g in pool]
        w = [(r, o) for r, o in w if r]
        team.append({"k": k, "n": rs[-1]["n"], "pos": rs[-1]["pos"], "with": [r for r, o in w if o],
                     "without": [r for r, o in w if not o]})
    if not team:
        return []
    wt = {t["k"]: (mean([r["MIN"] for r in t["with"][-20:]]) or 0) * (1.5 if pos_group(t["pos"]) == out_pos else 1)
          for t in team}
    tot = sum(wt.values()) or 1
    res = []
    for t in team:
        base_rows = t["with"][-20:] or t["without"][-20:]
        nw = len(t["without"])
        s = nw / (nw + SHRINK)
        stats = {}
        for st in MARKETS.values():
            base = mean([r.get(st) for r in base_rows])
            wi, wo = mean([r.get(st) for r in t["with"]]), mean([r.get(st) for r in t["without"]])
            prior = PRIOR_SHARE * (mean([r.get(st) for r in out_rows]) or 0) * wt[t["k"]] / tot
            raw = (wo - wi) if (wi is not None and wo is not None) else prior
            bump = s * raw + (1 - s) * prior
            if base is None:
                continue
            stats[st] = {"base": round(base, 2), "bump": round(bump, 2), "proj": round(base + bump, 2),
                         "with": None if wi is None else round(wi, 2), "without": None if wo is None else round(wo, 2)}
        res.append({"player": t["n"], "k": t["k"], "pos": t["pos"], "n_with": len(t["with"]), "n_without": nw,
                    "min_with": round(mean([r["MIN"] for r in t["with"]]) or 0, 1),
                    "min_without": None if not nw else round(mean([r["MIN"] for r in t["without"]]), 1),
                    "stats": stats})
    return sorted(res, key=lambda x: -x["stats"].get("PTS", {}).get("bump", 0))


# ---------------------------------------------------------------- injury feeds
def espn_injuries():
    """{(team nick, player key): (status, name, team name)} from ESPN's injury feed, or None if it failed or a part of it
    won't read. All or nothing: a player missing from one answer would look newly ruled out in the next. A part that
    won't read used to end the whole check, the NBA's own report included (self-audit 2026-12-25)."""
    d = S.espn("/injuries")
    if d is None:
        return None
    out = {}
    try:
        for grp in d.get("injuries", []):
            for inj in grp.get("injuries", []):
                ath = inj.get("athlete") or {}
                team = (ath.get("team") or {}).get("displayName") or grp.get("displayName") or ""
                st = inj.get("status") or (inj.get("type") or {}).get("description") or ""
                if team and ath.get("displayName"):
                    out[(nick(team), pkey(ath["displayName"]))] = (st.strip().title(), ath["displayName"], team)
    except (AttributeError, TypeError, IndexError):
        return None
    return out


def report_urls(now):
    """The latest two quarter-hour report slots (Eastern) at or before now, newest first."""
    d = S.et(now)
    base = d.replace(minute=d.minute - d.minute % 15, second=0, microsecond=0)
    out = []
    for i in range(2):
        t = base - timedelta(minutes=15 * i)
        h12 = t.hour % 12 or 12
        out.append(REPORT.format(d=t.strftime("%Y-%m-%d"), h=h12, m=t.minute, ap="AM" if t.hour < 12 else "PM"))
    return out


def fetch_pdf_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read()
    except urllib.error.HTTPError as e:
        return None if e.code in (403, 404) else False
    except Exception:
        return False
    if body[:4] != b"%PDF":
        return None
    import pdfplumber
    with pdfplumber.open(io.BytesIO(body)) as pdf:
        return [pg.extract_text() or "" for pg in pdf.pages]


def parse_report(pages):
    """Rows {game_date, team, k, name, status} from an official report's text (nbaprops.injury's parser)."""
    np_dir = os.path.join(os.path.dirname(HERE), "nba-props")
    if np_dir not in sys.path:
        sys.path.insert(0, np_dir)
    from nbaprops import injury
    return [{"game_date": str(r["game_date"]), "team": r["team"] or "", "k": pkey(r["name"]), "name": r["name"],
             "status": r["status"]} for r in injury.parse_report({"pages": pages}) if r.get("team")]


def check_news(state, now, games):
    """Poll both feeds; return new 'Out' transitions [{team, k, name, source, status_before}] (any team)."""
    news = []
    inj = espn_injuries()
    if inj is None:
        ST["espn"] = {"ok": False, "at": S.iso(now)}
    else:
        ST["espn"] = {"ok": True, "at": S.iso(now), "listed": len(inj)}
        prev = state["espn"]
        if state["init"].get("espn"):
            for (tn, k), (st, name, team) in inj.items():
                was = prev.get(f"{tn}|{k}", [""])[0]
                if st == "Out" and was != "Out":
                    news.append({"team": team, "k": k, "name": name, "source": "ESPN injury feed", "before": was or "not listed",
                                 "report": {kk[:10]: v for kk, v in state["report"].items() if kk[11:] == f"{tn}|{k}"}})
        state["espn"] = {f"{tn}|{k}": [st, name, team] for (tn, k), (st, name, team) in inj.items()}
        state["init"]["espn"] = True
    try:
        _report_news(state, now, news)
    except Exception as e:   # a report that won't read must not cost the ESPN news above, which is already marked seen
        ST["nba_report"] = {"ok": False, "at": S.iso(now), "error": f"{type(e).__name__}: {e}"[:200]}
        log("nba report failed: " + traceback.format_exc().replace("\n", " | "))
    # the names go on a Discord card (S.plain). Left out here, not in the feeds: a player missing from one answer would
    # look newly ruled out in the next
    good = [n for n in news if S.plain(n["name"]) and S.plain(n["team"])]
    if len(good) < len(news):
        log(f"{len(news) - len(good)} scratch(es) left out, a name that can't go on a card")
    return good


def _report_news(state, now, news):
    """The NBA's injury report PDF: new 'Out' entries go onto `news` (self-audit 2026-12-21: its own function, so a
    report that fails to parse can't take the ESPN feed's news down with it)."""
    for url in report_urls(now):
        if url in state["report_urls"]:
            break  # newest report already read
        pages = fetch_pdf_text(url)
        if pages is None:
            continue  # not published yet: try the slot before
        if pages is False:
            ST["nba_report"] = {"ok": False, "at": S.iso(now), "url": url}
            break
        state["report_urls"].append(url)
        rows = parse_report(pages)
        ST["nba_report"] = {"ok": True, "at": S.iso(now), "url": url, "listed": len(rows)}
        seen_teams = state["report_teams"]
        for r in rows:
            day_team = f"{r['game_date']}|{nick(r['team'])}"
            kk = f"{day_team}|{r['k']}"
            was = state["report"].get(kk)
            if r["status"] == "Out" and was != "Out" and day_team in seen_teams:
                news.append({"team": r["team"], "k": r["k"], "name": r["name"], "source": "NBA injury report",
                             "before": was or "not listed"})
            state["report"][kk] = r["status"]
        for r in rows:
            seen_teams[f"{r['game_date']}|{nick(r['team'])}"] = 1
        cutoff = (S.et(now) - timedelta(days=2)).strftime("%Y-%m-%d")
        state["report"] = {k: v for k, v in state["report"].items() if k[:10] >= cutoff}
        state["report_teams"] = {k: v for k, v in seen_teams.items() if k[:10] >= cutoff}
        break


# ---------------------------------------------------------------- lines
def lines_of(q):
    """{(book, player key, market): (point, price, link)} of every over in one event's quotes (stale_lines.quotes)."""
    out = {}
    for book, d in q.items():
        if book.startswith("_"):
            continue
        for key, (price, up) in d.items():
            mkt, player, name, pt = key
            if name == "Over" and mkt in MARKETS and pt is not None:
                link = "" if book not in S.TARGETS else (S.good_link(q["_links"].get((book, key)))
                                                         or S.good_link(q["_pages"].get(book)))
                out[(book, pkey(player), mkt)] = (pt, price, link)
    return out


def add_snap(eid, t, q, meta=None):
    with _lock:
        h = HIST.setdefault(eid, [])
        if h and h[-1][0] >= t:
            return
        h.append((t, lines_of(q), q))
        del h[:-40]
        if meta:
            EVENTS[eid] = meta
        # Only the newest snapshot before tip has its full quotes read (update_close); the older ones need only their
        # lines (pre_lines). A full quote set is about 0.7 MB, so keeping all 40 held about 27 MB a game in memory.
        # A snapshot's quotes go once a newer one exists that is itself more than QUOTES_KEEP before this feed's start:
        # the alert row's start (ESPN's) can differ from it, and a tick can miss a snapshot, so the last hour keeps all.
        c = EVENTS.get(eid, {}).get("commence")
        if c:
            cut = S.ts(c) - QUOTES_KEEP
            for i in range(len(h) - 1):
                if h[i][2] is not None and h[i + 1][0] < cut:
                    h[i] = (h[i][0], h[i][1], None)


def pull_stale_snaps():
    """Copy the stale scanner's latest NBA props polls into HIST."""
    for eid, (t, meta, q) in list(getattr(S, "PROP_SNAP", {}).items()):
        add_snap(eid, t, q, meta)


def fetch_event(eid, now):
    ev = S.get(f"basketball_nba/events/{eid}/odds", bookmakers=",".join(BOOKS), markets=",".join(MARKETS),
               oddsFormat="american", includeLinks="true")
    if not ev:
        return None
    q = S.quotes(ev, "prop")
    add_snap(eid, now, q, {"home": ev["home_team"], "away": ev["away_team"], "commence": ev["commence_time"]})
    return q


def find_event(game, now):
    """Odds API event id for an ESPN game (by team nicknames and start within 3 hours)."""
    def match(m):
        return (nick(m["home"]) == nick(game["home"]) and nick(m["away"]) == nick(game["away"])
                and abs(S.ts(m["commence"]) - S.ts(game["commence"])) < 3 * 3600)
    for eid, m in EVENTS.items():
        if match(m):
            return eid
    for e in S.get("basketball_nba/events") or []:
        m = {"home": e["home_team"], "away": e["away_team"], "commence": e["commence_time"]}
        EVENTS.setdefault(e["id"], m)
        if match(m):
            return e["id"]
    return None


def pre_lines(eid, t):
    """Latest snapshot taken at or before t (and no older than PRE_MAX_AGE): (time, lines) or (None, {})."""
    for st, ln, _ in reversed(HIST.get(eid, [])):
        if st <= t:
            return (st, ln) if t - st <= PRE_MAX_AGE else (None, {})
    return None, {}


def evaluate(trig, lines, pre_t, pre):
    """Flags for one scratch from the current lines: the best book per teammate and market."""
    flags = []
    for tm in trig["teammates"]:
        for mkt, st in MARKETS.items():
            s = tm["stats"].get(st)
            if not s or s["bump"] < MIN_BUMP[st]:
                continue
            pre_any = [v[0] for (b, k, m), v in pre.items() if k == tm["k"] and m == mkt]
            pre_med = statistics.median(pre_any) if pre_any else None
            best = None
            for book in S.TARGETS:
                cur = lines.get((book, tm["k"], mkt))
                if not cur:
                    continue
                pt, price, link = cur
                p0 = pre.get((book, tm["k"], mkt), (pre_med,))[0]
                if p0 is None:
                    continue  # no line before the news: can't tell whether it moved
                moved = pt - p0
                edge = s["proj"] - pt
                if price < MIN_PRICE or edge < MIN_EDGE[st] or moved >= 0.5 * s["bump"]:
                    continue
                f = {"player": tm["player"], "k": tm["k"], "market": mkt, "point": pt, "price": price, "book": book,
                     "link": link, "pre_point": p0, "moved": round(moved, 1), "edge": round(edge, 2),
                     "baseline": s["base"], "bump": s["bump"], "projection": s["proj"], "n_without": tm["n_without"]}
                if best is None or (pt, -price) < (best["point"], -best["price"]):
                    best = f
            if best:
                flags.append(best)
    return flags


# ---------------------------------------------------------------- triggers
def process_news(state, rows, news, games, now, team_cache):
    """Turn new 'Out' news into triggers for games tipping within WATCH_HOURS."""
    out = []
    for n in news:
        g = next((g for g in games if g["state"] == "pre" and nick(n["team"]) in (nick(g["home"]), nick(g["away"]))
                  and 0 < S.ts(g["commence"]) - now <= WATCH_HOURS * 3600), None)
        if not g:
            continue
        rep = n.get("report", {}).get(S.et(S.ts(g["commence"])).strftime("%Y-%m-%d"), "")  # official report, before ESPN's news
        if rep == "Out":
            continue  # the official report had him out already (ESPN only caught up): not news
        tid = f"{g['espn_id']}|{n['k']}"
        if any(t["id"] == tid for t in state["triggers"]):
            continue
        team_id = g["home_id"] if nick(n["team"]) == nick(g["home"]) else g["away_id"]
        games_t = team_cache.get(team_id) or team_games(team_id, now)
        team_cache[team_id] = games_t
        ok, why = is_starter(games_t, n["k"], season_of(now))
        t = {"id": tid, "team": n["team"], "player": n["name"], "k": n["k"], "source": n["source"],
             "before": n["before"], "detected": S.iso(now), "game": f"{g['away']} @ {g['home']}",
             "commence": g["commence"], "espn_game": g, "starter": ok, "why": why, "teammates": [],
             "event_id": None, "alerts": 0, "until": S.iso(now + FOLLOW_MIN * 60)}
        if any(x["k"] == n["k"] and x["game"] == t["game"] for x in state["triggers"]):
            continue
        if ok and str(n["before"]).strip().lower() in SKIP_BEFORE:
            t["skipped"] = f"was {n['before']}: already priced in"
        elif ok and rep.lower() in SKIP_BEFORE:  # ESPN's feed mostly says Day-To-Day: the report's Doubtful counts too
            t["skipped"] = f"was {rep} on the NBA report: already priced in"
        elif ok:
            t["teammates"] = beneficiaries(games_t, n["k"], season_of(now))
            t["event_id"] = find_event(g, now)
        log(f"scratch: {n['name']} ({n['team']}) out via {n['source']}, was {n['before']}; starter={ok} ({why}); "
            f"{len(t['teammates'])} teammates; event {t['event_id']}" + (f"; skipped, {t['skipped']}" if t.get("skipped") else ""))
        state["triggers"].append(t)
        out.append(t)
    return out


def follow(state, rows, now, new):
    """For each scratch still being followed: fetch its game's props, flag stale overs, log them."""
    got = {}  # event id -> its props fetched in this pass: scratches in the same game share one fetch
    for t in state["triggers"]:
        if not (t.get("starter") and t.get("event_id") and t.get("teammates")):
            continue
        if now > S.ts(t["until"]) or now >= S.ts(t["commence"]):
            t.pop("pre", None)  # the baseline kept for a restart: no longer needed
            continue
        if now - t.get("last_fetch", 0) < FOLLOW_EVERY - 5:
            continue
        pre_t, pre = pre_lines(t["event_id"], S.ts(t["detected"]) - 1)
        if pre_t is None and t.get("pre"):  # restarted since the news (HIST is only in memory): the baseline kept below
            pre_t, pre = t["pre"][0], {(b, k, m): (pt,) for b, k, m, pt in t["pre"][1]}
        if pre_t is None:  # nothing to tell a move from, so no alert is possible: don't pay for a fetch
            t["note"] = "no props snapshot from before the news"
            continue
        ks = {x["k"] for x in t["teammates"]}
        t.setdefault("pre", [pre_t, [[b, k, m, v[0]] for (b, k, m), v in pre.items() if k in ks]])
        t["last_fetch"] = now
        if t["event_id"] not in got:
            got[t["event_id"]] = fetch_event(t["event_id"], now)
        q = got[t["event_id"]]
        if q is None:
            continue
        for f in evaluate(t, lines_of(q), pre_t, pre):
            i = f"{t['event_id']}|{f['k']}|{f['market']}"
            if i in rows:
                continue
            r = rows[i] = {"id": i, "trigger_id": t["id"], "event_id": t["event_id"], "game": t["game"],
                           "commence": t["commence"], "team": t["team"], "out_player": t["player"], "source": t["source"],
                           "news_at": t["detected"], "before": t.get("before", ""), "market": f["market"],
                           "player": f["player"], "pick": "Over",
                           "point": f["point"], "book": f["book"], "price": int(f["price"]), "pre_point": f["pre_point"],
                           "pre_at": S.iso(pre_t), "moved": f["moved"], "baseline": f["baseline"], "bump": f["bump"],
                           "projection": f["projection"], "edge": f["edge"], "n_without": f["n_without"],
                           "first_seen": S.iso(now), "link": f["link"]}
            t["alerts"] = t.get("alerts", 0) + 1
            new.append(r)


p_over = S.p_over  # the count model lives in stale_lines.py, which moves its own prop closes the same way


def shift_fair(p0, l0, l1, stat):
    """Fair chance of over l1, given a fair chance p0 of over l0 for the same player and stat (see NB_DISP)."""
    return S.shift_fair(p0, l0, l1, NB_DISP.get(stat, 1.2))


def close_fair_of(quotes, market, k, point):
    """From one book's quotes: (fair chance of Over `point`, the line it was read at, the devigged over at that line).
    Our exact line if the book has it two-way, else its nearest line moved to ours (shift_fair). Nones if none."""
    mine = sorted((key for key in quotes or {} if key[0] == market and key[2] == "Over" and key[3] is not None
                   and pkey(key[1]) == k), key=lambda key: (abs(key[3] - point), key[3]))
    for key in mine:
        f = S.fair(quotes, key)
        if f is not None:
            return (f if key[3] == point else shift_fair(f, key[3], point, MARKETS[market])), key[3], f
    return None, None, None


def update_close(rows, now):
    """Before tip, keep each open alert's close at the latest snapshot: same book's over line and price (else
    FanDuel's), and the CLV % of our price against the fair chance at the close (see the module notes, step 6).
    Returns how many rows changed."""
    n = 0
    for r in rows.values():
        if r.get("result"):
            continue
        h = [x for x in HIST.get(r["event_id"], []) if x[0] < S.ts(r["commence"]) and x[2] is not None]
        if not h:
            continue
        t, ln, q = h[-1]
        if r.get("close_at") and S.ts(r["close_at"]) >= t:
            continue
        k = pkey(r["player"])
        c = ln.get((r["book"], k, r["market"]))
        book = r["book"]
        if c is None:
            c, book = ln.get((S.PROP_SHARP, k, r["market"])), S.PROP_SHARP
        if c is None:
            continue
        n += 1
        pt = round(float(r["point"]), 1)
        r["close_point"], r["close_price"], r["close_book"], r["close_at"] = c[0], int(c[1]), book, S.iso(t)
        r["line_clv"] = round(float(c[0]) - pt, 1)
        f, at, f0 = close_fair_of(q.get(S.PROP_SHARP), r["market"], k, pt)
        if at is not None:  # FanDuel's own close line and devigged over, kept so CLV can be recomputed later
            r["fd_close_point"], r["fd_close_fair"] = at, round(f0, 4)
        how = "" if f is None else "FanDuel" if at == pt else f"FanDuel {at:g}, shifted"
        if f is None and r["book"] != S.PROP_SHARP:
            f, at, _ = close_fair_of(q.get(r["book"]), r["market"], k, pt)
            how = "" if f is None else S.NAMES.get(r["book"], r["book"]) + ("" if at == pt else f" {at:g}, shifted")
        if f is not None:
            r["close_fair"], r["clv"], r["clv_how"] = round(f, 4), round(100 * (f * S.dec(float(r["price"])) - 1), 2), how
        else:
            r["close_fair"] = r["clv"] = r["clv_how"] = ""
    return n


def ensure_baseline(games, now, last):
    """Own props snapshot for games in the window if the stale scanner hasn't taken one in BASE_EVERY seconds."""
    for g in games:
        if g["state"] != "pre" or not 0 < S.ts(g["commence"]) - now <= WATCH_HOURS * 3600:
            continue
        eid = find_event(g, now)
        if not eid:
            continue
        h = HIST.get(eid)
        if (h and now - h[-1][0] < BASE_EVERY + 30) or now - last.get(eid, 0) < BASE_EVERY:
            continue
        last[eid] = now
        fetch_event(eid, now)


# ---------------------------------------------------------------- grading
def grade(rows, now=None):
    now = now or time.time()
    boxes, n = {}, 0
    for r in rows.values():
        if r.get("result") or now - S.ts(r["commence"]) <= S.GRADE_AFTER:
            continue
        away, home = r["game"].split(" @ ")
        if r["event_id"] not in boxes:
            boxes[r["event_id"]] = S.safely(f"ESPN's box score of {r['game']}", S.box, away, home, r["commence"])
        b, res, actual = boxes[r["event_id"]], None, None
        if b is not None:
            p = S.find_player(b, r["player"])
            st = MARKETS[r["market"]]
            if not p or st not in p:
                res = "void"
            else:
                actual = p[st]
                res = S.settle(r, actual)
        elif now - S.ts(r["commence"]) > S.GIVE_UP:
            res = "no result"
        if res is None:
            continue
        r["result"], r["graded_at"], r["actual"] = res, S.iso(now), "" if actual is None else actual
        r["profit"] = (round(S.dec(float(r["price"])) - 1, 4) if res == "win" else -1.0 if res == "loss"
                       else "" if res == "no result" else 0.0)
        n += 1
    return n


# ---------------------------------------------------------------- Discord
MKT = {"player_points": "Points", "player_rebounds": "Rebounds", "player_assists": "Assists", "player_threes": "3s made"}
FOOTER = {"text": "linesmith · late scratch · paper"}


def pick_text(r):
    return f"{r['player']} Over {float(r['point']):g} {MKT[r['market']]}"


def alert_embed(r):
    """Amber card in the dashboard's style: who is out on top, the play and price as the title (linked to the slip)."""
    start = S.et(S.ts(r["commence"])).strftime("%a %-I:%M %p ET")
    news = S.et(S.ts(r["news_at"])).strftime("%-I:%M %p")
    mv, link = float(r["moved"]), S.bet_link(r)
    moved = "not moved" if mv == 0 else f"{mv:+g}"
    fields = [{"name": "Projection", "value": f"`{float(r['projection']):.1f}` ({float(r['bump']):+.1f} with him out)", "inline": True},
              {"name": "Edge", "value": f"`{float(r['edge']):+.1f}`", "inline": True},
              {"name": "Line since news", "value": f"`{float(r['pre_point']):g}` to `{float(r['point']):g}` ({moved})", "inline": True},
              {"name": "Games without him", "value": f"`{r['n_without']}`", "inline": True},
              {"name": "Act fast", "value": "Edge fades within minutes. Bet only at this line or lower.", "inline": False}]
    e = {"color": S.AMBER, "author": {"name": f"NBA · Late scratch · {MKT[r['market']]} · {start}"},
         "title": f"{pick_text(r)}   {S.odds_txt(r['price'])}",
         "description": f"**OUT: {r['out_player']}** ({r['team']}), {r['source']} at {news}\n"
                        f"**{S.NAMES.get(r['book'], r['book'])}** · {r['game']}"
                        + (f"\n[Open bet slip ↗]({link})" if link else ""),
         "fields": fields, "footer": FOOTER, "timestamp": r["first_seen"]}
    if link:
        e["url"] = link
    return e


def alert_text(r):
    return (f"{r['out_player']} OUT: {pick_text(r)} {S.odds_txt(r['price'])} at {S.NAMES.get(r['book'], r['book'])}"
            f" · proj {float(r['projection']):.1f}")


def webhook():
    return (os.environ.get("SCRATCH_WEBHOOK") or S.webhook_file(WEBHOOK_FILE) or os.environ.get("STALE_WEBHOOK")
            or S.webhook_file() or os.environ.get("DISCORD_WEBHOOK"))


def market_name(r):
    """An alert's market as the CLV tab and the alert list name it, e.g. "NBA Points overs"."""
    return f"NBA {MKT.get(r['market'], r['market'])} overs"


def alert(new):
    """Discord card for each new play, only in markets on the alert list (Thomas, 2026-12-21: 100+ plays with a close,
    not losing to it; clv.ALERTS). Every play is still logged and graded. An unreadable list sends nothing.
    Returns how many plays Discord took."""
    url = webhook()
    if not url or not new:
        return 0
    try:
        import clv
        on = clv.alerting()
    except Exception as e:
        log(f"alert list unreadable, {len(new)} alert(s) not sent: {type(e).__name__}: {e}")
        return 0
    new = [r for r in new if ("Late scratch", market_name(r)) in on]
    new, sent = sorted(new, key=lambda r: -float(r["edge"])), 0
    for part, cards in S.messages(new, alert_embed):
        head = (f"Late scratch: {alert_text(part[0])}" if len(new) == 1
                else f"Late scratch, {len(new)} plays: " + " | ".join(alert_text(r) for r in part))
        if S.post(url, {"content": head[:1900], "embeds": cards}, "scratch alert failed"):
            sent += len(part)
    return sent


def daily(rows, now=None):
    """At 9 AM Eastern: yesterday's late-scratch results to the daily webhook, only if there were alerts."""
    now = now or time.time()
    d = S.et(now)
    if d.hour < S.DAILY_HOUR:
        return False
    try:
        with open(DAILY_STATE, encoding="utf-8") as f:
            if json.load(f).get("sent") == d.date().isoformat():
                return False
    except (OSError, ValueError):
        pass
    url = os.environ.get("STALE_DAILY_WEBHOOK") or S.webhook_file(S.DAILY_FILE)
    if not url:
        return False
    if grade(rows, now):
        save_rows(rows)
    day = d.date() - timedelta(days=1)
    rs = sorted([r for r in rows.values() if S.bet_day(S.ts(r["commence"])) == day], key=lambda r: r["first_seen"])
    if rs:
        s, tot = summary(rs), summary(list(rows.values()))
        icon = {"win": "W", "loss": "L", "push": "P", "void": "void", "no result": "–"}
        lines = [f"`{icon.get(r.get('result'), 'open')}` **{pick_text(r)}** `{S.odds_txt(r['price'])}` "
                 f"{S.NAMES.get(r['book'], r['book'])} · {r['out_player']} out"
                 + (f" · `{float(r['profit']):+.2f}u`" if r.get("profit") not in ("", None) else "")
                 + (f" · close {float(r['close_point']):g}" if r.get("close_point") not in ("", None) else "")
                 + (f" · CLV {float(r['clv']):+.1f}%" if r.get("clv") not in ("", None) else "") for r in rs[:25]]
        col = S.GREEN if s["units"] > 0 else S.RED if s["units"] < 0 else S.AMBER
        e = {"color": col if s["graded"] else S.GREY, "title": f"Late scratch · {day:%a %b %-d}", "footer": FOOTER,
             "description": "\n".join(lines)[:4000],
             "fields": [{"name": "Day", "value": f"`{s['record']}` · `{s['units']:+.2f}u`", "inline": True},
                        {"name": "All time", "value": f"`{tot['record']}` · `{tot['units']:+.2f}u`", "inline": True},
                        {"name": "Avg CLV, all time", "value": "–" if tot["avg_clv"] is None else
                         f"`{tot['avg_clv']:+.2f}%` · beat {tot['beat_clv']:.0f}% of {tot['with_clv']}", "inline": True},
                        {"name": "Avg line CLV", "value": "–" if tot["avg_line_clv"] is None else f"`{tot['avg_line_clv']:+.2f}`", "inline": True}]}
        S.post(url, {"content": f"Late scratch, {day:%a %b %-d}: {s['record']}, {s['units']:+.2f}u", "embeds": [e]})
    os.makedirs(TRACK, exist_ok=True)
    with open(DAILY_STATE, "w", encoding="utf-8") as f:
        json.dump({"sent": d.date().isoformat()}, f)
    return bool(rs)


# ---------------------------------------------------------------- loop
def tick(state, rows, ctx, now=None):
    """One pass: schedule, news, triggers, line checks, closes. Returns the plays logged."""
    now = now or time.time()
    if now - ctx.get("sb_at", 0) > SCORE_EVERY or not ctx.get("games"):
        g = scoreboard(now, ctx.get("games") or ())
        if g:
            ctx["games"], ctx["sb_at"] = g, now
    games = ctx.get("games", [])
    window = [g for g in games if g["state"] == "pre" and 0 < S.ts(g["commence"]) - now <= WATCH_HOURS * 3600]
    ST["watching"] = [{"game": f"{g['away']} @ {g['home']}", "commence": g["commence"]} for g in window]
    pull_stale_snaps()
    new = []
    if window or now - ctx.get("news_at", 0) >= IDLE:
        ctx["news_at"] = now
        news = check_news(state, now, games)
        ST["last_check"] = S.iso(now)
        for n in news:  # one at a time: they are already marked seen, so one that fails must not take the others along
            try:
                process_news(state, rows, [n], games, now, ctx.setdefault("teams", {}))
            except Exception:
                ctx["lost"] = f"scratch lost: {n['name']} ({n['team']})"  # for the page, until the next pass
                log(f"{ctx['lost']}: " + traceback.format_exc().replace("\n", " | "))
    if window:
        ensure_baseline(window, now, ctx.setdefault("base", {}))
    follow(state, rows, now, new)
    closed = update_close(rows, now)
    with _lock:  # games over 6 h ago: their close is final, so their snapshots (about 20 MB a game) go
        for eid in [e for e in HIST if e in EVENTS and S.ts(EVENTS[e]["commence"]) < now - 6 * 3600]:
            del HIST[eid]
    if new:
        try:
            save_rows(rows)
        finally:  # a save that fails (a full disk) doesn't cost the alert (self-audit 2026-12-23)
            sent = alert(new)
        log(f"logged {len(new)}, sent {sent or 0} to Discord: " + "; ".join(alert_text(r) for r in new))
    elif closed:
        save_rows(rows)
    save_state(state)
    return new, bool(window)


def prewarm(ctx, now):
    """Cache box scores for teams playing today (and tomorrow) so a scratch is evaluated in seconds."""
    teams, warm = ctx.setdefault("teams", {}), ctx.setdefault("warm_at", {})
    for g in list(ctx.get("games", [])):
        for tid in (g["home_id"], g["away_id"]):
            if tid not in teams or now - warm.get(tid, 0) > 6 * 3600:
                try:
                    teams[tid] = team_games(tid, now)
                except BROKEN as e:  # asked again at the next round; the other teams still warm (self-audit 2026-12-26)
                    log(f"team {tid}'s schedule won't read: {type(e).__name__}: {str(e)[:200]}")
                    continue
                warm[tid] = now
    ST["prewarm"] = {"teams": len(teams), "at": S.iso(now)}


def loop():
    state, rows, ctx = load_state(), load_rows(), {}
    last_grade = 0

    def warm():
        while True:
            try:
                prewarm(ctx, time.time())
            except Exception:
                log("prewarm crashed: " + traceback.format_exc().replace("\n", " | "))
            # until the first tick has loaded today's games there is nothing to warm: look again shortly instead of
            # in 30 minutes, so a scratch soon after a restart doesn't wait on box-score fetches (self-audit 2026-12-21)
            time.sleep(1800 if ctx.get("games") else 15)
    threading.Thread(target=warm, daemon=True, name="late_scratch_warm").start()
    while True:
        t0, busy = time.time(), False
        try:
            _, busy = tick(state, rows, ctx)
            ST["error"] = ctx.pop("lost", None) or (f"{len(LEFT)} ESPN game(s) won't read and are not watched" if LEFT else None)
        except Exception as e:
            ST["error"] = f"{type(e).__name__}: {e}"
            log("tick crashed: " + traceback.format_exc().replace("\n", " | "))
        try:
            save_status()
        except Exception as e:
            log(f"status not saved: {type(e).__name__}: {e}")
        if time.time() - last_grade > GRADE_EVERY:
            last_grade = time.time()
            try:
                if grade(rows):
                    save_rows(rows)
                daily(rows)
            except Exception:
                log("grade crashed: " + traceback.format_exc().replace("\n", " | "))
        time.sleep(max(5, (TICK if busy else 60) - (time.time() - t0)))


def start():
    if not os.environ.get("ODDS_API_KEY"):
        print("late_scratch: no ODDS_API_KEY, not started"); return
    global LOOP_HERE
    LOOP_HERE = True
    log("start")
    threading.Thread(target=loop, daemon=True, name="late_scratch").start()


# ---------------------------------------------------------------- dashboard
def summary(rs):
    g = [r for r in rs if r.get("result") in ("win", "loss", "push")]
    w, l, p = (sum(r["result"] == k for r in g) for k in ("win", "loss", "push"))
    units = sum(S._f(r.get("profit")) or 0 for r in g)
    lc = [S._f(r.get("line_clv")) for r in rs if r.get("result") != "void"]  # a void has no close that counts
    lc = [x for x in lc if x is not None]
    clv = [S.play_clv(r) for r in rs]
    clv = [x for x in clv if x is not None]
    lag = sorted((S.ts(r["first_seen"]) - S.ts(r["news_at"])) / 60 for r in rs if r.get("news_at") and r.get("first_seen"))
    return {"n": len(rs), "graded": len(g), "open": sum(not r.get("result") for r in rs),
            "void": sum(r.get("result") in ("void", "no result") for r in rs),
            "record": f"{w}-{l}" + (f"-{p}" if p else ""), "units": round(units, 2),
            "roi": round(100 * units / len(g), 1) if g else None,
            "avg_line_clv": round(sum(lc) / len(lc), 2) if lc else None,
            "beat_close": round(100 * sum(x > 0 for x in lc) / len(lc), 1) if lc else None,
            "with_close": len(lc), "avg_clv": round(sum(clv) / len(clv), 2) if clv else None,
            "with_clv": len(clv), "beat_clv": round(100 * sum(x > 0 for x in clv) / len(clv), 1) if clv else None,
            "clv_ci": S.ci95(clv), "shifted": sum("shifted" in (r.get("clv_how") or "") for r in rs),
            "median_lag": round(lag[len(lag) // 2], 1) if lag else None,
            "avg_edge": round(sum(float(r["edge"]) for r in rs) / len(rs), 2) if rs else None}


SIGNAL_N = 100  # alerts with a close before CLV is judged (Thomas, 2026-12-17: drop what loses to the close over ~100)
BACKTEST = os.path.join(os.path.dirname(HERE), "research", "late_scratch", "summary.json")


def signal(rs):
    """Is it beating the close yet? CLV % and P/L per alert with 95% bands, verdicts as the stale scanner's."""
    clv = [c for c in (S.play_clv(r) for r in rs) if c is not None]
    pl = [100 * S._f(r["profit"]) for r in rs if r.get("result") in ("win", "loss", "push") and S._f(r.get("profit")) is not None]
    c, p = S.ci95(clv), S.ci95(pl)

    def verdict(x):
        if x is None:
            return "waiting"
        if x["lo"] > 0:
            return "positive" if x["n"] >= SIGNAL_N else "positive_early"
        if x["hi"] < 0:
            return "negative" if x["n"] >= SIGNAL_N else "negative_early"
        return "not_yet"
    return {"target": SIGNAL_N, "clv": c, "pl": p, "clv_verdict": verdict(c), "pl_verdict": verdict(p)}


def backtest():
    """The saved backtest's summary (research/late_scratch/backtest.py), or None."""
    try:
        with open(BACKTEST, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def view(now=None):
    now = now or time.time()
    rows = sorted(load_rows().values(), key=lambda r: r["first_seen"], reverse=True)
    st = load_state()
    trig = [{k: v for k, v in t.items() if k not in ("espn_game", "pre")} for t in reversed(st["triggers"][-60:])]
    for t in trig:
        t["teammates"] = [{"player": x["player"], "n_without": x["n_without"], "min_with": x["min_with"],
                           "min_without": x["min_without"],
                           "bumps": {m: x["stats"][s]["bump"] for m, s in MARKETS.items() if s in x["stats"]}}
                          for x in t.get("teammates", [])[:6]]
    stat = status()
    running = bool(stat.get("last_check")) and now - S.ts(stat["last_check"]) < IDLE + 300
    by_mkt, by_before = {}, {}
    for r in rows:
        by_mkt.setdefault(MKT[r["market"]], []).append(r)
        if r.get("before"):
            by_before.setdefault(r["before"], []).append(r)
    started = [r for r in rows if S.ts(r["commence"]) <= now]  # their close is final
    import clv as C  # CLV by market on started games, flagged at C.FLAG_N plays with a close (Thomas, 2026-12-17)
    cs = lambda g: C.stats([S.play_clv(r) for r in g if S.ts(r["commence"]) <= now])
    return {"running": running, "status": stat, "summary": summary(rows), "rows": rows[:1000], "triggers": trig,
            "signal": signal(started), "backtest": backtest(),
            "by_market": sorted([dict(market=k, clv=cs(v), **summary(v)) for k, v in by_mkt.items()],
                                key=lambda x: (x["clv"]["status"] != "losing", -x["n"])),
            "by_before": sorted([dict(before=k, clv=cs(v), **summary(v)) for k, v in by_before.items()], key=lambda x: -x["n"]),
            "names": S.NAMES, "flag_n": C.FLAG_N,
            "rules": {"watch_hours": WATCH_HOURS, "follow_min": FOLLOW_MIN, "min_edge": MIN_EDGE, "min_bump": MIN_BUMP,
                      "min_price": MIN_PRICE}}


if __name__ == "__main__":
    start()
    while True:
        time.sleep(3600)
