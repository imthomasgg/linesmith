"""Offline checks from the 2026-12-21 self-audit: a broken quote from the feed can't stop a sport's alerts, Odds API
pulls are asked for gzip and read either way, the API key never reaches a log, new plays from the 5-minute poll are
alerted before the paper bot and shadow test run, and a late-scratch injury report that won't parse can't swallow the
ESPN feed's news."""
import gzip, io, json, os, sys, tempfile, time
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import stale_lines as S
import late_scratch as L

tmp = tempfile.mkdtemp()
S.TRACK = L.TRACK = tmp
for k, n in (("LOG_CSV", "f.csv"), ("LOG", "log"), ("BOARD", "b.json"), ("OTHER_CSV", "o.csv"), ("DISAGREE_CSV", "d.csv"),
             ("OFF_CSV", "off.csv"), ("CREDITS", "c.json")):
    if hasattr(S, k):
        setattr(S, k, os.path.join(tmp, n))
logged = []
S.log = logged.append

# ---------------------------------------------------------------- a broken quote is skipped, the rest still scans
now = time.time()
iso, start = S.iso(now), S.iso(now + 3600)


def bk(key, a, b, pa=None):
    oa = {"name": "A", "price": a}
    if pa is not None:
        oa["point"] = pa
    return {"key": key, "last_update": iso, "markets": [{"key": "h2h", "last_update": iso,
                                                         "outcomes": [oa, {"name": "B", "price": b}]}]}


def ev(i, poly_b):
    return {"id": f"e{i}", "commence_time": start, "home_team": "B", "away_team": "A", "sport_key": "basketball_nba",
            "bookmakers": [bk("pinnacle", -110, -110), bk("fanduel", 120, -150), bk("novig", -105, -115),
                           bk("polymarket", -110, poly_b)]}


for bad in (0, 50, -99.5, "abc", None, float("inf"), float("nan"), [1]):
    q = S.quotes(ev(1, bad), "game")
    assert ("h2h", "", "B", None) not in q["polymarket"] and q["polymarket"][("h2h", "", "A", None)][0] == -110, bad
    S.scan_event(ev(1, bad), "game", now)                      # a price of 0 used to raise ZeroDivisionError here
q = S.quotes({"bookmakers": [bk("fanduel", 120, -150, pa="x"), {"key": "novig", "markets": [{"key": "spreads",
             "outcomes": [{"name": None, "price": -110, "point": 1.5}, {"name": "B", "price": -110, "point": "nan"},
                          {"name": "A", "price": "-110", "point": "-1.5"}]}]}]}, "game")
assert ("h2h", "", "A", None) in q["fanduel"] and ("h2h", "", "B", None) in q["fanduel"]   # h2h ignores the point
assert list(q["novig"]) == [("spreads", "", "A", -1.5)] and q["novig"][("spreads", "", "A", -1.5)][0] == -110.0
assert S.quotes(ev(2, -110), "game")["fanduel"][("h2h", "", "A", None)][0] == 120.0        # good quotes unchanged

data = [ev(1, 0), ev(2, -110)]                                 # game 1 has a broken quote, game 2 a real stale line
S.get = lambda path, **kw: data if path.endswith("/odds") else []
S.KALSHI_BOT = S.SHADOW_PIN = S.MORE_SPORTS = False
sent = []
S.alert = lambda new: sent.extend(new or [])
S.poll({}, now)
assert any(r["event_id"] == "e2" for r in sent), sent       # game 2's play is alerted despite game 1's broken quote
for weird in ({"last_update": "not a time"}, {"outcomes": ["x", None, {"name": "A", "price": 10 ** 400}]}):
    e = ev(3, -110)
    e["bookmakers"][1]["markets"][0].update(weird)
    assert ("h2h", "", "A", None) not in S.quotes(e, "game")["fanduel"]
    S.scan_event(e, "game", now)

# ---------------------------------------------------------------- an absurd line can't hold the scanner (2026-12-22)
# p_over() counts up to the line, 80 times a price: FanDuel's nearest line at 1e12 used to run for hours under LOCK
for pt in (1e12, -1e12, 2000.1, float("inf"), float("nan")):
    e = {"bookmakers": [{"key": "fanduel", "last_update": iso, "markets": [{"key": "player_points", "outcomes": [
        {"name": n, "description": "P", "price": -110, "point": x} for x in (pt, 24.5) for n in ("Over", "Under")]}]}]}
    q = S.quotes(e, "prop")["fanduel"]
    assert {k[3] for k in q} == {24.5}, (pt, q)
    t0 = time.time()
    assert S.prop_close(q, ("player_points", "P", "Over", 22.5), "NBA")[1] == 24.5 and time.time() - t0 < 2
assert S.MAX_POINT == 2000

# ---------------------------------------------------------------- a game that can't be read is left out, not the poll
good = ev(4, -110)
broken = [dict(good, commence_time=x) for x in (None, "", "soon", 5)] + [dict(good, home_team=None), dict(good, id=""),
          {k: v for k, v in good.items() if k != "commence_time"}, None, "x", []]
n = len(logged)
for p in ("basketball_nba/odds", "basketball_nba/events"):
    assert S.usable(broken + [good], p) == [good]
assert len(logged) == n + 2 and f"{len(broken)} game(s) left out" in logged[-1]
assert S.usable(broken, "basketball_nba/odds") is None          # games came back, none readable: a failed pull
assert len(logged) == n + 2                                     # one line an hour, not one every 20 s
assert S.usable(good, "basketball_nba/events/e4/odds") == good and S.usable(broken[0], "basketball_nba/events/e4/odds") is None
for p, x in (("", [{"key": "basketball_nba"}]), ("basketball_nba/scores", [{"id": "x"}]), ("basketball_nba/odds", []),
             ("basketball_nba/events/e4/odds", {})):
    assert S.usable(x, p) == x                                  # sports, scores and empty answers pass as they are

# ---------------------------------------------------------------- the 5-minute poll alerts before the bot and the shadow
src = open(S.__file__, encoding="utf-8").read()
poll = src.split("def poll(")[1].split("\ndef ")[0]
assert poll.count("alert(take_new())") == 1
assert poll.index("save_log(rows)") < poll.index("alert(take_new())") < poll.index("if KALSHI_BOT:") < poll.index("if SHADOW_PIN:")

# ---------------------------------------------------------------- gzip asked for, read either way; no key in the log
import importlib
G = importlib.reload(S)                                         # the real get() again
G.log = logged.append
for k, n in (("TRACK", ""), ("LOG_CSV", "f.csv"), ("LOG", "log"), ("BOARD", "b.json"), ("CREDITS", "c.json")):
    if hasattr(G, k):
        setattr(G, k, os.path.join(tmp, n) if n else tmp)      # nothing the reload points back at the checkout
os.environ["ODDS_API_KEY"] = "SECRETKEY123"
GAME = {"id": "x", "home_team": "H", "away_team": "A", "commence_time": "2026-12-22T00:00:00Z"}
body = json.dumps([GAME, dict(GAME, commence_time=None)]).encode()   # get() itself leaves the unreadable one out


class Resp(io.BytesIO):
    def __init__(self, raw, enc):
        super().__init__(raw)
        self.headers = {"x-requests-remaining": "1000", "Content-Encoding": enc} if enc else {"x-requests-remaining": "999"}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


seen = []


def opener(answer):
    def urlopen(req, timeout=None):
        seen.append(req)
        if isinstance(answer, Exception):
            raise answer
        return answer
    return urlopen


G.urllib.request.urlopen = opener(Resp(gzip.compress(body), "gzip"))
assert G.get("basketball_nba/odds", markets="h2h") == [GAME] and G.STATUS["credits_left"] == 1000
assert seen[-1].get_header("Accept-encoding") == "gzip"
G.urllib.request.urlopen = opener(Resp(body, None))             # an answer that isn't gzipped still reads
assert G.get("basketball_nba/odds", markets="h2h") == [GAME] and G.STATUS["credits_left"] == 999
G.time.sleep = lambda s: None
url = seen[-1].full_url
G.STATUS["last_feed"] = None                                    # the health check's clock for the odds feed: a feed
G.urllib.request.urlopen = opener(Resp(json.dumps([dict(GAME, commence_time=1797897600)]).encode(), None))
assert G.get("basketball_nba/odds") is None and G.STATUS["last_feed"] is None    # with no readable game doesn't move it,
G.urllib.request.urlopen = opener(Resp(b"[]", None))
assert G.get("basketball_nba/odds") == [] and G.STATUS["last_feed"]              # a day without games does
G.urllib.request.urlopen = opener(ValueError(f"URL can't contain control characters. {url!r} (found at least ' ')"))
assert G.get("basketball_nba/events/abc def/odds") is None
assert logged and all("SECRETKEY123" not in x for x in logged) and "apiKey=***" in logged[-1], logged[-1]
assert G.no_key("x?a=1&apiKey=abc&b=2 'apiKey=zz'") == "x?a=1&apiKey=***&b=2 'apiKey=***'"
# a webhook pasted without https:// fails with an error that quotes it, token and all
import clv, lateness
play = next(r for r in sent if r["event_id"] == "e2")
clv.alerting, lateness.sent = lambda: {("Stale lines", G.market_name(play))}, lambda *a: None
os.environ["STALE_WEBHOOK"] = "discord.com/api/webhooks/123/TOKEN456"
G.alert([play])
del os.environ["STALE_WEBHOOK"]
assert logged[-1].startswith("alert failed") and "webhooks/***" in logged[-1] and "TOKEN456" not in logged[-1], logged[-1]
for f in ("nba_live_fav.py", "nba_live_props.py"):                # the live NBA loggers mask it the same way
    t = open(os.path.join(os.path.dirname(HERE), "Model", "tennis-longshots", f), encoding="utf-8").read()
    assert t.count('log(re.sub(r"apiKey=[^&\\s\'\\"]*", "apiKey=***", f"{type(e).__name__}: {e}') == 1, f
    assert t.count("{url.split('?')[0]}\")); time.sleep(3)  # no key in logs") == 1, f   # and still waits to retry
del os.environ["ODDS_API_KEY"]

# ---------------------------------------------------------------- late scratch: a report that won't parse keeps ESPN news
L.STATE, L.LOG = os.path.join(tmp, "st.json"), os.path.join(tmp, "late_scratch.log")
inj = [{("lakers", "star guard"): ("Questionable", "Star Guard", "Los Angeles Lakers")}]
L.espn_injuries = lambda: inj[0]
L.report_urls = lambda now: ["https://example.invalid/report.pdf"]


def bad_pdf(url):   # a report that starts like a PDF but doesn't parse (truncated upload, odd layout)
    raise ValueError("Unexpected EOF")


L.fetch_pdf_text = bad_pdf
st = L.load_state()
assert L.check_news(st, now, []) == [] and L.ST["nba_report"]["ok"] is False and "Unexpected EOF" in L.ST["nba_report"]["error"]
inj[0] = {("lakers", "star guard"): ("Out", "Star Guard", "Los Angeles Lakers")}      # ESPN: the starter is now Out
news = L.check_news(st, now, [])
assert [(n["name"], n["source"], n["before"]) for n in news] == [("Star Guard", "ESPN injury feed", "Questionable")], news
assert L.check_news(st, now, []) == []                          # and only once
lsrc = open(L.__file__, encoding="utf-8").read()
assert 'time.sleep(1800 if ctx.get("games") else 15)' in lsrc   # box scores warm soon after a restart, not 30 min later
import shutil
shutil.rmtree(tmp, ignore_errors=True)
print("feed guard ok")
