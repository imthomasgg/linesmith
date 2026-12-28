"""Offline checks from the 2026-12-21 bug hunt: things that went wrong without anyone being told. A delayed game keeps
its new start time, a Discord message stays inside Discord's limits and still arrives as text when its cards are
refused, a feed that is down shows in the log and in the health check, the late-scratch log says how many plays really
went to Discord, a game after midnight counts on the dashboard's day in the reports too, and the Logged tab never
drops a play in silence. No network."""
import io, json, os, sys, tempfile, time, urllib.error
from datetime import date
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import clv
import late_scratch as L
import shadow_pin as P
import stale_lines as S
import weekly_report as W

tmp = tempfile.mkdtemp()
S.TRACK = L.TRACK = tmp
for k, n in (("LOG_CSV", "f.csv"), ("LOG", "log"), ("BOARD", "b.json"), ("OTHER_CSV", "o.csv"), ("DISAGREE_CSV", "d.csv"),
             ("OFF_CSV", "off.csv"), ("CREDITS", "c.json"), ("KELLY", "k.json")):
    setattr(S, k, os.path.join(tmp, n))
logged = []
S.log = L.log = logged.append
S.time.sleep = lambda s: None
now = 1_797_800_000.0
START, LATER = S.iso(now + 600), S.iso(now + 4320)


# ---------------------------------------------------------------- 1. a delayed or moved game keeps its new start
def ev(start, sharp=(-110, -110)):
    seen = S.iso(now)
    bk = lambda key, a, b: {"key": key, "last_update": seen, "markets": [
        {"key": "h2h", "last_update": seen, "outcomes": [{"name": "Away", "price": a}, {"name": "Home", "price": b}]}]}
    return {"id": "g1", "commence_time": start, "home_team": "Home", "away_team": "Away",
            "bookmakers": [bk("pinnacle", *sharp), bk("fanduel", 118, -140), bk("novig", 100, -110)]}


def scan(rows, start, t, **kw):
    e = ev(start, **kw)
    flags, q = S.scan_event(e, "game", t)
    return S.record(rows, e, "NBA", "game", flags, q, t, "basketball_nba")


rows = {}
scan(rows, START, now)
(r,) = rows.values()
assert r["commence"] == START and r["close_at"] == S.iso(now)
scan(rows, LATER, now + 900, sharp=(-120, 100))        # past the first start, but tip-off is now an hour later
assert r["commence"] == LATER and r["close_at"] == S.iso(now + 900) and len(rows) == 1
assert float(r["clv"]) > 0
before = dict(r)
scan(rows, LATER, now + 5000, sharp=(-200, 170))       # in play: nothing moves
assert r == before
r["result"] = "win"                                    # already graded: its start stays as it was
scan(rows, S.iso(now + 90000), now + 900)
assert r["commence"] == LATER
r["result"] = ""
S.GRADE_AFTER, asked = 2.5 * 3600, []
S.box = lambda away, home, start, league=None: asked.append(start)
S.get, real_get = (lambda path, **kw: asked.append(path)), S.get
assert S.grade(rows, now + 600 + 2.6 * 3600) == 0 and asked == []   # 2.5 h after the first start: too early to grade
S.get = real_get
# the shadow test's log does the same
prop = {"id": "p1", "commence_time": LATER, "home_team": "Home", "away_team": "Away"}
sh = {"a": {"id": "a", "event_id": "p1", "commence": START, "point": 4.5, "market": "player_points", "player": "X",
            "pick": "Over", "price": 100, "sport": "NBA", "result": "", "role": "flag", "pair": "",
            "first_seen": S.iso(now)}}
P.save, P._last_grade[0] = (lambda rows: None), now + 1e6
P.run([(prop, "NBA", "prop", {})], now + 900, sh)
assert sh["a"]["commence"] == LATER

# ---------------------------------------------------------------- 2. Discord: limits, bad links, refused cards
os.environ["STALE_WEBHOOK"] = os.environ["SCRATCH_WEBHOOK"] = "https://discord.invalid/hook"
clv.alerting = lambda: {("Stale lines", "NBA Points"), ("Late scratch", "NBA Points overs")}
sent, answers = [], []


class Ok:
    def close(self):
        pass


def fake_urlopen(req, timeout=None):
    m = json.loads(req.data)
    sent.append(m)
    code = answers.pop(0) if answers else 200
    if code != 200:
        raise urllib.error.HTTPError(req.full_url, code, "x", {}, io.BytesIO(b'{"embeds": ["0 is not valid"]}'))
    return Ok()


S.urllib.request.urlopen = fake_urlopen


def play(i, link="https://sportsbook.fanduel.com/addToBetslip?marketId=1&selectionId=2"):
    return {"id": str(i), "sport": "NBA", "market": "player_points", "player": f"Player Number{i}", "pick": "Under",
            "point": 20.5, "price": 105, "book": "fanduel", "fair": 0.52, "fair_odds": -108, "playable_to": 100,
            "ev": 6.0 - i / 100, "commence": LATER, "game": "Los Angeles Clippers @ Miami Heat", "first_seen": S.iso(now),
            "confirm": {"pinnacle": 3.1, "novig": 2.2}, "link": link}


S.alert([play(i) for i in range(12)])                  # short cards: 10 a message, as before
assert [len(m["embeds"]) for m in sent] == [10, 2]
assert all(e["url"].startswith("https://sportsbook.fanduel.com/") for m in sent for e in m["embeds"])
sent.clear()
S.alert([play(i, "https://sportsbook.draftkings.com/event/1?outcomes=" + "x" * 700) for i in range(12)])
assert len(sent) > 2 and sum(len(m["embeds"]) for m in sent) == 12                 # long links: more, smaller messages
assert all(sum(map(S.embed_chars, m["embeds"])) <= 6000 for m in sent)
names = [e["title"] for m in sent for e in m["embeds"]]
assert len(set(names)) == 12 and all(n.split("   ")[0] in m["content"] for m in sent
                                     for n in [e["title"] for e in m["embeds"]])   # each message names its own plays
assert S.embed_chars({"title": "ab", "description": "c", "footer": {"text": "de"}, "author": {"name": "f"},
                      "fields": [{"name": "gh", "value": "i"}], "url": "not counted"}) == 9
sent.clear()
FD = "https://sportsbook.fanduel.com/"
for bad in (FD.replace("https", "http") + "a", "https://sportsbook.{state}.fanduel.com/x", "javascript:alert(1)", FD + "a b", "",
            None, FD + "a)b", FD + "a" * 2000):
    e = S.alert_embed(play(1, bad))
    assert "url" not in e and "Open bet slip" not in e["description"], bad
# only the books' own addresses are linked: an alert says to act fast, so a link elsewhere is left off (2026-12-23)
for good in (FD + "addToBetslip?marketId=1", "https://sportsbook.draftkings.com/event/1?outcomes=0ML1_1",
             "https://sportsbook.caesars.com/us/nj/bet/betslip?selectionIds=1",
             "https://fanatics.onelink.me/5kut/ab1?deep_link_value=sports-betslip&af_force_deeplink=true&pid=x&deep_link_sub1=%5B123%2C456%5D"):
    assert S.bet_link({"link": good}) == good == S.alert_embed(play(1, good))["url"], good
logged.clear()
for bad in ("https://fanduel-login.example/slip", "https://sportsbook.fanduel.com.evil.example/a", "https://notfanduel.com/a",
            "https://sportsbook.fanduel.com@evil.example/a", "https://evil.example/sportsbook.fanduel.com",
            "https://evil.example%2f.fanduel.com/a", "https://evil.example?.fanduel.com", "https://other.onelink.me/a",
            "https://evil.example\u2044.fanduel.com/a", "https:///a",
            # a link service: these parameters send you on
            "https://fanatics.onelink.me/5kut?pid=x&af_r=https%3A%2F%2Fevil.example%2Flogin",
            "https://fanatics.onelink.me/5kut?af_web_dp=https%253A%252F%252Fevil.example", "https://fanatics.onelink.me/?af_r=//evil.example",
            "https://fanatics.onelink.me/5kut?pid=x&af_r=https%3A%5C%5Cevil.example", "https://fanatics.onelink.me/5kut?af_dp=evil%3A",
            "https://fanatics.onelink.me/5kut?deep_link_value=https%3A%2F%2Fevil.example", "https://fanduel-login.example/again"):
    e = S.alert_embed(play(1, bad))
    assert "url" not in e and "Open bet slip" not in e["description"], bad
assert sum("fanduel-login.example" in x for x in logged) == 1 and all("left off" in x for x in logged), logged  # once each

answers[:] = [400]                                     # Discord refuses the cards: the play still arrives, as text
logged.clear()
S.alert([play(1), play(2)])
assert len(sent) == 2 and sent[0]["embeds"] and "embeds" not in sent[1]
assert "Player Number1" in sent[1]["content"] and "Player Number2" in sent[1]["content"]
assert sent[1]["allowed_mentions"] == {"parse": []}
assert any("0 is not valid" in x for x in logged) and not any("discord.invalid" in x for x in logged)
for codes, n in (([400, 400], 2), ([500], 1), ([404], 1)):   # refused twice, or any other error: no more tries
    sent.clear(); answers[:] = codes; logged.clear()
    S.alert([play(1)])
    assert len(sent) == n and not answers and any("alert failed" in x for x in logged), codes


# ---------------------------------------------------------------- 3. late scratch: what really went out
def scratch(i, market="player_points"):
    return {"id": f"s{i}", "player": f"Mate {i}", "market": market, "point": 11.5, "price": -110, "book": "fanduel",
            "commence": LATER, "news_at": S.iso(now), "moved": 0, "projection": 14.2, "bump": 2.4, "edge": 2.7,
            "pre_point": 11.5, "n_without": 9, "out_player": "Star Player", "team": "Miami Heat", "source": "ESPN",
            "game": "Los Angeles Clippers @ Miami Heat", "event_id": "g1", "first_seen": S.iso(now),
            "link": "https://sportsbook.fanduel.com/" + "x" * 300}


sent.clear()
assert L.alert([scratch(i) for i in range(10)]) == 10 and len(sent) == 2     # 10 of these cards don't fit one message
assert all(sum(map(S.embed_chars, m["embeds"])) <= 6000 for m in sent)
assert L.alert([scratch(1, "player_threes")]) == 0 and L.alert([]) == 0      # not on the alert list, nothing new
answers[:] = [500]
assert L.alert([scratch(1)]) == 0
L.scoreboard = lambda t, before=(): []
L.pull_stale_snaps = lambda: None
L.check_news = lambda *a: []
L.save_rows = L.save_state = lambda *a: None
L.follow = lambda state, rows, t, new: new.extend([scratch(1), scratch(2, "player_threes")])
logged.clear()
L.tick({}, {}, {}, now)
assert any(x.startswith("logged 2, sent 1 to Discord") for x in logged), logged

# ---------------------------------------------------------------- 4. a feed that is down says so
S.STATUS["last_feed"] = None


def down(req, timeout=None):
    raise urllib.error.HTTPError(req.full_url, 503, "x", {}, io.BytesIO(b""))


S.urllib.request.urlopen = down
logged.clear()
assert S.get("basketball_nba/odds") is None and S.STATUS["last_feed"] is None
assert logged == ["HTTP 503 basketball_nba/odds: gave up after 3 tries"], logged


# in the fast loop one pull waits for the next: two short tries, and no wait after the last (self-audit 2026-12-27)
waits, naps = [], []
S.time.sleep = naps.append


def hangs(req, timeout=None):
    waits.append(timeout)
    raise TimeoutError("timed out")


for answer in (hangs, down):
    S.urllib.request.urlopen = answer
    assert S.get("basketball_nba/odds") is None
assert waits == [30] * 3 and naps == [3, 3, 3, 6], (waits, naps)
waits.clear(), naps.clear(), logged.clear()
S._TL.quick = True
for answer in (hangs, down):
    S.urllib.request.urlopen = answer
    assert S.get("basketball_nba/odds") is None
assert waits == [15, 15] and naps == [3, 3] and logged[-1] == "HTTP 503 basketball_nba/odds: gave up after 2 tries", (waits, naps)
del S._TL.quick
seen, keep = [], S.fast_poll


def one_pass(rows):
    seen.append(getattr(S._TL, "quick", False))
    raise SystemExit


S.fast_poll = one_pass
try:
    S.fast_loop({})
except SystemExit:
    pass
assert seen == [True]                                    # and the fast loop's thread is the one that asks that way
S._TL.quick = False
S.fast_poll, S.time.sleep = keep, lambda s: None


class Answer(io.BytesIO):
    headers = {}


S.urllib.request.urlopen = lambda req, timeout=None: Answer(b"[]")
assert S.get("basketball_nba/events") == [] and S.STATUS["last_feed"] is None      # the free list is not the odds feed
assert S.get("basketball_nba/odds") == [] and time.time() - S.ts(S.STATUS["last_feed"]) < 5

src = open(os.path.join(os.path.dirname(HERE), "deploy", "health.py"), encoding="utf-8").read()
H = {}
exec(src.split("# Stale lines: both loops")[0], H)     # the functions only: the checks below them ping
ago = lambda m: S.iso(now - 60 * m)
good = {"last_poll": ago(4), "last_fast": ago(0), "last_feed": ago(0), "fast_error": None}
assert H["scanner"](good, now)[0]
assert not H["scanner"](dict(good, last_feed=ago(30)), now)[0]          # every pull failing: both loops still tick
assert not H["scanner"](dict(good, last_feed=None), now)[0]             # nothing since the restart
assert not H["scanner"](dict(good, last_poll=ago(30)), now)[0]          # one loop stuck, the other fine
assert not H["scanner"](dict(good, last_fast=ago(30)), now)[0]
assert not H["scanner"](dict(good, last_fast=None, fast_error="KeyError"), now)[0]
assert H["scanner"](dict(good, last_fast=None), now)[0]                 # the fast loop switched off
assert "odds feed 30 min ago" in H["scanner"](dict(good, last_feed=ago(30)), now)[1]


# Discord forgot an alert channel's webhook: every alert is lost, so the check goes red (self-audit 2026-12-27)
H["R"] = os.path.dirname(HERE)
os.environ.update(STALE_WEBHOOK="https://discord.invalid/a", LIVE_WEBHOOK="https://discord.invalid/b")
asked, codes, real_open = [], {}, S.urllib.request.urlopen


def discord(req, timeout=None):
    assert req.get_method() == "GET" and req.data is None and timeout == 10
    asked.append(req.full_url[-1])
    code = codes.get(req.full_url[-1], 200)
    if code == 0:
        raise TimeoutError("timed out")
    if code != 200:
        raise urllib.error.HTTPError(req.full_url, code, "x", {}, io.BytesIO(b""))
    return Answer(b"{}")


S.urllib.request.urlopen = discord
assert H["channels"]() == (True, "Discord channels known") and asked == ["a", "b"]
for code, ok in ((404, False), (401, False), (0, True), (429, True), (500, True), (403, True)):  # slow or busy is no fault
    for which, name in (("a", "of the alerts "), ("b", "of the live alerts ")):
        codes.clear(); codes[which] = code
        got = H["channels"]()
        assert got[0] is ok and (got[1] == "Discord didn't answer" if ok else name in got[1] and str(code) in got[1]) and "discord.invalid" not in got[1], (code, got)
S.urllib.request.urlopen = real_open
del os.environ["LIVE_WEBHOOK"]
import nba_live_alerts
nba_live_alerts.WEBHOOK_FILE = os.path.join(tmp, "none")
S.urllib.request.urlopen = lambda req, timeout=None: Answer(b"{}")
assert H["channels"]() == (False, "no Discord channel set up for the live alerts")
for junk in ("discord.invalid/a", "https://", "https://discord.invalid", "x y", "https://discord.invalid/a b"):   # nor could these be posted to
    os.environ["LIVE_WEBHOOK"] = junk
    assert H["channels"]() == (False, "no Discord channel set up for the live alerts"), junk
del os.environ["LIVE_WEBHOOK"]
S.urllib.request.urlopen = real_open


TT = os.path.join(tmp, "srv", "Model", "tennis-longshots", "tracking")
os.makedirs(TT)
LIVE = {n: {"last_poll": time.time(), "last_ok": time.time() - 660, "stopped": ""} for n in ("nba_live_props", "nba_live_fav")}


DISC = (True, "Discord channels known")


def health(status, dash):
    """What health.py pings, from the scanner's status (None: no board file) and the dashboard's NFL state (None: down)."""
    code = src
    env = {}
    exec(code.split("# Stale lines: both loops")[0], env)
    out = {}
    env["ping"] = lambda var, ok, note="": out.update({var: (ok, note)})
    env["R"] = os.path.join(tmp, "srv")
    f = os.path.join(env["R"], "stale-lines", "tracking", "stale_board.json")
    os.makedirs(os.path.dirname(f), exist_ok=True)
    if status is None:
        if os.path.exists(f):
            os.remove(f)
    else:
        with open(f, "w") as fh:
            json.dump({"status": status, "board": []}, fh)

    def get(url):
        if dash is None:
            raise OSError("refused")
        assert url.endswith(":8050/api/state"), url
        return {"state": dash}
    env["get"] = get
    env["channels"] = lambda: DISC
    for name, st in LIVE.items():
        with open(os.path.join(TT, name + "_state.json"), "w") as fh:
            json.dump(st, fh)
    exec("# Stale lines: both loops" + code.split("# Stale lines: both loops")[1], env)
    return out


# HC_NFL is the scanner's alarm (Thomas, 2026-12-21): green only while the scanner and the dashboard are both fine
real = time.time()
fresh = {k: S.iso(real - 60) for k in ("last_poll", "last_fast", "last_feed")}
off = {"off": True}
h = health(fresh, off)
assert h["HC_NFL"][0] is True and h["HC_STALE"][0] is True and "odds feed 1 min ago" in h["HC_NFL"][1], h
for k in fresh:
    h = health(dict(fresh, **{k: S.iso(real - 1800)}), off)
    assert h["HC_NFL"][0] is False and h["HC_STALE"][0] is False, (k, h)
assert health(None, off)["HC_NFL"][0] is False                          # no board file
# and for the NBA live logs, whose plays are alerted too (self-audit 2026-12-24)
assert "live props 11 min ago, live favourites 11 min ago" in health(fresh, off)["HC_NFL"][1]
for n in list(LIVE):
    was = LIVE[n]
    for bad in (dict(was, last_ok=real - 1900), dict(was, last_ok=0), {}, []):
        LIVE[n] = bad                       # polls that don't finish, or never did; no poll yet; a broken file
        h = health(fresh, off)
        assert h["HC_NFL"][0] is False and h["HC_STALE"][0] is True, (n, bad, h)
    LIVE[n] = {"last_poll": real - 60}      # from before last_ok was written
    assert health(fresh, off)["HC_NFL"][0] is True
    LIVE[n] = dict(was, last_ok=real - 9e5, stopped="credit guard: 9 left")    # stopped by its own rule: said, no alarm
    h = health(fresh, off)["HC_NFL"]
    assert h[0] is True and "stopped, credit guard: 9 left" in h[1], h
    LIVE[n] = was
DISC = (False, "Discord no longer knows the webhook of the alerts (HTTP 404)")
assert health(fresh, off)["HC_NFL"][0] is False and DISC[1] in health(fresh, off)["HC_NFL"][1]
DISC = (True, "")
assert health(fresh, None)["HC_NFL"][0] is False                        # dashboard down
assert health(fresh, {"last_scan": None})["HC_NFL"][0] is False         # the NFL scan switched back on and not scanning
assert health(fresh, {"last_scan": time.strftime("%I:%M %p")})["HC_NFL"][0] is True
# the tennis paper logs and the Kalshi big-order tracker are off (Thomas, 2026-12-22): their checks stay green, no
# false alarm. Switched back on, they answer for the jobs again: here neither has ever run
os.environ.pop("TENNIS_LOGS", None)
assert [health(fresh, off)[k] for k in ("HC_TENNIS", "HC_KALSHI")] == [(True, "tennis paper logs off")] * 2
os.environ["TENNIS_LOGS"] = "1"
assert not any(health(fresh, off)[k][0] for k in ("HC_TENNIS", "HC_KALSHI"))
with open(os.path.join(TT, "dashboard_state.json"), "w") as fh:
    json.dump({"last": {"tour_scan": real - 600}}, fh)
open(os.path.join(TT, "kalshi_tracker.log"), "w").close()
assert all(health(fresh, off)[k][0] for k in ("HC_TENNIS", "HC_KALSHI"))
del os.environ["TENNIS_LOGS"]

# ---------------------------------------------------------------- 5. one day everywhere: 12:30 AM is still last night
night = S.ts("2026-12-21T05:30:00Z")                    # Monday 12:30 AM Eastern: Sunday's game
g = dict(scratch(1), kind="prop", sport="NBA", pick="Over", commence=S.iso(night), result="win", profit=0.91, ev=5.0,
         fair=0.52, clv=2.0, close_fair=0.53)
assert "1-0" in S.daily_payload({"a": g}, date(2026, 12, 20))["content"]
assert "no plays" in S.daily_payload({"a": g}, date(2026, 12, 21))["content"]
tot = dict(g, market="totals", player="", pick="Under", point="221.5")
assert "**Under 221.5** `-110` FanDuel · Los Angeles Clippers @ Miami Heat" in S.daily_payload({"a": tot}, date(2026, 12, 20))["embeds"][0]["description"]
assert W.in_week(g, date(2026, 12, 14)) and not W.in_week(g, date(2026, 12, 21))

# ---------------------------------------------------------------- 6. the Logged tab
S.load_log = lambda: {str(i): dict({c: "" for c in S.COLS}, id=str(i), sport="NBA", kind="game", market="h2h", pick="Home",
                                   book="fanduel", price="110", fair="0.5", ev="5", best_ev="5", confirm='{"novig": 2}',
                                   commence=S.iso(now - 9000 - i), first_seen=S.iso(now - 9999 - i)) for i in range(2500)}
v = S.view(now)
assert v["logged"] == len(v["recent"]) == 2500                          # it stopped at 2,000
S.RECENT = 100
v = S.view(now)
assert v["logged"] == 2500 and len(v["recent"]) == 100 and v["recent"][0]["first_seen"] == S.iso(now - 9999)
page = open(os.path.join(os.path.dirname(HERE), "nfl-props-tracker", "app.html"), encoding="utf-8").read()
assert "(v.logged||0)>(v.recent||[]).length" in page                    # past the limit the page says so
tab = page[page.index("function log(){"):page.index("/* Stale lines: NBA late-scratch alerts */")]
import re
row_fields = set(re.findall(r"\br\.([a-z_]+)", tab)) - {"map", "length"}
assert row_fields <= set(S.RECENT_COLS), row_fields - set(S.RECENT_COLS)  # every column the tab reads is sent

# ---------------------------------------------------------------- 7. a player who played is never graded void
S.time.sleep = lambda s: None
logged.clear()
box = {"herbert jones": {"PTS": 3.0, "3PM": 1.0}, "jaylin williams": {"PTS": 9.0}, "cameron johnson": {"PTS": 12.0}, "kris murray": {}}
assert S.norm("Herb Jones") == "herbert jones" and S.norm("Ronald Holland II") == S.norm("Ron Holland")
assert S.find_player(box, "Herb Jones")["PTS"] == 3 and S.find_player(box, "Cam Johnson")["PTS"] == 12
assert S.find_player(box, "Kris Murray") == {} and not logged                     # listed, sat out
assert S.find_player(box, "Jalen Williams") is None                               # a teammate, not a spelling
assert logged == ["NBA Jalen Williams is not in ESPN's box score; same last name there: jaylin williams"], logged
assert S.find_player(box, "Jayson Tatum") is None and len(logged) == 1
assert S.find_player(dict(box, **{"camden johnson": {"PTS": 1.0}}), "Cam Johnson") is None   # two of them: neither
assert S.find_player({"elias pettersson": {"S": 1.0}}, "Eli Pettersson", "NHL") is None       # NBA only
assert L.pkey("Herb Jones") == L.pkey("Jones, Herbert") == "herbertjones"

T0 = "2026-12-20T18:00:00Z"
prow = lambda i, player, mkt, pick, pt, price, sport="NFL", ev="n1", **kw: dict(
    {c: "" for c in S.COLS}, id=i, sport=sport, kind="prop", event_id=ev, game="Cincinnati Bengals @ Carolina Panthers",
    commence=T0, market=mkt, player=player, pick=pick, point=str(pt), price=str(price), **kw)
team = lambda ha, i, name: {"homeAway": ha, "team": {"id": i, "displayName": name}}
GAME = {"events": [{"id": "55", "status": {"type": {"completed": True}}, "competitions": [{"competitors": [
    team("home", "29", "Carolina Panthers"), team("away", "4", "Cincinnati Bengals")]}]}]}
BOX = {"boxscore": {"players": [{"statistics": [{"name": "receiving", "labels": ["REC"], "keys": ["receptions"], "athletes": [
    {"athlete": {"displayName": "Raheim Sanders"}, "stats": ["2"]}]}]}]}}
S.espn = lambda path, league="basketball/nba": GAME if path.startswith("/scoreboard") else BOX
entry = lambda pid, last, valid: {"playerId": pid, "valid": valid, "didNotPlay": False, "displayName": last, "athlete": {
    "$ref": f"http://sports.core.api.espn.com/v2/sports/football/leagues/nfl/seasons/2026/athletes/{pid}?lang=en&region=us"}}
ROSTER = {"29": [entry(1, "Sanders", True), entry(2, "Waller", False), entry(5, "Sanders", True)], "4": [entry(3, "Clifford", False)]}
PEOPLE = {"1": "Ja'Tavion Sanders", "2": "Darren Waller", "3": "Sean Clifford", "5": "Raheim Sanders"}
asked = []


def core(url):
    asked.append(url)
    assert url.startswith("https://sports.core.api.espn.com/")
    k = url.rstrip("/").split("/")
    return {"entries": ROSTER[k[-2]]} if k[-1] == "roster" and ROSTER else {"fullName": PEOPLE[k[-1]]} if k[-1] in PEOPLE else None


S.espn_core = core
import importlib.util                                       # a fresh copy: parts 1 and 6 replaced some of S's functions
spec = importlib.util.spec_from_file_location("stale_fresh", S.__file__)
F = importlib.util.module_from_spec(spec)
spec.loader.exec_module(F)
F.log, F.espn, F.espn_core, F.get = logged.append, S.espn, core, lambda *a, **k: None
rows = {r["id"]: r for r in (prow("a", "Ja'Tavion Sanders", "player_receptions", "Under", 0.5, 125),   # on the field, no catch
                             prow("b", "Ja'Tavion Sanders", "player_receptions", "Over", 0.5, -150),
                             prow("c", "Darren Waller", "player_receptions", "Under", 1.5, 100),       # inactive
                             prow("d", "Sean Clifford", "player_pass_yds", "Under", 9.5, 100),         # dressed, never on
                             prow("e", "Raheim Sanders", "player_receptions", "Over", 1.5, 100))}      # in the box score
t = S.ts(T0) + 5 * 3600
assert F.grade(rows, t) == 5
assert [rows[k]["result"] for k in "abcde"] == ["win", "loss", "void", "void", "win"], rows
assert rows["a"]["actual"] == 0.0 and rows["a"]["profit"] == 1.25
assert len([u for u in asked if u.endswith("roster")]) == 4   # asked once a player, and no further than his team
# ESPN's roster doesn't answer: neither void nor graded, asked again next time
ROSTER, keep = {}, ROSTER
rows = {"a": prow("a", "Ja'Tavion Sanders", "player_receptions", "Under", 0.5, 125)}
assert F.grade(rows, t) == 0 and rows["a"]["result"] == ""
# plays graded void before the fix are looked at once more, and only once
old = dict(result="void", profit="0.0", graded_at="2026-12-20T21:00:00Z")
rows = {"a": prow("a", "Ja'Tavion Sanders", "player_receptions", "Under", 0.5, 125, **old),
        "c": prow("c", "Darren Waller", "player_receptions", "Under", 1.5, 100, **old)}
late = S.ts(F.VOID_FIX) + 9 * 86400
assert F.grade(rows, late) == 0 and rows["a"]["result"] == "void" and rows["a"]["graded_at"] == old["graded_at"]   # no answer
ROSTER = keep
assert F.grade(rows, late) == 2 and [rows[k]["result"] for k in "ac"] == ["win", "void"]
asked.clear()
assert F.grade(rows, late + 60) == 0 and not asked
BOX = {"boxscore": {"players": []}}                                                # final, box score not up yet
rows = {"e": prow("e", "Raheim Sanders", "player_receptions", "Over", 1.5, 100)}
assert F.grade(rows, t) == 0 and rows["e"]["result"] == ""
print("quiet failures OK")
