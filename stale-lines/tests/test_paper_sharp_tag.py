"""Offline test for the sharp-average tag on NBA props (paper_sharp_tag.py; fake quotes and Kalshi, temp files): the average
and its tags, Kalshi's matching and retries, the pass mark, and that the plays and alerts are the same with and without it."""
import copy, json, os, sys, tempfile
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.LOG_CSV, S.BOARD, S.LOG, S.KELLY, S.OTHER_CSV, S.DISAGREE_CSV, S.OFF_CSV, S.CREDITS = (
    os.path.join(tmp, f) for f in ("f.csv", "b.json", "l.log", "k.json", "o.csv", "d.csv", "off.csv", "c.json"))
import clv as C, paper_props as P, paper_sharp_tag as T
T.LOG_CSV, P.LOG_CSV = os.path.join(tmp, "tag.csv"), os.path.join(tmp, "paper.csv")
START = "2026-12-20T00:30:00Z"  # Dec 19 in New York
NOW = S.ts(START) - 3 * 3600
close = lambda a, b, d=1e-3: abs(a - b) < d


def bk(key, over, under, pt=24.5, at=NOW, player="Luka Doncic", market="player_points"):
    up = S.iso(at - 20)
    return {"key": key, "last_update": up, "markets": [{"key": market, "last_update": up, "outcomes": [
        {"name": n, "description": player, "point": pt, "price": p} for n, p in (("Over", over), ("Under", under)) if p]}]}


def game(*books, id="g1", start=START):
    return {"id": id, "commence_time": start, "home_team": "Home", "away_team": "Away", "bookmakers": list(books)}


def km(strike, bid, ask, name="Luka Dončić", day="26DEC19", series="KXNBAPTS", **kw):
    return dict({"event_ticker": f"{series}-{day}LALBOS", "ticker": "x", "floor_strike": strike, "strike_type": "greater",
                 "yes_sub_title": f"{name}: {int(strike + 1)}+", "yes_bid_dollars": str(bid), "yes_ask_dollars": str(ask)}, **kw)


# ---------------------------------------------------------------- plays and alerts are the same with and without the tag
assert S.prop_books("NBA").split(",") == S.PROP_BOOKS + ["prophetx"] and len(S.PROP_BOOKS) + 1 <= 10  # still one region
assert all(S.prop_books(s).split(",") == S.PROP_BOOKS for s in ("NHL", "NFL")) and "prophetx" not in S.PROP_BOOKS  # NHL: a credit more a pull
assert not {"prophetx", "kalshi"} & set(S.TARGETS + S.ALL_TARGETS + S.PROP_CONFIRM + S.PAPER_BOOKS + [S.PROP_SHARP])
base = [bk("fanduel", -130, 100), bk("draftkings", 105, -135), bk("pinnacle", -125, 105), bk("novig", -120, 110)]
# ProphetX at any price, even one that would make or break every play here
for px in (bk("prophetx", -400, 300), bk("prophetx", 300, -400), bk("prophetx", 115, -115, pt=30.5)):
    seen = []
    for books, on in ((base, False), (base + [px], True)):
        S.SHARP_TAG, rows = on, {}
        S.NEW.clear(); S.TAGS.clear(); S.LAST_PULL.clear()
        ev = game(*copy.deepcopy(books))
        flags, q = S.scan_event(ev, "prop", NOW)
        board = S.record(rows, ev, "NBA", "prop", flags, q, NOW)
        seen.append(json.dumps([flags, rows, board, S.NEW], sort_keys=True, default=str))
        assert len(rows) == len(S.NEW) == 1 and len(S.TAGS) == (1 if on else 0)
        again, q2 = S.scan_event(ev, "prop", NOW + 30)  # the same play again is not queued again
        S.record(rows, ev, "NBA", "prop", again, q2, NOW + 30)
        assert len(S.TAGS) == (1 if on else 0)
    assert seen[0] == seen[1]
S.TAGS.clear()
for sport, kind in (("NFL", "prop"), ("NBA", "game")):  # only NBA props
    S.record({}, game(*base), sport, kind, flags, q, NOW)
assert not S.TAGS

# ---------------------------------------------------------------- the average
play = lambda **kw: dict({"id": "p", "first_seen": S.iso(NOW), "event_id": "g1", "commence": START, "market": "player_points",
                          "player": "Luka Doncic", "pick": "Over", "point": 24.5, "book": "draftkings", "price": 105, "ev": 5.0}, **kw)
q = S.quotes(game(bk("fanduel", -300, 250), bk("pinnacle", -125, 105), bk("novig", -120, 110), bk("prophetx", 100, -120)), "prop")
s = T.sharps(q, play(), NOW)
assert list(s) == ["pinnacle", "novig", "prophetx"]  # never FanDuel, which made the play
assert close(s["pinnacle"], S.devig(S.imp(-125), S.imp(105))) and close(s["prophetx"], S.devig(S.imp(100), S.imp(-120)))
u = T.sharps(q, play(pick="Under"), NOW)
assert all(close(s[b] + u[b], 1) for b in s)
assert T.sharps(q, play(point=25.5), NOW) == {}                                   # another number is no price for ours
assert T.sharps(q, play(), NOW + 700) == {}                                       # over 10 minutes old
assert "novig" not in T.sharps(S.quotes(game(bk("novig", -120, None)), "prop"), play(), NOW)  # one side only
assert T.average([0.5]) is None and close(T.average([0.4, 0.6]), 0.5) and close(T.average([0.5, 0.8]), 2 / 3)
row = T.tag(play(), {"pinnacle": 0.5, "novig": 0.5}, {"kalshi_note": "no market"})
assert row["tag"] == "edge" and row["n"] == 2 and close(row["avg_ev"], 2.5) and row["kalshi"] == ""
assert T.tag(play(price=-110), {"pinnacle": 0.5, "novig": 0.5}, {})["tag"] == "no edge"
assert T.tag(play(price=100), {"pinnacle": 0.5, "novig": 0.5}, {})["tag"] == "edge"                  # exactly 0 stays
assert T.tag(play(), {"pinnacle": 0.5}, {"kalshi": 0.4})["tag"] == "no edge"                         # Kalshi is one of the two
assert T.tag(play(), {"pinnacle": 0.5}, {})["tag"] == "few"

# ---------------------------------------------------------------- Kalshi
asked, feed = [], {}


def fake(series, now):
    asked.append(series)
    ms = feed.get(series, [])
    if ms is not None:
        T.LISTED[series] = (now, ms)
    return ms


real, T.listing = T.listing, fake
feed["KXNBAPTS"] = [None, {}, km(24.5, 0.1, 0.12, name="Someone Else"), km(24.5, 0.1, 0.12, day="26DEC20"), km(29.5, 0.1, 0.12),
                    km(24.5, 0.1, 0.12, strike_type="less"), km(24.5, 0.50, 0.55)]
k = T.kalshi(play(), NOW)
assert close(k["kalshi"], 0.525) and k["kalshi_note"] == "" and k["kalshi_bid"] == 0.5 and k["kalshi_at"] == S.iso(NOW)  # 5 cents is fine
assert close(T.kalshi(play(pick="Under"), NOW)["kalshi"], 0.475)
assert T.kalshi(play(point=26.5), NOW) == {"kalshi_note": "no market"}
for bid, ask in ((0.50, 0.56), (0, 0.04), (0.97, 1.0), (0.5, 0)):
    feed["KXNBAPTS"] = [km(24.5, bid, ask)]
    k = T.kalshi(play(), NOW)
    assert "kalshi" not in k and k["kalshi_note"] == "too wide", (bid, ask)
assert T.kalshi(play(market="player_steals"), NOW) == {"kalshi_note": "no market"}
asked.clear()
T.kalshi(play(market="player_threes"), NOW)
assert asked == ["KXNBA3PT"]

# the listing itself: pages, the cache, and a Kalshi that doesn't answer
T.listing, T.LISTED, pages, urls = real, {}, [{"markets": [km(1.5, 0.1, 0.2)], "cursor": "c"}, {"markets": [km(2.5, 0.1, 0.2)], "cursor": ""}], []


class Ans:
    def __init__(self, d): self.d = d
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def read(self, *a): return json.dumps(self.d).encode()


def urlopen(req, timeout):
    urls.append(req.full_url)
    if not pages:
        raise OSError("busy")
    return Ans(pages.pop(0))


T.urllib.request.urlopen, old_open = urlopen, T.urllib.request.urlopen
assert len(T.listing("KXNBAPTS", NOW)) == 2 and len(urls) == 2 and urls[1].endswith("cursor=c")
assert all(u.startswith("https://api.elections.kalshi.com/trade-api/v2/markets?") for u in urls)
assert len(T.listing("KXNBAPTS", NOW + 10)) == 2 and len(urls) == 2  # cached
assert T.listing("KXNBAPTS", NOW + 60) is None and T.kalshi(play(), NOW + 60) is None
pages.append({"error": "x"})
assert T.listing("KXNBAPTS", NOW + 60) is None
T.urllib.request.urlopen, T.listing = old_open, fake

# ---------------------------------------------------------------- the thread's pass
feed["KXNBAPTS"] = None
rows, waiting = {}, []
S.TAGS.append((play(), q, NOW))
S.TAGS.append(({"id": "broken"}, q, NOW))  # costs itself only
assert T.step(rows, waiting, NOW + 3) == 0 and len(waiting) == 1 and not S.TAGS  # Kalshi is down: it waits
feed["KXNBAPTS"] = [km(24.5, 0.52, 0.54)]
assert T.step(rows, waiting, NOW + 8) == 1 and waiting == [] and rows["p"]["n"] == 4
assert P.load(T.LOG_CSV)["p"]["tag"] == rows["p"]["tag"] == "edge" and P.load(T.LOG_CSV)["p"]["kalshi"] == "0.53"
feed["KXNBAPTS"] = None
S.TAGS.append((play(id="p2"), q, NOW))
S.TAGS.append((play(), q, NOW))  # tagged already: the first tag stands
assert T.step(rows, waiting, NOW + 3) == 0
assert T.step(rows, waiting, NOW + 200) == 1 and rows["p2"]["kalshi_note"] == "no answer" and rows["p2"]["n"] == 3  # not for ever
assert len(rows) == 2 and waiting == []

# ---------------------------------------------------------------- the CLV tab
main = {}
for i, (res, c, tag) in enumerate([("win", 4.0, "edge"), ("loss", -2.0, "no edge"), ("void", 1.0, "no edge"), ("", 1.0, "few")]):
    main[f"m{i}"] = dict(play(id=f"m{i}"), sport="NBA", kind="prop", result=res, player=f"Player {i}", confirm='{"pinnacle": 3.0}',
                         profit={"win": 1.05, "loss": -1.0, "void": 0}.get(res, ""),
                         clv=c, first_seen=S.iso(NOW + i))
    rows[f"m{i}"] = dict({c: "" for c in T.COLS}, id=f"m{i}", first_seen=S.iso(NOW + i), tag=tag)
main["late"] = dict(main["m3"], id="late", player="Late", commence="2099-01-01T00:00:00Z")
rows["late"] = dict(rows["m3"], id="late")
main["untagged"] = dict(main["m3"], id="untagged", player="Untagged", first_seen=S.iso(NOW + 9))
main["before"] = dict(main["m3"], id="before", player="Before", first_seen=S.iso(NOW - 9999))
main["nfl"] = dict(main["untagged"], id="nfl", sport="NFL")
for i in ("p", "p2"):  # not in the main log: nothing to count
    rows[i]["first_seen"] = S.iso(NOW)
P.save(rows, T.LOG_CSV, T.COLS)
S.save_log(main)
v = {r["market"]: r for r in T.view(S.ts(START) + 1)}
assert list(v) == list(T.TAG_NAMES.values())
e, n, f = v.values()
assert (e["plays"], e["clv"]["n"], e["units"]) == (1, 1, 1.05) and (n["plays"], n["graded"], n["clv"]["n"], n["units"]) == (2, 1, 1, -1.0)
assert f["plays"] == 1 and "1 more not tagged" in f["note"] and n["bar"] == 300 and e["bar"] == f["bar"] == 0
assert n["note"] == "Judged at 300 plays with a close"
assert all(x in C.view(S.ts(START) + 1)["paper"] for x in v.values()) and not C.view(S.ts(START) + 1)["errors"]
os.remove(T.LOG_CSV)
assert [r["plays"] for r in T.view()] == [0, 0, 0] and T.results() == ([], 0)

# ---------------------------------------------------------------- the pass mark
no = lambda n, c=(0.0, 0.6), won=0.45: [("no edge", c[i % 2], 1.0 if i < n * won else -1.0) for i in range(n)]
yes = [("edge", 3.0 + (i % 2), 1.0) for i in range(500)]
assert T.verdict(yes + no(299)) is None and T.verdict([]) is None
d = T.verdict(yes + no(300))
assert d["drop"] and close(d["roi"], -10) and close(d["clv"], 0.3) and close(d["gap"], 3.2)
assert T.verdict(yes + no(300) + [("edge", -50.0, -1.0)] * 400 + [("no edge", 50.0, 1.0)] * 400) == d  # judged once
assert T.verdict(yes + [("no edge", None, 1.0), ("no edge", 9.0, None)] * 50 + no(300)) == d  # no close or no result: not counted
assert not T.verdict(yes + no(300, won=0.5))["drop"]                       # they don't lose
assert not T.verdict(yes + no(300, c=(1.0, 1.1)))["drop"]                  # they beat the close by 1%
assert not T.verdict([("edge", 3.0 * (i % 2) - 1.1, 1.0) for i in range(500)] + no(300))["drop"]  # no better than the others
assert not T.verdict(no(300))["drop"]                                      # nothing to compare with

# ---------------------------------------------------------------- it runs in the scanner, and is on no alert list
src = open(os.path.join(HERE, "stale_lines.py"), encoding="utf-8").read()
assert src.count('bookmakers=prop_books(cfg["sport"])') == 2  # the 5-minute poll and the fast loop
assert "paper_sharp_tag.start()" in src and src.count("TAGS.append(") == 1 and "paper_sharp_tag" in __import__("scanner").RUNS
assert "Paper" not in C.ALERT_TRACKERS
print("paper sharp tag: all checks passed")
