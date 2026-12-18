"""Offline test for the Kalshi paper tracker (fake Kalshi + Yahoo APIs, fake clock, temp files). Paper only."""
import json, math, os, sys, tempfile, threading
from statistics import NormalDist
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.LOG = os.path.join(tmp, "l.log")
import kalshi_maker_paper as M
M.ORDERS, M.ACTIONS, M.KILL, M.SERIES_FILE, M.NDX_ORDERS, M.NDX_DAYS = (
    os.path.join(tmp, f) for f in ("o.csv", "a.jsonl", "KILL", "s.json", "n.csv", "d.json"))
M.BANKROLL, M.PAGES = 30000.0, 1
assert M.sizes(1000) == 3 and M.sizes(30000) == 100 and M.sizes(100) == 1 and M.QTY == 3 and M.NDX_QTY == 3
M.QTY = M.NDX_QTY = 100  # the tests below were written at the research size
for k in ("KALSHI_MAKER_OFF", "KALSHI_MAKER_ON"):
    os.environ.pop(k, None)

# the tracker never writes to Kalshi: no POST / DELETE, no request body, no auth headers, no credentials
src = open(M.__file__.replace(".pyc", ".py")).read()
for bad in ("method=", "POST", "DELETE", "data=", "KALSHI-ACCESS", "private_key", "Authorization", "api_key"):
    assert bad not in src, bad
assert M.KB == "https://api.elections.kalshi.com/trade-api/v2"
assert "fav_maker" not in M.STRATS and M.STRATS == ["gas_weekly", "fav_maker_no"]  # the YES >= 90c rule is gone

# fees: makers pay only on quadratic_with_maker_fees series, scaled by the series' multiplier; takers 0.07
assert M.rate("quadratic", 1) == 0 and M.rate("quadratic_with_maker_fees", 1) == 0.0175
assert M.rate("quadratic_with_maker_fees", 0.5) == 0.00875
assert M.fee(0.91, 100, 0.0175) == 0.15 and M.fee(0.91, 100, 0) == 0 and M.fee(0.5, 0, 0.0175) == 0
assert M.fee(0.40, 37, M.TAKER) == 0.63 and M.fee(0.75, 100, M.TAKER) == 1.32

T0 = S.ts("2026-12-17T12:00:00Z")  # a Thursday, 7 am ET
CLK = [T0]
M.clock = lambda: CLK[0]
iso = S.iso
CL = iso(T0 + 86400)


def mk(tk, b, a, vol=5000, status="active", **kw):
    """A market as Kalshi lists it (scheduled close 30 days out unless given)."""
    return dict({"ticker": tk, "event_ticker": tk.rsplit("-", 1)[0], "yes_bid_dollars": f"{b:.4f}",
                 "yes_ask_dollars": f"{a:.4f}", "no_bid_dollars": f"{1 - a:.4f}", "no_ask_dollars": f"{1 - b:.4f}",
                 "volume_fp": f"{vol:.2f}", "status": status, "market_type": "binary", "title": tk, "close_time": CL}, **kw)


def ev(et, cat, ms):
    return {"event_ticker": et, "series_ticker": et.split("-")[0], "category": cat, "title": et, "markets": ms}


SERIES = {"KXPOL": ("one_off", "quadratic", 1, 500000, "Politics"),
          "KXFEE": ("custom", "quadratic_with_maker_fees", 1, 3000, "Companies"),
          "KXWEEKLY": ("weekly", "quadratic", 1, 900000, "Economics"),
          "KXBTCD": ("hourly", "quadratic", 1, 900000, "Crypto"),
          "KXWX": ("daily", "quadratic", 1, 900000, "Crypto"),
          "KXBTCC": ("custom", "quadratic", 1, 900000, "Crypto"),
          "KXTHIN": ("one_off", "quadratic", 1, 500, "Politics"),
          "KXNBAX": ("one_off", "quadratic", 1, 900000, "Sports"),
          "KXELEC": ("one_off", "quadratic", 1, 900000, "Elections"),
          "KXAAAGASW": ("weekly", "quadratic", 1, 7e7, "Economics")}
B, C = "KXPOL-E1-B", "KXPOL-E1-C"
E1 = ev("KXPOL-E1", "Politics", [
    mk(B, 0.06, 0.08),                      # YES mid 7c: NO bid 92c
    mk(C, 0.00, 0.20),                      # no YES bid, mid 10c, spread 20c: still in (no spread filter), NO bid 80c
    mk("KXPOL-E1-D", 0.10, 0.12),           # mid 11c: no
    mk("KXPOL-E1-E", 0.06, 0.08, vol=500),  # market volume under 1,000: no
    mk("KXPOL-E1-L", 0.04, 0.05),           # live liquidity-reward program: no
    mk("KXPOL-E1-F", 0.92, 0.93),           # a 92c favourite: no longer a strategy
    mk("KXPOL-E1-Y", 0.03, 0.05, close_time=iso(T0 + 400 * 86400)),  # scheduled close over a year out: no
    mk("KXPOL-E1-Z", 0.00, 0.00)])          # no quotes at all: no
PAGE1 = {"cursor": "p2", "events": [
    E1, ev("KXNBAX-E2", "Sports", [mk("KXNBAX-E2-A", 0.06, 0.08)]),       # Sports: skipped before any lookup
    ev("KXELEC-E6", "Elections", [mk("KXELEC-E6-A", 0.06, 0.08)]),        # Elections: skipped before any lookup
    ev("KXWEEKLY-E3", "Economics", [mk("KXWEEKLY-E3-A", 0.06, 0.08)]),    # recurring weekly, closes within 48 h: yes
    ev("KXBTCD-E4", "Crypto", [mk("KXBTCD-E4-A", 0.06, 0.08)]),           # hourly series: no
    ev("KXWX-E5", "Crypto", [mk("KXWX-E5-A", 0.06, 0.08)]),               # recurring Crypto: no
    ev("KXBTCC-E7", "Crypto", [mk("KXBTCC-E7-A", 0.06, 0.08)]),           # one-off ("custom") Crypto: no
    ev("KXTHIN-E4", "Politics", [mk("KXTHIN-E4-A", 0.06, 0.08)])]}        # series volume under 1,000: no
PAGE2 = {"cursor": "", "events": [ev("KXFEE-E5", "Companies", [mk(f"KXFEE-E5-M{i}", 0.08, 0.09) for i in range(1, 5)])]}
CL30, CL60 = iso(T0 + 30 * 3600), iso(T0 + 60 * 3600)
G1, G2 = "KXAAAGASW-26DEC18-3.30", "KXAAAGASW-26DEC18-3.40"
GAS = [ev("KXAAAGASW-26DEC18", "Economics", [
    mk(G1, 0.85, 0.86, close_time=CL30),                       # YES bid 85c, 30 h out: bid YES
    mk(G2, 0.08, 0.10, close_time=CL30),                       # NO bid 90c: bid NO
    mk("KXAAAGASW-26DEC18-3.20", 0.97, 0.98, close_time=CL30),  # 97c: over 95c, no
    mk("KXAAAGASW-26DEC18-3.35", 0.50, 0.52, close_time=CL30)]),
       ev("KXAAAGASW-26DEC25", "Economics", [mk("KXAAAGASW-26DEC25-3.30", 0.85, 0.86, close_time=CL60)])]  # 60 h: no
LIPS = [{"incentive_type": "liquidity", "market_ticker": "KXPOL-E1-L", "start_date": iso(T0 - 86400), "end_date": iso(T0 + 86400)},
        {"incentive_type": "liquidity", "market_ticker": B, "start_date": iso(T0 - 9 * 86400), "end_date": iso(T0 - 86400)},  # over
        {"incentive_type": "volume", "market_ticker": C, "start_date": iso(T0 - 86400), "end_date": iso(T0 + 86400)}]  # not LIP
MK, TR, BOOK, NDXM, calls = {}, {}, {}, [], []
for e in PAGE1["events"] + PAGE2["events"] + GAS:
    for m in e["markets"]:
        MK[m["ticker"]] = dict(m)
LIP_OK = [True]


def fake_kget(path):
    calls.append(path)
    if path.startswith("/series/"):
        f, ft, mult, vol, cat = SERIES[path.split("/")[2].split("?")[0]]
        return {"series": {"frequency": f, "fee_type": ft, "fee_multiplier": mult, "volume_fp": f"{vol:.2f}", "category": cat}}
    if path.startswith("/incentive_programs?"):
        assert "status=active" in path
        return {"incentive_programs": LIPS, "next_cursor": ""} if LIP_OK[0] else None
    if path == "/series":  # every series' category and frequency
        return {"series": [{"ticker": k, "category": v[4], "frequency": v[0]} for k, v in SERIES.items()]}
    if path.startswith("/events?"):
        assert "series_ticker=KXAAAGASW" in path
        return {"events": GAS, "cursor": ""}
    if path.startswith("/markets?status=open&limit=1000&mve_filter=exclude&max_close_ts="):  # the 48 h listing, flat
        assert int(path.split("max_close_ts=")[1].split("&")[0]) == int(CLK[0] + M.CLOSE_CAP)
        pg = PAGE2 if "cursor=p2" in path else PAGE1
        return {"cursor": pg["cursor"], "markets": [dict(m) for e in json.loads(json.dumps(pg["events"])) for m in e["markets"]]}
    if path.startswith("/markets/trades?"):
        t = path.split("ticker=")[1].split("&")[0]
        return {"trades": TR.get(t, []), "cursor": ""}
    if path.startswith("/markets?series_ticker=KXNASDAQ100U"):
        assert "status=open" in path and "min_close_ts=" in path and "max_close_ts=" in path
        return {"markets": [dict(m) for m in NDXM], "cursor": ""}
    if path.endswith("/orderbook"):
        return {"orderbook_fp": BOOK[path.split("/")[2]]}
    if path.startswith("/markets?"):
        tks = path.split("tickers=")[1].split(",")
        return {"markets": [dict(MK[t]) for t in tks if t in MK]}
    raise AssertionError(path)


def tr(dt, yes, n, taker="no"):
    return {"created_time": iso(T0 + dt), "yes_price_dollars": f"{yes:.4f}", "no_price_dollars": f"{1 - yes:.4f}",
            "count_fp": f"{n:.2f}", "taker_side": taker}


M.kget = fake_kget
YCALLS = []
M.yget = lambda sym: (YCALLS.append(sym), ([], {}))[1]

# ---- OFF BY DEFAULT: without KALSHI_MAKER_ON=1 nothing runs, no thread starts, no call is made, no file is written
assert not M.on()
assert M.start() is False and not [t for t in threading.enumerate() if t.name in ("kalshi_maker", "kalshi_ndx")]
assert M.run() == [] and M.ndx_run() == [] and calls == [] and YCALLS == []
assert not os.path.exists(M.ORDERS) and not os.path.exists(M.NDX_ORDERS) and not os.path.exists(M.ACTIONS)
v = M.view()
assert v["on"] is False and v["status"].startswith("off") and v["all"]["orders"] == 0
os.environ["KALSHI_MAKER_ON"] = "0"
assert not M.on() and M.start() is False and M.run() == []
open(M.ON_FILE, "w").close()
assert M.on() and M.view()["on"] is True
os.remove(M.ON_FILE)
assert not M.on()
os.environ["KALSHI_MAKER_ON"] = "1"
assert M.on() and M.view()["on"] is True
started, RealThread = [], threading.Thread


class FakeThread:
    def __init__(self, target=None, daemon=None, name=None):
        started.append((name, daemon))

    def start(self):
        pass


threading.Thread = FakeThread
try:
    assert M.start() is True and started == [("kalshi_maker", True), ("kalshi_ndx", True)], started
finally:
    threading.Thread = RealThread

# ---- selection rules
assert M.fav_side(E1, MK[B], T0) == "fav_maker_no" and M.fav_side(E1, MK[C], T0) == "fav_maker_no"
for t in ("KXPOL-E1-D", "KXPOL-E1-F", "KXPOL-E1-Y", "KXPOL-E1-Z"):
    assert M.fav_side(E1, MK[t], T0) is None, t
assert M.fav_side(E1, MK["KXPOL-E1-Y"], T0 + 399 * 86400) == "fav_maker_no"  # within 48 h of its close: in
assert M.fav_side(PAGE1["events"][1], MK["KXNBAX-E2-A"], T0) is None  # Sports
assert M.fav_side(PAGE1["events"][2], MK["KXELEC-E6-A"], T0) is None  # Elections
assert M.fav_side(E1, dict(MK[B], mve_collection_ticker="KXMVE"), T0) is None  # multivariate combo
assert M.gas_side(MK[G1], T0) == "yes" and M.gas_side(MK[G2], T0) == "no"
assert M.gas_side(MK[G1], T0 + 7 * 3600) is None  # 23 h before close: too late
assert M.bid(MK[B], "no") == 0.92 and M.quote(MK[B]) == (0.06, 0.08, 0.07, 0.02)

# ---- cycle 1: listing page 1 + the gas ladder + the LIP list
p = M.run()
rows = M.load()
assert set(rows) == {f"fav_maker_no|{B}", f"fav_maker_no|{C}", "fav_maker_no|KXWEEKLY-E3-A", f"gas_weekly|{G1}", f"gas_weekly|{G2}"}, set(rows)
b, c = rows[f"fav_maker_no|{B}"], rows[f"fav_maker_no|{C}"]
assert b["side"] == "no" and float(b["price"]) == 0.92 and float(b["mid"]) == 0.07 and b["placed_at"] == iso(T0)
assert c["side"] == "no" and float(c["price"]) == 0.8 and b["close_time"] == CL
g1, g2 = rows[f"gas_weekly|{G1}"], rows[f"gas_weekly|{G2}"]
assert (g1["side"], float(g1["price"]), g2["side"], float(g2["price"])) == ("yes", 0.85, "no", 0.9)
assert all(r["qty"] == "100" for r in rows.values())
assert not any(c.startswith("/series/KXNBAX") or c.startswith("/series/KXELEC") for c in calls), calls
assert M.STATE["cursor"] == "p2" and M.SERIES["KXPOL"]["frequency"] == "one_off" and M.STATE["lip"] == 1
assert sum(c.startswith("/incentive_programs") for c in calls) == 1

# ---- cycle 2 (10 min later): fills. B: a print before we placed (ignored), one at our 92c NO (optimistic only),
# one through it (NO 91c, conservative), one above (nothing). C's market didn't trade: no trades call at all.
CLK[0] = T0 + 600
MK[B]["volume_fp"], MK[G1]["volume_fp"] = "5200.00", "9000.00"
TR[B] = [tr(-30, 0.10, 50), tr(100, 0.08, 40), tr(200, 0.09, 30), tr(300, 0.07, 100, "yes")]
TR[G1] = [tr(100, 0.84, 500)]
del calls[:]
M.run()
assert not any(c.startswith("/markets/trades") and C in c for c in calls), calls
assert not any(c.startswith("/incentive_programs") for c in calls), calls  # LIP list cached for an hour
rows = M.load()
b = rows[f"fav_maker_no|{B}"]
assert float(b["filled"]) == 30 and float(b["cost"]) == 27.6 and float(b["fees"]) == 0, b
assert float(b["opt_filled"]) == 70 and float(b["opt_cost"]) == 64.4 and b["opt"] == "1" and b["status"] == "resting", b
assert b["last_check"] == iso(T0 + 600)
g1 = rows[f"gas_weekly|{G1}"]
assert g1["status"] == "filled" and float(g1["filled"]) == 100 and float(g1["cost"]) == 85.0, g1  # capped at 100
# listing page 2: one event with 4 qualifying markets gets EVENT_MAX = 3 orders, maker-fee series
fee_rows = [r for r in rows.values() if r["series"] == "KXFEE"]
assert len(fee_rows) == 3 and all(r["fee_type"] == "quadratic_with_maker_fees" for r in fee_rows), fee_rows
assert M.STATE["cursor"] == "" and M.STATE["sweeps"] == 1

# ---- cycle 3: B trades through again, then its YES mid rises to 13c: cancelled after counting the fill.
# C's YES mid rises to 15c: cancelled (no fills: graded 'unfilled'). M1 fills at 91c with the maker fee.
CLK[0] = T0 + 1200
MK[B].update(yes_bid_dollars="0.1200", yes_ask_dollars="0.1400", no_bid_dollars="0.8600", volume_fp="5300.00")
TR[B] = [tr(700, 0.13, 20)]
MK[C].update(yes_bid_dollars="0.1000", yes_ask_dollars="0.2000")
M1 = "KXFEE-E5-M1"
MK[M1]["volume_fp"] = "6000.00"
TR[M1] = [tr(800, 0.10, 100)]
M.run()
rows = M.load()
b, c, m1 = rows[f"fav_maker_no|{B}"], rows[f"fav_maker_no|{C}"], rows[f"fav_maker_no|{M1}"]
assert b["status"] == "cancelled" and b["note"] == "mid above 12c" and float(b["filled"]) == 50, b
assert float(b["opt_filled"]) == 90 and float(b["cost"]) == 46.0
assert c["status"] == "cancelled" and c["note"] == "mid above 12c" and c["result"] == "unfilled", c
assert m1["status"] == "filled" and float(m1["fees"]) == 0.15 and float(m1["cost"]) == 91.15, m1
assert not b["result"] and b["graded_at"] == iso(T0 + 1200)  # looked: not settled yet

# ---- cycle 4 (3 days on): settlement. B settled NO (win), G1 YES (win), M1 YES (loss); G2 closed unfilled.
# The LIP list is re-read (over an hour old).
CLK[0] = T0 + 3 * 86400
MK[B].update(status="finalized", result="no")
MK[G1].update(status="finalized", result="yes")
MK[G2].update(status="closed")
MK[M1].update(status="finalized", result="yes")
GAS[:] = []
del calls[:]
M.run()
assert sum(c.startswith("/incentive_programs") for c in calls) == 1
rows = M.load()
b, g1, g2, m1 = (rows[k] for k in (f"fav_maker_no|{B}", f"gas_weekly|{G1}", f"gas_weekly|{G2}", f"fav_maker_no|{M1}"))
assert b["result"] == "win" and float(b["payout"]) == 50 and float(b["profit"]) == 4.0, b
assert abs(float(b["opt_profit"]) - (90 - 82.8)) < 1e-9, b
assert g1["result"] == "win" and float(g1["profit"]) == 15.0, g1
assert m1["result"] == "loss" and float(m1["profit"]) == -91.15, m1
assert g2["status"] == "cancelled" and g2["note"] == "market closed" and g2["result"] == "unfilled", g2
rk = M.risk(rows)
assert rk["pl"] == round(4.0 + 15.0 - 91.15, 2) and rk["bankroll"] == round(30000 + rk["pl"], 2)
# two fav_maker_no orders still resting on KXFEE-E5 (no fills): 100 x 91c + maker fee each; plus the weekly one, 100 x 92c
assert abs(rk["open_exposure"] - 2 * 100 * 0.91 * (1 + 0.0175 * 0.09) - 100 * 0.92) < 0.006, rk["open_exposure"]

# ---- kill switch: a new qualifying market is blocked (no order, logged once), resting orders cancelled
E1["markets"].append(mk("KXPOL-E1-G", 0.05, 0.06))
MK["KXPOL-E1-G"] = dict(E1["markets"][-1])
assert M.set_kill(True)
CLK[0] += 600
p = M.run()
rows = M.load()
assert p == [] and "fav_maker_no|KXPOL-E1-G" not in rows
assert all(r["status"] != "resting" for r in rows.values())
assert {r["note"] for r in rows.values() if r["series"] == "KXFEE" and r["status"] == "cancelled"} == {"kill switch"}
acts = [json.loads(x) for x in open(M.ACTIONS)]
assert [x for x in acts if x["action"] == "block" and x["reason"] == "kill switch" and x["ticker"] == "KXPOL-E1-G"]
assert {x["action"] for x in acts} >= {"place", "fill", "opt_fill", "cancel", "grade", "block"}, {x["action"] for x in acts}
assert not M.set_kill(False)
E1["markets"].pop()

# ---- caps: per market (all strategies together) and total, on the paper bankroll
cc = {"strategy": "fav_maker_no", "e": E1, "m": MK[B], "side": "no", "t": T0, "s": M.SERIES["KXPOL"]}
rk = {"killed": False, "bankroll": 30000, "exposure": {B: 250.0}, "market_cap": 300.0, "total_cap": 1000.0, "open_exposure": 300.0}
assert M.place({}, cc, rk, T0) is None and M.BLOCKED[f"fav_maker_no|{B}"] == "per-market cap"
rk["exposure"], rk["open_exposure"] = {}, 950.0
assert M.place({}, cc, rk, T0) is None and M.BLOCKED[f"fav_maker_no|{B}"] == "total cap"
rk["open_exposure"] = 100.0
r = M.place({}, cc, rk, T0)
assert r and r["status"] == "resting" and abs(rk["open_exposure"] - (100 + 100 * 0.86)) < 1e-9  # B's NO bid is now 86c
assert f"fav_maker_no|{B}" not in M.BLOCKED

# total cap in a full cycle: gas first, then fav_maker_no in listing order (fresh log, bankroll 300, no market cap)
M.ORDERS, M.ACTIONS = os.path.join(tmp, "o2.csv"), os.path.join(tmp, "a2.jsonl")
M.BANKROLL, M.MARKET_CAP, M.STATE["cursor"] = 300.0, 1.0, ""
M.BLOCKED.clear()
M.LIP.update(t=0.0, tickers=None)  # the clock goes back: read the LIP list again
CLK[0] = T0
MK[B].update(yes_bid_dollars="0.0600", yes_ask_dollars="0.0800", no_bid_dollars="0.9200")
GAS[:] = [ev("KXAAAGASW-26DEC18", "Economics", [mk(G1, 0.85, 0.86, close_time=CL30), mk(G2, 0.08, 0.10, close_time=CL30)])]
M.run()
assert set(M.load()) == {f"gas_weekly|{G1}", f"gas_weekly|{G2}", f"fav_maker_no|{B}"}, set(M.load())
assert M.BLOCKED == {f"fav_maker_no|{C}": "total cap", "fav_maker_no|KXWEEKLY-E3-A": "total cap"}, M.BLOCKED

# LIP list never read (Kalshi down): no new fav_maker_no bids, gas still placed
M.ORDERS, M.STATE["cursor"], M.MARKET_CAP, M.BANKROLL = os.path.join(tmp, "o3.csv"), "", 0.01, 30000.0
M.LIP.update(t=0.0, tickers=None)
LIP_OK[0] = False
M.BLOCKED.clear()
M.run()
assert set(M.load()) == {f"gas_weekly|{G1}", f"gas_weekly|{G2}"} and M.STATE["lip"] is None, set(M.load())
LIP_OK[0] = True

# ---- pre-set stop: STOP after 300 settled conservative fills with a loss rate above 5%
def settled(n, losses):
    return [{"strategy": "fav_maker_no", "filled": "100", "result": "loss" if i < losses else "win"} for i in range(n)]


assert M.stop_check(settled(300, 16))["flag"] == "STOP" and M.stop_check(settled(300, 16))["loss_rate"] == 5.33
assert M.stop_check(settled(300, 15))["flag"] == "ok"   # exactly 5%: not above
assert M.stop_check(settled(299, 40))["flag"] == "ok"   # too few fills yet
assert M.stop_check(settled(300, 16) + [{"strategy": "gas_weekly", "filled": "100", "result": "loss"}] * 50)["losses"] == 16
# and a stopped strategy places no new bids (gas carries on)
M.ORDERS, M.STATE["cursor"] = os.path.join(tmp, "o4.csv"), ""
M.save({f"fav_maker_no|X{i}": dict(id=f"fav_maker_no|X{i}", strategy="fav_maker_no", placed_at=iso(T0 - 86400),
                                   ticker=f"X{i}", status="filled", qty=100, price=0.9, filled=100, cost=90,
                                   result=r["result"], profit=10 if r["result"] == "win" else -90, graded_at=iso(T0),
                                   fee_type="quadratic", fee_mult=1, event=f"XE{i}")
        for i, r in enumerate(settled(300, 20))})
M.run()
new = [k for k in M.load() if not k.startswith("fav_maker_no|X")]
assert sorted(new) == sorted([f"gas_weekly|{G1}", f"gas_weekly|{G2}"]) and M.STATE["fav_stop"], new
v = M.view()
assert v["stop"] == "STOP" and v["fav_maker_no_stop"]["settled_fills"] == 300
assert [x for x in v["by_strategy"] if x["strategy"] == "fav_maker_no"][0]["stop"] == "STOP"
M.ORDERS, M.ACTIONS = os.path.join(tmp, "o.csv"), os.path.join(tmp, "a.jsonl")

# ---- dashboard view: by strategy
v = M.view()
bs = {x["strategy"]: x for x in v["by_strategy"]}
assert v["paper"] and v["on"] and set(bs) == set(M.STRATS) and v["stop"] == "ok"
assert bs["fav_maker_no"]["filled"] == 2 and bs["fav_maker_no"]["settled"] == 2 and bs["fav_maker_no"]["record"] == "1-1"
assert bs["fav_maker_no"]["pl"] == round(4.0 - 91.15, 2) and bs["fav_maker_no"]["opt_filled"] == 2
assert bs["fav_maker_no"]["orders"] == 6 and bs["fav_maker_no"]["fill_rate"] == 33.3  # + the weekly bid, never filled
assert bs["gas_weekly"]["record"] == "1-0" and bs["gas_weekly"]["roi"] == round(100 * 15 / 85, 1)
assert v["all"]["orders"] == sum(x["orders"] for x in v["by_strategy"]) and v["all"]["open_exposure"] == 0
json.dumps(v)

# ---------------------------------------------------------------- ndx_hourly
TN = S.ts("2026-12-17T17:30:30Z")  # Thursday 12:30:30 ET
CLK[0] = TN
SPOT, VXN, PREV = 21000.0, 25.0, 20800.0
NB = {"^NDX": [(TN - 60 * k - 90, SPOT + k) for k in range(5, 0, -1)] + [(TN - 90, SPOT), (TN - 30, 99999.0)],  # last: still forming
      "^VXN": [(TN - 90, VXN), (TN - 30, 80.0)]}
YCALLS.clear()


def fake_yget(sym):
    YCALLS.append(sym)
    return list(NB[sym]), {"chartPreviousClose": PREV}


M.yget = fake_yget
CLOSE = iso(TN + 29.5 * 60)  # the 1 pm ET market; the NDX bar closed at TN - 30, so tau = 30 min
sig = VXN / 100 / math.sqrt(252 * 390)
Phi = NormalDist().cdf


def pa(K, tau=30.0):
    return Phi(math.log(SPOT / K) / (sig * math.sqrt(tau)))


def nm(tk, st, b, a, floor=None, cap=None, close=CLOSE):
    return {"ticker": f"KXNASDAQ100U-26DEC17H1300-{tk}", "event_ticker": "KXNASDAQ100U-26DEC17H1300", "strike_type": st,
            "floor_strike": floor, "cap_strike": cap, "close_time": close, "status": "active", "market_type": "binary",
            "yes_bid_dollars": f"{b:.4f}", "yes_ask_dollars": f"{a:.4f}", "volume_fp": "800.00"}


NDXM[:] = [nm("N1", "greater_or_equal", 0.36, 0.40, floor=21000),    # fair .50, ask 40c: buy YES
           nm("N2", "greater", 0.25, 0.28, floor=21100),             # fair ~.14, bid 25c: buy NO at 75c
           nm("N3", "between", 0.19, 0.23, floor=20950, cap=20999.99),  # fair ~.21: nothing
           nm("N4", "less", 0.70, 0.72, cap=21050),                  # fair ~.71: nothing
           nm("N5", "greater", 0.76, 0.80, floor=20900),             # listing says buy YES, the book (ask 85c) doesn't
           nm("N6", "greater_or_equal", 0.10, 0.12, floor=21000, close=iso(TN + 240)),        # 4 min left: never
           nm("N7", "greater_or_equal", 0.10, 0.12, floor=21000, close=iso(TN + 5 * 3600))]   # 5 h out: never
assert abs(M.ndx_fair(NDXM[0], SPOT, sig, 30) - 0.5) < 1e-12
assert abs(M.ndx_fair(NDXM[1], SPOT, sig, 30) - pa(21100)) < 1e-12
assert abs(M.ndx_fair(NDXM[2], SPOT, sig, 30) - (pa(20950) - pa(21000.00))) < 1e-9
assert abs(M.ndx_fair(NDXM[3], SPOT, sig, 30) - (1 - pa(21050))) < 1e-12
assert M.ndx_fair(dict(NDXM[0], strike_type="custom"), SPOT, sig, 30) is None
f3, f4 = M.ndx_fair(NDXM[2], SPOT, sig, 30), M.ndx_fair(NDXM[3], SPOT, sig, 30)
assert M.ndx_signal(0.19, 0.23, f3) is None and M.ndx_signal(0.70, 0.72, f4) is None, (f3, f4)
# the 5c edge is before the fee (as in finance/scripts/evalrows.py); NDX_EDGE_AFTER_FEE would require it after
assert M.ndx_signal(0.0, 0.44, 0.50) == ("yes", 0.44, 0.5 - 0.44) and M.ndx_signal(0.0, 0.45, 0.50) is None
M.NDX_EDGE_AFTER_FEE = True
assert M.ndx_signal(0.0, 0.44, 0.50) is None and M.ndx_signal(0.0, 0.40, 0.50)[0] == "yes"
M.NDX_EDGE_AFTER_FEE = False
BOOK.update({"KXNASDAQ100U-26DEC17H1300-N1": {"yes_dollars": [["0.3000", "10.00"], ["0.3600", "5.00"]],
                                             "no_dollars": [["0.5000", "900.00"], ["0.6000", "37.00"]]},  # YES ask 40c x 37
             "KXNASDAQ100U-26DEC17H1300-N2": {"yes_dollars": [["0.2500", "500.00"]], "no_dollars": [["0.7200", "50.00"]]},
             "KXNASDAQ100U-26DEC17H1300-N5": {"yes_dollars": [["0.7600", "50.00"]], "no_dollars": [["0.1500", "50.00"]]}})
for m in NDXM:
    MK[m["ticker"]] = dict(m)
N1, N2 = "ndx_hourly|KXNASDAQ100U-26DEC17H1300-N1", "ndx_hourly|KXNASDAQ100U-26DEC17H1300-N2"

# outside US cash hours: nothing at all (no Yahoo, no Kalshi)
CLK[0] = T0
del calls[:]
assert M.ndx_run() == [] and YCALLS == [] and calls == [] and M.NDX_STATE["skip"] == "outside US cash hours"
CLK[0] = S.ts("2026-12-19T17:30:30Z")  # Saturday
assert M.ndx_run() == [] and M.NDX_STATE["skip"] == "outside US cash hours"
# kill switch: nothing
CLK[0] = TN
M.set_kill(True)
assert M.ndx_run() == [] and YCALLS == [] and M.NDX_STATE["skip"] == "kill switch"
M.set_kill(False)
# NDX bar older than 2 minutes: skipped
NB["^NDX"], keep = [(TN - 300, SPOT)], NB["^NDX"]
assert M.ndx_run() == [] and M.NDX_STATE["skip"] == "NDX bar 240 s old", M.NDX_STATE
NB["^NDX"] = keep

# in cash hours with a fresh bar: N1 YES at 40c for the 37 shown, N2 NO at 75c for 100 (500 shown)
del calls[:]
p = M.ndx_run()
nrows = M.load(M.NDX_ORDERS)
assert set(nrows) == {N1, N2}, set(nrows)
a1, a2 = nrows[N1], nrows[N2]
assert (a1["side"], float(a1["price"]), float(a1["qty"]), float(a1["shown"])) == ("yes", 0.4, 37, 37), a1
assert float(a1["fees"]) == 0.63 and float(a1["cost"]) == 15.43 and float(a1["fair"]) == 0.5 and float(a1["edge"]) == 0.1
assert float(a1["ndx"]) == SPOT and int(a1["ndx_age"]) == 30 and float(a1["tau_min"]) == 30 and a1["day"] == "2026-12-17"
assert (a2["side"], float(a2["price"]), float(a2["qty"]), float(a2["shown"])) == ("no", 0.75, 100, 500), a2
assert float(a2["fees"]) == 1.32 and float(a2["cost"]) == 76.32
assert abs(float(a2["edge"]) - round(0.25 - pa(21100), 4)) < 1e-9
assert not any("-N3/" in c or "-N4/" in c or "-N6/" in c or "-N7/" in c for c in calls), calls  # no signal: no book read
assert any(c.endswith("-N5/orderbook") for c in calls)
assert M.NDX_STATE["markets"] == 5 and M.NDX_STATE["signals"] == 3 and M.NDX_STATE["skip"] is None
# a minute later: one order per market, never again
CLK[0] = TN + 60
for k in NB:
    NB[k] = [(t + 60, x) for t, x in NB[k]]
del calls[:]
assert M.ndx_run() == [] and not any(c.endswith("-N1/orderbook") for c in calls)
# after the close: graded from Kalshi's settlement (N1 YES won, N2 YES so our NO lost)
CLK[0] = TN + 3600
MK[NDXM[0]["ticker"]].update(status="finalized", result="yes", volume_fp="1200.00")
MK[NDXM[1]["ticker"]].update(status="finalized", result="yes", volume_fp="300.00")  # thin strike
M.ndx_run()
nrows = M.load(M.NDX_ORDERS)
assert nrows[N1]["result"] == "win" and float(nrows[N1]["profit"]) == 21.57, nrows[N1]
assert nrows[N2]["result"] == "loss" and float(nrows[N2]["profit"]) == -76.32, nrows[N2]
nv = M.view()["ndx_hourly"]
assert nv["all"]["record"] == "1-1" and nv["all"]["settled_contracts"] == 137 and nv["all"]["pl"] == round(21.57 - 76.32, 2)
assert nv["by_side"]["yes"]["record"] == "1-0" and nv["by_side"]["no"]["record"] == "0-1"
assert nv["by_day"]["up"]["entries"] == 2 and nv["by_day"]["down"]["entries"] == 0  # NDX 21000 vs previous close 20800
assert nv["by_side_day"]["yes_up"]["pl"] == 21.57 and nv["net_edge_5c"]["entries"] == 2
assert nv["days"]["2026-12-17"]["prev"] == PREV
assert nv["final_volume_500"]["entries"] == 1 and nv["final_volume_500"]["record"] == "1-0"  # N2 ended under 500
json.dumps(M.view())
print("ok")

# ---- bankroll $1,000: old 100-contract resting orders shrink to 3, partly filled ones keep what filled, others untouched
M.QTY = 3
rs = {"a": dict(id="a", status="resting", qty="100", filled="0"), "b": dict(id="b", status="resting", qty="100", filled="7"),
      "c": dict(id="c", status="filled", qty="100", filled="100"), "d": dict(id="d", status="resting", qty="3", filled="0")}
assert M.rescale(rs, 0) == 2
assert (rs["a"]["qty"], rs["b"]["qty"], rs["c"]["qty"], rs["d"]["qty"]) == (3, 7, "100", "3"), rs
assert M.rescale(rs, 0) == 0
print("rescale ok")

# ---- one-time scale of the old 100-contract record to $1,000 (x 3/100): fills, cost, P/L; resting ends at QTY; once only
M.ORDERS, M.NDX_ORDERS, M.SCALED = (os.path.join(tmp, f) for f in ("so.csv", "sn.csv", "scaled.json"))
M.QTY = 3
old = {"w": dict(id="w", strategy="fav_maker_no", placed_at="2026-12-17T14:09:00Z", status="filled", qty="100", filled="100",
                 cost="96.0", fees="0", opt_filled="100", opt_cost="96.0", payout="100", profit="4.0", opt_profit="4.0", result="win"),
       "p": dict(id="p", strategy="fav_maker_no", placed_at="2026-12-17T15:00:00Z", status="resting", qty="28", filled="27.35",
                 cost="26.0", fees="0", opt_filled="", opt_cost="", payout="", profit="", opt_profit=""),
       "n": dict(id="n", strategy="fav_maker_no", placed_at="2026-12-17T19:10:00Z", status="resting", qty="3", filled="0",
                 cost="0", fees="0", opt_filled="0", opt_cost="0", payout="", profit="", opt_profit="")}
M.save(old)
M.save({"x": dict(id="x", strategy="ndx_hourly", placed_at="2026-12-17T16:00:00Z", qty="100", shown="400", fees="1.68",
                  cost="41.68", payout="0", profit="-41.68", result="loss")}, M.NDX_ORDERS, M.NDX_COLS)
assert M.migrate_scale(0) == (2, 1)
o, nx = M.load(), M.load(M.NDX_ORDERS)
assert (float(o["w"]["qty"]), float(o["w"]["filled"]), float(o["w"]["cost"]), float(o["w"]["profit"])) == (3, 3, 2.88, 0.12), o["w"]
assert (float(o["p"]["qty"]), float(o["p"]["filled"]), o["p"]["profit"]) == (3, 0.8205, ""), o["p"]
assert (o["n"]["qty"], o["n"]["filled"]) == ("3", "0"), o["n"]  # placed after the cutover: untouched
assert (float(nx["x"]["qty"]), float(nx["x"]["cost"]), float(nx["x"]["profit"]), nx["x"]["shown"]) == (3, 1.2504, -1.2504, "400")
assert M.migrate_scale(0) is None and float(M.load()["w"]["qty"]) == 3  # marker: never twice
print("scale ok")

# ---- view()["settled"]: every settled result (maker + Nasdaq), oldest first, summing to the P/L tiles
v = M.view()
assert [x[1] for x in v["settled"]] and abs(sum(x[2] for x in v["settled"]) - (v["risk"]["pl"] + v["ndx_hourly"]["all"]["pl"])) < 0.01, v["settled"]
assert v["settled"] == sorted(v["settled"])
print("settled ok")

# ---- 48-hour close limit: a resting longshot bid whose market closes later is cancelled (fills kept); a near one stays
far = dict(id="fav_maker_no|FAR", strategy="fav_maker_no", ticker="FAR", status="resting", qty="3", filled="1", opt_filled="1",
           last_check=iso(T0), last_vol="5", last_mid="", close_time=iso(T0 + 200 * 86400), note="")
near = dict(far, id="fav_maker_no|NEAR", ticker="NEAR", close_time=iso(T0 + 86400))
rs = {r["id"]: r for r in (far, near)}
mk2 = {t: {"ticker": t, "status": "active", "volume_fp": "5", "yes_bid_dollars": "0.04", "yes_ask_dollars": "0.06"} for t in ("FAR", "NEAR")}
M.manage(rs, mk2, T0 + 3600, False, {"trades": 0, "t0": T0}, T0 + 3600, T0 + 3600)
assert rs["fav_maker_no|FAR"]["status"] == "cancelled" and "48 h" in rs["fav_maker_no|FAR"]["note"] and rs["fav_maker_no|FAR"]["filled"] == "1"
assert rs["fav_maker_no|NEAR"]["status"] == "resting"
print("close cap ok")
