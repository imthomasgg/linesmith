"""Offline test for the live plays' Discord alerts (Thomas, 2026-12-22): only plays in a market on the alert list, only
to the live plays' own channel, each play once, never a word about it elsewhere. Temp files, fake Discord, no network."""
import json, os, sys, tempfile, threading
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nba_live_alerts as A
import nba_live_fav as F
import nba_live_props as N

tmp = tempfile.mkdtemp()
for k in ("LIVE_WEBHOOK", "STALE_WEBHOOK", "DISCORD_WEBHOOK"):
    os.environ.pop(k, None)
A.WEBHOOK_FILE = os.path.join(tmp, "live_webhook")
S = A._stale()
import clv as C
S.LOG = os.path.join(tmp, "s.log")
assert C.LIVE_TRACKERS == (N.TRACKER, F.TRACKER) and set(C.LIVE_TRACKERS) <= set(C.ALERT_TRACKERS)
assert [N.market_name(s) for s in N.SERIES] == ["In-game points", "In-game rebounds", "In-game assists", "In-game threes"]


def put(markets):
    with open(C.ALERTS, "w", encoding="utf-8") as f:
        json.dump({"markets": [{"tracker": t, "market": m} for t, m in markets]}, f)
    # every rewrite gets a time of its own: two in one clock tick had the same one on the server, so the second didn't count
    put.n = getattr(put, "n", 0) + 1
    st = os.stat(C.ALERTS)
    os.utime(C.ALERTS, ns=(st.st_atime_ns, st.st_mtime_ns + put.n * 1_000_000_000))


C.ALERTS = os.path.join(tmp, "alerts.json")
SWITCH, A.SIDES_OFF = A.SIDES_OFF, {}  # the list and the cards first; the sides Thomas turned off have their own part below
put([(N.TRACKER, "In-game points"), (N.TRACKER, "In-game threes"), ("Stale lines", "NBA Assists")])
hook, logged = [], []
S.post = lambda url, m, what="": hook.append((url, m)) or True


def play(player, stat, edge=0.122, american=120, fair=0.51, side="Under", **kw):
    return dict({"logged_at": "2026-12-19T01:00:00Z", "min_in": 20, "book": "fanduel", "american": american,
                 "kalshi_fair": fair, "edge": edge, "side": side, "pick": f"{player} {side} 24.5 {N.STAT_NAMES[stat]}",
                 "matchup": "UTA @ BOS", "market_name": N.market_name(stat), "bar": N.EDGE, "up_pct": 30,
                 "link": "https://sportsbook.fanduel.com/addToBetslip?marketId=1&selectionId=2"}, **kw)


batch = [play("Al", "PTS"), play("Bo", "REB", 0.4), play("Cy", "3PM", 0.2), play("Di", "AST", 0.3)]
# no channel of its own yet: nothing is sent anywhere, even with the other channels set up, and the log says so
os.environ["DISCORD_WEBHOOK"] = os.environ["STALE_WEBHOOK"] = "https://hook.example/other"
assert A.webhook() is None and C.live_channel() is False
assert A.send(N.TRACKER, batch, logged.append) == 0 and hook == [] and logged == ["no live channel set up, 2 alert(s) not sent"]
# the channel's webhook saved in the file: picked up at the next alert, only listed markets, biggest edge first
with open(A.WEBHOOK_FILE, "w") as f:
    f.write("https://hook.example/live\n")
assert C.live_channel() is True
assert A.send(N.TRACKER, batch, logged.append) == 2 and logged[-1] == "sent 2 of 2 alert(s) to Discord"
assert len(hook) == 1 and hook[0][0] == "https://hook.example/live", hook
m = hook.pop()[1]
assert m["content"] == ("2 live plays: Cy Under 24.5 threes +120 at FanDuel · edge +20.0% | "
                        "Al Under 24.5 points +120 at FanDuel · edge +12.2%"), m["content"]
e = m["embeds"][1]
v = {f["name"]: f["value"] for f in e["fields"]}
assert e["title"] == "Al Under 24.5 points   +120" and e["author"]["name"] == "NBA live · In-game points · 20 min after tip", e
assert v == {"Edge": "`+12.2%`", "Playable to": "`+116`", "Kalshi fair": "`-104` (51.0%)",
             "Act fast": "Only 30% of these are still up a minute later. Skip it if the price is worse than playable to."}, v
assert e["url"].startswith("https://sportsbook.fanduel.com/") and "Open bet slip" in e["description"] and "UTA @ BOS" in e["description"]
json.dumps(m)
# the same market name in another tracker doesn't count, and a batch with nothing listed sends nothing
assert A.send(F.TRACKER, [play("Al", "PTS")], logged.append) == 0 and A.send(N.TRACKER, [play("Di", "AST")], logged.append) == 0
assert hook == []
# one play; a link Discord wouldn't take is left out; no "still up" figure yet
A.send(N.TRACKER, [play("Al", "PTS", american=-150, fair=0.7, link="https://sportsbook.fanduel.com/{state}/a", up_pct=None)], logged.append)
m = hook.pop()[1]
assert m["content"] == "Live: Al Under 24.5 points -150 at FanDuel · edge +12.2%" and "url" not in m["embeds"][0], m
assert m["embeds"][0]["fields"][3]["value"].startswith("Skip it") and "bet slip" not in m["embeds"][0]["description"]
# Overs of the live props never alert (Thomas, 2026-12-27: "Off"), nor do threes Unders (2026-12-28: "Turn them off");
# the other Unders do. Nor do the live favourites, at any book (2026-12-28)
A.SIDES_OFF = SWITCH
assert SWITCH == {(N.TRACKER, None, "Over"): "2026-12-27", (N.TRACKER, "In-game threes", "Under"): "2026-12-28",
                  (F.TRACKER, F.MARKET, None): "2026-12-28"}
assert A.send(N.TRACKER, [play("Cy", "3PM", 0.9, side=x) for x in ("Over", "Under")], logged.append) == 0 and hook == []
what = lambda m, side, book="fanduel", day=None, t=N.TRACKER: A.alerts_off(t, m, side, book, day)
assert what("In-game threes", "Under") == "Threes Unders" == what("In-game threes", "Under", "fanatics")
assert what("In-game threes", "Over") == "Overs" and what("In-game points", "Under") is None
assert what("In-game threes", "Under", day="2026-12-27") is None and what("In-game threes", "Under", day="2026-12-28") == "Threes Unders"
assert what("In-game threes", "Under", "fanatics", "2026-12-27") == "Fanatics"
assert what(F.MARKET, None, t=F.TRACKER) == "Moneyline" == what(F.MARKET, "", "fanatics", "2026-12-28", F.TRACKER)
assert what(F.MARKET, "", "fanatics", "2026-12-27", F.TRACKER) == "Fanatics" and what(F.MARKET, "", "fanduel", "2026-12-27", F.TRACKER) is None
overs = [play("Al", "PTS", side="Over"), play("Cy", "3PM", 0.9, side="Over")]
assert A.send(N.TRACKER, overs, logged.append) == 0 and hook == []
assert A.send(N.TRACKER, overs + [play("Ed", "PTS")], logged.append) == 1
assert hook.pop()[1]["content"] == "Live: Ed Under 24.5 points +120 at FanDuel · edge +12.2%" and hook == []
# a side on the list by itself (Thomas, 2027-01-02) alerts and the other doesn't, whatever is off
every = [play("Al", s, side=side) for s in N.SERIES for side in ("Over", "Under")]
SWITCH, A.SIDES_OFF = A.SIDES_OFF, {}
with open(C.ALERTS, "w") as f:
    json.dump({"markets": [{"tracker": N.TRACKER, "market": "In-game points", "side": "Over"},
                           {"tracker": N.TRACKER, "market": "In-game assists", "side": "Under"}]}, f)
os.utime(C.ALERTS, ns=(1, 1))
assert A.send(N.TRACKER, every, logged.append) == 2
assert (c := hook.pop()[1]["content"]).count(" Over ") == c.count(" Under ") == 1 and "Over 24.5 points" in c and "assists" in c, c
A.SIDES_OFF = SWITCH
# the nightly self-audit adding a side, even every side there is, doesn't turn any of them back on
put([(N.TRACKER, "In-game points")])
new = C.add_alerts([{"tracker": N.TRACKER, "market": N.market_name(s), "side": side, "added": "2026-12-28", "with_close": 500,
                     "clv": 9.0} for s in N.SERIES for side in ("Over", "Under")])
assert len(new) == 6 and {(N.TRACKER, N.market_name(s), "Over") for s in N.SERIES if s != "PTS"} <= C.alerting()  # points: listed whole
assert A.send(N.TRACKER, every, logged.append) == 3
assert " Over " not in (c := hook.pop()[1]["content"]) and c.count(" Under ") == 3 and "threes" not in c and hook == [], c
put([(N.TRACKER, "In-game points")])
assert len(C.add_alerts([{"tracker": F.TRACKER, "market": F.MARKET, "side": None, "added": "2026-12-29", "with_close": 500, "clv": 9.0}])) == 1
fav = lambda b: dict(play("BOS", "PTS", 0.3, side=None), market_name=F.MARKET, pick="BOS ML", book=b)
assert A.send(F.TRACKER, [fav(b) for b in A.BOOK], logged.append) == 0 and hook == []
off, whole = C.sides_off(), {(N.TRACKER, N.market_name(s), None) for s in N.SERIES} | {(F.TRACKER, F.MARKET, None)}
assert {"tracker": F.TRACKER, "market": F.MARKET, "side": None, "since": "2026-12-28"} in off and C.sides_on(whole, off, F.TRACKER, F.MARKET) == []
assert {"tracker": N.TRACKER, "market": None, "side": "Over", "since": "2026-12-27"} in off
assert {"tracker": N.TRACKER, "market": "In-game threes", "side": "Under", "since": "2026-12-28"} in off
assert {s: C.sides_on(whole, off, N.TRACKER, N.market_name(s)) for s in N.SERIES} == {
    s: [] if s == "3PM" else ["Under"] for s in N.SERIES}  # threes: both ways off, not shown as alerting
# nor does any live play at Fanatics, prop or favourite (Thomas, 2026-12-27), whatever markets are listed
assert A.BOOKS_OFF == {"fanatics": "2026-12-27"} and C.books_off() == [{"book": "Fanatics", "since": "2026-12-27"}]
put([(N.TRACKER, N.market_name(s)) for s in N.SERIES] + [(F.TRACKER, F.MARKET)])
del A.SIDES_OFF[(F.TRACKER, F.MARKET, None)]  # a favourite back on: Fanatics is still off for it
assert A.send(N.TRACKER, [play("Al", s, 0.9, book="fanatics", side=x) for s in N.SERIES for x in ("Over", "Under")], logged.append) == 0
assert A.send(F.TRACKER, [fav("fanatics")], logged.append) == 0 and hook == []
assert A.send(N.TRACKER, [play("Al", "PTS", 0.9, book="fanatics"), play("Bo", "REB", book="draftkings"), play("Cy", "AST")], logged.append) == 2
assert "Fanatics" not in (c := hook.pop()[1]["content"]) and "at DraftKings" in c and "at FanDuel" in c, c
assert A.send(F.TRACKER, [fav("fanatics"), fav("draftkings")], logged.append) == 1
assert hook.pop()[1]["content"] == "Live: BOS ML +120 at DraftKings · edge +30.0%" and hook == []
# an unreadable list sends nothing, never every market
with open(C.ALERTS, "w") as f:
    f.write("{nope")
os.utime(C.ALERTS, ns=(1, 1))
assert A.send(N.TRACKER, batch, logged.append) == 0 and hook == [] and logged[-1].startswith("alert list unreadable, 4 alert(s)")

# playable to: the worst price that still clears the 10% bar, on both sides of even money
for fair in [x / 200 for x in range(40, 197)]:
    p = A.playable(fair, 0.10)
    assert abs(p) >= 100 and fair * F.dec(p) - 1 >= 0.10 - 1e-9, (fair, p)
    worse = p - 1 if p > 100 else -101 if p == 100 else p - 1
    assert fair * F.dec(worse) - 1 < 0.10, (fair, p)
# the share still up needs 100 checked plays
up = lambda n, k: A.still_up([{"still_offered": "1"}] * k + [{"still_offered": "0"}] * (n - k) + [{"still_offered": ""}] * 9)
assert up(99, 30) is None and up(100, 30) == 30

# alert() runs in the background and a crash in it only reaches the log
gate, done = threading.Event(), threading.Event()
A.send = lambda t, p, log: (gate.wait(5), done.set(), 1 / 0)
A.alert(N.TRACKER, [], logged.append)
assert not any(t.name == "nba_live_alerts" for t in threading.enumerate())
A.alert(N.TRACKER, batch, logged.append)
assert not done.is_set()          # it came back while Discord was still busy
t = next(t for t in threading.enumerate() if t.name == "nba_live_alerts")
gate.set(); t.join(5)
assert done.is_set() and logged[-1] == "alert error: ZeroDivisionError: division by zero", logged[-1]
print("test_nba_live_alerts: ok")
