"""Offline test for the Discord alert list (Thomas, 2026-12-21): only plays in a market on clv.ALERTS go to Discord,
from the stale-line scanner; everything is still logged. A market earns a place with 100+ plays
with a close and an average CLV of 0 or more; the nightly self-audit reads alert_check() and adds with add_alerts().
Every entry on the committed list met that bar the day it was added. Temp files, fake Discord, no network."""
import json, os, shutil, subprocess, sys, tempfile, time
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import clv as C
import stale_lines as S

REPO_LIST = C.ALERTS
tmp = tempfile.mkdtemp()
S.TRACK, S.LOG = tmp, os.path.join(tmp, "s.log")
NOW = S.ts("2026-12-21T18:00:00Z")

# ---- the committed list: valid, no repeats, only alerting trackers, and every entry met the bar when it was added
assert C.ALERTS == os.path.join(HERE, "alert_markets.json")
listed = C.load_alerts()
keys = [(m["tracker"], m["market"]) for m in listed]
assert len(keys) == len(set(keys)), keys
for m in listed:
    assert m["tracker"] in C.ALERT_TRACKERS, m
    assert time.strptime(m["added"], "%Y-%m-%d") and m["with_close"] >= C.FLAG_N and m["clv"] >= 0, m
assert {("NBA live props", f"In-game {x}") for x in ("points", "threes", "rebounds")} <= set(keys), keys  # 2026-12-22
assert {("Stale lines", f"NBA {x}") for x in ("Points", "Rebounds", "Assists", "3s made")} <= set(keys), keys
assert C.alerting() == frozenset(keys)


# ---- the stale-line scanner sends only listed markets; the rest are left out of Discord (still in the log)
def put(markets, path=None):
    p = path or C.ALERTS
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"rule": "test", "markets": [{"tracker": t, "market": m} for t, m in markets]}, f)
    # every rewrite gets a time of its own: two in one clock tick had the same one on the server, so the second didn't count
    put.n = getattr(put, "n", 0) + 1
    st = os.stat(p)
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + put.n * 1_000_000_000))


C.ALERTS = os.path.join(tmp, "alerts.json")
put([("Stale lines", "NBA Points"), ("Stale lines", "NBA Total")])
assert C.alerting() == {("Stale lines", "NBA Points"), ("Stale lines", "NBA Total")}


def play(sport, market, ev=4.0, player="", pick="Under"):
    return {"sport": sport, "market": market, "kind": "prop" if market.startswith("player_") else "game",
            "player": player, "pick": pick, "point": 20.5, "price": 110, "book": "draftkings", "ev": ev, "fair": 0.5,
            "fair_odds": 100, "playable_to": 105, "confirm": {"pinnacle": 1.0}, "game": "Away @ Home",
            "commence": "2026-12-22T00:00:00Z", "first_seen": S.iso(NOW), "link": ""}


assert S.market_name(play("NBA", "player_points")) == "NBA Points"
assert S.market_name(play("NBA", "alternate_totals")) == "NBA Alt total"  # an alternate line is its own market here
hook = []
S.post = lambda url, m, what="": hook.append(m) or True
os.environ["STALE_WEBHOOK"] = "https://hook.example/alert"
batch = [play("NBA", "player_points", 5.0, "A"), play("NCAAB", "h2h", 9.0), play("NBA", "alternate_totals", 8.0),
         play("NBA", "player_rebounds", 7.0, "B"), play("NBA", "totals", 3.0), play("NBA", "player_points", 6.0, "C")]
S.alert(batch)
assert len(hook) == 1 and [e["author"]["name"].split(" · ")[:2] for e in hook[0]["embeds"]] == [
    ["NBA", "Points"], ["NBA", "Points"], ["NBA", "Total"]], hook  # best EV first, only the listed markets
assert hook[0]["content"].startswith("3 new stale lines") and "NCAAB" not in json.dumps(hook), hook[0]["content"]
hook.clear()
S.alert([play("NCAAB", "h2h"), play("NBA", "player_rebounds", player="B")])
assert hook == []  # nothing listed in the batch: no message at all
put([("Stale lines", "NBA Points"), ("Stale lines", "NCAAB Moneyline")])  # the audit adds one: no restart needed
S.alert([play("NCAAB", "h2h")])
assert len(hook) == 1 and hook[0]["content"].startswith("New stale line"), hook
hook.clear()

# NBA rebounds, points and assists Overs never alert (Thomas, 2026-12-28); their Unders do, and so do both sides of the 3s
assert S.SIDES_OFF == {("NBA Rebounds", "Over"): "2026-12-28", ("NBA Points", "Over"): "2026-12-28",
                       ("NBA Assists", "Over"): "2026-12-28"}
reb = lambda side, who: play("NBA", "player_rebounds", player=who, pick=side)
pts = lambda side, who: play("NBA", "player_points", player=who, pick=side)
ast = lambda side, who: play("NBA", "player_assists", player=who, pick=side)
thr = lambda side, who: play("NBA", "player_threes", player=who, pick=side)
put([("Stale lines", f"NBA {m}") for m in ("Points", "Rebounds", "Assists", "3s made")])
S.alert([reb("Over", "A"), pts("Over", "B"), ast("Over", "C")])
assert hook == [], hook
S.alert([f("Over", "A") for f in (reb, pts, ast, thr)] + [f("Under", "B") for f in (reb, pts, ast, thr)])
sent = json.dumps(hook.pop())
assert "5 new stale lines" in sent and hook == [], sent
assert all(x in sent for x in ("B Under 20.5 Rebounds", "B Under 20.5 Points", "B Under 20.5 Assists", "A Over 20.5 3s made",
                               "B Under 20.5 3s made")), sent
assert not any(x in sent for x in ("A Over 20.5 Rebounds", "A Over 20.5 Points", "A Over 20.5 Assists")), sent
# the nightly self-audit adding the markets doesn't turn them back on: its list knows no sides
put([("Stale lines", "NBA 3s made")])
new = C.add_alerts([{"tracker": "Stale lines", "market": m, "added": "2026-12-29", "with_close": 500, "clv": 9.0}
                    for m in ("NBA Rebounds", "NBA Points", "NBA Assists")])
assert len(new) == 3 and {("Stale lines", f"NBA {m}") for m in ("Rebounds", "Points", "Assists")} <= C.alerting()
S.alert([reb("Over", "A"), pts("Over", "A"), ast("Over", "A")])
assert hook == [], hook
S.alert([reb("Under", "A")])
assert hook.pop()["content"].startswith("New stale line: A Under 20.5") and hook == []
assert not S.side_off(reb("Over", "A"), "2026-12-27") and S.side_off(reb("Over", "A"), "2026-12-28")  # by the day's games
assert all({"tracker": "Stale lines", "market": m, "side": "Over", "since": "2026-12-28"} in C.sides_off()
           for m in ("NBA Rebounds", "NBA Points", "NBA Assists"))

# an unreadable list sends nothing (never every market) and says so in the scanner's log
for bad in ("{not json", json.dumps({"markets": [{"market": "NBA Points"}]})):
    with open(C.ALERTS, "w") as f:
        f.write(bad)
    os.utime(C.ALERTS, ns=(1, time.time_ns()))
    S.alert([play("NBA", "player_points")])
    assert hook == [], hook
os.remove(C.ALERTS)
S.alert([play("NBA", "player_points"), play("NBA", "player_points", player="D")])
assert hook == []
assert open(S.LOG).read().count("alert list unreadable") == 3 and "2 alert(s) not sent" in open(S.LOG).read()
del os.environ["STALE_WEBHOOK"]


# ---- alert_check: what the nightly audit adds, and what it asks Thomas about
def row(tracker, market, xs):
    return C.market(tracker, market, [(x, None) for x in xs], "stale/log", "")


rows = [row("Stale lines", "NBA Spread", [0.0] * 100),               # exactly 100 with a close, average 0: earned
        row("Stale lines", "NBA Total", [1.0] * 99),                 # 99: not yet
        row("Stale lines", "NHL Moneyline", [-0.1] * 150),           # losing to the close: never added
        row("Stale lines", "NBA Points", [-0.5, 0.3] * 60),          # listed and now losing: for Thomas
        row("NBA live props", "In-game assists", [6.0] * 104),       # live plays alert too (Thomas, 2026-12-22)
        row("NBA live favourites", "In-game moneyline", [9.0] * 99), # 99: not yet
        row("NBA 3PT model", "3s, 25% model blend", [6.0] * 144),    # sends no alerts, so never added
        row("Stale lines", "NBA Rebounds", [2.0] * 140)]             # listed and fine
entries = [{"tracker": "Stale lines", "market": m, "added": "2026-12-21"} for m in ("NBA Points", "NBA Rebounds", "NBA Gone")]
chk = C.alert_check(rows, entries, NOW)
assert [(a["tracker"], a["market"]) for a in chk["add"]] == [("Stale lines", "NBA Spread"), ("NBA live props", "In-game assists")], chk["add"]
assert chk["add"][0] == {"tracker": "Stale lines", "market": "NBA Spread", "added": "2026-12-21", "with_close": 100, "clv": 0.0}
assert [x["market"] for x in chk["losing"]] == ["NBA Points"] and chk["losing"][0]["with_close"] == 120, chk["losing"]
assert chk["missing"] == [{"tracker": "Stale lines", "market": "NBA Gone"}], chk["missing"]
assert {x["market"]: x.get("status") for x in chk["on"]} == {"NBA Points": "losing", "NBA Rebounds": "beating", "NBA Gone": None}
assert C.ready(rows[0]) and not C.ready(rows[1]) and not C.ready(rows[2]) and C.ready(rows[4])
assert C.alert_check(rows, entries, S.ts("2026-12-22T04:30:00Z"))["add"][0]["added"] == "2026-12-21"  # Eastern date

# ---- add_alerts: appends the new markets once, keeps the file's rule and earlier entries
lst = os.path.join(tmp, "copy.json")
shutil.copy(REPO_LIST, lst)
d, fresh = json.load(open(lst)), {(a["tracker"], a["market"]) for a in chk["add"]}
d["markets"] = [m for m in d["markets"] if (m["tracker"], m["market"]) not in fresh]  # one the real list has gained since
json.dump(d, open(lst, "w"))
before = C.load_alerts(lst)
got = C.add_alerts(chk["add"] + [{"tracker": "NBA 3PT model", "market": "3s, 25% model blend", "added": "x"}], lst)
assert [g["market"] for g in got] == ["NBA Spread", "In-game assists"], got
after = json.load(open(lst))
assert after["rule"] == json.load(open(REPO_LIST))["rule"] and after["markets"][:len(before)] == before
assert after["markets"][len(before):] == got and C.add_alerts(chk["add"], lst) == []  # a second run adds nothing

# the audit's command line: --add-alerts takes /api/clv's answer as saved from the server
api = os.path.join(tmp, "api_clv.json")
json.dump({"markets": [], "alerts": dict(chk, add=[dict(chk["add"][0], market="NHL Spread")])}, open(api, "w"))
repo_before = open(REPO_LIST, "rb").read()
out = subprocess.run([sys.executable, os.path.join(HERE, "clv.py"), "--add-alerts", api, "--to", lst],
                     capture_output=True, text=True, check=True, cwd=tmp)
assert [m["market"] for m in json.loads(out.stdout)] == ["NHL Spread"], out.stdout
assert C.load_alerts(lst)[-1]["market"] == "NHL Spread" and open(REPO_LIST, "rb").read() == repo_before

# ---- view(): every market row says whether it alerts; a broken list shows as an error, not as "off"
C.SOURCES = (("Stale lines", lambda now: rows[:4] + rows[7:]), ("NBA live props", lambda now: rows[4:7]))
C.polymarket = lambda now: []
put([("Stale lines", "NBA Points"), ("Stale lines", "NBA Rebounds")])
v = C.view(NOW)
json.dumps(v)
A = {(m["tracker"], m["market"]): m["alerts"] for m in v["markets"]}
assert A == {("Stale lines", "NBA Spread"): "ready", ("Stale lines", "NBA Total"): "off",
             ("Stale lines", "NHL Moneyline"): "off", ("Stale lines", "NBA Points"): "on",
             ("NBA live props", "In-game assists"): "ready",
             ("NBA live favourites", "In-game moneyline"): "off", ("NBA 3PT model", "3s, 25% model blend"): None,
             ("Stale lines", "NBA Rebounds"): "on"}, A
assert v["alerts"]["trackers"] == ["Stale lines", "NBA live props", "NBA live favourites"] and not v["errors"], v["errors"]
os.remove(C.ALERTS)
v = C.view(NOW)
assert v["alerts"] is None and any(e.startswith("Alert list:") for e in v["errors"]), v["errors"]
assert all(m["alerts"] is None for m in v["markets"])
print("test_alert_markets: ok")
