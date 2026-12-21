"""Kalshi's own data for the pre-game exchange-lag test (public GETs only, no credentials):
settled game events (results) for NBA, NHL, NCAAB and NFL, matched to the Odds API games of pull_pregame.py, and
1-minute candlesticks (yes bid / ask) for both team markets over the last 2 hours before each start.
Usage: python fetch_kalshi.py   (reads OUT/events_<sport>.json, writes OUT/kalshi_games.json and OUT/kalshi_candles.jsonl.gz)"""
import gzip, json, os, re, threading, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

OUT = os.environ.get("XLAG_OUT", "/mnt/project-files/exchange-lag/data")
KB = "https://api.elections.kalshi.com/trade-api/v2"
SERIES = {"basketball_nba": "KXNBAGAME", "icehockey_nhl": "KXNHLGAME", "basketball_ncaab": "KXNCAAMBGAME",
          "americanfootball_nfl": "KXNFLGAME"}
LO, HI = datetime(2026, 12, 7, tzinfo=timezone.utc).timestamp(), datetime(2026, 12, 24, tzinfo=timezone.utc).timestamp()
_lock, _last = threading.Lock(), [0.0]


def kget(path):
    for i in range(8):
        with _lock:
            w = 0.08 - (time.time() - _last[0])
            if w > 0:
                time.sleep(w)
            _last[0] = time.time()
        try:
            req = urllib.request.Request(KB + path, headers={"Accept": "application/json", "User-Agent": "research (read-only)"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                time.sleep(2 * (i + 1)); continue
            return None
        except Exception:
            time.sleep(3)
    return None


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def simple(s):
    s = s.lower().replace("&", "and").replace("st.", "st").replace("'", "").replace("’", "")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def settled_events(series):
    out, cur = [], ""
    for _ in range(40):
        d = kget(f"/events?series_ticker={series}&with_nested_markets=true&limit=200&min_close_ts={int(LO)}"
                 + (f"&cursor={cur}" if cur else ""))
        if not d:
            break
        out += d.get("events") or []
        cur = d.get("cursor") or ""
        if not cur or not d.get("events"):
            break
    return out


def match(sport, oevs, kevs):
    """Odds API event id -> {event, series, tip, markets {odds team name: (ticker, result)}}."""
    by_day = {}
    for e in kevs:
        ms = [m for m in e.get("markets") or [] if m.get("yes_sub_title")]
        if len(ms) != 2:
            continue
        tip = ts(ms[0]["expected_expiration_time"]) - 3 * 3600
        by_day.setdefault(datetime.fromtimestamp(tip - 6 * 3600, timezone.utc).date(), []).append((tip, e, ms))
    out = {}
    for oid, o in oevs.items():
        c = ts(o["commence"])
        cands = by_day.get(datetime.fromtimestamp(c - 6 * 3600, timezone.utc).date(), [])
        best = None
        for tip, e, ms in cands:
            names = {}
            for team in (o["home"], o["away"]):
                st = simple(team)
                hit = [m for m in ms if st.startswith(simple(m["yes_sub_title"])) or simple(m["yes_sub_title"]).startswith(st)]
                if len(hit) == 1:
                    names[team] = hit[0]
            if len(names) == 2 and names[o["home"]]["ticker"] != names[o["away"]]["ticker"] and abs(tip - c) < 4 * 3600:
                if best is None or abs(tip - c) < abs(best[0] - c):
                    best = (tip, e, names)
        if best:
            tip, e, names = best
            out[oid] = {"event": e["event_ticker"], "series": SERIES[sport], "commence": o["commence"],
                        "markets": {t: (m["ticker"], m.get("result") or "") for t, m in names.items()}}
    return out


def candles(series, ticker, a, b):
    d = kget(f"/series/{series}/markets/{ticker}/candlesticks?start_ts={int(a)}&end_ts={int(b)}&period_interval=1")
    rows = []
    for c in (d or {}).get("candlesticks") or []:
        yb, ya = c.get("yes_bid") or {}, c.get("yes_ask") or {}
        def px(x):
            v = x.get("close_dollars", x.get("close"))
            try:
                v = float(v)
            except (TypeError, ValueError):
                return None
            return v / 100 if v > 1.5 else v
        rows.append([c.get("end_period_ts"), px(yb), px(ya), c.get("volume_fp", c.get("volume"))])
    return rows


def main():
    games = {}
    for sport, series in SERIES.items():
        p = os.path.join(OUT, f"events_{sport}.json")
        if not os.path.exists(p):
            continue
        oevs = json.load(open(p))
        kevs = settled_events(series)
        m = match(sport, oevs, kevs)
        print(f"{sport}: odds events {len(oevs)}, Kalshi events {len(kevs)}, matched {len(m)}", flush=True)
        for oid, g in m.items():
            games[oid] = dict(g, sport=sport)
    json.dump(games, open(os.path.join(OUT, "kalshi_games.json"), "w"))
    jobs = []
    for oid, g in games.items():
        c = ts(g["commence"])
        for team, (tk, _) in g["markets"].items():
            jobs.append((oid, team, g["series"], tk, c - 130 * 60, c + 10 * 60))

    def job(j):
        oid, team, series, tk, a, b = j
        return {"id": oid, "team": team, "ticker": tk, "c": candles(series, tk, a, b)}

    with ThreadPoolExecutor(8) as ex, gzip.open(os.path.join(OUT, "kalshi_candles.jsonl.gz"), "wt") as f:
        for i, r in enumerate(ex.map(job, jobs)):
            f.write(json.dumps(r, separators=(",", ":")) + "\n")
            if i % 200 == 0:
                print(i, "/", len(jobs), flush=True)
    print("done", len(jobs))


if __name__ == "__main__":
    main()
