"""Offline test for the props' second log (nba_live_props.py, SECOND LOG, 2026-12-27): a bet the log took at Fanatics, whose
alerts are off, still alerts at FanDuel or DraftKings, once, by the same rule, and never enters the log or its record."""
import json, os, sys, tempfile
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nba_live_daily as D
import nba_live_props as N
A, F = N.A, N.F

tmp = tempfile.mkdtemp()
N.TRACK = F.TRACK = tmp
N.CSV, N.POLLS, N.STATE, N.LOG, N.SKIPS = (os.path.join(tmp, f) for f in ("b.csv", "polls", "st.json", "l.log", "skip.csv"))
F.CSV = os.path.join(tmp, "f.csv")
os.environ["ODDS_API_KEY"] = "test"
ts, iso = N.ts, N.iso
A._stale()
import clv as C
C.ALERTS = os.path.join(tmp, "alerts.json")
json.dump({"markets": [{"tracker": N.TRACKER, "market": "In-game points", "added": "2026-12-22"}]}, open(C.ALERTS, "w"))
# the real send(), on a fake Discord: what the channel gets, with the plays of the second log already saved by then
hook = []
A.webhook = lambda: "https://hook.example/live"
A._stale().post = lambda url, m, what="": hook.append((m["content"], len(N.load_rows(N.second_csv())))) or True
A.alert = A.send

tip, G = ts("2026-12-29T00:10:00Z"), "26DEC28UTABOS"
FN, DK, FD = "fanatics", "draftkings", "fanduel"
S = {"now": tip + 1200, "q": {}, "live": None, "res": ""}   # q: {(book, player): (over, under)}; Kalshi's Over is 49-51c
TICK = {"Al Pha": f"KXNBAPTS-{G}-BOSAPHA-25", "Bo Beta": f"KXNBAPTS-{G}-UTABBETA-25"}


def http(url, want_headers=False):
    if url.startswith(N.EVENTS + "?"):
        return [{"id": "ev1", "commence_time": iso(tip), "home_team": "Boston Celtics", "away_team": "Utah Jazz"}], {}
    if "/odds?" in url:
        lu = iso(S["now"] - 5)
        return {"bookmakers": [{"key": b, "link": "https://page/" + b, "markets": [{"key": "player_points", "last_update": lu, "outcomes": [
            {"name": s, "description": p, "price": x, "point": 24.5} for (bk, p), px in S["q"].items() if bk == b
            for s, x in zip(("Over", "Under"), px)]}]} for b in (FN, DK, FD)]}, {"x-requests-remaining": "2000000", "x-requests-last": "4"}
    if url.endswith("/orderbook"):
        b, a = S["live"] or (0.49, 0.51)
        return {"orderbook_fp": {"yes_dollars": [[str(b), "9"]], "no_dollars": [[f"{1 - a:.2f}", "9"]]}}
    fin = bool(S["res"])
    ms = [{"ticker": t, "event_ticker": t.rsplit("-", 2)[0], "yes_sub_title": f"{p}: 25+", "floor_strike": 24.5, "strike_type": "greater",
           "yes_bid_dollars": "0" if fin else "0.49", "yes_ask_dollars": "1" if fin else "0.51",
           "status": "finalized" if fin else "active", "result": S["res"]} for p, t in TICK.items()]
    if "event_ticker=" in url:
        return {"markets": ms}
    if "series_ticker=" in url:
        return {"markets": ms if "KXNBAPTS" in url and not fin else [], "cursor": ""}
    return {"market": next(m for m in ms if url.endswith(m["ticker"]))}


def scan(q=None, after=20, live=None):
    """One scan `after` seconds later with these prices (kept until changed): what Discord got from it."""
    S.update(now=S["now"] + after, live=live)
    if q is not None:
        S["q"] = q
    del hook[:]
    N.poll(now=S["now"])
    return [c for c, _ in hook]


log = lambda: [(r["player"], r["side"], r["book"], r["american"]) for r in N.load_rows()]
two = lambda: [(r["player"], r["side"], r["book"], r["american"]) for r in N.load_rows(N.second_csv())]
AL, BO = "Al Pha", "Bo Beta"
N.http = http
# Fanatics first (+130 on a 50% Under = +15%): logged, no alert, and FanDuel at +110 (+5%) is no play
assert scan({(FN, AL): (-170, 130), (FD, AL): (-140, 110)}) == [] and log() == [(AL, "Under", FN, "130")] and two() == []
# FanDuel gets there later: alerted at FanDuel's price, saved first, in the second log only
assert scan({(FN, AL): (-170, 130), (FD, AL): (-160, 125)}) == ["Live: Al Pha Under 24.5 points +125 at FanDuel · edge +12.5%"]
assert hook[0][1] == 1 and two() == [(AL, "Under", FD, "125")] and log() == [(AL, "Under", FN, "130")]
# once per bet, whatever comes later, and at DraftKings too
assert scan() == [] and scan({(DK, AL): (-200, 160), (FD, AL): (-200, 150)}) == [] and len(two()) == len(log()) == 1
# both clear at the same scan: Fanatics' better price takes the log, DraftKings the alert (the best of the books that alert)
assert scan({(FN, BO): (-190, 150), (DK, BO): (-170, 130), (FD, BO): (-160, 125)}) == ["Live: Bo Beta Under 24.5 points +130 at DraftKings · edge +15.0%"]
assert log()[1:] == [(BO, "Under", FN, "150")] and two()[1:] == [(BO, "Under", DK, "130")]
# Overs are off at every book, so an Over logged at Fanatics hides nothing that would alert
assert scan({(FN, AL): (130, -170)}) == [] and scan({(FD, AL): (130, -170)}) == [] and log()[2:] == [(AL, "Over", FN, "130")] and len(two()) == 2
# both logs follow their plays: the next reading of the same book, 5 minutes later, the result
scan({(FN, AL): (-170, 130), (FD, AL): (-140, 110)}, after=400)
r, q = N.load_rows()[0], N.load_rows(N.second_csv())[0]
assert r["next_poll_at"] and q["next_poll_at"] and r["edge_5m"] == "0.15" and q["edge_5m"] == "0.125", (r, q)
S["res"] = "no"
scan(after=3 * 3600)
assert [r["result"] for r in N.load_rows()] == ["won", "won", "lost"] and [r["pl"] for r in N.load_rows(N.second_csv())] == ["1.25", "1.3"]
# the log's own record doesn't know them; the page has them apart
v = N.view()
assert v["bets"] == 3 and v["by_book"][FD]["bets"] == v["by_book"][DK]["bets"] == 0, v
assert (v["second"]["bets"], v["second"]["w"], v["second"]["units"]) == (2, 2, 2.55) and v["skipped"] == 0, v["second"]
json.dumps(v)
# the 9 AM results: they were alerts, so they count as alerts, and not among the plays logged
m = D.message(date(2026, 12, 28))
day, far = m["embeds"]
assert m["content"] == "Live plays, Mon Dec 28: 2-0, +2.55u" and day["description"].startswith("2 live plays alerted here\n**Points** · 2-0"), m
off = {f["name"]: f["value"] for f in day["fields"]}["Logged, alerts off"].split("\n")
assert off[0].startswith("**Overs** · 0-1") and off[1].startswith("**Fanatics, all other plays** · 2-0 · `+2.80u`"), off
assert far["description"].split("\n")[0].startswith("**Alerts here** · 2-0 · `+2.55u`") and "**Every live play logged** · 2-1" in far["description"], far


def fresh():
    for f in (N.CSV, N.second_csv(), N.SKIPS, N.STATE):
        if os.path.exists(f):
            os.remove(f)
    N.MEM.clear()
    S.update(now=tip + 1200, res="", live=None)


# the live check holds here too: gone on Kalshi's order book = no alert, not a word in the skips, asked again at the next scan
fresh()
scan({(FN, AL): (-170, 130)})
assert scan({(FD, AL): (-160, 125)}, live=(0.59, 0.61)) == [] and two() == [] and N.load_skips() == []
assert scan() == ["Live: Al Pha Under 24.5 points +125 at FanDuel · edge +12.5%"]
# a play logged at FanDuel or DraftKings alerted already: nothing more for that bet
fresh()
assert len(scan({(DK, AL): (-160, 125)})) == 1 and scan({(FD, AL): (-170, 130), (FN, AL): (-170, 130)}) == [] and two() == []
# with Fanatics' alerts back on, its play alerts itself and the second log stops
fresh()
keep, A.BOOKS_OFF = A.BOOKS_OFF, {}
assert len(scan({(FN, AL): (-170, 130)})) == 1 and scan({(FD, AL): (-160, 125)}) == [] and two() == []
A.BOOKS_OFF = keep
# a side of a market that is off (threes Unders, Thomas, 2026-12-28; points here): logged at Fanatics, nothing at a second book
fresh()
A.SIDES_OFF[(N.TRACKER, "In-game points", "Under")] = "2026-12-28"
assert scan({(FN, AL): (-170, 130)}) == [] and scan({(FD, AL): (-160, 125)}) == [] and two() == [] and log() == [(AL, "Under", FN, "130")]
del A.SIDES_OFF[(N.TRACKER, "In-game points", "Under")]
# whatever goes wrong in it, the log carries on
fresh()
N.second_plays = lambda *a: 1 / 0
assert scan({(FN, AL): (-170, 130), (DK, BO): (-160, 125)}) == ["Live: Bo Beta Under 24.5 points +125 at DraftKings · edge +12.5%"] and len(log()) == 2
assert "second log error: ZeroDivisionError" in open(N.LOG, encoding="utf-8").read()
print("test_nba_live_second: ok")
