"""Offline test for the faster polling (Thomas, 2026-12-17): the fast loop's cadence by time to start, hot props and
extra sports in the fast loop, the 5-minute poll reusing its pulls, the credit floor, the credit meter, and the two
loops running side by side. Fake Odds API, temp files."""
import json, os, sys, tempfile, threading, time, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.SHADOW_PIN = False
S.LOG_CSV, S.BOARD, S.LOG, S.KELLY, S.OTHER_CSV, S.DISAGREE_CSV, S.CREDITS = (
    os.path.join(tmp, f) for f in ("f.csv", "b.json", "l.log", "k.json", "o.csv", "d.csv", "c.json"))
NOW = S.ts("2026-12-18T22:00:00Z")  # 5 PM ET
UP = "2026-12-18T21:59:00Z"
H = 3600
sent = []
S.alert = lambda new: sent.extend(new)
bot = []  # what the Kalshi paper bot is handed
sys.modules["kalshi_bot"] = types.SimpleNamespace(run=lambda batch, now: bot.extend(batch))
S.KALSHI_BOT = True
S.ALT = False  # alternate lines and team totals: tests/test_alt_lines.py
espn_calls = []  # grading's ESPN scoreboard: offline here (it used to reach ESPN for real on every test run, server and GitHub)
S.espn = lambda path, league="basketball/nba": espn_calls.append(path)


def iso(t):
    return S.iso(t)


def bk(key, markets):
    return {"key": key, "last_update": UP, "markets": [{"key": m, "last_update": UP, "outcomes": o} for m, o in markets]}


def ml(h, a):
    return ("h2h", [{"name": "Home", "price": h}, {"name": "Away", "price": a}])


def threes(o, u, player="A Player"):
    return ("player_threes", [{"name": "Over", "description": player, "point": 2.5, "price": o},
                              {"name": "Under", "description": player, "point": 2.5, "price": u}])


def game(i, start):  # Fanatics still +150 on Away after Pinnacle moved; Circa agrees: one flag
    return {"id": i, "commence_time": iso(start), "home_team": f"Home{i}", "away_team": f"Away{i}",
            "bookmakers": [bk("pinnacle", [ml(-150, 130)]), bk("circasports", [ml(-148, 128)]),
                           bk("fanatics", [ml(-180, 150)])]}


def props(i, start):  # DraftKings Over +110 vs FanDuel's fair ~-115; Novig agrees: one flag
    return {"id": i, "commence_time": iso(start), "home_team": f"Home{i}", "away_team": f"Away{i}",
            "bookmakers": [bk("fanduel", [threes(-120, -110)]), bk("draftkings", [threes(110, -140)]),
                           bk("novig", [threes(-105, -105)])]}


# ------------------------------------------------ cadence by the next start
assert S.FAST_TIERS == [(3, 20), (12, 30)] and S.FAST_EVERY == 60 and S.HOT_HOURS == 3 and S.HOT_EVERY == 60
assert S.game_every([NOW + 2 * H], NOW) == 20
assert S.game_every([NOW - H, NOW + 2.9 * H, NOW + 20 * H], NOW) == 20  # a game already started doesn't count
assert S.game_every([NOW + 3.5 * H], NOW) == 30 and S.game_every([NOW + 11.9 * H], NOW) == 30
assert S.game_every([NOW + 13 * H], NOW) == 60 and S.game_every([], NOW) == 60
assert S.hot(NOW + 2 * H, NOW) and not S.hot(NOW + 4 * H, NOW) and not S.hot(NOW - 60, NOW)
# hot NBA props every 30 s (Thomas, 2026-12-18: our own 60 s wait was the largest part of an alert's lateness);
# the other sports' props stay on HOT_EVERY
assert S.PROP_EVERY == {"basketball_nba": 30}
_ev = dict(S.EVENTS)
S.EVENTS.clear()
S.EVENTS.update({sk: (NOW, [{"id": "e" + sk, "commence_time": iso(NOW + 2 * H), "home_team": "H", "away_team": "A"}])
                 for sk in S.PROPS})
_every = {S.PROPS[sk]["sport"]: every for (kd, _), sp, _, every, _ in S.fast_jobs(NOW) if kd == "prop"
          for sk in S.PROPS if S.PROPS[sk]["sport"] == sp}
assert _every == {"NBA": 30, "NHL": 60, "NFL": 60}, _every
S.EVENTS.clear()
S.EVENTS.update(_ev)

# ------------------------------------------------ the fast loop
NBA_HOT, NBA_WARM, NHL_LATER = NOW + 2 * H, NOW + 4 * H, NOW + 20 * H
SOCCER_SOON = NOW + 1 * H
def feeds_now():
    return {"basketball_nba/odds": [game("g1", NBA_HOT)], "icehockey_nhl/odds": [game("h1", NHL_LATER)],
            "basketball_nba/events/p1/odds": props("p1", NBA_HOT), "basketball_nba/events/p2/odds": props("p2", NBA_WARM),
            "soccer_epl/odds": [game("s1", SOCCER_SOON)]}


feeds = feeds_now()
events = {"basketball_nba/events": [{k: props(i, t)[k] for k in ("id", "commence_time", "home_team", "away_team")}
                                    for i, t in (("p1", NBA_HOT), ("p2", NBA_WARM))]}
calls = []


def fake_get(path, **p):
    calls.append((path, p.get("markets")))
    if path in events:
        return events[path]
    if path == "" or path.endswith("/events"):
        return []
    return feeds.get(path, [])


S.get = fake_get
S.MORE_EVENTS["soccer_epl"] = (NOW, [SOCCER_SOON])  # the 5-minute poll's events list: an EPL game within 3 h
for sk in S.MORE:
    S.MORE_EVENTS.setdefault(sk, (NOW, []))
S.TENNIS.update(t=NOW, keys=[])
S.EVENTS["basketball_nba"] = (NOW, events["basketball_nba/events"])
for sk in S.PROPS:
    S.EVENTS.setdefault(sk, (NOW, []))
rows = {}
S.fast_poll(rows, now=NOW)
odds = [c[0] for c in calls if c[0].endswith("odds")]
# game lines first, then the hot props (p1 tips in 2 h; p2 in 4 h is the 5-minute poll's), then the hot extra league
assert odds == [f"{k}/odds" for k in S.SPORTS] + ["basketball_nba/events/p1/odds", "soccer_epl/odds"], odds
assert dict(calls)["soccer_epl/odds"] == "h2h"
logged = {(r["event_id"], r["kind"], r["book"]) for r in rows.values()}
assert logged == {("g1", "game", "fanatics"), ("h1", "game", "fanatics"), ("p1", "prop", "draftkings"),
                  ("s1", "game", "fanatics")}, logged
assert {r["event_id"] for r in sent} == {"g1", "h1", "p1", "s1"}  # alerted
assert "p1" in S.PROP_SNAP and S.PROP_SNAP["p1"][0] == NOW  # late_scratch's baseline is the fast loop's pull
st = S.STATUS
assert st["last_fast"] == iso(NOW) and st["fast_mode"] == "fast", st
assert st["fast_plan"] == {"NBA": 60, "NFL": 60, "NHL": 60, "NCAAB": 60, "props": 1, "extra": 1, "alt": 0, "alt_hot": 0}, \
    st["fast_plan"]
with open(S.BOARD, encoding="utf-8") as f:
    assert {b["game"] for b in json.load(f)["board"]} == {"Awayg1 @ Homeg1", "Awayh1 @ Homeh1", "Awayp1 @ Homep1",
                                                          "Aways1 @ Homes1"}

# now the plan knows NBA tips within 3 h (20 s) and NHL within 20 h (60 s)
calls.clear()
S.fast_poll(rows, now=NOW + 10)
assert not calls  # nothing due yet
S.fast_poll(rows, now=NOW + 20)
assert [c[0] for c in calls] == ["basketball_nba/odds"], calls  # only the sport with a game within 3 h
assert S.STATUS["fast_plan"]["NBA"] == 20 and S.STATUS["fast_plan"]["NHL"] == 60
calls.clear()
S.fast_poll(rows, now=NOW + 60)
assert sorted(c[0] for c in calls if c[0].endswith("odds")) == sorted(
    [f"{k}/odds" for k in S.SPORTS] + ["basketball_nba/events/p1/odds", "soccer_epl/odds"]), calls
assert len(sent) == 4 and int(rows[next(i for i in rows if i.startswith("g1|"))]["polls"]) == 3  # no repeat alerts
assert S.PROP_SNAP["p1"][0] == NOW  # late_scratch's baseline stays at the 5-minute pace

# ------------------------------------------------ the 5-minute poll reuses what the fast loop pulled
calls.clear()
bot.clear()
S.poll(rows, now=NOW + 90)
pulled = [c[0] for c in calls if c[0].endswith("odds")]
assert pulled == ["basketball_nba/events/p2/odds"], pulled  # only the props the fast loop doesn't cover
assert {(ev["id"], kind) for ev, _, kind, _ in bot} == {("g1", "game"), ("h1", "game"), ("p1", "prop"), ("p2", "prop")}
assert {r["event_id"] for r in rows.values()} == {"g1", "h1", "p1", "p2", "s1"}
assert len(sent) == 5 and sent[-1]["event_id"] == "p2"
v = S.view(now=NOW + 95)
assert v["running"] and {b["game"].split(" @ ")[0] for b in v["board"]} == {"Awayg1", "Awayh1", "Awayp1", "Awayp2",
                                                                            "Aways1"}, v["board"]

# the fast loop stopped (no pass for FAST_STALE seconds): the 5-minute poll pulls everything itself again
calls.clear()
S.poll(rows, now=NOW + 60 + S.FAST_STALE + 1)
pulled = sorted(c[0] for c in calls if c[0].endswith("odds"))
assert pulled == sorted([f"{k}/odds" for k in S.SPORTS] + ["basketball_nba/events/p1/odds",
                                                           "basketball_nba/events/p2/odds", "soccer_epl/odds"]), pulled

# ------------------------------------------------ few credits left: the old cadence
S.STATUS["credits_left"] = S.CREDIT_FLOOR - 1
assert S.saver() and S.game_every([NOW + 2 * H], NOW) == 60 and not S.hot(NBA_HOT, NOW)
jobs = S.fast_jobs(NOW)
assert [(j[0], j[3]) for j in jobs] == [(("game", k), 60) for k in S.SPORTS], jobs  # no props, no extra leagues
calls.clear()
T = NOW + 1000
UP = iso(T - 60)  # the feed moves on too: a second source over 10 min old backs no play (CONFIRM_MAX_AGE)
feeds.update(feeds_now())
S.fast_poll(rows, now=T)
assert [c[0] for c in calls if c[0].endswith("odds")] == [f"{k}/odds" for k in S.SPORTS], calls
assert S.STATUS["fast_mode"] == "saver"
calls.clear()
S.poll(rows, now=T + 5)  # the fast loop is alive but in saver mode: hot props and the EPL are the poll's again
pulled = sorted(c[0] for c in calls if c[0].endswith("odds"))
assert pulled == ["basketball_nba/events/p1/odds", "basketball_nba/events/p2/odds", "soccer_epl/odds"], pulled
with open(S.BOARD, encoding="utf-8") as f:  # the EPL flag came from the fast loop, which no longer pulls the EPL:
    shown = [b for b in json.load(f)["board"] if b["sport"] == "EPL"]  # shown from the poll's own pull, once
assert len(shown) == 1, shown
S.fast_poll(rows, now=T + 60 + S.FAST_STALE)  # the fast loop's old EPL and props flags drop off its board
assert {b["sport"] for b in S.BOARDS["fast"]} == {"NBA", "NHL"} and all(b["kind"] == "game" for b in S.BOARDS["fast"])
S.STATUS["credits_left"] = S.CREDIT_FLOOR + 1
assert not S.saver()

# ------------------------------------------------ credit meter: account-wide rate from x-requests-used
S.METER["samples"] = None
S.STATUS.update(credits_day=None, credits_month=None)
S.meter(1_000_000, now=NOW)
S.meter(1_000_100, now=NOW + 60)  # within METER_EVERY: not sampled
assert S.STATUS["credits_day"] is None  # under an hour of samples: no rate yet
for k in range(1, 25):  # 2,000 credits an hour for 2 hours
    S.meter(1_000_000 + 2000 * k * 300 // 3600 * 1, now=NOW + k * 300)
assert abs(S.STATUS["credits_day"] - 48_000) < 1000, S.STATUS
assert abs(S.STATUS["credits_month"] - S.STATUS["credits_day"] * 30.4) < 50 and S.STATUS["credits_window_h"] == 2.0
with open(S.CREDITS, encoding="utf-8") as f:
    assert len(json.load(f)) == 25
S.METER["samples"] = None  # a restart reads the samples back
S.meter(1_000_000 + 2000 * 25 * 300 // 3600, now=NOW + 25 * 300)
assert len(S.METER["samples"]) == 26
S.meter(300, now=NOW + 26 * 300)  # the quota reset: 300 used since, not -1M
assert 40_000 < S.STATUS["credits_day"] < 60_000, S.STATUS
# the count can dip a little between two answers (2,674,475 -> 2,674,457 on 2026-12-22): not a reset. It used to add the
# whole month's use to the day, and the pace it made (85M a month) slowed the alternate lines for a day
S.METER["samples"] = [(NOW - 86400 + 300 * i, 2_600_000 + 400 * i - (418 if i == 20 else 0)) for i in range(288)]
S.meter(2_600_000 + 400 * 288, now=NOW)
assert abs(S.STATUS["credits_day"] - 400 * 288) < 500 and not S.alt_capped(), S.STATUS
assert S.credits_used([(0, 100), (1, 90), (2, 100), (3, 130)]) == 30                  # the way back up isn't counted twice
assert S.credits_used([(0, 4_000_000), (1, 4_000_500), (2, 300), (3, 280), (4, 900)]) == 1400   # a real reset
S.METER["samples"] = None
S.STATUS.update(credits_day=None, credits_month=None, credits_window_h=None)

# ------------------------------------------------ both loops side by side (threads), live clock
S.FAST_CACHE.clear(); S.FAST_LAST.clear(); S.FAST_BOARD.clear()
S.STATUS["last_fast"] = None
now0 = time.time()
# This part runs on the real clock, so its prices must be fresh on the real clock too: with the fixed UP above they
# turned an hour old at 22:59 UTC on 2026-12-18, the scanner (rightly) skipped the stale sharp quotes, and this test
# began failing on every branch, which blocked every deploy.
UP = iso(now0 - 60)
live_feeds = {"basketball_nba/odds": [game("L1", now0 + 2 * H)], "icehockey_nhl/odds": [game("L2", now0 + 5 * H)]}
live_events = [{"id": f"LP{i}", "commence_time": iso(now0 + (1 + i) * H), "home_team": "H", "away_team": "A"}
               for i in range(6)]


def live_get(path, **p):
    time.sleep(0.002)
    if path == "basketball_nba/events":
        return live_events
    if path.startswith("basketball_nba/events/LP"):
        return props(path.split("/")[2], S.ts(next(e["commence_time"] for e in live_events if e["id"] == path.split("/")[2])))
    if path == "" or path.endswith("/events"):
        return []
    return live_feeds.get(path, [])


S.get = live_get
S.MORE_SPORTS = False
S.KALSHI_BOT = False
shared, errors, stop = S.load_log(), [], threading.Event()
before = len(shared)


def fast():
    while not stop.is_set():
        try:
            S.fast_poll(shared)
        except Exception as e:
            errors.append(e)
        time.sleep(0.01)


th = threading.Thread(target=fast)
th.start()
try:
    for _ in range(5):
        S.poll(shared)
        S.grade_save(shared)
finally:
    stop.set()
    th.join(10)
assert not errors, errors
got = S.load_log()
assert {r["event_id"] for r in got.values()} >= {"L1", "L2"} | {f"LP{i}" for i in range(6)}, sorted(got)
assert len(got) == len(shared) == before + 8
print("ok")
