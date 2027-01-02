"""Offline test for the live plays' daily results (Thomas, 2026-12-23): 9 AM Eastern, once a day, to the live channel
only; yesterday's alerted plays, the ones still up a minute later, and the totals so far. Temp files, fake Discord."""
import json, os, sys, tempfile
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nba_live_daily as D
A, F, N = D.A, D.F, D.N

tmp = tempfile.mkdtemp()
for k in ("LIVE_WEBHOOK", "STALE_WEBHOOK", "STALE_DAILY_WEBHOOK", "DISCORD_WEBHOOK"):
    os.environ.pop(k, None)
A.WEBHOOK_FILE = os.path.join(tmp, "live_webhook")
N.TRACK, N.LOG, N.CSV = tmp, os.path.join(tmp, "n.log"), os.path.join(tmp, "n.csv")
F.TRACK, F.CSV, D.STATE = tmp, os.path.join(tmp, "f.csv"), os.path.join(tmp, "daily.json")
S = A._stale()
import clv as C
S.LOG = os.path.join(tmp, "s.log")
C.ALERTS = os.path.join(tmp, "alerts.json")
json.dump({"markets": [{"tracker": N.TRACKER, "market": "In-game points", "added": "2026-12-22"},
                       {"tracker": N.TRACKER, "market": "In-game threes", "added": "2026-12-22"},
                       {"tracker": N.TRACKER, "market": "In-game rebounds", "added": "2026-12-23"},
                       {"tracker": "Stale lines", "market": "NBA Points", "added": "2026-12-21"}]}, open(C.ALERTS, "w"))


def prop(tip, stat, result, pl, e5="0.05", up="0", game="26DEC22UTABOS", side="Over", book="fanduel"):
    return dict({c: "" for c in N.COLS}, logged_at=tip, tip=tip, game=game, stat=stat, result=result, pl=pl, edge_5m=e5,
                still_offered=up, player="P", side=side, book=book, line="1.5")


D22, D21 = "2026-12-23T00:40:00Z", "2026-12-22T00:40:00Z"     # 7:40 PM ET on Dec 22 and Dec 21
LATE = "2026-12-23T05:30:00Z"                                 # 12:30 AM ET: still the Dec 22 day
N.save_rows([prop(D21, "PTS", "won", "0.9", game="26DEC21MIADEN"),          # before the alerts began
             prop(D22, "PTS", "won", "1.2", "0.1", "1"), prop(D22, "PTS", "lost", "-1.0", "-0.02"),
             prop(LATE, "PTS", "won", "0.8", "0.04", "1", "26DEC22DALGSW"), prop(D22, "PTS", "void", "0.0", "0.5"),
             prop(D22, "3PM", "lost", "-1.0", "-"), prop(D22, "3PM", "", "", ""),
             prop(D22, "REB", "won", "1.0"),                               # on the list, but only from the 23rd
             prop(D22, "AST", "lost", "-1.0"),
             prop("2026-12-24T00:40:00Z", "PTS", "won", "5.0", game="26DEC23NYKLAL")])   # a later day: not in this message
F.save_rows([dict({c: "" for c in F.COLS}, logged_at=D22, tip=D22, event="KXNBAGAME-26DEC22UTABOS", team="BOS", result="won",
                  pl="0.5", edge_5m="0.2", still_offered="0")])

m = D.message(date(2026, 12, 22))
json.dumps(m)
day, far = m["embeds"]
v = {f["name"]: f["value"] for f in day["fields"]}
# points: +1.2 -1.0 +0.8 (the void is left out of the record and the CLV); threes: -1.0 and one with no result yet
assert m["content"] == "Live plays, Tue Dec 22: 2-2, +0.00u", m["content"]
assert day["title"] == "Daily results · Tue Dec 22" and day["color"] == S.AMBER
assert day["description"].split("\n") == ["6 live plays alerted here",
                                          "**Points** · 2-1 · `+1.00u` · ROI +33.3% · CLV +4.0%",
                                          "**Threes** · 0-1 · `-1.00u` · ROI -100.0%"], day["description"]
assert v["Record"] == "`2-2`" and v["Avg CLV, 5 min later"] == "`+4.00%`" and v["Beat that price"] == "`67%`" and v["Not graded"] == "`2`", v
assert v["Still up a minute later: 2 of 6"] == "**Those only** · 2-0 · `+2.00u` · ROI +100.0% · CLV +7.0%", v
rest = v["Logged, not alerted yet"].split("\n")
assert rest == ["**Moneyline** · 1-0 · `+0.50u` · ROI +50.0% · 1 of 100 plays",
                "**Assists Overs** · 0-1 · `-1.00u` · ROI -100.0% · 1 of 100 plays",
                "**Rebounds Overs** · 1-0 · `+1.00u` · ROI +100.0% · 1 of 100 plays"], rest
assert far["description"].split("\n") == ["**Alerts here** · 2-2 · `+0.00u` · ROI +0.0% · CLV +4.0%",
                                          "**Of those, still up a minute later** · 2-0 · `+2.00u` · ROI +100.0% · CLV +7.0%",
                                          "**Every live play logged** · 5-3 · `+1.40u` · ROI +17.5% · CLV +6.7%"], far["description"]
assert "ROI +17.5%" in far["fields"][0]["name"] and "95% range" in far["fields"][0]["value"] and "●" in far["fields"][0]["value"]
# the next day rebounds alert too, and a day with nothing says so
reb = D.plays()[7]
for side, said in ((None, "1-0, +1.00u"), ("Over", "1-0, +1.00u"), ("Under", "no alerts")):  # listed whole, or a side alone
    assert D.payload([dict(reb, day="2026-12-23")], date(2026, 12, 23), {(N.TRACKER, "In-game rebounds", side): "2026-12-23"})[
        "content"] == "Live plays, Wed Dec 23: " + said, side
# "not alerted yet" goes side by side: 2 Overs and 1 Under with a close, each with its own count, the one listed not in it
both = [dict(reb, day="2026-12-23", key=i, side=s) for i, s in enumerate(("Over", "Over", "Under"))]
for listed, want in (({}, ["**Rebounds Overs** · 2-0 · `+2.00u` · ROI +100.0% · 2 of 100 plays",
                           "**Rebounds Unders** · 1-0 · `+1.00u` · ROI +100.0% · 1 of 100 plays"]),
                     ({(N.TRACKER, "In-game rebounds", "Over"): "2026-12-23"},
                      ["**Rebounds Unders** · 1-0 · `+1.00u` · ROI +100.0% · 1 of 100 plays"])):
    f = {x["name"]: x["value"] for x in D.payload(both, date(2026, 12, 23), listed)["embeds"][0]["fields"]}
    assert f["Logged, not alerted yet"].split("\n") == want, f
quiet = D.message(date(2026, 12, 25))
assert quiet["content"] == "Live plays, Fri Dec 25: no alerts" and "No live plays logged" in quiet["embeds"][0]["description"]
only = D.message(date(2026, 12, 21))
assert "No live plays alerted" in only["embeds"][0]["description"] and only["embeds"][0]["fields"][0]["name"] == "Logged, not alerted yet"
assert D.payload([], date(2026, 12, 22), {})["embeds"][1]["description"] == "No live plays yet."
# live prop Overs and plays at Fanatics stopped alerting on Dec 27: from that day's games on they count as logged only,
# before it as alerted
old, D27 = N.load_rows(), "2026-12-27T20:40:00Z"
N.save_rows(old + [prop(D27, "PTS", "won", "0.9", game="26DEC27OKCHOU", side="Under"),
                   prop(D27, "PTS", "lost", "-1.0", "-0.03", game="26DEC27OKCHOU"),
                   prop(D27, "AST", "won", "1.5", "0.03", game="26DEC27OKCHOU")])
over = D.message(date(2026, 12, 27))
v = {f["name"]: f["value"] for f in over["embeds"][0]["fields"]}
assert over["content"] == "Live plays, Sun Dec 27: 1-0, +0.90u"
assert over["embeds"][0]["description"] == "1 live play alerted here\n**Points** · 1-0 · `+0.90u` · ROI +90.0% · CLV +5.0%"
assert v["Logged, alerts off"] == "**Overs** · 1-1 · `+0.50u` · ROI +25.0% · CLV +0.0%" and "Logged, not alerted yet" not in v, v
assert "Logged, alerts off" not in [f["name"] for f in D.message(date(2026, 12, 26))["embeds"][0].get("fields", [])]
far27 = over["embeds"][1]["description"].split("\n")
assert far27[0].startswith("**Alerts here** · 4-2") and far27[2].startswith("**Every live play logged** · 8-4"), far27
N.save_rows(N.load_rows() + [prop(D27, "PTS", "won", "2.0", game="26DEC27OKCHOU", side="Under", book="fanatics"),
                             prop(D27, "PTS", "lost", "-1.0", game="26DEC27OKCHOU", book="fanatics")])
favs = F.load_rows()
F.save_rows([dict(favs[0], book="fanatics")] + [dict(favs[0], logged_at=D27, tip=D27, event="KXNBAGAME-26DEC27OKCHOU", team="OKC", book=b)
                                                for b in ("fanatics", "draftkings")])
C_ADDED = {(N.TRACKER, "In-game points", None): "2026-12-22", (F.TRACKER, F.MARKET, None): "2026-12-22"}
both = D.payload(D.plays(), date(2026, 12, 27), C_ADDED)
v = {f["name"]: f["value"] for f in both["embeds"][0]["fields"]}
assert both["embeds"][0]["description"].split("\n") == ["2 live plays alerted here", "**Moneyline** · 1-0 · `+0.50u` · ROI +50.0% · CLV +20.0%",
                                                        "**Points** · 1-0 · `+0.90u` · ROI +90.0% · CLV +5.0%"], both["embeds"][0]
assert [x[:x.index("u`") + 2] for x in v["Logged, alerts off"].split("\n")] == ["**Overs** · 1-2 · `-0.50u`", "**Fanatics, all other plays** · 2-0 · `+2.50u`"], v
before = D.payload(D.plays(), date(2026, 12, 22), C_ADDED)["embeds"][0]
assert "**Moneyline** · 1-0" in before["description"] and "Logged, alerts off" not in [f["name"] for f in before["fields"]]
N.save_rows(old)
# so did the favourites on Dec 28, as a line of their own; the ones sent before it stay in the record
D28 = "2026-12-28T20:40:00Z"
F.save_rows([dict(favs[0], logged_at=t, tip=t, event=f"KXNBAGAME-26DEC{t[8:10]}OKCHOU", team="OKC", book=b)
             for t in (D27, D28) for b in ("fanduel", "fanatics")])
for iso, sent, off in ((date(2026, 12, 27), "1-0, +0.50u", "**Fanatics, all other plays** · 1-0 · `+0.50u`"),
                       (date(2026, 12, 28), "no alerts", "**Moneyline** · 2-0 · `+1.00u`")):
    m = D.payload([p for p in D.plays() if p["tracker"] == F.TRACKER], iso, C_ADDED)
    v = {f["name"]: f["value"] for f in m["embeds"][0]["fields"]}
    assert m["content"].endswith(": " + sent) and "\n" not in v["Logged, alerts off"] and v["Logged, alerts off"].startswith(off), m
    assert "Logged, not alerted yet" not in v, v
    assert m["embeds"][1]["description"].startswith("**Alerts here** · 1-0 · `+0.50u`"), m["embeds"][1]
F.save_rows(favs)
# threes Unders stopped on Dec 28: a line of their own from that day's games on, Fanatics last; alerted before it
for tip, iso in ((D27, date(2026, 12, 27)), (D28, date(2026, 12, 28))):
    N.save_rows([prop(tip, "3PM", "won", "1.0", side="Under"), prop(tip, "PTS", "lost", "-1.0", side="Under"), prop(tip, "3PM", "lost", "-1.0"),
                 prop(tip, "3PM", "won", "2.0", side="Under", book="fanatics"), prop(tip, "AST", "won", "3.0", side="Under", book="fanatics")])
    m = D.payload(D.plays(), iso, {(N.TRACKER, N.market_name(s), None): "2026-12-22" for s in ("PTS", "3PM", "AST")})
    f = {f["name"]: f["value"] for f in m["embeds"][0]["fields"]}["Logged, alerts off"].split("\n")
    f = [x[:x.index("u`") + 2] for x in f]
    if iso.day == 27:
        assert m["content"].endswith("1-1, +0.00u") and f == ["**Overs** · 0-1 · `-1.00u`", "**Fanatics, all other plays** · 2-0 · `+5.00u`"], (m, f)
    else:
        assert m["content"].endswith("0-1, -1.00u") and f == ["**Overs** · 0-1 · `-1.00u`", "**Threes Unders** · 2-0 · `+3.00u`",
                                                              "**Fanatics, all other plays** · 1-0 · `+3.00u`"], (m, f)
N.save_rows(old)
# a CLV just under 0 reads +0.0%, not -0.0%
assert D.line("X", D.total([dict(D.plays()[1], clv=-0.02)])).endswith("CLV +0.0%")
# a night of 300 plays in every market stays inside Discord's limits
big = [dict(D.plays()[1], market=k, day="2026-12-22") for k in ("In-game points", "In-game threes", "In-game rebounds", "In-game assists", F.MARKET) for _ in range(60)]
b = D.payload(big, date(2026, 12, 22), {(N.TRACKER, k, None): "2026-12-22" for k in ("In-game points", "In-game threes")})
assert sum(S.embed_chars(e) for e in b["embeds"]) < 2500 and all(len(f["value"]) <= 1024 for e in b["embeds"] for f in e.get("fields", []))

# ---- the graphic: the alerted plays only, the second log's among them, so its record is the message's first line
import results_card as R
drawn, draw, shots = [], R.draw, []
R.draw = lambda d: drawn.append(d) or draw(d)
m22, png = D.message(date(2026, 12, 22), graphic=True)
d = drawn[-1]
assert m22 == D.message(date(2026, 12, 22)) and png.startswith(b"\x89PNG"), m22["content"]      # nothing added to the text
assert d["stats"][0][1] == "2-2" and round(d["units"], 2) == 0 and d["sub"] == "6 plays across 2 NBA games, 1 unit each, 1 not graded yet", d
assert [r[:2] for r in d["rows"]] == [("Points", "2-1"), ("Threes", "0-1")] and d["extra"][:2] == ("2 still up 1 min later", "2-0"), d
second = [dict(x, second=True) for x in D.plays() if x["day"] == "2026-12-22" and x["market"] == "In-game points" and x["result"] == "won"][:1]
keep = D.plays
D.plays = lambda: keep() + second
m22, _ = D.message(date(2026, 12, 22), graphic=True)
assert m22["content"].startswith("Live plays, Tue Dec 22: 3-2") and drawn[-1]["stats"][0][1] == "3-2", (m22["content"], drawn[-1])
D.plays = keep
n = len(drawn)
assert D.message(date(2026, 12, 25), graphic=True) == (quiet, None) == (D.message(date(2026, 12, 25)), None) and len(drawn) == n  # no games
assert D.message(date(2026, 12, 21), graphic=True) == (only, None) and len(drawn) == n                   # logged, none alerted
N.save_rows(old + [prop(D22, "PTS", "", "")] * 2)                                                        # 3 of 8 not graded
m22, png = D.message(date(2026, 12, 22), graphic=True)
assert png is None and m22["content"].endswith("\nNo graphic today: 3 of 8 plays aren't graded yet."), m22["content"]
N.save_rows(old)

# ---- when it goes out
hook, ok = [], [True]
S.post = lambda url, m, what="", png=None: hook.append((url, m["content"])) or shots.append(png) or ok[0]
at = lambda s: S.ts(s)
nine = at("2026-12-23T14:00:00Z")      # 9 AM Eastern
os.environ["STALE_WEBHOOK"] = os.environ["DISCORD_WEBHOOK"] = "https://hook.example/other"
assert D.daily(nine) is False and hook == []                                    # no live channel: never another one
open(A.WEBHOOK_FILE, "w").write("https://hook.example/live\n")
assert D.daily(nine - 1) is False and D.daily(at("2026-12-23T17:00:00Z")) is False and hook == []   # 8:59 AM, noon
ok[0] = False
assert D.daily(nine) is False and len(hook) == 1 and not os.path.exists(D.STATE)                    # refused: tried again
ok[0] = True
assert D.daily(nine + 300) is True and hook[-1] == ("https://hook.example/live", "Live plays, Tue Dec 22: 2-2, +0.00u"), hook
assert D.daily(nine + 600) is False and len(hook) == 2                          # once a day
assert D.daily(nine + 86400) is True and hook[-1][1] == "Live plays, Wed Dec 23: 1-0, +5.00u", hook[-1]
assert open(N.LOG, encoding="utf-8").read().count("daily results sent for") == 2
assert all(x.startswith(b"\x89PNG") for x in shots) and len(shots) == 3, [x and x[:8] for x in shots]   # each with its graphic
print("test_nba_live_daily: ok")
