"""Offline test for nba_live_fav (fake APIs, temp files)."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nba_live_fav as N

tmp = tempfile.mkdtemp()
N.TRACK = tmp
N.CSV, N.POLLS, N.STATE, N.LOG = (os.path.join(tmp, f) for f in ("b.csv", "p.jsonl", "st.json", "l.log"))
os.environ["ODDS_API_KEY"] = "test"
ts, iso = N.ts, N.iso
sent = []   # what goes to the live plays' Discord alerts (nba_live_alerts.py), with the plays already saved by then
N.A.alert = lambda tracker, plays, log: sent.append((tracker, plays, len(N.load_rows())))

# helpers
assert N.event_ticker("POR", "DAL", ts("2026-12-11T01:10:00Z")) == "KXNBAGAME-26DEC10PORDAL"   # ET date
assert N.event_ticker("POR", "DAL", ts("2026-03-20T23:30:00Z")) == "KXNBAGAME-26MAR20PORDAL"
assert abs(N.dec(-150) - 1.6667) < 1e-3 and N.dec(120) == 2.2
# fair: average of own mid and 1 - other mid; wide spread ignored
f = N.kalshi_fair({"DAL": {"bid": 0.70, "ask": 0.72}, "POR": {"bid": 0.28, "ask": 0.30}}, "DAL", "POR")
assert abs(f[0] - 0.71) < 1e-9
f = N.kalshi_fair({"DAL": {"bid": 0.60, "ask": 0.72}, "POR": {"bid": 0.28, "ask": 0.30}}, "DAL", "POR")
assert abs(f[0] - 0.71) < 1e-9                       # own spread 12c: uses the other market only
assert N.kalshi_fair({"DAL": {"bid": 0.6, "ask": 0.7}, "POR": {"bid": None, "ask": 0.3}}, "DAL", "POR") is None
# pick: best decimal among fresh qualifying books; stale quote ignored even if best
p = N.pick(0.71, {"fanduel": (-120, 10), "draftkings": (-110, 30), "fanatics": (105, 300)})
assert p[0] == "draftkings" and abs(p[3] - (0.71 * N.dec(-110) - 1)) < 1e-9
assert N.pick(0.71, {"fanduel": (-180, 10)})[0] == "fanduel"   # 0.71 x 1.5556 - 1 = +10.4%
assert N.pick(0.71, {"fanduel": (-200, 10)}) is None             # +6.5%
assert N.pick(0.71, {"fanduel": (-110, 30), "draftkings": (-110, 5)})[0] == "fanduel"   # tie: FanDuel first

# ---- end to end with fake APIs: POR @ DAL, tip 01:00Z
tip = ts("2026-12-11T01:00:00Z")
EV = "KXNBAGAME-26DEC10PORDAL"
state = {"now": tip + 1800, "kal": {"DAL": (0.70, 0.72), "POR": (0.28, 0.30)}, "result": "",
         "q": {"fanduel": (-150, 20), "draftkings": (-200, 10), "fanatics": (-140, 400)}, "remaining": "4600000"}
calls = []


def odds_body():
    bms = []
    for b, (am, age) in state["q"].items():
        lu = iso(state["now"] - age)
        bms.append({"key": b, "last_update": lu, "markets": [{"key": "h2h", "last_update": lu, "outcomes": [
            {"name": "Dallas Mavericks", "price": am, "link": "https://slip/" + b}, {"name": "Portland Trail Blazers", "price": 150}]}]})
    return [{"id": "x", "commence_time": iso(tip), "home_team": "Dallas Mavericks", "away_team": "Portland Trail Blazers",
             "bookmakers": bms},
            {"id": "y", "commence_time": iso(tip + 3 * 3600), "home_team": "Utah Jazz", "away_team": "Miami Heat",
             "bookmakers": []}]


def fake_http(url, want_headers=False):
    calls.append(url)
    if url.startswith(N.ODDS):
        assert "bookmakers=fanduel%2Cdraftkings%2Cfanatics" in url and "markets=h2h" in url and "includeLinks=true" in url
        return (odds_body(), {"X-Requests-Remaining": state["remaining"]})
    if "/markets?event_ticker=" + EV in url:
        st = "finalized" if state["result"] else "active"
        return {"markets": [{"ticker": f"{EV}-{c}", "yes_bid_dollars": str(b), "yes_ask_dollars": str(a), "status": st,
                             "result": state["result"] if c == "DAL" else ""} for c, (b, a) in state["kal"].items()]}
    if "/markets/" + EV + "-DAL" in url:
        return {"market": {"result": state["result"]}}
    if url.startswith(N.EVENTS + "?"):   # the free events list: asked only while the credit guard has the log stopped
        assert want_headers
        return ([], {"X-Requests-Remaining": state["remaining"]})
    raise AssertionError(url)


N.http = fake_http
w = N.poll(now=state["now"])
assert w == N.FAST, w
rows = N.load_rows()
assert len(rows) == 1, rows
r = rows[0]
# fair 0.71: FD -150 -> 1.6667 x 0.71 = +18.3%; DK -200 = +6.5% (no); Fanatics -140 stale (400 s)
assert r["book"] == "fanduel" and r["team"] == "DAL" and r["american"] == "-150" and r["edge"] == "0.1833", r
assert r["market"] == EV + "-DAL" and r["min_in"] == "30"
# next poll 60 s later: FD moved to -170 (worse) -> not still offered; no new bet for the same team
state["now"] += 60; state["q"]["fanduel"] = (-170, 5)
N.poll(now=state["now"])
r = N.load_rows()[0]
assert r["still_offered"] == "0" and r["next_american"] == "-170", r
assert len(N.load_rows()) == 1
# the play went to the live alerts once, saved first, with its bet slip link
assert len(sent) == 1 and sent[0][0] == "NBA live favourites" and sent[0][2] == 1, sent
q = sent[0][1][0]
assert (q["pick"], q["matchup"], q["market_name"], q["link"], q["american"]) == (
    "DAL ML", "POR @ DAL", "In-game moneyline", "https://slip/fanduel", -150), q
# 5 min later Kalshi has moved up
state["now"] += 300; state["kal"] = {"DAL": (0.74, 0.76), "POR": (0.24, 0.26)}
N.poll(now=state["now"])
r = N.load_rows()[0]
assert r["kalshi_fair_5m"] == "0.75" and r["edge_5m"] == str(round(0.75 * 1.6667 - 1, 4)), r
# game over, settled: DAL won
state["now"] = tip + 3 * 3600; state["result"] = "yes"
N.poll(now=state["now"])
r = N.load_rows()[0]
assert r["result"] == "won" and abs(float(r["pl"]) - 0.6667) < 1e-3, r
v = N.view()
assert v["bets"] == 1 and v["settled"] == 1 and v["w"] == 1 and v["roi"] == 66.7 and v["still_offered_pct"] == 0, v
assert v["by_book"]["fanduel"] == 1 and N.load_state()["credits"] == 4600000.0
# stopped since 2027-01-01 (Thomas): the page says so even right after a poll, and keeps the results
assert v["running"] is False and v["off"] == N.OFF == "2027-01-01" and v["stopped"] and len(v["rows"]) == 1, v
# Cumulative units chart: every settled bet's P/L, oldest first, even past the page's 200 rows (Thomas, 2026-12-21)
assert v["curve"] == [round(float(r["pl"]), 4)], v["curve"]
many = [dict(r, logged_at=iso(ts(r["logged_at"]) + i), result="won" if i % 2 else "lost", pl="1.0" if i % 2 else "-1.0")
        for i in range(250)] + [dict(r, logged_at=iso(ts(r["logged_at"]) + 999), result="", pl="")]
assert len(N.curve(many)) == 250 and N.curve(many)[:2] == [-1.0, 1.0] and sum(N.curve(many)) == 0
# Today box (Thomas, 2026-12-19): the day runs to 3 AM Eastern, a bet counts on the day its game started
assert str(N.bet_day(ts("2026-12-19T04:30:00Z"))) == "2026-12-18"   # 11:30 PM EST
assert str(N.bet_day(ts("2026-12-19T07:59:00Z"))) == "2026-12-18"   # 2:59 AM EST: still the night before
assert str(N.bet_day(ts("2026-12-19T08:00:00Z"))) == "2026-12-19"   # 3 AM EST rolls over
assert str(N.bet_day(ts("2026-07-04T06:59:00Z"))) == "2026-07-03"   # 2:59 AM EDT
assert str(N.bet_day(ts("2026-07-04T07:00:00Z"))) == "2026-07-04"   # 3 AM EDT
assert N.day_of({"tip": ""}) == "" and N.day_of({}) == ""
rows = N.load_rows()   # the settled DAL bet, tip 8 PM EST Dec 10
late = dict(rows[0], tip=iso(ts("2026-12-11T05:30:00Z")), team="UTA", result="", pl="")      # 12:30 AM tip: Dec 10
lost = dict(rows[0], tip=iso(ts("2026-12-11T00:00:00Z")), team="MIA", result="lost", pl="-1.0")
nextday = dict(rows[0], tip=iso(ts("2026-12-12T00:00:00Z")), team="NYK", result="won", pl="0.5")
t = N.today(rows + [late, lost, nextday], now=ts("2026-12-11T07:30:00Z"))   # 2:30 AM EST Dec 11
assert t == {"label": "Thu Dec 10", "day": "2026-12-10", "bets": 3, "settled": 2, "w": 1, "units": -0.33,
             "roi": -16.7, "open": 1, "void": 0}, t
t = N.today(rows + [late, lost, nextday], now=ts("2026-12-11T08:00:00Z"))   # 3 AM: Friday, only the NYK game
assert t["label"] == "Fri Dec 11" and t["bets"] == 1 and t["w"] == 1 and t["units"] == 0.5, t
assert N.today(rows, now=ts("2026-12-11T08:00:00Z"))["roi"] is None
assert v["today"]["label"] and v["rows"][0]["day"] == "2026-12-10", v["rows"][0]

# what the next poll found: prices compared as quoted, not with the decimal column rounded to 4 places, where an
# unmoved -110 (1.9091 against 1.90909) read as worse (2026-12-21)
def nxt(am, new, age=5, at="x"):
    return N.next_check({"next_poll_at": at, "american": am, "decimal": round(N.dec(am), 4), "next_american": new, "next_age_s": age})
for a in list(range(-400, -99)) + list(range(100, 401)):
    assert nxt(str(a), a) == "up" and nxt(str(a), str(a), "60") == "up", a   # as polled (int) and as read back (text)
assert nxt("-110", "-105") == "up" and nxt("-110", "-112") == "worse" and nxt("-105", "100") == "up" and nxt("100", "-105") == "worse"
assert nxt("-110", "-110", 61) == "old" and nxt("-110", "-110", "") == "old" and nxt("-110", "-120", 300) == "worse"
assert nxt("-110", "", "") == "gone" and nxt("-110", "", "", "") == ""
# the flags that rounding got wrong are put right once, when the tracker starts; the rest are left as they are
old = [dict(rows[0], american=a, decimal=str(round(N.dec(a), 4)), next_american=b, next_age_s=g, next_poll_at=t, still_offered=f)
       for a, b, g, t, f in (("-110", "-110", "9", "x", "0"), ("-110", "-115", "9", "x", "0"), ("120", "130", "9", "x", "1"),
                             ("-110", "-110", "99", "x", "0"), ("-110", "", "", "x", "0"), ("-110", "", "", "", ""))]
assert N.fix_flags(old) == 1 and [r["still_offered"] for r in old] == ["1", "0", "1", "0", "0", ""], old
assert N.fix_flags(old) == 0
keep, loop, N.loop = N.load_rows(), N.loop, lambda: None
N.save_rows([dict(old[0], still_offered="0")]); N.start()
assert N.load_rows()[0]["still_offered"] == "1" and "put right on 1 bets" in open(N.LOG, encoding="utf-8").read()
N.loop = loop; N.save_rows(keep)

# credit guard
state["remaining"] = "99999"; state["now"] += 60
N.poll(now=state["now"])
assert N.load_state()["stopped"].startswith("credit guard")
n = len(calls); assert N.poll(now=state["now"] + 60) == N.SLOW and [u[:len(N.EVENTS)] for u in calls[n:]] == [N.EVENTS]  # nothing paid
# it starts again by itself, but only with 200,000 credits or more (Thomas, 2026-12-25)
for left in ("99999", "150000", "199999", "nan", "inf", "x", "", None):
    state["remaining"], n = left, len(calls)
    assert N.poll(now=state["now"] + 60) == N.SLOW and N.load_state()["stopped"].startswith("credit guard"), left
    assert not any(u.startswith(N.ODDS) for u in calls[n:]), left
state["remaining"], n = "200000", len(calls)
N.poll(now=state["now"] + 60)
assert N.load_state()["stopped"] == "" and N.load_state()["credits"] == 200000 and sum(u.startswith(N.ODDS) for u in calls[n:]) == 1
assert "credits are back, 200000 left" in open(N.LOG, encoding="utf-8").read()
# a stop somebody set by hand stays, and asks nothing; so does one with the events list unreachable
N.save_state(dict(N.load_state(), stopped="paused by Thomas")); n = len(calls)
assert N.poll(now=state["now"] + 60) == N.SLOW and len(calls) == n and N.load_state()["stopped"] == "paused by Thomas"
N.save_state(dict(N.load_state(), stopped="credit guard: 9 left")); N.http = lambda url, want_headers=False: (None, {})
assert N.poll(now=state["now"] + 60) == N.SLOW and N.load_state()["stopped"] == "credit guard: 9 left"
print("ok")
