"""Kalshi stale-line bot, PAPER ONLY (Thomas, 2026-12-15). It records the orders it would place; it places none.
It holds no Kalshi credentials and makes no signed or write requests: it only reads Kalshi's public market data (GET).
Real orders come only after a week or two of paper results and Thomas's explicit go-ahead.

Fair price: the stale-line scanner's own devigged sharp price, from the same Odds API poll (no extra credits):
Pinnacle for game lines (NBA, NFL, NHL, NCAAB moneyline / spread / total), FanDuel for NBA props (points, rebounds,
assists, 3s). Same line only, as in the scanner: a Kalshi spread, total or prop strike must equal the sharp line.
More markets (Thomas, 2026-12-16), same rules:
- More sports, polled by the bot itself (Pinnacle only, 1 region): college football, soccer (EPL, La Liga, Serie A,
  Bundesliga, Ligue 1, Champions / Europa / Conference League, EFL Championship, Eredivisie, MLS, FA Cup, LaLiga 2,
  2. Bundesliga), EuroLeague, UFC and ATP / WTA tennis. A sport is only polled when Kalshi has a game in it within
  EXTRA_HOURS, and at most every EXTRA_EVERY seconds. Soccer moneylines are 3-way: Pinnacle's home / draw / away are
  devigged together (power method), YES "Liverpool" = Liverpool win, NO "Liverpool" = draw or the other team (1 - p),
  YES "Tie" = draw.
- The whole spread and total ladder: Kalshi lists 4 to 20 strikes a game, and Pinnacle's main line matches one.
  Pinnacle's own alternate spreads and totals (about 10 lines either side of the main one) price the rest, each
  devigged on its own. Fetched per game (2 credits) for games within ALT_HOURS that have a Kalshi ladder, at most
  every ALT_EVERY seconds. Still the same line only: a strike Pinnacle doesn't quote is skipped.
- Kalshi market -> sportsbook pick: game "Portland" YES = Portland ML, NO = the other team ML; spread "Portland wins
  by over 8.5" YES = Portland -8.5, NO = the other team +8.5; total "Over 258.5" YES = Over, NO = Under; prop
  "Evan Mobley: 25+" (strike 24.5) YES = Over 24.5, NO = Under 24.5.
- Trigger: buying at the Kalshi ask is MIN_EV (3%) or more better than fair after the taker fee:
  EV = fair / (ask + 0.07 ask (1 - ask)) - 1, and at most MAX_EV (bigger gaps are bad matches or dead markets).
- Order: a limit buy at the "playable to" price = the highest cent price whose EV after the taker fee is still 3%+.
  It first takes what the order book offers at or below that price (taker fee), the rest rests at the limit
  (maker fee 0.0175 P (1-P)). Every poll (5 min) a resting order fills from Kalshi trades that sold into its price
  since the last check (queue position ignored, so resting fills are a little optimistic), its limit drops if the
  fair price fell (cancelled if nothing clears 3% any more), and it is cancelled at the start.
- One order per play (event, market, player, pick), the first time it hits.
- Size: quarter Kelly off the fair price at the limit cost, f = 0.25 (fair - cost) / (1 - cost), of the paper
  bankroll (BANKROLL + settled P/L).
- Risk: per-game cap (GAME_CAP of bankroll across all orders on one game), daily loss limit (no new orders while
  settled P/L over the last 24 h is below -DAILY_LOSS of bankroll), kill switch (file KILL, env KALSHI_PAPER_OFF=1,
  or the dashboard button): no new orders and every resting order cancelled.
- Paused (Thomas, 2026-12-17): while the kill switch is on the bot looks for nothing. No Kalshi markets, no Pinnacle
  pulls (no Odds API credits), no new or blocked rows; it only cancels resting orders and grades filled ones.
- Reset (Thomas, 2026-12-17): `python kalshi_bot.py reset` (kill switch must be on) moves the order and action logs
  to tracking/kalshi_paper_archive/<time>/, so the paper bankroll starts again at BANKROLL. Nothing is deleted.
  `python kalshi_bot.py pause` / `resume` / `status` turn the kill switch on / off and print the state.
- Graded from Kalshi's own settlement; CLV = sharp fair at the last poll before the start / average cost - 1.
Files: tracking/kalshi_paper_orders.csv (one row per order), tracking/kalshi_paper_actions.jsonl (every place, fill,
reprice, cancel, block and grade). view() feeds /api/stale_kalshi."""
import contextlib, csv, json, math, os, re, shutil, sys, time, urllib.error, urllib.request
from datetime import datetime, timezone

import stale_lines as S

KB = "https://api.elections.kalshi.com/trade-api/v2"
ORDERS = os.path.join(S.TRACK, "kalshi_paper_orders.csv")
ACTIONS = os.path.join(S.TRACK, "kalshi_paper_actions.jsonl")
KILL = os.path.join(S.TRACK, "kalshi_paper_KILL")
LOCK = os.path.join(S.TRACK, "kalshi_paper.lock")  # one writer at a time: the bot's run or a reset
ARCHIVE = os.path.join(S.TRACK, "kalshi_paper_archive")
GAME_SERIES = {"NBA": "KXNBA", "NFL": "KXNFL", "NHL": "KXNHL", "NCAAB": "KXNCAAMB", "NCAAF": "KXNCAAF",
               "EPL": "KXEPL", "La Liga": "KXLALIGA", "Serie A": "KXSERIEA", "Bundesliga": "KXBUNDESLIGA",
               "Ligue 1": "KXLIGUE1", "UCL": "KXUCL", "UEL": "KXUEL", "UECL": "KXUECL",
               "EFL Champ": "KXEFLCHAMPIONSHIP", "Eredivisie": "KXEREDIVISIE", "MLS": "KXMLS", "FA Cup": "KXFACUP",
               "La Liga 2": "KXLALIGA2", "Bundesliga 2": "KXBUNDESLIGA2", "EuroLeague": "KXEUROLEAGUE"}  # + GAME / SPREAD / TOTAL
KIND = {"GAME": "h2h", "SPREAD": "spreads", "TOTAL": "totals"}
# Moneyline-only sports: one series of head-to-head markets, named by the player or fighter
H2H_SERIES = {"UFC": "KXUFCFIGHT", "ATP": "KXATPMATCH", "WTA": "KXWTAMATCH"}
# Sports the scanner doesn't poll: the bot pulls Pinnacle for them itself (Thomas, 2026-12-16)
EXTRA = {"americanfootball_ncaaf": "NCAAF", "soccer_epl": "EPL", "soccer_spain_la_liga": "La Liga",
         "soccer_italy_serie_a": "Serie A", "soccer_germany_bundesliga": "Bundesliga",
         "soccer_france_ligue_one": "Ligue 1", "soccer_uefa_champs_league": "UCL", "soccer_uefa_europa_league": "UEL",
         "soccer_uefa_europa_conference_league": "UECL", "soccer_efl_champ": "EFL Champ",
         "soccer_netherlands_eredivisie": "Eredivisie", "soccer_usa_mls": "MLS", "soccer_fa_cup": "FA Cup",
         "soccer_spain_segunda_division": "La Liga 2", "soccer_germany_bundesliga2": "Bundesliga 2",
         "basketball_euroleague": "EuroLeague", "mma_mixed_martial_arts": "UFC"}  # + live tennis_atp_* / tennis_wta_*
SOCCER = {v for k, v in EXTRA.items() if k.startswith("soccer_")}
EXTRA_EVERY, EXTRA_HOURS = 600, 36       # Pinnacle pull per extra sport: every 10 min, only with a Kalshi game in 36 h
ALT_EVERY, ALT_HOURS = 900, 12           # Pinnacle alternate spreads / totals per game: every 15 min, from 12 h out
EXTRA_CACHE, ALT_CACHE, TENNIS = {}, {}, {"t": 0, "keys": []}
PROP_SERIES = {"KXNBAPTS": "player_points", "KXNBAREB": "player_rebounds", "KXNBAAST": "player_assists",
               "KXNBA3PT": "player_threes"}
MIN_EV, MAX_EV = 0.03, S.MAX_EV
TAKER, MAKER = 0.07, 0.0175          # Kalshi fee = rate x contracts x P x (1-P), rounded up to the cent per order
MIN_PRICE, MAX_PRICE = 0.03, 0.97
BANKROLL = float(os.environ.get("KALSHI_PAPER_BANKROLL") or 1000)  # paper dollars
KELLY_MULT, GAME_CAP, DAILY_LOSS = 0.25, 0.05, 0.10
GRADE_AFTER, GRADE_EVERY, GIVE_UP = 2 * 3600, 1800, 4 * 86400
COLS = ["id", "placed_at", "sport", "kind", "event_id", "game", "commence", "ticker", "side", "kalshi_title",
        "market", "player", "pick", "point", "fair", "ask", "ask_ev", "limit", "limit_ev", "kelly", "qty",
        "taker_qty", "maker_qty", "filled", "cost", "fees", "avg_cost", "status", "last_check", "close_fair", "clv",
        "result", "payout", "profit", "graded_at", "note"]
MON = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
STATE = {"last_run": None, "error": None, "matched_events": 0, "kalshi_events": 0}


# ---------------------------------------------------------------- Kalshi public data (read-only GETs)
def kget(path):
    for i in range(4):
        wait = 0.3 - (time.time() - kget.last)
        if wait > 0:
            time.sleep(wait)
        kget.last = time.time()
        try:
            req = urllib.request.Request(KB + path, headers={"Accept": "application/json",
                                                             "User-Agent": "linesmith paper tracker (read-only)"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                time.sleep(2 * (i + 1)); continue
            S.log(f"kalshi HTTP {e.code} {path.split('?')[0]}"); return None
        except Exception as e:
            S.log(f"kalshi {type(e).__name__}: {e} {path.split('?')[0]}"); time.sleep(2)
    return None
kget.last = 0


def open_markets(series):
    out, cur = [], ""
    for _ in range(20):
        d = kget(f"/markets?series_ticker={series}&status=open&limit=1000" + (f"&cursor={cur}" if cur else ""))
        if d is None:
            return None
        out += d.get("markets") or []
        cur = d.get("cursor")
        if not cur or not d.get("markets"):
            break
    return out


def asks(ticker, side):
    """[(price, size)] to buy `side`, best first, from the order book; None if unavailable.
    Buying YES lifts NO bids (YES ask = 1 - NO bid) and vice versa."""
    d = kget(f"/markets/{ticker}/orderbook")
    ob = (d or {}).get("orderbook_fp")
    if ob is None:
        return None
    bids = ob.get("no_dollars" if side == "yes" else "yes_dollars") or []
    return sorted((round(1 - float(p), 2), float(n)) for p, n in bids)


def trades_since(ticker, t_from, t_to):
    out, cur = [], ""
    for _ in range(20):
        d = kget(f"/markets/trades?ticker={ticker}&limit=1000&min_ts={int(t_from)}&max_ts={int(t_to) + 1}"
                 + (f"&cursor={cur}" if cur else ""))
        if d is None:
            return None
        out += d.get("trades") or []
        cur = d.get("cursor")
        if not cur or not d.get("trades"):
            break
    return out


# ---------------------------------------------------------------- pricing
def fee1(p, rate=TAKER):
    return rate * p * (1 - p)


def fee(p, n, rate=TAKER):
    return math.ceil(round(100 * rate * n * p * (1 - p), 6)) / 100 if n > 0 else 0.0


def cost1(p, rate=TAKER):
    return p + fee1(p, rate)


def ev(fair, p, rate=TAKER):
    return fair / cost1(p, rate) - 1


def limit_price(fair, rate=TAKER):
    """Highest cent price still MIN_EV or more better than fair after the fee ('playable to'); None if none."""
    best = None
    for c in range(1, 100):
        if ev(fair, c / 100, rate) >= MIN_EV:
            best = c / 100
    return best


def kelly(fair, c):
    return max(0.0, (fair - c) / (1 - c))


# ---------------------------------------------------------------- matching Odds API events to Kalshi
CANON = {"state": "st", "saint": "st", "mount": "mt"}
COMMON = {"city", "united", "town", "club", "real", "sporting", "athletic", "atletico", "rovers", "county", "albion",
          "wanderers", "athletico", "inter", "olympique", "racing", "dynamo", "fc", "sc", "cf", "ac", "afc"}


def nm(s):
    import unicodedata
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\(.*?\)", " ", s).replace("&", " and ").replace("-", " ")
    t = [CANON.get(w, w) for w in re.sub(r"[^a-z0-9 ]", "", s).split()]
    return ["los", "angeles"] if t[:1] == ["la"] and len(t) == 2 else t  # "LA C" style


def team_match(kalshi, odds, loose=False):
    """Score > 0 if the Kalshi team name ('Los Angeles L', 'Portland', 'UC Irvine') starts the Odds API name, or
    (2+ words) appears whole inside it ('Little Rock' in 'Arkansas-Little Rock Trojans'). loose (soccer): one
    distinctive word of 4+ letters inside it also counts ('Bilbao' in 'Athletic Bilbao', 'Leipzig' in 'RB Leipzig')."""
    k, o = nm(kalshi), nm(odds)
    if not k or len(k) > len(o):
        return 0
    if all(a == b for a, b in zip(k[:-1], o)) and o[len(k) - 1].startswith(k[-1]):
        return len(k) + 1
    if len(k) >= 2 and any(o[i:i + len(k)] == k for i in range(1, len(o) - len(k) + 1)):
        return len(k)
    if loose and len(k) == 1 and len(k[0]) >= 4 and k[0] not in COMMON and k[0] in o[1:]:
        return 1
    return 0


def et_day(commence):
    from zoneinfo import ZoneInfo
    d = datetime.fromtimestamp(S.ts(commence), ZoneInfo("America/New_York"))
    return f"{d:%y}{MON[d.month - 1]}{d:%d}"


def games_index(markets):
    """{event suffix: {team code: Kalshi team name}} from a GAME series ('KXNBAGAME-26DEC15DENPOR-POR').
    Soccer's draw market ('-TIE') is left out: it is no team."""
    out = {}
    for m in markets or []:
        suf, code = m["event_ticker"].split("-", 1)[1], m["ticker"].rsplit("-", 1)[1]
        if code == "TIE":
            out.setdefault(suf, {})
            continue
        out.setdefault(suf, {})[code] = m.get("yes_sub_title") or m.get("title") or ""
    return out


def match_event(ev, games, loose=False, days=(0,)):
    """(suffix, {code: Odds API team name}) of the one Kalshi game that matches, else None.
    days: ET dates to try around the start (tennis and UFC: the day before / after too, schedules slip)."""
    t, hits = S.ts(ev["commence_time"]), []
    for dd in days:
        day = et_day(S.iso(t + 86400 * dd))
        for suf, teams in games.items():
            if not suf.startswith(day) or len(teams) != 2:
                continue
            (c1, n1), (c2, n2) = teams.items()
            a = min(team_match(n1, ev["away_team"], loose), team_match(n2, ev["home_team"], loose))
            b = min(team_match(n1, ev["home_team"], loose), team_match(n2, ev["away_team"], loose))
            if a and a >= b:
                hits.append((suf, {c1: ev["away_team"], c2: ev["home_team"]}))
            elif b:
                hits.append((suf, {c1: ev["home_team"], c2: ev["away_team"]}))
        if hits:
            break
    return hits[0] if len(hits) == 1 else None


def keys(m, kind_mkt, teams, players):
    """{'yes': odds key, 'no': odds key} for one Kalshi market; key = (market, player, pick, point)."""
    part = m["ticker"].rsplit("-", 1)[1]
    k = m.get("floor_strike")
    if kind_mkt == "h2h3":  # soccer: home / draw / away; NO = either of the other two
        if part == "TIE":
            return {"yes": ("h2h", "", "Draw", None), "no": ("h2h", "", "Not Draw", None)}
        if part not in teams:
            return {}
        return {"yes": ("h2h", "", teams[part], None), "no": ("h2h", "", "Not " + teams[part], None)}
    if kind_mkt == "h2h":
        if part not in teams:
            return {}
        other = [v for c, v in teams.items() if c != part][0]
        return {"yes": ("h2h", "", teams[part], None), "no": ("h2h", "", other, None)}
    if k is None:
        return {}
    k = round(float(k), 1)
    if kind_mkt == "spreads":
        code = next((c for c in sorted(teams, key=len, reverse=True) if part.startswith(c)), None)
        if code is None:
            return {}
        other = [v for c, v in teams.items() if c != code][0]
        return {"yes": ("spreads", "", teams[code], -k), "no": ("spreads", "", other, k)}
    if kind_mkt == "totals":
        return {"yes": ("totals", "", "Over", k), "no": ("totals", "", "Under", k)}
    name = (m.get("yes_sub_title") or m.get("title") or "").rsplit(":", 1)[0]
    player = players.get(S.norm(name))
    if not player:
        return {}
    return {"yes": (kind_mkt, player, "Over", k), "no": (kind_mkt, player, "Under", k)}


def quote(m, side):
    """(ask, size at the ask) to buy `side` from the market listing; (None, 0) if no ask."""
    a = float(m.get(f"{side}_ask_dollars") or 0)
    n = float(m.get("yes_ask_size_fp" if side == "yes" else "yes_bid_size_fp") or 0)
    return (a, n) if 0 < a < 1 else (None, 0)


def devig_n(ps):
    """Power devig of an n-way market: fair % of each side, from implied %s that add up to over 100%."""
    if sum(ps) <= 1:
        return [p / sum(ps) for p in ps]
    lo, hi = 1.0, 3.0
    for _ in range(60):
        k = (lo + hi) / 2
        lo, hi = (k, hi) if sum(p ** k for p in ps) > 1 else (lo, k)
    return [p ** ((lo + hi) / 2) for p in ps]


def fair(q, key, now=None):
    """Devigged probability of `key` from one book's quotes. 3-way moneylines (a Draw is quoted): all three sides
    devigged together, and 'Not X' = 1 - fair(X). Everything else: the scanner's two-way fair."""
    if not q:
        return None
    mkt, _, pick, _ = key
    three = [k for k in q if k[0] == "h2h"]
    if mkt == "h2h" and any(k[2] == "Draw" for k in three):
        if len(three) != 3:
            return None
        imps = [S.imp(q[k][0]) for k in three]
        if not (0.98 <= sum(imps) <= S.MAX_OVERROUND):
            return None
        if now is not None and now - min(q[k][1] for k in three) > S.SHARP_MAX_AGE:
            return None
        fs = dict(zip([k[2] for k in three], devig_n(imps)))
        name = pick[4:] if pick.startswith("Not ") else pick
        if name not in fs:
            return None
        return 1 - fs[name] if pick.startswith("Not ") else fs[name]
    return S.fair(q, key, now)


def with_alts(sharp, event_id):
    """The sharp book's quotes plus its cached alternate spreads / totals (the main line wins where both quote)."""
    alt = (ALT_CACHE.get(event_id) or (0, {}))[1]
    if not alt:
        return sharp
    out = dict(alt)
    out.update(sharp)
    return out


def candidates(batch, kalshi, now):
    """Every Kalshi side whose ask is MIN_EV+ better than the sharp fair after the taker fee.
    batch = [(odds event, sport, kind, quotes)] from the scanner; kalshi = {series: [markets]}."""
    out, matched = [], 0
    for oe, sport, kind, q in batch:
        if S.ts(oe["commence_time"]) <= now or (sport not in GAME_SERIES and sport not in H2H_SERIES):
            continue
        hit = event_match(oe, sport, kalshi)
        if hit is None:
            continue
        matched += 1
        suf, teams = hit
        sharp = q.get(S.PROP_SHARP if kind == "prop" else S.GAME_SHARP)
        if not sharp:
            continue
        if kind != "prop":
            sharp = with_alts(sharp, oe["id"])
        series = ({s: PROP_SERIES[s] for s in PROP_SERIES} if kind == "prop"
                  else game_series(sport))
        players = {S.norm(p): p for (_, p, _, _) in sharp if p} if kind == "prop" else {}
        for s, mkt in series.items():
            for m in kalshi.get(s) or []:
                if m["event_ticker"] != f"{s}-{suf}":
                    continue
                for side, key in keys(m, mkt, teams, players).items():
                    f = fair(sharp, key, now)
                    a, n = quote(m, side)
                    if f is None or a is None or not (MIN_PRICE <= a <= MAX_PRICE):
                        continue
                    e = ev(f, a)
                    if MIN_EV <= e <= MAX_EV:
                        out.append({"event": oe, "sport": sport, "kind": kind, "m": m, "side": side, "key": key,
                                    "fair": f, "ask": a, "ask_size": n, "ask_ev": e})
    STATE["matched_events"] = matched
    return out


def game_series(sport):
    """{Kalshi series: market kind} for one sport's game lines."""
    if sport in H2H_SERIES:
        return {H2H_SERIES[sport]: "h2h"}
    pre = GAME_SERIES[sport]
    return {pre + k: ("h2h3" if v == "h2h" and sport in SOCCER else v) for k, v in KIND.items()}


def game_key(sport):
    return H2H_SERIES.get(sport) or GAME_SERIES[sport] + "GAME"


def event_match(oe, sport, kalshi):
    days = (0, -1, 1) if sport in H2H_SERIES else (0,)
    return match_event(oe, games_index(kalshi.get(game_key(sport))), loose=sport in SOCCER, days=days)


# ---------------------------------------------------------------- extra sports and alternate lines (Pinnacle only)
def tennis_keys(now):
    """Odds API keys of the ATP / WTA tournaments on now (the list is free; refreshed hourly)."""
    if now - TENNIS["t"] > 3600:
        d = S.get("")  # /v4/sports
        if d is not None:
            TENNIS.update(t=now, keys=[s["key"] for s in d if s.get("active") and not s.get("has_outrights")
                                       and s["key"].startswith(("tennis_atp_", "tennis_wta_"))])
    return {k: ("ATP" if k.startswith("tennis_atp_") else "WTA") for k in TENNIS["keys"]}


def soon(markets, now, hours):
    """True if a Kalshi game in this series is expected to finish within `hours` (or so) from now."""
    for m in markets or []:
        t = m.get("expected_expiration_time") or m.get("close_time")
        if t and S.ts(t) - now < (hours + 6) * 3600:
            return True
    return False


def extra_batch(kalshi, now):
    """[(odds event, sport, 'game', quotes)] for the sports the scanner doesn't poll: Pinnacle h2h / spreads / totals,
    pulled only for a sport with a Kalshi game coming up, at most every EXTRA_EVERY seconds (cached in between)."""
    out = []
    for sk, sport in list(EXTRA.items()) + list(tennis_keys(now).items()):
        gk = game_key(sport)
        if gk not in kalshi:
            kalshi[gk] = open_markets(gk) or []
        if not soon(kalshi[gk], now, EXTRA_HOURS):
            continue
        t, evs = EXTRA_CACHE.get(sk, (0, None))
        if evs is None or now - t >= EXTRA_EVERY:
            mk = "h2h" if sport in H2H_SERIES else ",".join(S.GAME_MARKETS)
            got = S.get(f"{sk}/odds", bookmakers=S.GAME_SHARP, markets=mk, oddsFormat="american")
            if got is not None:
                evs, t = got, now
                EXTRA_CACHE[sk] = (t, evs)
        for e in evs or []:
            if S.ts(e["commence_time"]) > now:
                out.append((e, sport, "game", S.quotes(e, "game")))
    return out


def fetch_alts(batch, kalshi, now):
    """Pinnacle's alternate spreads and totals for games with a Kalshi ladder starting within ALT_HOURS."""
    for oe, sport, kind, _ in batch:
        start = S.ts(oe["commence_time"])
        if kind != "game" or sport not in GAME_SERIES or not (now < start <= now + ALT_HOURS * 3600):
            continue
        t, _ = ALT_CACHE.get(oe["id"], (0, {}))
        if now - t < ALT_EVERY or not oe.get("sport_key"):
            continue
        hit = event_match(oe, sport, kalshi)
        pre = GAME_SERIES[sport]
        if hit is None or not any(m["event_ticker"].endswith("-" + hit[0])
                                  for s in (pre + "SPREAD", pre + "TOTAL") for m in kalshi.get(s) or []):
            continue
        d = S.get(f"{oe['sport_key']}/events/{oe['id']}/odds", bookmakers=S.GAME_SHARP,
                  markets="alternate_spreads,alternate_totals", oddsFormat="american")
        if d is None:
            continue
        q = S.quotes(d, "game").get(S.GAME_SHARP) or {}
        ren = {"alternate_spreads": "spreads", "alternate_totals": "totals"}
        ALT_CACHE[oe["id"]] = (now, {(ren.get(k[0], k[0]),) + k[1:]: v for k, v in q.items()})
    for k in [k for k, (t, _) in ALT_CACHE.items() if now - t > 86400]:
        del ALT_CACHE[k]


# ---------------------------------------------------------------- order log
def load():
    if not os.path.exists(ORDERS):
        return {}
    with open(ORDERS, newline="", encoding="utf-8") as f:
        return {r["id"]: r for r in csv.DictReader(f)}


def save(rows):
    os.makedirs(S.TRACK, exist_ok=True)
    with open(ORDERS + ".tmp", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        for r in sorted(rows.values(), key=lambda r: r["placed_at"]):
            w.writerow({c: r.get(c, "") for c in COLS})
    os.replace(ORDERS + ".tmp", ORDERS)


def act(now, r, action, **kw):
    os.makedirs(S.TRACK, exist_ok=True)
    with open(ACTIONS, "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": S.iso(now), "id": r["id"], "action": action, **kw}) + "\n")


def _f(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def killed():
    return os.environ.get("KALSHI_PAPER_OFF") == "1" or os.path.exists(KILL)


def set_kill(on):
    os.makedirs(S.TRACK, exist_ok=True)
    if on:
        with open(KILL, "w") as f:
            f.write(S.iso(time.time()))
    elif os.path.exists(KILL):
        os.remove(KILL)
    return killed()


@contextlib.contextmanager
def locked():
    """Exclusive lock on the order log across processes (the dashboard's run and a reset from the command line)."""
    os.makedirs(S.TRACK, exist_ok=True)
    try:
        import fcntl
    except ImportError:  # Windows: no lock (the server is Linux)
        yield
        return
    fd = os.open(LOCK, os.O_RDONLY | os.O_CREAT, 0o644)  # read-only is enough for flock, whoever owns the file
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)  # closing releases the lock


def reset(now=None):
    """Start the paper bankroll again: move the order and action logs into ARCHIVE/<time>/ (kept, not deleted).
    Only while the kill switch is on, so the bot can't place anything in between. Returns the archive folder."""
    if not killed():
        raise RuntimeError("turn the kill switch on first (python kalshi_bot.py pause)")
    now = now or time.time()
    with locked():
        dest = os.path.join(ARCHIVE, datetime.fromtimestamp(now, timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
        os.makedirs(dest, exist_ok=True)
        for p in (ORDERS, ACTIONS):
            if os.path.exists(p):
                shutil.move(p, os.path.join(dest, os.path.basename(p)))
    STATE.update(matched_events=0, kalshi_events=0)
    return dest


def risk(rows, now):
    settled = [r for r in rows.values() if r.get("result") in ("win", "loss", "void")]
    pl = sum(_f(r["profit"]) for r in settled)
    day = sum(_f(r["profit"]) for r in settled if now - S.ts(r["graded_at"]) < 86400)
    expo = {}
    for r in rows.values():
        if r["status"] != "blocked" and not r.get("result"):
            rest = (int(r["qty"]) - int(r["filled"])) * cost1(_f(r["limit"])) if r["status"] == "resting" else 0
            expo[r["event_id"]] = expo.get(r["event_id"], 0) + _f(r["cost"]) + rest
    bank = BANKROLL + pl
    return {"bankroll": round(bank, 2), "start": BANKROLL, "pl": round(pl, 2), "pl_24h": round(day, 2),
            "daily_limit": round(DAILY_LOSS * BANKROLL, 2), "game_cap": round(GAME_CAP * bank, 2),
            "exposure": expo, "open_exposure": round(sum(expo.values()), 2),
            "daily_stop": day <= -DAILY_LOSS * BANKROLL, "killed": killed()}


def set_fill(r):
    n = int(r["filled"])
    r["avg_cost"] = round(_f(r["cost"]) / n, 4) if n else ""


def place(rows, c, rk, now, book=None):
    """Record the order one candidate would get, after the risk checks. book = asks() result (fetched if None)."""
    ev_, m, side = c["event"], c["m"], c["side"]
    mkt, player, pick, pt = c["key"]
    lim = limit_price(c["fair"])
    r = {"id": f"{m['ticker']}|{side}", "placed_at": S.iso(now), "sport": c["sport"], "kind": c["kind"],
         "event_id": ev_["id"], "game": f"{ev_['away_team']} @ {ev_['home_team']}", "commence": ev_["commence_time"],
         "ticker": m["ticker"], "side": side, "kalshi_title": m.get("yes_sub_title") or m.get("title") or "",
         "market": mkt, "player": player, "pick": pick, "point": "" if pt is None else pt,
         "fair": round(c["fair"], 4), "ask": c["ask"], "ask_ev": round(100 * c["ask_ev"], 2), "limit": lim,
         "limit_ev": round(100 * ev(c["fair"], lim), 2) if lim else "", "qty": 0, "taker_qty": 0, "maker_qty": 0,
         "filled": 0, "cost": 0.0, "fees": 0.0, "last_check": S.iso(now), "close_fair": round(c["fair"], 4)}
    rows[r["id"]] = r
    bank, why = rk["bankroll"], None
    k = KELLY_MULT * kelly(c["fair"], cost1(lim)) if lim else 0
    r["kelly"] = round(k, 4)
    qty = math.floor(k * bank / cost1(lim)) if lim else 0
    room = rk["game_cap"] - rk["exposure"].get(r["event_id"], 0)
    if rk["killed"]:
        why = "kill switch"
    elif rk["daily_stop"]:
        why = "daily loss limit"
    elif qty >= 1 and room < cost1(lim):
        why = "per-game cap"
    elif qty < 1:
        why = "size under 1 contract"
    if why:
        r["status"], r["note"] = "blocked", why
        act(now, r, "block", reason=why, ask=c["ask"], fair=r["fair"])
        return r
    qty = min(qty, math.floor(room / cost1(lim)))
    r["qty"] = qty
    book = asks(m["ticker"], side) if book is None else book
    if book is None:
        book = [(c["ask"], c["ask_size"])]
    left, spent, fees = qty, 0.0, 0.0
    for p, n in book:  # sweep the book up to the limit (taker)
        if p > lim or left <= 0:
            break
        take = min(left, int(n))
        if take <= 0:
            continue
        spent += take * p; fees += fee(p, take); left -= take
    r["taker_qty"] = r["filled"] = qty - left
    r["fees"] = round(fees, 2)
    r["cost"] = round(spent + fees, 2)
    set_fill(r)
    r["status"] = "filled" if left == 0 else "resting"
    rk["exposure"][r["event_id"]] = rk["exposure"].get(r["event_id"], 0) + r["cost"] + left * cost1(lim)
    act(now, r, "place", side=side, ticker=m["ticker"], qty=qty, limit=lim, ask=c["ask"], fair=r["fair"],
        ask_ev=r["ask_ev"], kelly=r["kelly"], bankroll=bank)
    if r["taker_qty"]:
        act(now, r, "fill", how="taker", qty=r["taker_qty"], cost=r["cost"])
    return r


def fill_resting(r, now, upto):
    """Fill a resting order from Kalshi trades that sold into its limit since the last check (each trade once: only
    those after the last check and up to `upto`, whole seconds)."""
    t0, lim, upto = S.ts(r["last_check"]), _f(r["limit"]), int(min(now, upto))
    tr = trades_since(r["ticker"], t0, upto) if upto > t0 else []
    if tr is None:
        return False
    left = int(r["qty"]) - int(r["filled"])
    for t in sorted(tr, key=lambda t: t["created_time"]):
        if left <= 0:
            break
        if not (t0 < S.ts(t["created_time"]) <= upto):  # Kalshi's whole-second bounds: before the window or after it
            continue
        if t.get("taker_side") == r["side"]:  # a taker bought our side: not a sale into our bid
            continue
        p = float(t["yes_price_dollars"]) if r["side"] == "yes" else float(t.get("no_price_dollars") or 1 - float(t["yes_price_dollars"]))
        if p > lim + 1e-9:
            continue
        n = min(left, int(float(t["count_fp"])))
        if n <= 0:
            continue
        f = fee(lim, n, MAKER)
        r["cost"] = round(_f(r["cost"]) + n * lim + f, 2)
        r["fees"] = round(_f(r["fees"]) + f, 2)
        r["maker_qty"] = int(r["maker_qty"]) + n
        r["filled"] = int(r["filled"]) + n
        left -= n
        act(now, r, "fill", how="resting", qty=n, price=lim, at=t["created_time"])
    set_fill(r)
    r["last_check"] = S.iso(upto)
    if left <= 0:
        r["status"] = "filled"
    return True


def manage(rows, fairs, now, kill):
    """Resting orders: fill from trades, reprice on a fair-price drop, cancel at the start or on the kill switch.
    Every order before its start: refresh the sharp fair (the close) and CLV."""
    for r in rows.values():
        tip = S.ts(r["commence"])
        f = fairs.get((r["event_id"], r["market"], r["player"], r["pick"], r["point"]))
        if f is not None and now < tip:
            r["close_fair"] = round(f, 4)
        if r["status"] == "resting":
            if not fill_resting(r, now, min(now, tip)):
                continue
            if r["status"] == "resting":
                if now >= tip:
                    r["status"] = "cancelled at start"
                    act(now, r, "cancel", reason="start", filled=int(r["filled"]), qty=int(r["qty"]))
                elif kill:
                    r["status"], r["note"] = "cancelled", "kill switch"
                    act(now, r, "cancel", reason="kill switch", filled=int(r["filled"]))
                elif f is not None:
                    lim = limit_price(f)
                    if lim is None:
                        r["status"], r["note"] = "cancelled", "fair price moved"
                        act(now, r, "cancel", reason="fair price moved", fair=round(f, 4))
                    elif lim < _f(r["limit"]):
                        act(now, r, "reprice", old=_f(r["limit"]), new=lim, fair=round(f, 4))
                        r["limit"] = lim
        if int(r["filled"] or 0) and _f(r.get("avg_cost")):
            r["clv"] = round(100 * (_f(r["close_fair"]) / _f(r["avg_cost"]) - 1), 2)


def grade(rows, now):
    n = 0
    for r in rows.values():
        if r.get("result") or r["status"] in ("resting",):
            continue
        tip = S.ts(r["commence"])
        if int(r["filled"] or 0) == 0:
            if now >= tip and r["status"] != "blocked":
                r["result"], r["profit"], r["graded_at"] = "unfilled", 0.0, S.iso(now)
            continue
        if now - tip < GRADE_AFTER or (r.get("graded_at") and now - S.ts(r["graded_at"]) < GRADE_EVERY):
            continue
        d = kget(f"/markets/{r['ticker']}")
        m = (d or {}).get("market") or {}
        res = m.get("result")
        if res in ("yes", "no"):
            won = res == r["side"]
            r["result"], r["payout"] = ("win" if won else "loss"), float(r["filled"]) if won else 0.0
        elif m.get("status") in ("settled", "finalized") and res:
            r["result"] = "void"
            sv = _f(m.get("settlement_value_dollars"), None)  # the YES side's value; NO gets 1 - it
            v = _f(r["avg_cost"]) if sv is None else sv if r["side"] == "yes" else 1 - sv
            r["payout"] = round(float(r["filled"]) * v, 2)
        elif now - tip > GIVE_UP:
            r["result"], r["payout"] = "no result", ""
        else:
            r["graded_at"] = S.iso(now)  # checked, not settled yet: look again in GRADE_EVERY
            r["result"] = ""
            continue
        r["graded_at"] = S.iso(now)
        r["profit"] = round(r["payout"] - _f(r["cost"]), 2) if r["payout"] != "" else ""
        act(now, r, "grade", result=r["result"], profit=r["profit"])
        n += 1
    return n


# ---------------------------------------------------------------- one run per scanner poll
def run(batch, now=None, kalshi=None):
    """Called by stale_lines.poll() with every event it scanned: [(odds event, sport, kind, quotes)]."""
    now = now or time.time()
    with locked():
        return _run(batch, now, kalshi)


def _run(batch, now, kalshi):
    rows = load()
    kill = killed()
    if kill:  # paused: no market or odds pulls and no new orders; resting orders are cancelled, filled ones graded
        manage(rows, {}, now, kill)
        g = grade(rows, now)
        if rows:
            save(rows)
        STATE.update(last_run=S.iso(now), error=None, matched_events=0, kalshi_events=0)
        if g:
            S.log(f"kalshi paper (paused): {g} graded")
        return []
    if kalshi is None:  # live: pull Kalshi's open markets, the extra sports and Pinnacle's alternate lines
        kalshi = {}
        batch = list(batch) + extra_batch(kalshi, now)
        need = {game_key(sp) for _, sp, _, _ in batch if sp in GAME_SERIES or sp in H2H_SERIES}
        if any(k == "prop" for _, _, k, _ in batch):
            need |= set(PROP_SERIES) | {"KXNBAGAME"}
        for s in sorted(need - set(kalshi)):
            kalshi[s] = open_markets(s) or []
        # ladders only for sports with a matched game (saves Kalshi calls for empty leagues)
        for sp in sorted({sp for oe, sp, _, _ in batch if sp in GAME_SERIES and event_match(oe, sp, kalshi)}):
            for s in game_series(sp):
                if s not in kalshi:
                    kalshi[s] = open_markets(s) or []
        fetch_alts(batch, kalshi, now)
    STATE["kalshi_events"] = sum(len(games_index(v)) for s, v in kalshi.items()
                                 if s.endswith("GAME") or s in H2H_SERIES.values())
    fairs = {}
    for ev_, sport, kind, q in batch:
        sharp = q.get(S.PROP_SHARP if kind == "prop" else S.GAME_SHARP) or {}
        if kind != "prop":
            sharp = with_alts(sharp, ev_["id"])
        for r in rows.values():
            if r["event_id"] == ev_["id"]:
                pt = None if r["point"] in ("", None) else round(float(r["point"]), 1)
                f = fair(sharp, (r["market"], r["player"], r["pick"], pt), now)
                if f is not None:
                    fairs[(r["event_id"], r["market"], r["player"], r["pick"], r["point"])] = f
    manage(rows, fairs, now, kill)
    rk = risk(rows, now)
    plays = {(r["event_id"], r["market"], r["player"], r["pick"]) for r in rows.values()}
    placed = []
    for c in sorted(candidates(batch, kalshi, now), key=lambda c: -c["ask_ev"]):
        p = (c["event"]["id"], c["key"][0], c["key"][1], c["key"][2])
        if p in plays or f"{c['m']['ticker']}|{c['side']}" in rows:
            continue
        plays.add(p)
        placed.append(place(rows, c, rk, now))
    g = grade(rows, now)
    save(rows)
    STATE.update(last_run=S.iso(now), error=None)
    if placed or g:
        S.log(f"kalshi paper: {len([r for r in placed if r['status'] != 'blocked'])} orders, "
              f"{len([r for r in placed if r['status'] == 'blocked'])} blocked, {g} graded")
    return placed


# ---------------------------------------------------------------- dashboard
def summarise(rs, now):
    """One breakdown row: filled orders in a group -> record, cost, P/L, ROI on cost, CLV (as on the summary tiles)."""
    g = [r for r in rs if r.get("result") in ("win", "loss", "void")]
    w, l, v = (sum(r["result"] == k for r in g) for k in ("win", "loss", "void"))
    cost, pl = sum(_f(r["cost"]) for r in g), sum(_f(r["profit"]) for r in g)
    clv = [_f(r["clv"]) for r in rs if r.get("clv") not in ("", None) and S.ts(r["commence"]) <= now]
    return {"n": len(rs), "graded": len(g), "open": sum(not r.get("result") for r in rs), "void": v,
            "record": f"{w}-{l}", "staked": round(cost, 2), "pl": round(pl, 2),
            "roi": round(100 * pl / cost, 1) if cost else None,
            "avg_ev": round(sum(_f(r["ask_ev"]) for r in rs) / len(rs), 2) if rs else None,
            "with_close": len(clv), "avg_clv": round(sum(clv) / len(clv), 2) if clv else None,
            "beat_close": round(100 * sum(c > 0 for c in clv) / len(clv), 1) if clv else None}


def fill_type(r):
    taker, n = int(r["taker_qty"] or 0), int(r["filled"] or 0)
    return "Taker only" if taker >= n else "Resting only" if taker == 0 else "Taker + resting"


def price_band(r):
    p = _f(r["avg_cost"]) or _f(r["limit"])
    return "Under 20¢" if p < 0.2 else "20–40¢" if p < 0.4 else "40–60¢" if p < 0.6 else "60–80¢" if p < 0.8 else "80¢+"


def breakdown(filled, now):
    """Filled orders by sport and market (as the stale-line log), by Kalshi side, by how they filled and by price
    (Thomas, 2026-12-17). Sorted by filled orders, most first."""
    def by(key):
        groups = {}
        for r in filled:
            groups.setdefault(key(r), []).append(r)
        return sorted([dict(group=k, **summarise(g, now)) for k, g in groups.items()], key=lambda x: (-x["n"], x["group"]))
    market = by(lambda r: (r["sport"], r["market"]))
    for x in market:
        x["sport"], x["market"] = x.pop("group")
    order = ["Under 20¢", "20–40¢", "40–60¢", "60–80¢", "80¢+"]
    return {"by_market": market, "by_side": by(lambda r: r["side"].upper()), "by_fill": by(fill_type),
            "by_price": sorted(by(price_band), key=lambda x: order.index(x["group"]))}


def view(now=None):
    now = now or time.time()
    rows = list(load().values())
    rk = risk({r["id"]: r for r in rows}, now)
    rk.pop("exposure")
    real = [r for r in rows if r["status"] != "blocked"]
    filled = [r for r in real if int(r["filled"] or 0)]
    g = [r for r in filled if r.get("result") in ("win", "loss", "void")]
    w, l = sum(r["result"] == "win" for r in g), sum(r["result"] == "loss" for r in g)
    cost = sum(_f(r["cost"]) for r in g)
    pl = sum(_f(r["profit"]) for r in g)
    clv = [_f(r["clv"]) for r in filled if r.get("clv") not in ("", None) and S.ts(r["commence"]) <= now]
    summary = {"orders": len(real), "blocked": len(rows) - len(real), "filled": len(filled),
               "resting": sum(r["status"] == "resting" for r in real),
               "fill_rate": round(100 * len(filled) / len(real), 1) if real else None,
               "taker_contracts": sum(int(r["taker_qty"] or 0) for r in real),
               "maker_contracts": sum(int(r["maker_qty"] or 0) for r in real),
               "graded": len(g), "record": f"{w}-{l}", "staked": round(cost, 2), "pl": round(pl, 2),
               "roi": round(100 * pl / cost, 1) if cost else None,
               "avg_clv": round(sum(clv) / len(clv), 2) if clv else None, "with_close": len(clv),
               "beat_close": round(100 * sum(c > 0 for c in clv) / len(clv), 1) if clv else None}
    acts = []
    if os.path.exists(ACTIONS):
        with open(ACTIONS, encoding="utf-8") as f:
            acts = [json.loads(x) for x in f.readlines()[-300:] if x.strip()]
    return {"paper": True, "state": STATE, "risk": rk, "summary": summary, **breakdown(filled, now),
            "rules": {"min_ev": 100 * MIN_EV, "kelly": KELLY_MULT, "game_cap_pct": 100 * GAME_CAP,
                      "daily_loss_pct": 100 * DAILY_LOSS, "taker_fee": TAKER, "maker_fee": MAKER},
            "orders": sorted(rows, key=lambda r: r["placed_at"], reverse=True)[:1000], "actions": acts[::-1]}


if __name__ == "__main__":  # python kalshi_bot.py pause | resume | reset | status
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "pause":
        set_kill(True)
    elif cmd == "resume":
        set_kill(False)
    elif cmd == "reset":
        try:
            print("archived to", reset())
        except RuntimeError as e:
            sys.exit(str(e))
    elif cmd != "status":
        sys.exit("usage: python kalshi_bot.py pause | resume | reset | status")
    rk = risk(load(), time.time())
    print(json.dumps({k: rk[k] for k in ("killed", "bankroll", "start", "pl", "open_exposure")}),
          f"orders={len(load())}")
