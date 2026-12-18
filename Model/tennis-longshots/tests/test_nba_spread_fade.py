"""Offline test for nba_spread_fade (fake APIs, temp files). Fixture: GSW@NOP, Dec 7 2026, one of the 17 backtest bets."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nba_spread_fade as N

tmp = tempfile.mkdtemp()
N.TRACK = tmp
N.SNAP, N.CSV, N.STATE, N.LOG = (os.path.join(tmp, f) for f in ("s.jsonl", "b.csv", "st.json", "l.log"))
ts, iso = N.ts, N.iso
tip = ts("2026-12-08T01:10:00Z")  # Odds API commence_time; ESPN scheduled tip is 01:00
order = ts("2026-12-08T00:50:26Z")
assert N.event_ticker("GSW", "NOP", tip) == "KXNBASPREAD-26DEC07GSWNOP"
assert N.event_ticker("GSW", "NOP", ts("2026-03-20T23:30:00Z")) == "KXNBASPREAD-26MAR20GSWNOP"  # EDT


def snap(t, gsw, nop):
    return {"t": int(t), "games": [{"home": "pelicans", "away": "warriors", "tip": int(tip),
                                    "sp": {"warriors": gsw, "pelicans": nop}},
                                   # the same matchup again 2 days later, listed but not priced yet: not this game's line
                                   {"home": "pelicans", "away": "warriors", "tip": int(tip + 2 * 86400), "sp": {}},
                                   {"home": "knicks", "away": "heat", "tip": int(tip), "sp": {}}]}


with open(N.SNAP, "w") as f:
    for t, g, n in ((ts("2026-12-08T00:45:36Z"), [-2.5, -114], [2.5, -106]),
                    (ts("2026-12-08T00:50:36Z"), [-2.5, -110], [2.5, -110]),
                    (ts("2026-12-08T00:55:36Z"), [-2.5, -118], [2.5, -102])):  # first snapshot 60 s+ after = 00:55:36
        f.write(json.dumps(snap(t, g, n)) + "\n")
    f.write("{broken\n")


def tr(u, c, yp, side):
    return {"created_time": iso(u), "count_fp": str(c), "yes_price_dollars": str(yp), "taker_side": side}


T = {"KXNBASPREAD-26DEC07GSWNOP-GSW3": [tr(order - 600, 100, 0.52, "yes"),
                                         tr(order, 31600, 0.53, "yes"), tr(order, 200000, 0.52, "yes"),  # $120,748; worst fill 0.53 listed first
                                         tr(order + 10, 50, 0.53, "yes"),       # same side: not the fade fill
                                         tr(order + 33, 300, 0.52, "no"),       # fade fill: NO at 0.48
                                         tr(order + 40, 99999, 0.40, "yes")],
     "KXNBASPREAD-26DEC07GSWNOP-GSW5": [tr(order, 100000, 0.40, "yes")],    # $40k but FanDuel line is 2.5: skipped
     "KXNBASPREAD-26DEC07GSWNOP-NOP1": [tr(order - 30, 60000, 0.45, "yes")],  # NOP -0.5: no FanDuel line: skipped
     # NO on "NOP over 2.5" = GSW +2.5: no FanDuel line either, and after ESPN's scheduled tip (before commence_time)
     "KXNBASPREAD-26DEC07GSWNOP-NOP3": [tr(order - 900, 10, 0.40, "yes"), tr(ts("2026-12-08T01:03:00Z"), 100000, 0.55, "no")]}
MK = [{"ticker": t, "floor_strike": float(t[-1]) - 0.5} for t in T]
RES = {"result": ""}
calls = []


def fake_http(url, headers=None):
    calls.append(url)
    if url.startswith(N.ESPN):
        assert "dates=20261207" in url, url
        return {"events": [{"date": "2026-12-08T01:00Z", "competitions": [{"status": {"type": {"completed": True}}, "competitors": [
            {"homeAway": "home", "score": "119", "team": {"displayName": "New Orleans Pelicans"}},
            {"homeAway": "away", "score": "120", "team": {"displayName": "Golden State Warriors"}}]}]}]}
    path = url[len(N.KALSHI):]
    if path.startswith("/markets?event_ticker=KXNBASPREAD-26DEC07GSWNOP"):
        return {"markets": MK}
    if path.startswith("/markets?event_ticker="):
        return {"markets": []}
    if path.startswith("/markets/trades"):
        t = path.split("ticker=")[1].split("&")[0]
        return {"trades": list(reversed(T[t])), "cursor": ""}
    if path.startswith("/markets/"):
        return {"market": {"result": RES["result"]}}
    raise AssertionError(url)


N.http = fake_http
N.kget.last = 0
N.sweep(now=tip + 3600)
rows = N.load_rows()
assert len(rows) == 1, rows
r = rows[0]
assert r["market"].endswith("GSW3") and r["backed"] == "GSW" and r["faded"] == "NOP" and r["order_side"] == "yes", r
assert float(r["usd"]) > 120000 and r["min_to_tip"] == "-10", r
assert abs(float(r["k_after"]) - 0.53) < 1e-9 and abs(float(r["k_before"]) - 0.52) < 1e-9, r
assert abs(float(r["fd_novig"]) - 0.5086) < 1e-3 and abs(float(r["gap"]) - 0.0214) < 1e-3, r
assert abs(float(r["fade_price"]) - 0.48) < 1e-9, r
assert float(r["fd_fade_line"]) == 2.5 and float(r["fd_fade_price"]) == -102, r
assert r["kalshi_result"] == "" and r["final"] == "120-119" and r["fd_fade_result"] == "won", r
assert abs(float(r["pl_fd"]) - 100 / 102) < 1e-3, r
# processed once only
n = len([c for c in calls if "/markets/trades" in c])
N.sweep(now=tip + 4000)
assert len([c for c in calls if "/markets/trades" in c]) == n
# settles: GSW did not win by 3+ -> NO -> fade won
RES["result"] = "no"
N.sweep(now=tip + 5000)
r = N.load_rows()[0]
c = 0.48 + 0.01 + 0.07 * 0.48 * 0.52
assert r["fade_won"] == "1" and abs(float(r["pl_kalshi"]) - (1 - c) / c) < 1e-3, r
v = N.view()
assert v["kalshi"]["n"] == 1 and v["kalshi"]["w"] == 1 and v["fanduel"]["w"] == 1 and v["bets"] == 1, v
# CLV: Kalshi's last trade before ESPN's 01:00 tip is YES 0.40 at 00:51:06 (the NOP3 NO fill at 01:03 is another
# market and after tip), so the faded NO closed at 0.60 against our 0.48 + 1c + fee. FanDuel's last snapshot before
# tip (00:55:36) has NOP +2.5 -102 / GSW -2.5 -118: our line, so CLV = devigged 48.3% x 1.98 - 1.
assert abs(float(r["k_close"]) - 0.60) < 1e-9 and abs(float(r["clv_kalshi"]) - 100 * (0.60 / c - 1)) < 0.01, r
assert float(r["fd_close_line"]) == 2.5 and float(r["fd_close_price"]) == -102, r
assert abs(float(r["clv_fd"]) - 100 * (N.novig(-102, -118) * N.dec(-102) - 1)) < 0.01 and float(r["clv_fd"]) < 0, r
assert v["kalshi"]["with_close"] == 1 and v["kalshi"]["avg_clv"] > 18 and v["kalshi"]["beat_close"] == 100, v
assert v["fanduel"]["avg_clv"] < 0 and v["fanduel"]["beat_close"] == 0, v
# a row logged before CLV existed is backfilled once from Kalshi's trades; a moved FanDuel line keeps no CLV %
old = dict(r)
for k in ("k_close", "clv_kalshi", "fd_close_line", "fd_close_price", "clv_fd"):
    old.pop(k)
old["fd_fade_line"] = "3.5"
N.save_rows([old])
n = len([c for c in calls if "/markets/trades" in c])
N.sweep(now=tip + 6000)
r = N.load_rows()[0]
assert len([c for c in calls if "/markets/trades" in c]) == n + 1, calls[-3:]
assert abs(float(r["k_close"]) - 0.60) < 1e-9 and float(r["clv_kalshi"]) > 18, r
assert float(r["fd_close_line"]) == 2.5 and r["clv_fd"] == "", r
N.sweep(now=tip + 7000)
assert len([c for c in calls if "/markets/trades" in c]) == n + 1  # backfilled once only
assert N.k_close([], "yes", tip) == "-" and N.clv_kalshi("-", 0.48) == "" and N.clv_kalshi(0.5, "") == ""
# threshold: Kalshi 0.52 vs -110/-110 (0.500) must qualify despite float rounding
assert 0.52 - N.novig(-110, -110) >= N.GAP - 1e-9
print("ALL OK")
