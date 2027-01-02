"""Offline test for the Discord alert list (Thomas, 2026-12-21): only plays on clv.ALERTS go to Discord, from the
stale-line scanner; everything is still logged. Each side of a market earns its own place (Thomas, 2027-01-02) with 100+
plays with a close and an average CLV of 0 or more; the nightly self-audit reads alert_check() and adds with
add_alerts(). Every entry on the committed list met that bar the day it was added. Temp files, fake Discord, no network."""
import json, os, shutil, subprocess, sys, tempfile, time
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import clv as C
import stale_lines as S

REPO_LIST = C.ALERTS
tmp = tempfile.mkdtemp()
S.TRACK, S.LOG = tmp, os.path.join(tmp, "s.log")
NOW = S.ts("2026-12-21T18:00:00Z")
SWITCH, S.SIDES_OFF = S.SIDES_OFF, {}  # the list on its own first; the sides Thomas turned off have their own part below

# ---- the committed list: valid, no repeats, only alerting trackers, and every entry met the bar when it was added
assert C.ALERTS == os.path.join(HERE, "alert_markets.json")
listed = C.load_alerts()
every = [C.entry_key(m) for m in listed]
assert len(every) == len(set(every)), every
keys = [k[:2] for k in every if k[2] is None]  # the whole markets
for m in listed:
    assert m["tracker"] in C.ALERT_TRACKERS, m
    assert time.strptime(m["added"], "%Y-%m-%d") and m["with_close"] >= C.FLAG_N and m["clv"] >= 0, m
    # a whole market earned it before sides were judged one by one, or has none (the live favourites)
    assert m.get("side") or m["added"] < "2027-01-02" or m["tracker"] == "NBA live favourites", m
    assert not m.get("side") or C.entry_key(m)[:2] not in keys, m  # covered already
assert {("NBA live props", f"In-game {x}") for x in ("points", "threes", "rebounds")} <= set(keys), keys  # 2026-12-22
assert {("Stale lines", f"NBA {x}") for x in ("Points", "Rebounds", "Assists", "3s made")} <= set(keys), keys
assert C.alerting() == frozenset(every)


# ---- the stale-line scanner sends only listed markets; the rest are left out of Discord (still in the log)
def put(markets, path=None):
    p = path or C.ALERTS
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"rule": "test", "markets": [dict(tracker=t, market=m, **({"side": side[0]} if side else {}))
                                               for t, m, *side in markets]}, f)
    # every rewrite gets a time of its own: two in one clock tick had the same one on the server, so the second didn't count
    put.n = getattr(put, "n", 0) + 1
    st = os.stat(p)
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + put.n * 1_000_000_000))


C.ALERTS = os.path.join(tmp, "alerts.json")
put([("Stale lines", "NBA Points"), ("Stale lines", "NBA Total")])
assert C.alerting() == {("Stale lines", "NBA Points", None), ("Stale lines", "NBA Total", None)}


def play(sport, market, ev=4.0, player="", pick="Over", fair=0.5, point=20.5):
    return {"sport": sport, "market": market, "kind": "prop" if market.startswith("player_") else "game",
            "player": player, "pick": pick, "point": point, "price": 110, "book": "draftkings", "ev": ev, "fair": fair,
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

# ---- a side on the list by itself (Thomas, 2027-01-02): its plays go out and the other side's don't
ML, SP = ("Stale lines", "NCAAB Moneyline"), ("Stale lines", "NCAAB Spread")
fav, dog = (play("NCAAB", "h2h", pick=t, fair=f, point="") for t, f in (("Duke", 0.6), ("Elon", 0.4)))
lay, get = (play("NCAAB", "spreads", pick=t, point=x) for t, x in (("Yale", -3.5), ("Rice", 3.5)))
over, under = (play("NBA", "totals", pick=x) for x in ("Over", "Under"))
draw, tie = play("EPL", "h2h", pick="Draw", fair=0.26, point=""), play("NCAAB", "h2h", pick="Iona", fair=0.5, point="")
def went(*listed):
    put(listed)
    S.alert([fav, dog, lay, get, over, under, draw, tie])
    return sorted(e["title"].split("   ")[0].split()[0] for e in hook.pop()["embeds"]) if hook else []
assert went((*ML, "Favourite")) == ["Duke", "Iona"]  # an even game: the favourite, as on the CLV tab
assert went((*ML, "Underdog")) == ["Elon"]
assert went((*ML, "Favourite"), (*ML, "Underdog")) == ["Duke", "Elon", "Iona"] == went(ML) == went((*ML, None))
assert went((*SP, "Favourite")) == ["Yale"] and went((*SP, "Underdog")) == ["Rice"]
assert went(("Stale lines", "NBA Total", "Under")) == ["Under"] and went(("Stale lines", "NBA Total", "Over")) == ["Over"]
assert went(("Stale lines", "EPL Moneyline", "Draw")) == ["Draw"] and went(("Stale lines", "EPL Moneyline", "Underdog")) == []
assert went() == [] and hook == []
S.SIDES_OFF = {(ML[1], "Underdog"): "2026-12-20"}    # a side Thomas turns off: off, listed by itself or with its market
assert went((*ML, "Underdog")) == [] and went(ML) == went((*ML, "Favourite"), (*ML, "Underdog")) == ["Duke", "Iona"]
S.SIDES_OFF = {}
for r, side in ((fav, "Favourite"), (dog, "Underdog"), (lay, "Favourite"), (get, "Underdog"), (over, "Over"), (draw, "Draw")):
    k = ("Stale lines", S.market_name(r))           # was_alerted(): since the day its own side joined
    assert C.play_side(r) == side and S.was_alerted(r, {(*k, side): "2026-12-21"}) and S.was_alerted(r, {(*k, None): "2026-12-21"})
    assert not S.was_alerted(r, {(*k, side): "2026-12-22"}) and not S.was_alerted(r, {(*k, "x"): "2026-12-01"}), side

# ---- the sides Thomas turned off (2026-12-28): the real switch, every NBA prop market listed, both sides of each
S.SIDES_OFF = SWITCH
assert SWITCH == {(f"NBA {m}", s): "2026-12-28" for m, s in (("Rebounds", "Over"), ("Points", "Over"), ("Assists", "Over"),
                                                           ("3s made", "Under"), ("Points", "Under"))}
PROPS = {"Points": "player_points", "Rebounds": "player_rebounds", "Assists": "player_assists", "3s made": "player_threes"}
every = [play("NBA", k, player="P", pick=s) for k in PROPS.values() for s in ("Over", "Under")]
put([("Stale lines", f"NBA {m}") for m in PROPS])
S.alert(every)
assert sorted(e["title"].split("   ")[0] for e in hook.pop()["embeds"]) == [
    "P Over 20.5 3s made", "P Under 20.5 Assists", "P Under 20.5 Rebounds"] and hook == []
S.alert([r for r in every if S.side_off(r)])
assert hook == [], hook  # nothing left in the batch: no message at all
# the nightly self-audit adding every side there is doesn't turn them back on
put([("Stale lines", "NBA Rebounds")])
new = C.add_alerts([{"tracker": "Stale lines", "market": f"NBA {m}", "side": s, "added": "2026-12-29", "with_close": 500, "clv": 9.0}
                    for m in PROPS for s in ("Over", "Under")])
assert len(new) == 6 and {("Stale lines", f"NBA {m}", s) for m in PROPS if m != "Rebounds" for s in ("Over", "Under")} <= C.alerting()
S.alert(every)
assert len(hook.pop()["embeds"]) == 3 and hook == []
over = play("NBA", "player_rebounds")
assert not S.side_off(over, "2026-12-27") and S.side_off(over, "2026-12-28")  # by the day's games
off = C.sides_off()
assert all({"tracker": "Stale lines", "market": m, "side": s, "since": d} in off for (m, s), d in SWITCH.items())
for on in (C.alerting(), {("Stale lines", f"NBA {m}", None) for m in PROPS}):  # listed side by side, or whole
    assert {m: C.sides_on(on, off, "Stale lines", f"NBA {m}") for m in PROPS} == {
        "Points": [], "Rebounds": ["Under"], "Assists": ["Under"], "3s made": ["Over"]}
live = {("NBA live props", "In-game points", None), ("NBA live favourites", "In-game moneyline", None)}
assert C.sides_on(live, off, "NBA live props", "In-game points") == ["Under"]
assert C.sides_on(live, off, "NBA live favourites", "In-game moneyline") == [] and C.sides_on(live, [], "NBA live favourites", "In-game moneyline") == [None]
S.SIDES_OFF = {}

# an unreadable list sends nothing (never every market) and says so in the scanner's log
for bad in ("{not json", json.dumps({"markets": [{"market": "NBA Points"}]}),
            json.dumps({"markets": [{"tracker": "Stale lines", "market": "NBA Points"}, {"tracker": "Stale lines", "market": "NBA Total", "side": "Overs"}]})):
    with open(C.ALERTS, "w") as f:
        f.write(bad)
    os.utime(C.ALERTS, ns=(1, time.time_ns()))
    S.alert([play("NBA", "player_points")])
    assert hook == [], hook
os.remove(C.ALERTS)
S.alert([play("NBA", "player_points"), play("NBA", "player_points", player="D")])
assert hook == []
assert open(S.LOG).read().count("alert list unreadable") == 4 and "2 alert(s) not sent" in open(S.LOG).read()
del os.environ["STALE_WEBHOOK"]


# ---- alert_check: what the nightly audit adds, and what it asks Thomas about
def row(tracker, market, xs):
    side = None if tracker in C.NO_SIDES else "Under" if tracker == "NBA live props" else "Favourite" if "Spread" in market or "Moneyline" in market else "Over"
    return C.market(tracker, market, [(x, None, side) for x in xs], "stale/log", "")


rows = [row("Stale lines", "NBA Spread", [0.0] * 100),               # exactly 100 with a close, average 0: earned
        row("Stale lines", "NBA Total", [1.0] * 99),                 # 99: not yet
        row("Stale lines", "NHL Moneyline", [-0.1] * 150),           # losing to the close: never added
        row("Stale lines", "NBA Points", [-0.5, 0.3] * 60),          # listed and now losing: for Thomas
        row("NBA live props", "In-game assists", [6.0] * 104),       # live plays alert too (Thomas, 2026-12-22)
        row("NBA live favourites", "In-game moneyline", [9.0] * 99), # 99: not yet, and no sides
        row("NBA 3PT model", "3s, 25% model blend", [6.0] * 144),    # sends no alerts, so never added
        row("Stale lines", "NBA Rebounds", [2.0] * 140)]             # listed and fine
entries = [{"tracker": "Stale lines", "market": m, "added": "2026-12-21"} for m in ("NBA Points", "NBA Rebounds", "NBA Gone")]
chk = C.alert_check(rows, entries, NOW)
assert [(a["tracker"], a["market"]) for a in chk["add"]] == [("Stale lines", "NBA Spread"), ("NBA live props", "In-game assists")], chk["add"]
assert chk["add"][0] == {"tracker": "Stale lines", "market": "NBA Spread", "side": "Favourite", "added": "2026-12-21", "with_close": 100, "clv": 0.0}
assert [x["market"] for x in chk["losing"]] == ["NBA Points"] and chk["losing"][0]["with_close"] == 120, chk["losing"]
assert chk["missing"] == [{"tracker": "Stale lines", "market": "NBA Gone", "side": None}], chk["missing"]
assert {(x["market"], x["side"]): x.get("status") for x in chk["on"]} == {
    ("NBA Points", "Over"): "losing", ("NBA Points", "Under"): "early", ("NBA Rebounds", "Over"): "beating",
    ("NBA Rebounds", "Under"): "early", ("NBA Gone", None): None}
fav = C.alert_check([row("NBA live favourites", "In-game moneyline", [9.0] * 100)], [], NOW)["add"]
assert [(x["market"], x["side"]) for x in fav] == [("In-game moneyline", None)]  # the one market without sides
assert C.alert_check([C.market("Stale lines", "NBA Total", [(9.0, None, None)] * 200, "", "")], [], NOW)["add"] == []  # no side known: none added
assert C.ready(rows[0]) and not C.ready(rows[1]) and not C.ready(rows[2]) and C.ready(rows[4])
assert C.alert_check(rows, entries, S.ts("2026-12-22T04:30:00Z"))["add"][0]["added"] == "2026-12-21"  # Eastern date


# ---- add_alerts: appends the new markets once, keeps the file's rule and earlier entries
lst = os.path.join(tmp, "copy.json")
shutil.copy(REPO_LIST, lst)
d, fresh = json.load(open(lst)), {(a["tracker"], a["market"]) for a in chk["add"]}
d["markets"] = [m for m in d["markets"] if (m["tracker"], m["market"]) not in fresh]  # one the real list has gained since
json.dump(d, open(lst, "w"))
before = C.load_alerts(lst)
got = C.add_alerts(chk["add"] + [{"tracker": "NBA 3PT model", "market": "3s, 25% model blend", "side": "Over", "added": "x", "with_close": 500, "clv": 9.0}], lst)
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

# ---- each side by itself (Thomas, 2027-01-02: "have each side start when it hits 100. Do this for all markets that have
# been split into two sides"): its own plays with a close, its own average CLV, whatever the other side has
assert not hasattr(C, "EACH_SIDE") and S.market_name(play("NCAAB", "h2h")) == ML[1]  # the name the scanner's plays and the tab use


def sided(a, b, names=("Favourite", "Underdog"), key=ML, x=(2.0, 2.0), other=0):
    return C.market(*key, [(x[0], None, names[0])] * a + [(x[1], None, names[1])] * b + [(5.0, None, None)] * other, "stale/log", "")


for names, key in ((("Favourite", "Underdog"), ML), (("Over", "Under"), ("Stale lines", "NHL Saves")), (("Over", "Under"), ("NBA live props", "In-game blocks"))):
    for a, b, other, want in ((99, 300, 0, [1]), (300, 99, 0, [0]), (400, 0, 0, [0]), (99, 99, 300, []), (100, 99, 0, [0]), (100, 100, 5, [0, 1])):
        k = C.alert_check([sided(a, b, names, key, other=other)], [], NOW)
        assert [(x["market"], x["side"], x["with_close"]) for x in k["add"]] == [(key[1], names[i], (a, b)[i]) for i in want], (a, b, k["add"])
        assert k["on"] == k["losing"] == k["missing"] == []
k = C.alert_check([sided(150, 150, x=(-0.1, 3.0))], [], NOW)               # each on its own average CLV too
assert [(x["side"], x["clv"]) for x in k["add"]] == [("Underdog", 3.0)], k
r = C.market(*ML, [(2.0, None, "Favourite")] * 90 + [(None, None, "Favourite")] * 60 + [(2.0, None, "Underdog")] * 120, "stale/log", "")
assert [x["side"] for x in C.alert_check([r], [], NOW)["add"]] == ["Underdog"]  # a play without a close is no play here
r = C.market("Stale lines", "EPL Moneyline", [(2.0, None, "Draw")] * 100 + [(2.0, None, "Favourite")] * 40, "stale/log", "")
assert [x["side"] for x in C.alert_check([r], [], NOW)["add"]] == ["Draw"]

# one side listed: the other keeps waiting for its own 100, then joins; each is asked about by itself when it loses
one = [{"tracker": ML[0], "market": ML[1], "side": "Favourite", "added": "2026-12-20"}]
k = C.alert_check([sided(120, 99)], one, NOW)
assert k["add"] == [] and k["on"] == [dict(one[0], with_close=120, clv=2.0, status="beating")], k
k = C.alert_check([sided(120, 100, x=(-1.0, 2.0))], one, NOW)
assert [x["side"] for x in k["add"]] == ["Underdog"] and [(x["side"], x["status"]) for x in k["losing"]] == [("Favourite", "losing")], k
assert C.alert_check([], one, NOW)["missing"] == [{"tracker": ML[0], "market": ML[1], "side": "Favourite"}]
# an entry for the whole market, from before sides were judged one by one, covers both and asks about each by itself
pts = ("Stale lines", "NBA Points")
whole, r = [{"tracker": pts[0], "market": pts[1], "added": "2026-12-21"}], sided(120, 130, ("Over", "Under"), pts, (-1.0, 2.0))
k = C.alert_check([r], whole, NOW)
assert [(x["side"], x["added"], x["with_close"]) for x in k["on"]] == [("Over", "2026-12-21", 120), ("Under", "2026-12-21", 130)], k
assert k["add"] == [] and [x["side"] for x in k["losing"]] == ["Over"] and k["missing"] == []
# a side Thomas turned off is not on, not a question for him and not up for adding, listed or not
off = [{"tracker": pts[0], "market": pts[1], "side": s, "since": "2026-12-28"} for s in ("Over", "Under")]
k = C.alert_check([r], whole, NOW, off[:1])
assert [x["side"] for x in k["on"]] == ["Under"] and k["add"] == k["losing"] == [], k
k = C.alert_check([r], whole, NOW, off)
assert k["on"] == k["add"] == k["losing"] == k["missing"] == [], k
assert [x["side"] for x in C.alert_check([sided(120, 130, ("Over", "Under"), pts)], [], NOW, off[:1])["add"]] == ["Under"]
k = C.alert_check([sided(120, 130, ("Over", "Under"), ("NBA live props", "In-game blocks"))], [], NOW,
                  [{"tracker": "NBA live props", "market": None, "side": "Over", "since": "2026-12-27"}])
assert [x["side"] for x in k["add"]] == ["Under"], k                       # the live props' Overs, whatever the market

# the list takes each side once, and refuses what doesn't say its side or doesn't show the bar
lst2 = os.path.join(tmp, "sides.json")
put([pts], lst2)
late = C.alert_check([sided(100, 300), r], whole, NOW)["add"]
assert [x["side"] for x in late] == ["Favourite", "Underdog"]
old = {"tracker": ML[0], "market": ML[1], "added": "2027-01-02", "with_close": 399, "clv": 2.0, "each_side": {"Favourite": 100, "Underdog": 299}}
for bad in (old, dict(old, side="Favourite", with_close=99), dict(old, side="Favourite", clv=-0.1), dict(old, side="Favourite", clv=None),
            dict(old, side=None), dict(old, side="Favourites"), dict(old, side=["Over"]),  # a whole market, a side there isn't
            dict(old, tracker=pts[0], market=pts[1], side="Over")):    # the last: covered by the whole market's entry
    assert C.add_alerts([bad], lst2) == [], bad
assert len(C.add_alerts(fav, lst2)) == 1 and C.add_alerts(fav, lst2) == []
put([pts], lst2)
assert C.add_alerts(late[:1], lst2) == late[:1] and C.alerting(lst2) == {(*pts, None), (*ML, "Favourite")}
assert C.add_alerts(late, lst2) == late[1:] and C.add_alerts(late, lst2) == [] and (*ML, "Underdog") in C.alerting(lst2)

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
S.SIDES_OFF = {("NBA Points", s): "2026-12-28" for s in ("Over", "Under")}
C.SOURCES = (("Stale lines", lambda now: [sided(120, 130, ("Over", "Under"), pts), rows[7]]),)
v = C.view(NOW)
assert {m["market"]: m["alerts"] for m in v["markets"]}["NBA Points"] == "off" and not v["errors"], v["errors"]
assert [(m["market"], m["side"]) for m in v["alerts"]["on"]] == [("NBA Rebounds", "Over"), ("NBA Rebounds", "Under")]
S.SIDES_OFF = {}
# side by side: each row of the tab has its own, and the market is on when a side of it is
C.SOURCES = (("Stale lines", lambda now: [sided(150, 120), sided(150, 120, ("Over", "Under"), ("Stale lines", "NHL Saves"), (2.0, -1.0))]),)
put([(*ML, "Favourite")])
v = C.view(NOW)
assert {m["market"]: (m["alerts"], {s["side"]: s["alerts"] for s in m["sides"]}) for m in v["markets"]} == {
    "NCAAB Moneyline": ("on", {"Favourite": "on", "Underdog": "ready"}), "NHL Saves": ("ready", {"Over": "ready", "Under": "off"})}, v["markets"]
assert {(x["market"], x["side"]) for x in v["alerts"]["add"]} == {("NCAAB Moneyline", "Underdog"), ("NHL Saves", "Over")} and not v["errors"]
os.remove(C.ALERTS)
v = C.view(NOW)
assert v["alerts"] is None and any(e.startswith("Alert list:") for e in v["errors"]), v["errors"]
assert all(m["alerts"] is None for m in v["markets"])
print("test_alert_markets: ok")
