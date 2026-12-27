"""Offline test for the scan times of nba_live_props (Thomas, 2026-12-27: every 20 seconds, lined up with FanDuel's updates,
no monthly cap): a night of three games on a fake clock, each with FanDuel updates of its own."""
import bisect, gzip, json, os, random, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nba_live_props as N

tmp = tempfile.mkdtemp()
N.TRACK = tmp
N.CSV, N.POLLS, N.STATE, N.LOG, N.SKIPS = (os.path.join(tmp, f) for f in ("b.csv", "polls", "st.json", "l.log", "skip.csv"))
os.environ["ODDS_API_KEY"] = "test"
N.A.alert = lambda *a: None
ts, iso = N.ts, N.iso

# ---- a pull that fails: one more try after 3 s, 10 s each at most, and the key never reaches the log
tries, naps, keep = [], [], (N.urllib.request.urlopen, N.time.sleep)


def refuse(req, timeout):
    tries.append(timeout)
    raise N.urllib.error.HTTPError(req.full_url, 503, "busy", {}, None) if len(tries) > 2 else OSError(f"no route to {req.full_url}")


N.urllib.request.urlopen, N.time.sleep = refuse, naps.append
assert N.http("https://x/odds?apiKey=SECRET1&a=b", want_headers=True) == (None, {}) and N.http("https://x/odds?apiKey=SECRET1") is None
N.urllib.request.urlopen, N.time.sleep = keep
said = open(N.LOG, encoding="utf-8").read()
assert tries == [10] * 4 and naps == [3, 3] and "SECRET1" not in said and said.count("gave up after 2 tries https://x/odds") == 2, (tries, naps, said)

# ---- when a game is scanned again
T = 1_000_000.0
assert [N.next_scan(T, T + a) - T for a in (0, 3, 22, 23, 46, 47, 71, 72, 77, 78, 92)] == [26, 26, 26, 50, 50, 75, 75, 81, 81, 88, 96]
assert N.next_scan(T, T + 93) == T + 113 and N.next_scan(T, T + 900) == T + 920      # long overdue: every 20 s
assert N.next_scan(None, T) == T + 20                                                  # no FanDuel price at all
q = lambda age: {"Over": (100, age), "Under": (-120, age)}
assert N.fd_update({1: {"q": {"fanduel": q(40), "draftkings": q(2)}}, 2: {"q": {"fanduel": q(12)}}}, T) == T - 12
assert N.fd_update({1: {"q": {"draftkings": q(2)}}, 2: {"q": {"fanduel": q(None)}}}, T) is None

# ---- a night: three games, FanDuel updates 66 to 84 s apart, one in 14 skipped, DraftKings about every 40 s
random.seed(4)
TIP = ts("2026-12-29T00:10:00Z")
GAMES = {"a": ("Boston Celtics", "Utah Jazz", "UTABOS"), "b": ("Denver Nuggets", "Miami Heat", "MIADEN"), "c": ("Phoenix Suns", "Los Angeles Lakers", "LALPHX")}
END, clock, calls = TIP + 600 + 7200, {"t": TIP + 600}, []


def times(step):
    out = [TIP]
    while out[-1] < END + 300:
        out.append(out[-1] + step())
    return out


UP = {(g, b): times(f) for g in GAMES for b, f in (("fanduel", lambda: random.uniform(66, 84) + (73 if random.random() < 1 / 14 else 0)),
                                                   ("draftkings", lambda: random.uniform(28, 52)))}
fail = {"odds": set(), "events": False, "kalshi": False}


def last(g, b):
    return UP[(g, b)][bisect.bisect_right(UP[(g, b)], clock["t"] - 1) - 1]


def http(url, want_headers=False):
    calls.append((clock["t"], url))
    hdr = {"x-requests-remaining": "2000000", "x-requests-last": "4" if "/odds?" in url else "0"}
    if url.startswith(N.EVENTS + "?"):
        return (None, {}) if fail["events"] else ([{"id": g, "commence_time": iso(TIP), "home_team": h, "away_team": a} for g, (h, a, _) in GAMES.items()], hdr)
    if "/odds?" in url:
        g = url.split("/events/")[1][0]
        if g in fail["odds"]:
            return None, {}
        mk = lambda b, o: {"key": b, "markets": [{"key": "player_points", "last_update": iso(last(g, b)), "outcomes": [
            {"name": s, "description": "Al Pha", "price": p, "point": 24.5} for s, p in (("Over", o), ("Under", -150))]}]}
        return {"bookmakers": [mk("fanduel", 120), mk("draftkings", 100)]}, hdr
    if url.endswith("/orderbook"):
        return {"orderbook_fp": {"yes_dollars": [["0.50", "9"]], "no_dollars": [["0.48", "9"]]}}
    if fail["kalshi"]:
        return None
    if "series_ticker=KXNBAPTS" in url:
        return {"markets": [{"ticker": f"KXNBAPTS-26DEC28{c}-X-25", "event_ticker": f"KXNBAPTS-26DEC28{c}", "yes_sub_title": "Al Pha: 25+", "floor_strike": 24.5,
                             "strike_type": "greater", "yes_bid_dollars": "0.50", "yes_ask_dollars": "0.52", "status": "active"} for _, _, c in GAMES.values()]}
    return {"markets": []}


def night(seconds):
    """The loop on the fake clock: {game: times it was scanned}, and every wait poll() asked for."""
    n, stop, waits = len(calls), clock["t"] + seconds, []
    while clock["t"] < stop:
        waits.append(N.poll(now=clock["t"]))
        clock["t"] += max(1, waits[-1])
    return {g: [t for t, u in calls[n:] if f"/events/{g}/odds?" in u] for g in GAMES}, waits, calls[n:]


N.http = http
scans, waits, asked = night(7200)
for g, s in scans.items():
    gap = [b - a for a, b in zip(s, s[1:])]
    assert 2.5 < min(gap) and max(gap) <= 28.5, (g, min(gap), max(gap))
    assert 18 <= sum(gap) / len(gap) <= 22, (g, sum(gap) / len(gap))                   # about every 20 s
    # a scan lands just after FanDuel's updates, each game's own
    late = [s[bisect.bisect_left(s, u + 1)] - u for u in UP[(g, "fanduel")] if TIP + 700 < u < END - 200]
    assert sum(late) / len(late) < 9 and sum(x <= 10 for x in late) > 0.85 * len(late), (g, sum(late) / len(late))
    late = [s[bisect.bisect_left(s, u + 1)] - u for u in UP[(g, "draftkings")] if TIP + 700 < u < END - 200]
    assert sum(late) / len(late) < 16, (g, sum(late) / len(late))
assert len({round(t) for s in scans.values() for t in s}) > len(scans["a"]) * 2         # not all three at the same moment
ev = [t for t, u in asked if u.startswith(N.EVENTS + "?")]
assert min(b - a for a, b in zip(ev, ev[1:])) >= 60 and len(ev) > 90                    # the list of games: once a minute
ka = [t for t, u in asked if "series_ticker=KXNBAPTS" in u]
assert min(b - a for a, b in zip(ka, ka[1:])) >= 5                                      # Kalshi's listing: 5 s apart or more
st = N.load_state()
assert st["used_month"] == 4 * sum(map(len, scans.values())) and not st["stopped"] and st["last_ok"] > END - 60, st
lines = [json.loads(x) for x in gzip.open(os.path.join(N.POLLS, "2026-12-28.jsonl.gz"), "rt")]
assert len(lines) == sum(map(len, scans.values())) and {x["g"] for x in lines} == {"26DEC28" + c for _, _, c in GAMES.values()}
# "the next poll" of a bet waits for FanDuel's next update, up to 2 minutes; 5 minutes later is still 5 minutes
rows = N.load_rows()
assert len(rows) == 3 and {r["still_offered"] for r in rows} == {"1"}, rows
for r in rows:
    d = ts(r["next_poll_at"]) - ts(r["logged_at"])
    assert 50 <= d <= 130 and d + float(r["quote_age_s"]) - float(r["next_age_s"]) > 60, r
    assert r["edge_5m"] == "0.122", r
B = {"logged_at": iso(T), "quote_age_s": "5"}
assert not N.reread(B, 65, T + 60) and not N.reread(B, 63, T + 60) and N.reread(B, 9, T + 60) and not N.reread(B, None, T + 60)
assert N.reread(dict(B, quote_age_s=""), 9, T + 60)

# ---- one game's odds fail: it is asked again 20 s later, the others keep their times
fail["odds"] = {"a"}; clock["t"] = N.time.time()
UP = {k: [clock["t"] - 7000 + 73 * i for i in range(300)] for k in UP}
TIP = clock["t"] - 3600; GAMES = {g: (h, a, c) for g, (h, a, c) in GAMES.items()}
day = N.game_key("X", "Y", TIP)[:7]
real, N.kalshi_props = N.kalshi_props, lambda: None if fail["kalshi"] else {day + c: {("PTS", "al pha", 24.5): {"ticker": "T", "bid": 0.50, "ask": 0.52, "status": "active", "result": ""}} for _, _, c in GAMES.values()}
N.MEM.clear(); N.save_rows([])
scans, _, _ = night(300)
assert all(b - a == 20 for a, b in zip(scans["a"], scans["a"][1:])) and len(scans["b"]) >= 13 and N.load_state()["last_ok"] > clock["t"] - 30
# all of them fail: scans go on, but it doesn't pass for a good poll
fail["odds"] = set(GAMES); night(30); ok = N.load_state()["last_ok"]
scans, _, _ = night(120)
assert all(len(s) >= 5 for s in scans.values()) and N.load_state()["last_ok"] == ok
fail["odds"] = set(); night(60)
# the events list fails: the games that are on stay on, for 10 minutes
fail["events"] = True
scans, _, asked = night(500)
assert all(len(s) > 20 for s in scans.values()) and sum(u.startswith(N.EVENTS + "?") for _, u in asked) <= 9
scans, waits, _ = night(400)
assert waits[-1] == N.FAST and not [t for s in scans.values() for t in s if t > clock["t"] - 120]
fail["events"] = False; night(60)
# Kalshi doesn't answer: nothing is paid for, and the next look is 20 s away
fail["kalshi"] = True; night(10)
scans, waits, _ = night(100)
assert set(waits) == {N.FAST} and not any(scans.values())
fail["kalshi"] = False
assert all(night(60)[0].values())
N.kalshi_props = real

# ---- the page keeps the plays of the two speeds apart
row = dict.fromkeys(N.COLS, "", ) | {"game": "26DEC26UTABOS", "tip": "2026-12-27T00:40:00Z", "book": "fanduel", "stat": "PTS", "side": "Over", "american": "120", "decimal": "2.2", "edge": "0.1"}
N.save_rows([dict(row, logged_at="2026-12-27T03:00:00Z", result="won", pl="1.2"), dict(row, logged_at=N.SPEED_SINCE, result="lost", pl="-1.0"), dict(row, logged_at="2026-12-29T03:00:00Z")])
v = N.view()["by_speed"]
assert (v["minute"]["bets"], v["minute"]["units"], v["20s"]["bets"], v["20s"]["units"]) == (1, 1.2, 2, -1.0), v
print("ok")
