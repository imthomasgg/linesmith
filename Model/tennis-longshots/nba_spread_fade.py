"""Paper log: fade big pre-game Kalshi NBA spread orders that put Kalshi 2+ pts above FanDuel (Thomas, 2026-12-10).

Paper only: no bets, no alerts. Runs as two threads inside the dashboard (start()); view() feeds /api/nba_fade.
Backtest (Oct 20 - Dec 9 2026, found after looking at the copy results, 1 cell of ~300): 26 bets, 15-11, +12% at +1c
(an earlier count of 13-4 / +49% read same-second fills in an arbitrary order).

Same rule as the backtest (research/nba_kalshi, analyze.py / fade_25k.py):
- Order = consecutive fills in one KXNBASPREAD market, same taker side, same second. $ = what the taker paid.
- Market "TEAM over N.5": YES backs TEAM -N.5, NO backs the other team +N.5.
- Pre-game = 24 h before ESPN's scheduled tip up to it (fallback: Odds API commence_time - 10 min). $25,000+.
- FanDuel = latest stored spread snapshot at/before the order (we poll The Odds API every 5 minutes, 1 credit a call,
  like the backtest's 5-minute historical grid); its line for the backed team must equal the Kalshi point.
- gap = order's worst fill price (backed side) - FanDuel no-vig of the backed side; qualify gap >= 2c and gap > the
  gap at the previous order. One bet per game and backed team (first qualifying order).
- Kalshi fade = first opposite-side trade in the same market 30 s+ after the order; paper price +1c plus the taker
  fee 0.07 P (1-P). Skipped outside 3-97c. Settled on the market result.
- FanDuel fade = the other team's spread at the first snapshot 60 s+ after the order (before tip); settled on the
  ESPN final score (a push returns the stake).
- CLV (Thomas, 2026-12-17; recorded, not part of the rule): Kalshi = the last trade before ESPN's scheduled tip, in
  the faded side's terms, / our cost (price +1c + fee) - 1. FanDuel = the last snapshot before that tip, devigged, x
  our price - 1, at our line only (a moved line keeps its close line and no CLV %).
Games are processed once, 45+ minutes after tip, from Kalshi's public trade history; settlement follows."""
import csv, json, os, sys, threading, time, traceback, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
TRACK = os.path.join(HERE, "tracking")
SNAP = os.path.join(TRACK, "nba_fd_spreads.jsonl")
CSV = os.path.join(TRACK, "nba_spread_fade.csv")
STATE = os.path.join(TRACK, "nba_spread_fade_state.json")
LOG = os.path.join(TRACK, "nba_spread_fade.log")
KALSHI = "https://api.elections.kalshi.com/trade-api/v2"
ODDS = "https://api.the-odds-api.com/v4/sports/basketball_nba/odds"
ESPN = "https://site.web.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
MIN_USD, GAP, SLIP, FEE = 25000, 0.02, 0.01, 0.07
SNAP_EVERY, SWEEP_EVERY = 300, 600
COLS = ["game", "tip", "market", "strike", "order_time", "min_to_tip", "order_side", "backed", "faded", "usd",
        "k_before", "k_after", "fd_line", "fd_price", "fd_novig", "gap", "snap_age_s",
        "fade_price", "fade_time", "fd_fade_line", "fd_fade_price", "kalshi_result", "fade_won", "pl_kalshi",
        "final", "fd_fade_result", "pl_fd", "k_close", "clv_kalshi", "fd_close_line", "fd_close_price", "clv_fd"]

NICK = {"ATL": "hawks", "BOS": "celtics", "BKN": "nets", "BRK": "nets", "CHA": "hornets", "CHO": "hornets",
        "CHI": "bulls", "CLE": "cavaliers", "DAL": "mavericks", "DEN": "nuggets", "DET": "pistons", "GSW": "warriors",
        "HOU": "rockets", "IND": "pacers", "LAC": "clippers", "LAL": "lakers", "MEM": "grizzlies", "MIA": "heat",
        "MIL": "bucks", "MIN": "timberwolves", "NOP": "pelicans", "NYK": "knicks", "OKC": "thunder", "ORL": "magic",
        "PHI": "76ers", "PHX": "suns", "PHO": "suns", "POR": "blazers", "SAC": "kings", "SAS": "spurs",
        "TOR": "raptors", "UTA": "jazz", "WAS": "wizards"}
MON = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]


def log(s):
    os.makedirs(TRACK, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {s}\n")


def http(url, headers=None):
    for i in range(4):
        try:
            req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0",
                                                       **(headers or {})})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                time.sleep(5 * (i + 1)); continue
            log(f"HTTP {e.code} {url.split('?')[0]}"); return None
        except Exception as e:
            log(f"{type(e).__name__}: {e} {url.split('?')[0]}"); time.sleep(5)
    return None


def kget(path):
    wait = 0.25 - (time.time() - kget.last)
    if wait > 0:
        time.sleep(wait)
    kget.last = time.time()
    return http(KALSHI + path)
kget.last = 0


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def iso(u):
    return datetime.fromtimestamp(u, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def nick(name):
    return str(name).split()[-1].lower()


def dec(am):
    am = float(am)
    return 1 + (am / 100 if am > 0 else 100 / -am)


def novig(a, b):
    ia, ib = 1 / dec(a), 1 / dec(b)
    return ia / (ia + ib)


def et_date(u):
    """US Eastern calendar date (Kalshi's event date) without zoneinfo: EDT 2nd Sun Mar - 1st Sun Nov."""
    d = datetime.fromtimestamp(u, timezone.utc)
    y = d.year
    m3 = datetime(y, 3, 8, tzinfo=timezone.utc); dst0 = m3 + timedelta(days=(6 - m3.weekday()) % 7, hours=7)
    n1 = datetime(y, 11, 1, tzinfo=timezone.utc); dst1 = n1 + timedelta(days=(6 - n1.weekday()) % 7, hours=6)
    return d - timedelta(hours=4 if dst0 <= d < dst1 else 5)


def event_ticker(away, home, tip):
    d = et_date(tip)
    return f"KXNBASPREAD-{d:%y}{MON[d.month - 1]}{d:%d}{away}{home}"


def code_of(nk):
    for c, n in NICK.items():
        if n == nk:
            return c
    return None


# ---------------------------------------------------------------- FanDuel snapshots (The Odds API)
def odds_key():
    k = os.environ.get("ODDS_API_KEY")
    if not k:
        p = os.path.expanduser("~/.config/nfl/odds_api_key")
        k = open(p).read().strip() if os.path.exists(p) else None
    return k


def snapshot():
    """One FanDuel spreads snapshot of every listed NBA game (1 credit). Appends to SNAP."""
    k = odds_key()
    if not k:
        log("no ODDS_API_KEY"); return None
    q = urllib.parse.urlencode({"apiKey": k, "regions": "us", "bookmakers": "fanduel", "markets": "spreads",
                                "oddsFormat": "american"})
    d = http(f"{ODDS}?{q}")
    if d is None:
        return None
    now = int(time.time())
    games = []
    for e in d:
        sp = {}
        for b in e.get("bookmakers") or []:
            if b.get("key") != "fanduel":
                continue
            for m in b.get("markets") or []:
                if m.get("key") == "spreads":
                    for o in m.get("outcomes") or []:
                        if o.get("point") is not None and o.get("price") is not None:
                            sp[nick(o["name"])] = [float(o["point"]), float(o["price"])]
        games.append({"home": nick(e["home_team"]), "away": nick(e["away_team"]), "tip": int(ts(e["commence_time"])),
                      "sp": sp})
    rec = {"t": now, "games": games}
    os.makedirs(TRACK, exist_ok=True)
    with open(SNAP, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, separators=(",", ":")) + "\n")
    return rec


def load_snaps():
    out = []
    if os.path.exists(SNAP):
        with open(SNAP, encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except Exception:
                    pass
    out.sort(key=lambda r: r["t"])
    return out


def game_series(snaps, away, home, tip=None):
    """[(t, tip, {nick: [point, price]})] for one game, pre-tip snapshots only. tip: keep only that game when the
    same matchup is listed again (it would otherwise sit after this game in each snapshot and be read as its line)."""
    ser = []
    for s in snaps:
        for g in s["games"]:
            if g["home"] == home and g["away"] == away and s["t"] < g["tip"] and (tip is None or abs(g["tip"] - tip) < 6 * 3600):
                ser.append((s["t"], g["tip"], g["sp"]))
    return ser


# ---------------------------------------------------------------- Kalshi
def markets(event):
    d = kget(f"/markets?event_ticker={event}&limit=200")
    return (d or {}).get("markets") or []


def trades(ticker, t_from, t_to):
    out, cur = [], ""
    for _ in range(200):
        d = kget(f"/markets/trades?ticker={ticker}&limit=1000&min_ts={int(t_from)}&max_ts={int(t_to)}" +
                 (f"&cursor={cur}" if cur else ""))
        if d is None:
            return None
        for t in d.get("trades") or []:
            out.append((ts(t["created_time"]), float(t["count_fp"]), float(t["yes_price_dollars"]), t["taker_side"]))
        cur = d.get("cursor")
        if not cur or not d.get("trades"):
            break
    out.reverse()  # the API lists newest first; keep the fill sequence within a second
    out.sort(key=lambda x: x[0])
    return out


def build_orders(tr):
    """(time, side, usd, p_after, p_before, i, j) per order; prices in the order's own side's terms.
    Fills of one order share a timestamp and Kalshi lists them in no price order, so p_after = the order's worst
    (marginal) fill and p_before = the previous order's worst fill."""
    out, i, prev = [], 0, None
    while i < len(tr):
        u, c, yp, side = tr[i]
        usd, j, ps = 0.0, i, []
        while j < len(tr) and int(tr[j][0]) == int(u) and tr[j][3] == side:
            usd += tr[j][1] * (tr[j][2] if side == "yes" else 1 - tr[j][2]); ps.append(tr[j][2]); j += 1
        last = max(ps) if side == "yes" else min(ps)
        conv = (lambda p: p) if side == "yes" else (lambda p: 1 - p)
        out.append((u, side, usd, conv(last), None if prev is None else conv(prev), i, j))
        prev = last; i = j
    return out


def k_close(tr, side, tip):
    """The faded side's last traded price before tip ('-' if none). side = the big order's (backed) taker side."""
    last = None
    for v, c, yp, s in tr:
        if v < tip:
            last = yp
    return "-" if last is None else round(last if side == "no" else 1 - last, 4)


def clv_kalshi(close, fade_price):
    """CLV in %: Kalshi's last price before tip over what the fade cost us (+1c and the fee). '' if not a bet."""
    if _f(close) is None or fade_price in ("", None) or not (0.03 <= float(fade_price) <= 0.97):
        return ""
    return round(100 * (float(close) / cost(fade_price) - 1), 2)


def fd_close(snaps, r):
    """FanDuel's last pre-tip quote for the faded team: (line, price, CLV % or '' if the line moved), or None."""
    ev = r["game"].split("-", 1)[1]
    away, home, tip = NICK.get(ev[7:10]), NICK.get(ev[10:13]), ts(r["tip"])
    last = None
    for s in snaps:
        if s["t"] >= tip:
            break
        for g in s["games"]:
            if g["away"] == away and g["home"] == home and abs(g["tip"] - tip) < 6 * 3600:
                f, b = g["sp"].get(NICK[r["faded"]]), g["sp"].get(NICK[r["backed"]])
                if f and b:
                    last = (f, b)
    if last is None:
        return None
    (fl, fp), (bl, bp) = last
    same = abs(fl - float(r["fd_fade_line"])) < 1e-9 and abs(fl + bl) < 1e-9
    return fl, fp, round(100 * (novig(fp, bp) * dec(r["fd_fade_price"]) - 1), 2) if same else ""


def espn_tips(tip_u):
    """{(away nick, home nick): scheduled tip} from ESPN for the game's US date (the backtest's tip source)."""
    j = http(f"{ESPN}?dates={et_date(tip_u):%Y%m%d}") or {}
    out = {}
    for e in j.get("events") or []:
        comp = (e.get("competitions") or [{}])[0]
        side = {c.get("homeAway"): nick((c.get("team") or {}).get("displayName", "")) for c in comp.get("competitors") or []}
        if "home" in side and "away" in side and e.get("date"):
            out[(side["away"], side["home"])] = ts(e["date"])
    return out


def signals(event, mkts, tr_by, ser, away, home, tip=None):
    """Apply the backtest rule to one game. Returns rows (unsettled)."""
    if not ser:
        return []
    tip = tip or ser[-1][1]
    cands = []
    for m in mkts:
        tk = m["ticker"]
        mteam = tk.rsplit("-", 1)[-1].rstrip("0123456789")
        strike = m.get("floor_strike")
        tr = tr_by.get(tk) or []
        if strike is None or mteam not in (away, home):
            continue
        for u, side, usd, pa, pb, i, j in build_orders(tr):
            if not (tip - 24 * 3600 <= u < tip) or usd < MIN_USD:
                continue
            cands.append((u, tk, mteam, float(strike), side, usd, pa, pb, j, tr))
    cands.sort(key=lambda c: c[0])
    rows, used = [], set()
    for u, tk, mteam, strike, side, usd, pa, pb, j, tr in cands:
        other = home if mteam == away else away
        back = mteam if side == "yes" else other
        fade = other if back == mteam else mteam
        point = -strike if back == mteam else strike
        if (event, back) in used:
            continue
        L0 = [s for s in ser if s[0] <= u]
        if not L0 or u - L0[-1][0] > 600:
            continue
        sp = L0[-1][2]
        b, f = sp.get(NICK[back]), sp.get(NICK[fade])
        if not b or not f or abs(b[0] - point) > 1e-9:
            continue
        nv = novig(b[1], f[1])
        ga, gb = pa - nv, (None if pb is None else pb - nv)
        if not (ga >= GAP - 1e-9 and (gb is None or ga > gb + 1e-12)):
            continue
        used.add((event, back))
        fill = next(((v, (yp if side == "no" else 1 - yp)) for v, c, yp, s in tr[j:] if v >= u + 30 and s != side), None)
        L1 = next((s for s in ser if s[0] >= u + 60), None)
        ff = L1[2].get(NICK[fade]) if L1 else None
        rows.append({"game": event, "tip": iso(tip), "market": tk, "strike": strike, "order_time": iso(u),
                     "min_to_tip": round((u - tip) / 60), "order_side": side, "backed": back, "faded": fade,
                     "usd": round(usd), "k_before": "" if pb is None else round(pb, 4), "k_after": round(pa, 4),
                     "fd_line": b[0], "fd_price": b[1], "fd_novig": round(nv, 4), "gap": round(ga, 4),
                     "snap_age_s": int(u - L0[-1][0]),
                     "fade_price": "" if not fill else round(fill[1], 4), "fade_time": "" if not fill else iso(fill[0]),
                     "fd_fade_line": ff[0] if ff else "", "fd_fade_price": ff[1] if ff else "",
                     "kalshi_result": "", "fade_won": "", "pl_kalshi": "", "final": "", "fd_fade_result": "", "pl_fd": ""})
        if fill:
            rows[-1]["k_close"] = k_close(tr, side, tip)
            rows[-1]["clv_kalshi"] = clv_kalshi(rows[-1]["k_close"], rows[-1]["fade_price"])
    return rows


def cost(p, slip=SLIP):
    """What a Kalshi fade at price p costs a contract: +1c and the taker fee 0.07 P (1-P)."""
    return float(p) + slip + FEE * float(p) * (1 - float(p))


def pl_kalshi(p, won, slip=SLIP):
    if p in ("", None) or not (0.03 <= float(p) <= 0.97):
        return ""
    c = cost(p, slip)
    return round((1 - c) / c if won else -1.0, 4)


def espn_final(away, home, tip):
    d = et_date(tip)
    j = http(f"{ESPN}?dates={d:%Y%m%d}")
    for e in (j or {}).get("events") or []:
        comp = (e.get("competitions") or [{}])[0]
        if not ((comp.get("status") or {}).get("type") or {}).get("completed"):
            continue
        sc = {}
        for c in comp.get("competitors") or []:
            sc[nick((c.get("team") or {}).get("displayName", ""))] = (c.get("homeAway"), int(float(c.get("score") or 0)))
        if NICK[away] in sc and NICK[home] in sc:
            return {away: sc[NICK[away]][1], home: sc[NICK[home]][1]}
    return None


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
        return {"done": {}, "last_sweep": 0}


def save_state(s):
    tmp = STATE + ".tmp"
    json.dump(s, open(tmp, "w", encoding="utf-8")); os.replace(tmp, STATE)


def sweep(now=None):
    """Process finished games (45+ min after tip, within 2 days) once, then settle open rows."""
    now = now or time.time()
    st, rows = load_state(), load_rows()
    snaps = load_snaps()
    games = {}
    for s in snaps:
        for g in s["games"]:
            if now - 2 * 86400 < g["tip"] < now - 45 * 60:
                games[(g["away"], g["home"])] = g["tip"]
    for (an, hn), tip in games.items():
        away, home = code_of(an), code_of(hn)
        if not away or not home:
            continue
        ev = event_ticker(away, home, tip)
        if ev in st["done"]:
            continue
        mk = markets(ev)
        if not mk:
            if now - tip > 6 * 3600:
                st["done"][ev] = "no kalshi event"
            continue
        ser = game_series(snaps, an, hn, tip)
        tr_by = {}
        ok = True
        for m in mk:
            t = trades(m["ticker"], tip - 25 * 3600, tip + 30 * 60)
            if t is None:
                ok = False; break
            tr_by[m["ticker"]] = t
        if not ok:
            continue
        sched = espn_tips(tip).get((an, hn), tip - 600)  # Odds API commence_time runs ~10 min after
        new = signals(ev, mk, tr_by, ser, away, home, tip=sched)
        rows += new
        st["done"][ev] = len(new)
        log(f"{ev}: {len(mk)} markets, {len(ser)} FanDuel snapshots, {len(new)} bets")
    # closing prices (CLV), then settle
    for r in rows:
        if r.get("k_close", "") == "" and r["fade_price"] != "" and now > ts(r["tip"]):  # rows logged before CLV
            t = trades(r["market"], ts(r["order_time"]), ts(r["tip"]))
            if t is not None:
                r["k_close"] = k_close(t, r["order_side"], ts(r["tip"]))
                r["clv_kalshi"] = clv_kalshi(r["k_close"], r["fade_price"])
        if r.get("fd_close_line", "") == "" and r["fd_fade_line"] != "" and now > ts(r["tip"]):
            c = fd_close(snaps, r)
            r["fd_close_line"], r["fd_close_price"], r["clv_fd"] = c if c else ("-", "", "")
        if r["kalshi_result"] == "":
            m = (kget(f"/markets/{r['market']}") or {}).get("market") or {}
            if m.get("result") in ("yes", "no"):
                won = m["result"] != r["order_side"]
                r["kalshi_result"], r["fade_won"] = m["result"], "1" if won else "0"
                r["pl_kalshi"] = pl_kalshi(r["fade_price"], won)
        if r["final"] == "" and r["fd_fade_line"] != "":
            ev = r["game"].split("-", 1)[1]
            away, home = ev[7:10], ev[10:13]
            fin = espn_final(away, home, ts(r["tip"]))
            if fin:
                r["final"] = f"{fin[away]}-{fin[home]}"
                fade, back = r["faded"], r["backed"]
                m = fin[fade] - fin[back] + float(r["fd_fade_line"])
                res = "push" if abs(m) < 1e-9 else ("won" if m > 0 else "lost")
                r["fd_fade_result"] = res
                r["pl_fd"] = 0.0 if res == "push" else round(dec(r["fd_fade_price"]) - 1 if res == "won" else -1.0, 4)
    save_rows(rows)
    st["last_sweep"] = now
    save_state(st)


def snap_loop():
    while True:
        try:
            snapshot()
        except Exception:
            log("snapshot error: " + traceback.format_exc().strip().splitlines()[-1])
        t = time.time(); time.sleep(((t - 36) // SNAP_EVERY + 1) * SNAP_EVERY + 36 - t)  # like the historical grid: hh:m0:36 / hh:m5:36


def sweep_loop():
    while True:
        try:
            sweep()
        except Exception:
            log("sweep error: " + traceback.format_exc().strip().splitlines()[-1])
        time.sleep(SWEEP_EVERY)


def start():
    os.makedirs(TRACK, exist_ok=True)
    log("start")
    threading.Thread(target=snap_loop, daemon=True, name="nba_fd_snap").start()
    threading.Thread(target=sweep_loop, daemon=True, name="nba_spread_fade").start()


# ---------------------------------------------------------------- dashboard
def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def view():
    rows = load_rows()
    k = [r for r in rows if _f(r.get("pl_kalshi")) is not None]
    fd = [r for r in rows if r.get("fd_fade_result") in ("won", "lost", "push")]
    alive = os.path.exists(SNAP) and time.time() - os.path.getmtime(SNAP) < 900
    pk = sum(_f(r["pl_kalshi"]) for r in k)
    pf = sum(_f(r["pl_fd"]) or 0 for r in fd)
    ck = [x for x in (_f(r.get("clv_kalshi")) for r in rows) if x is not None]
    cf = [x for x in (_f(r.get("clv_fd")) for r in rows) if x is not None]
    clv = lambda xs: {"with_close": len(xs), "avg_clv": round(sum(xs) / len(xs), 2) if xs else None,
                      "beat_close": round(100 * sum(x > 0 for x in xs) / len(xs), 1) if xs else None}
    return {"running": alive, "bets": len(rows), "open": sum(1 for r in rows if r["kalshi_result"] == ""),
            "kalshi": {"n": len(k), "w": sum(r["fade_won"] == "1" for r in k), "units": round(pk, 2),
                       "roi": round(100 * pk / len(k), 1) if k else None,
                       "implied": round(100 * sum(_f(r["fade_price"]) for r in k) / len(k), 1) if k else None, **clv(ck)},
            "fanduel": {"n": len(fd), "w": sum(r["fd_fade_result"] == "won" for r in fd),
                        "p": sum(r["fd_fade_result"] == "push" for r in fd), "units": round(pf, 2),
                        "roi": round(100 * pf / len(fd), 1) if fd else None, **clv(cf)},
            "games_checked": len(load_state().get("done", {})),
            "rows": rows[::-1][:200]}


if __name__ == "__main__":
    if "--snap" in sys.argv:
        print(json.dumps(snapshot())[:2000])
    elif "--sweep" in sys.argv:
        sweep(); print(json.dumps(view())[:3000])
    else:
        start()
        while True:
            time.sleep(3600)
