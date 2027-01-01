"""Offline test: a broken entry in the odds feed or in Kalshi's listing can't stop the two NBA live logs or their Discord alerts, and the credits
a poll spent are counted even when it fails later on (self-audit 2026-12-24)."""
import copy, json, os, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nba_live_fav as F
import nba_live_props as N

tmp = tempfile.mkdtemp()
for m, n in ((F, "f"), (N, "n")):
    m.TRACK = tmp
    m.CSV, m.POLLS, m.STATE, m.LOG = (os.path.join(tmp, n + x) for x in (".csv", "polls", "st.json", ".log"))
os.environ["ODDS_API_KEY"] = "test"
S, logged = F.A._stale(), []
S.log = logged.append
sent = []
F.A.alert = lambda tracker, plays, log: sent.append((tracker, len(plays)))
NOW = F.ts("2026-12-25T01:30:00Z")
TIP = F.iso(NOW - 1800)
HALF = "Al \ud83d Pha"                                     # half an emoji: valid JSON, but a file can't hold it


def game(i, home, away, tip=TIP):
    return {"id": i, "commence_time": tip, "home_team": home, "away_team": away}


GOOD = game("good", "Boston Celtics", "Utah Jazz")
FRESH = F.iso(NOW - 10)
ML = [{"key": "fanduel", "last_update": FRESH, "markets": [{"key": "h2h", "last_update": FRESH, "outcomes": [
    {"name": "Boston Celtics", "price": 100}, {"name": "Utah Jazz", "price": -120}]}]}]
PTS = [{"key": "fanduel", "last_update": FRESH, "markets": [{"key": "player_points", "last_update": FRESH, "outcomes": [
    {"name": n, "description": "Al Pha", "price": p, "point": 24.5} for n, p in (("Over", 120), ("Under", -150))]}]}]
feed = {}


def http(url, want_headers=False):
    hdr = {"x-requests-remaining": "2000000", "x-requests-last": "4" if "/events/" in url else "0"}
    if url.startswith(N.EVENTS + "?"):
        return feed["events"], hdr
    if url.startswith(N.EVENTS + "/"):
        return feed["props"], hdr
    if url.startswith(F.ODDS):
        return feed["ml"], hdr
    if url.endswith("/orderbook"):  # Kalshi right now, the same as in the listing below
        return {"orderbook_fp": {"yes_dollars": [["0.50", "9"]], "no_dollars": [["0.48", "9"]]}}
    if "series_ticker=KXNBAPTS" in url:
        return {"markets": [{"ticker": "KXNBAPTS-26DEC24UTABOS-X-25", "event_ticker": "KXNBAPTS-26DEC24UTABOS", "status": "active",
                             "yes_sub_title": "Al Pha: 25+", "floor_strike": 24.5, "strike_type": "greater",
                             "yes_bid_dollars": "0.50", "yes_ask_dollars": "0.52"}]}
    if "event_ticker=KXNBAGAME-26DEC24UTABOS" in url:
        return {"markets": [{"ticker": f"KXNBAGAME-26DEC24UTABOS-{c}", "yes_bid_dollars": b, "yes_ask_dollars": a, "status": "active",
                             "result": ""} for c, b, a in (("BOS", "0.60", "0.62"), ("UTA", "0.38", "0.40"))]}
    return {"markets": []}


F.http = N.http = http


def run(mod, **now_in_feed):
    """One poll on an empty log: what it logged."""
    feed.update(events=[GOOD], ml=[dict(GOOD, bookmakers=ML)], props=dict(GOOD, bookmakers=PTS))
    feed.update(now_in_feed)
    for f in (mod.CSV, mod.STATE):
        if os.path.exists(f):
            os.remove(f)
    sent.clear(); N.MEM.clear()
    mod.poll(now=NOW)
    return mod.load_rows()


assert [r["team"] for r in run(F)] == ["BOS"] and sent == [("NBA live favourites", 1)]
assert [r["player"] for r in run(N)] == ["Al Pha"] and sent == [("NBA live props", 1)]

# a game that won't read, next to a good one: the good one is logged and alerted
broken = [None, "x", dict(GOOD, commence_time=None), dict(GOOD, commence_time="soon"), dict(GOOD, home_team=None),
          dict(GOOD, away_team=HALF), {}]
for bad in broken:
    assert len(run(F, ml=[bad, dict(GOOD, bookmakers=ML)])) == 1 and len(sent) == 1, bad
    assert len(run(N, events=[bad, GOOD])) == 1 and len(sent) == 1, bad
assert len(run(F, ml=[dict(game("w", " ", "Miami Heat"), bookmakers=ML), dict(GOOD, bookmakers=ML)])) == 1
assert len(run(N, events=[game("w", " ", "Miami Heat"), GOOD])) == 1
assert run(F, ml=broken) == [] and run(N, events=broken) == []         # nothing to read: a failed poll
assert not F.load_state()["last_ok"] and not N.load_state()["last_ok"]
assert any("left out" in x for x in logged)


# a broken bookmaker, market or price inside the game: the rest of it still counts
def mixed(books):
    """`books` with every kind of broken entry around the good ones."""
    out = copy.deepcopy(books)
    for m in out[0]["markets"]:
        o = m["outcomes"][0]
        m["outcomes"] = [None, "x", {}, dict(o, price=0), dict(o, price="abc"), dict(o, price=float("nan")), dict(o, price=10 ** 400),
                         dict(o, name=None), dict(o, name="")] + m["outcomes"]
        if "point" in o:
            m["outcomes"] = [dict(o, point="x"), dict(o, point=float("inf")), dict(o, point=10 ** 400), dict(o, description=HALF),
                             dict(o, description=["a"]), dict(o, description=None)] + m["outcomes"]
    out[0]["markets"] = [None, {}, {"key": ["h2h"]}, {"key": out[0]["markets"][0]["key"], "outcomes": None}] + out[0]["markets"]
    return [None, "x", {}, {"key": "draftkings"}, {"key": "draftkings", "markets": "x"}] + out


rows = run(F, ml=[dict(GOOD, bookmakers=mixed(ML))])
assert [(r["team"], r["american"], r["quote_age_s"]) for r in rows] == [("BOS", "100", "10")] and len(sent) == 1, rows
rows = run(N, props=dict(GOOD, bookmakers=mixed(PTS)))
assert [(r["player"], r["american"], r["quote_age_s"]) for r in rows] == [("Al Pha", "120", "10")] and len(sent) == 1, rows
# a price whose time won't read is never fresh enough to be a play
for when in (5, "soon", ["x"]):
    ml, pts = copy.deepcopy(ML), copy.deepcopy(PTS)
    ml[0]["markets"][0]["last_update"] = pts[0]["markets"][0]["last_update"] = when
    assert run(F, ml=[dict(GOOD, bookmakers=ml)]) == [] and run(N, props=dict(GOOD, bookmakers=pts)) == [], when
    assert F.load_state()["last_ok"] == N.load_state()["last_ok"] == NOW
# nor one whose time is well ahead of ours (self-audit 2026-12-29): it used to count as read this second. A time that lost its
# zone is one: the server reads it as New York time, 5 hours ahead. A clock a little ahead is still "now". The log says it once
# an hour a book.
def stamped(books, when):
    out = copy.deepcopy(books)
    out[0]["last_update"] = out[0]["markets"][0]["last_update"] = when
    return out


real_logs, props_log = (F.log, N.log), []
F.log, N.log = logged.append, props_log.append
zone = os.environ.get("TZ")
os.environ["TZ"] = "America/New_York"; time.tzset()
for ahead, plays in ((0, 1), (30, 1), (600, 1), (601, 0), (5 * 3600, 0), (10 ** 9, 0), ("no zone", 0)):
    when = F.iso(NOW - 10).rstrip("Z") if ahead == "no zone" else F.iso(NOW + ahead)
    logged.clear(); props_log.clear(); F.AHEAD_SAID.clear()
    f, n = run(F, ml=[dict(GOOD, bookmakers=stamped(ML, when))]), run(N, props=dict(GOOD, bookmakers=stamped(PTS, when)))
    assert len(f) == len(n) == plays and all(r["quote_age_s"] == "0" for r in f + n), (ahead, f, n)
    for said in (logged, props_log):                    # each in its own log
        assert sum("cannot be right" in x and x.startswith("fanduel") for x in said) == (not plays), (ahead, said)
    assert F.load_state()["last_ok"] == N.load_state()["last_ok"] == NOW, ahead
b = {"key": "novig", "last_update": F.iso(NOW + 9000)}
logged.clear(); F.AHEAD_SAID.clear()
assert [F.quote_age({}, b, NOW + s) for s in (0, 60, 3599, 3600)] == [None] * 4 and len(logged) == 2, logged
assert F.quote_age({}, dict(b, key=None), NOW) is None and F.quote_age({}, {"last_update": F.iso(NOW - 900)}, NOW) == 900
os.environ.pop("TZ") if zone is None else os.environ.update(TZ=zone)
time.tzset()
F.log, N.log = real_logs
for odd in (None, [], "x", {"bookmakers": 5}):          # None: one game's page is gone, say, just after it ended
    assert run(N, props=odd) == [] and N.load_state()["last_ok"] == NOW, odd

# a poll that fails after the paid call: its credits stay counted, and it doesn't pass for a good one
real = N.candidates
N.candidates = lambda *a: 1 / 0
for n in (1, 2, 3):
    if n == 1:
        for f in (N.CSV, N.STATE):
            os.remove(f) if os.path.exists(f) else None
        feed.update(events=[GOOD], props=dict(GOOD, bookmakers=PTS))
    N.MEM.clear()
    try:
        N.poll(now=NOW)
        raise SystemExit("the failure went unseen")
    except ZeroDivisionError:
        assert N.load_state()["used_month"] == 4 * n and not N.load_state()["last_ok"], N.load_state()
N.candidates = real
# nor does one in which every paid pull failed, or Kalshi didn't answer
two = [GOOD, game("good2", "Boston Celtics", "Utah Jazz")]
assert run(N, events=two, props=None) == [] and not N.load_state()["last_ok"]
F.http = N.http = lambda url, want_headers=False: http(url, want_headers) if want_headers else None
assert run(N) == [] and not N.load_state()["last_ok"]
assert N.poll(now=NOW) == N.FAST        # and the next look is 20 s away: a game is on, whatever Kalshi says or doesn't
assert run(N, events=[game("later", "Boston Celtics", "Utah Jazz", F.iso(NOW + 9e4))]) == [] and N.poll(now=NOW) == N.SLOW
assert run(F) == [] and not F.load_state()["last_ok"]
assert N.kalshi_props() is None and F.kalshi_markets("KXNBAGAME-26DEC24UTABOS") is None
F.http = N.http = lambda url, want_headers=False: http(url, want_headers) if want_headers else {"markets": []}
assert run(N) == [] and N.load_state()["last_ok"] == NOW      # answered, and listed nothing: over
assert N.poll(now=NOW) == N.SLOW
assert run(F) == [] and F.load_state()["last_ok"] == NOW
F.http = N.http = http

# a broken entry in Kalshi's own listing: the rest of it still counts (self-audit 2026-12-25)
def kalshi(change):
    """The feed with Kalshi's market lists put through change()."""
    def h(url, want_headers=False):
        got = http(url, want_headers)
        return got if want_headers or url.endswith("/orderbook") else change(copy.deepcopy(got))
    F.http = N.http = h


def around(d):
    m = (d["markets"] or [{}])[0]
    d["markets"] = [None, "x", {}, dict(m, ticker=None), dict(m, ticker=["a"]), dict(m, ticker=HALF)] + d["markets"] + [
        dict(m, ticker="ODD-1", event_ticker=7, yes_sub_title=["a"], floor_strike="x", yes_bid_dollars=[], yes_ask_dollars=10 ** 400,
             status=[], result={}, strike_type=5), dict(m, ticker="ODD-2", floor_strike=float("nan"), yes_sub_title=5)]
    return d


kalshi(around)
F.LEFT_OUT[0] = -1e18
rows = run(F)
assert [r["team"] for r in rows] == ["BOS"] and len(sent) == 1 and F.load_state()["last_ok"] == NOW, rows
rows = run(N)
assert [r["player"] for r in rows] == ["Al Pha"] and len(sent) == 1 and N.load_state()["last_ok"] == NOW, rows
said = [x for m in (F, N) if os.path.exists(m.LOG) for x in open(m.LOG, encoding="utf-8") if "market(s) left out" in x]
assert len(said) == 1, said                               # said once an hour, not at every look
assert set(N.kalshi_event("KXNBAPTS-26DEC24UTABOS")) >= {"ODD-1"}
for odd in ([], "x", 5, {"markets": "x"}, {"markets": [None, {}]}, {"markets": {"a": 1}}, {"markets": 7},
            {"markets": True}):  # not one market reads: no answer
    kalshi(lambda d: odd)
    assert run(F) == [] and not F.load_state()["last_ok"] and run(N) == [] and not N.load_state()["last_ok"], odd
    assert N.kalshi_event("X") is None and F.kalshi_result("X") is None and N.kalshi_market("X") is None, odd
# the picked team's own market won't read, the other's does: the play is logged with its market's name, so it gets graded
def one_side(d):
    for m in d["markets"]:
        m["ticker"] = None if str(m["ticker"]).endswith("-BOS") else m["ticker"]
    return d


kalshi(one_side)
assert [(r["team"], r["market"]) for r in run(F)] == [("BOS", "KXNBAGAME-26DEC24UTABOS-BOS")]
for odd in ({"market": 5}, {"market": None}, {"market": ["x"]}):
    kalshi(lambda d: odd)
    assert F.kalshi_result("X") is None and N.kalshi_market("X") is None, odd

# an order book that won't read confirms nothing: no play is logged on a listing alone (Thomas, 2026-12-26)
for odd in (None, [], "x", {}, {"orderbook_fp": None}, {"orderbook_fp": {"yes_dollars": 5, "no_dollars": []}},
            {"orderbook_fp": {"yes_dollars": [None, ["0.5"], {}], "no_dollars": []}}, {"orderbook_fp": {"yes_dollars": [[10 ** 400, "1"]]}}):
    N.http = lambda url, want_headers=False: odd if url.endswith("/orderbook") else http(url, want_headers)
    assert run(N) == [] and not sent and N.load_state()["last_ok"] == NOW, odd
N.http = http
assert len(run(N)) == 1

# a count of credits that isn't a number is no count: "nan" would switch off the credit guard and the monthly cap
for odd in ("nan", "inf", "-inf", "x", ""):
    F.http = N.http = lambda url, want_headers=False: (http(url, True)[0], {"x-requests-remaining": odd, "x-requests-last": odd}) \
        if want_headers else http(url)
    for mod in (F, N):
        assert len(run(mod)) == 1 and mod.load_state().get("credits") is None and not mod.load_state().get("stopped"), (mod, odd)
    assert N.load_state()["used_month"] == 0, odd
F.http = N.http = http

# the page says "running" by the last poll that came through, not the last one tried
import time
for mod in (F, N):
    for st, up in (({"last_poll": time.time(), "last_ok": time.time() - 1300}, False), ({"last_poll": time.time(), "last_ok": time.time()}, True),
                   ({"last_poll": time.time()}, True)):
        mod.save_state(dict({k: v for k, v in mod.load_state().items() if k != "last_ok"}, **st))
        assert mod.view()["running"] is (up and mod is N), (mod.__name__, st)   # F is stopped for good (Thomas, 2027-01-01)
# the first poll after the update fails: the state file has no last_ok yet, and the failed try doesn't count as one
for mod in (F, N):
    mod.save_state({"last_poll": NOW - 7200, "stopped": ""})
    keep, mod.load_rows = mod.load_rows, lambda: 1 / 0
    try:
        mod.poll(now=NOW)
        raise SystemExit("the failure went unseen")
    except ZeroDivisionError:
        assert mod.load_state()["last_ok"] == NOW - 7200 and mod.load_state()["last_poll"] == NOW
    mod.load_rows = keep
print("nba live feed ok")
