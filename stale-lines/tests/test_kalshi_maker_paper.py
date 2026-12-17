"""Offline test for the Kalshi maker paper tracker (fake Kalshi API, fake clock, temp files). Paper only."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.LOG = os.path.join(tmp, "l.log")
import kalshi_maker_paper as M
M.ORDERS, M.ACTIONS, M.KILL, M.SERIES_FILE = (os.path.join(tmp, f) for f in ("o.csv", "a.jsonl", "KILL", "s.json"))
M.BANKROLL, M.PAGES = 30000.0, 1
os.environ.pop("KALSHI_MAKER_OFF", None)

# the tracker never writes to Kalshi: no POST / DELETE, no request body, no auth headers, no credentials
src = open(M.__file__.replace(".pyc", ".py")).read()
for bad in ("method=", "POST", "DELETE", "data=", "KALSHI-ACCESS", "private_key", "Authorization", "api_key"):
    assert bad not in src, bad

# fees: makers pay only on quadratic_with_maker_fees series, scaled by the series' multiplier
assert M.rate("quadratic", 1) == 0 and M.rate("quadratic_with_maker_fees", 1) == 0.0175
assert M.rate("quadratic_with_maker_fees", 0.5) == 0.00875
assert M.fee(0.91, 100, 0.0175) == 0.15 and M.fee(0.91, 100, 0) == 0 and M.fee(0.5, 0, 0.0175) == 0

T0 = S.ts("2026-12-17T12:00:00Z")
CLK = [T0]
M.clock = lambda: CLK[0]
iso = S.iso


def mk(tk, b, a, vol=5000, status="active", **kw):
    """A market as Kalshi lists it. Fav markets carry no close_time: picking them must not read it."""
    return dict({"ticker": tk, "event_ticker": tk.rsplit("-", 1)[0], "yes_bid_dollars": f"{b:.4f}",
                 "yes_ask_dollars": f"{a:.4f}", "no_bid_dollars": f"{1 - a:.4f}", "no_ask_dollars": f"{1 - b:.4f}",
                 "volume_fp": f"{vol:.2f}", "status": status, "market_type": "binary", "title": tk}, **kw)


def ev(et, cat, ms):
    return {"event_ticker": et, "series_ticker": et.split("-")[0], "category": cat, "title": et, "markets": ms}


SERIES = {"KXPOL": ("one_off", "quadratic", 1, 500000, "Politics"),
          "KXFEE": ("custom", "quadratic_with_maker_fees", 1, 300000, "Companies"),
          "KXWEEKLY": ("weekly", "quadratic", 1, 900000, "Economics"),
          "KXTHIN": ("one_off", "quadratic", 1, 5000, "Politics"),
          "KXNBAX": ("one_off", "quadratic", 1, 900000, "Sports"),
          "KXAAAGASW": ("weekly", "quadratic", 1, 7e7, "Economics")}
A, B = "KXPOL-E1-A", "KXPOL-E1-B"
E1 = ev("KXPOL-E1", "Politics", [
    mk(A, 0.92, 0.93),                      # mid 92.5, spread 1c: fav_maker, YES bid 92c
    mk(B, 0.06, 0.08),                      # mid 7, spread 2c: fav_maker_no, NO bid 92c
    mk("KXPOL-E1-C", 0.90, 0.96),           # spread 6c: no
    mk("KXPOL-E1-D", 0.96, 0.97),           # mid 96.5: no
    mk("KXPOL-E1-E", 0.92, 0.93, vol=500)])  # market volume under 1,000: no
PAGE1 = {"cursor": "p2", "events": [
    E1, ev("KXNBAX-E2", "Sports", [mk("KXNBAX-E2-A", 0.92, 0.93)]),       # Sports: skipped before any lookup
    ev("KXWEEKLY-E3", "Economics", [mk("KXWEEKLY-E3-A", 0.92, 0.93)]),     # recurring series: no
    ev("KXTHIN-E4", "Politics", [mk("KXTHIN-E4-A", 0.92, 0.93)])]}         # series volume under 200k: no
PAGE2 = {"cursor": "", "events": [ev("KXFEE-E5", "Companies", [mk(f"KXFEE-E5-M{i}", 0.91, 0.92) for i in range(1, 5)])]}
CL30, CL60 = iso(T0 + 30 * 3600), iso(T0 + 60 * 3600)
G1, G2 = "KXAAAGASW-26DEC18-3.30", "KXAAAGASW-26DEC18-3.40"
GAS = [ev("KXAAAGASW-26DEC18", "Economics", [
    mk(G1, 0.85, 0.86, close_time=CL30),                       # YES bid 85c, 30 h out: bid YES
    mk(G2, 0.08, 0.10, close_time=CL30),                       # NO bid 90c: bid NO
    mk("KXAAAGASW-26DEC18-3.20", 0.97, 0.98, close_time=CL30),  # 97c: over 95c, no
    mk("KXAAAGASW-26DEC18-3.35", 0.50, 0.52, close_time=CL30)]),
       ev("KXAAAGASW-26DEC25", "Economics", [mk("KXAAAGASW-26DEC25-3.30", 0.85, 0.86, close_time=CL60)])]  # 60 h: no
MK, TR, calls = {}, {}, []
for e in PAGE1["events"] + PAGE2["events"] + GAS:
    for m in e["markets"]:
        MK[m["ticker"]] = dict(m)


def fake_kget(path):
    calls.append(path)
    if path.startswith("/series/"):
        f, ft, mult, vol, cat = SERIES[path.split("/")[2].split("?")[0]]
        return {"series": {"frequency": f, "fee_type": ft, "fee_multiplier": mult, "volume_fp": f"{vol:.2f}", "category": cat}}
    if path.startswith("/events?"):
        if "series_ticker=KXAAAGASW" in path:
            return {"events": GAS, "cursor": ""}
        return json.loads(json.dumps(PAGE2 if "cursor=p2" in path else PAGE1))
    if path.startswith("/markets/trades?"):
        t = path.split("ticker=")[1].split("&")[0]
        return {"trades": TR.get(t, []), "cursor": ""}
    if path.startswith("/markets?"):
        tks = path.split("tickers=")[1].split(",")
        return {"markets": [dict(MK[t]) for t in tks if t in MK]}
    raise AssertionError(path)


def tr(dt, yes, n, taker="no"):
    return {"created_time": iso(T0 + dt), "yes_price_dollars": f"{yes:.4f}", "no_price_dollars": f"{1 - yes:.4f}",
            "count_fp": f"{n:.2f}", "taker_side": taker}


M.kget = fake_kget
assert M.fav_side(E1, E1["markets"][0]) == "fav_maker" and M.fav_side(E1, E1["markets"][1]) == "fav_maker_no"
assert M.fav_side(E1, E1["markets"][2]) is None and M.fav_side(E1, E1["markets"][3]) is None
assert M.fav_side(PAGE1["events"][1], PAGE1["events"][1]["markets"][0]) is None  # Sports
assert M.gas_side(MK[G1], T0) == "yes" and M.gas_side(MK[G2], T0) == "no"
assert M.gas_side(MK[G1], T0 + 7 * 3600) is None  # 23 h before close: too late
assert M.bid(MK[B], "no") == 0.92 and M.quote(MK[A]) == (0.92, 0.93, 0.925, 0.01)

# ---- cycle 1: listing page 1 + the gas ladder
p = M.run()
rows = M.load()
assert set(rows) == {f"fav_maker|{A}", f"fav_maker_no|{B}", f"gas_weekly|{G1}", f"gas_weekly|{G2}"}, set(rows)
a, b = rows[f"fav_maker|{A}"], rows[f"fav_maker_no|{B}"]
assert a["side"] == "yes" and float(a["price"]) == 0.92 and a["status"] == "resting" and a["placed_at"] == iso(T0)
assert b["side"] == "no" and float(b["price"]) == 0.92 and float(b["mid"]) == 0.07
g1, g2 = rows[f"gas_weekly|{G1}"], rows[f"gas_weekly|{G2}"]
assert (g1["side"], float(g1["price"]), g2["side"], float(g2["price"])) == ("yes", 0.85, "no", 0.9)
assert all(r["qty"] == "100" for r in rows.values())
assert not any(c.startswith("/series/KXNBAX") for c in calls), calls  # Sports never looked up
assert M.STATE["cursor"] == "p2" and M.SERIES["KXPOL"]["frequency"] == "one_off"

# ---- cycle 2 (10 min later): fills. A: a print before we placed (ignored), one at our 92c (optimistic only),
# one through it at 91c (conservative), one above (nothing). B's market didn't trade: no trades call at all.
CLK[0] = T0 + 600
MK[A]["volume_fp"], MK[G1]["volume_fp"] = "5200.00", "9000.00"
TR[A] = [tr(-30, 0.90, 50), tr(100, 0.92, 40), tr(200, 0.91, 30), tr(300, 0.93, 100, "yes")]
TR[G1] = [tr(100, 0.84, 500)]
del calls[:]
M.run()
assert not any(c.startswith("/markets/trades") and B in c for c in calls), calls
rows = M.load()
a = rows[f"fav_maker|{A}"]
assert float(a["filled"]) == 30 and float(a["cost"]) == 27.6 and float(a["fees"]) == 0, a
assert float(a["opt_filled"]) == 70 and float(a["opt_cost"]) == 64.4 and a["opt"] == "1" and a["status"] == "resting", a
assert a["last_check"] == iso(T0 + 600)
g1 = rows[f"gas_weekly|{G1}"]
assert g1["status"] == "filled" and float(g1["filled"]) == 100 and float(g1["cost"]) == 85.0, g1  # capped at 100
# listing page 2: one event with 4 qualifying markets gets EVENT_MAX = 3 orders, maker-fee series
fee_rows = [r for r in rows.values() if r["series"] == "KXFEE"]
assert len(fee_rows) == 3 and all(r["fee_type"] == "quadratic_with_maker_fees" for r in fee_rows), fee_rows
assert M.STATE["cursor"] == "" and M.STATE["sweeps"] == 1

# ---- cycle 3: A trades through again, then its mid falls to 87c: cancelled after counting the fill.
# B's YES mid rises to 13c: cancelled (no fills: graded 'unfilled'). M1 fills at 91c with the maker fee.
CLK[0] = T0 + 1200
MK[A].update(yes_bid_dollars="0.8600", yes_ask_dollars="0.8800", volume_fp="5300.00")
TR[A] = [tr(700, 0.87, 20)]
MK[B].update(yes_bid_dollars="0.1200", yes_ask_dollars="0.1400")
M1 = "KXFEE-E5-M1"
MK[M1]["volume_fp"] = "6000.00"
TR[M1] = [tr(800, 0.90, 100)]
M.run()
rows = M.load()
a, b, m1 = rows[f"fav_maker|{A}"], rows[f"fav_maker_no|{B}"], rows[f"fav_maker|{M1}"]
assert a["status"] == "cancelled" and a["note"] == "mid below 88c" and float(a["filled"]) == 50, a
assert float(a["opt_filled"]) == 90 and float(a["cost"]) == 46.0
assert b["status"] == "cancelled" and b["note"] == "mid above 12c" and b["result"] == "unfilled", b
assert m1["status"] == "filled" and float(m1["fees"]) == 0.15 and float(m1["cost"]) == 91.15, m1
assert not a["result"] and a["graded_at"] == iso(T0 + 1200)  # looked: not settled yet

# ---- cycle 4 (3 days on): settlement. A settled YES, G1 YES, M1 NO; G2 closed unfilled: cancelled, 'unfilled'
CLK[0] = T0 + 3 * 86400
MK[A].update(status="finalized", result="yes")
MK[G1].update(status="finalized", result="yes")
MK[G2].update(status="closed")
MK[M1].update(status="finalized", result="no")
GAS[:] = []
M.run()
rows = M.load()
a, g1, g2, m1 = (rows[k] for k in (f"fav_maker|{A}", f"gas_weekly|{G1}", f"gas_weekly|{G2}", f"fav_maker|{M1}"))
assert a["result"] == "win" and float(a["payout"]) == 50 and float(a["profit"]) == 4.0, a
assert abs(float(a["opt_profit"]) - (90 - 82.8)) < 1e-9, a
assert g1["result"] == "win" and float(g1["profit"]) == 15.0, g1
assert m1["result"] == "loss" and float(m1["profit"]) == -91.15, m1
assert g2["status"] == "cancelled" and g2["note"] == "market closed" and g2["result"] == "unfilled", g2
rk = M.risk(rows)
assert rk["pl"] == round(4.0 + 15.0 - 91.15, 2) and rk["bankroll"] == round(30000 + rk["pl"], 2)
# two fav_maker orders still resting on KXFEE-E5 (no fills): their exposure is 100 x 91c + maker fee each
assert abs(rk["open_exposure"] - 2 * 100 * 0.91 * (1 + 0.0175 * 0.09)) < 0.006, rk["open_exposure"]

# ---- kill switch: a new qualifying market is blocked (no order, logged once), resting orders cancelled
E1["markets"].append(mk("KXPOL-E1-F", 0.93, 0.94))
MK["KXPOL-E1-F"] = dict(E1["markets"][-1])
assert M.set_kill(True)
CLK[0] += 600
p = M.run()
rows = M.load()
assert p == [] and "fav_maker|KXPOL-E1-F" not in rows
assert all(r["status"] != "resting" for r in rows.values())
assert {r["note"] for r in rows.values() if r["series"] == "KXFEE" and r["status"] == "cancelled"} == {"kill switch"}
acts = [json.loads(x) for x in open(M.ACTIONS)]
assert [x for x in acts if x["action"] == "block" and x["reason"] == "kill switch" and x["ticker"] == "KXPOL-E1-F"]
assert {x["action"] for x in acts} >= {"place", "fill", "opt_fill", "cancel", "grade", "block"}, {x["action"] for x in acts}
assert not M.set_kill(False)

# ---- caps: per market (all strategies together) and total, on the paper bankroll
c = {"strategy": "fav_maker", "e": E1, "m": MK[A], "side": "yes", "t": T0, "s": M.SERIES["KXPOL"]}
rk = {"killed": False, "bankroll": 30000, "exposure": {A: 250.0}, "market_cap": 300.0, "total_cap": 1000.0, "open_exposure": 300.0}
assert M.place({}, c, rk, T0) is None and M.BLOCKED[f"fav_maker|{A}"] == "per-market cap"
rk["exposure"], rk["open_exposure"] = {}, 950.0
assert M.place({}, c, rk, T0) is None and M.BLOCKED[f"fav_maker|{A}"] == "total cap"
rk["open_exposure"] = 100.0
r = M.place({}, c, rk, T0)
assert r and r["status"] == "resting" and abs(rk["open_exposure"] - (100 + 100 * 0.86)) < 1e-9  # A's bid is now 86c
assert f"fav_maker|{A}" not in M.BLOCKED

# total cap in a full cycle: gas first, then fav_maker, then fav_maker_no (fresh log, bankroll 300, no market cap)
M.ORDERS, M.ACTIONS = os.path.join(tmp, "o2.csv"), os.path.join(tmp, "a2.jsonl")
M.BANKROLL, M.MARKET_CAP, M.STATE["cursor"] = 300.0, 1.0, ""
M.BLOCKED.clear()
CLK[0] = T0
E1["markets"].pop()
MK[A].update(yes_bid_dollars="0.9200", yes_ask_dollars="0.9300", status="active", result="")
MK[B].update(yes_bid_dollars="0.0600", yes_ask_dollars="0.0800")
GAS[:] = [ev("KXAAAGASW-26DEC18", "Economics", [mk(G1, 0.85, 0.86, close_time=CL30), mk(G2, 0.08, 0.10, close_time=CL30)])]
M.run()
assert set(M.load()) == {f"gas_weekly|{G1}", f"gas_weekly|{G2}", f"fav_maker|{A}"}, set(M.load())
assert M.BLOCKED == {f"fav_maker_no|{B}": "total cap"}, M.BLOCKED
M.ORDERS, M.ACTIONS, M.BANKROLL, M.MARKET_CAP = os.path.join(tmp, "o.csv"), os.path.join(tmp, "a.jsonl"), 30000.0, 0.01

# ---- dashboard view: by strategy
v = M.view()
bs = {x["strategy"]: x for x in v["by_strategy"]}
assert v["paper"] and set(bs) == set(M.STRATS)
assert bs["fav_maker"]["filled"] == 2 and bs["fav_maker"]["settled"] == 2 and bs["fav_maker"]["record"] == "1-1"
assert bs["fav_maker"]["pl"] == round(4.0 - 91.15, 2) and bs["fav_maker"]["opt_filled"] == 2
assert bs["fav_maker_no"]["orders"] == 1 and bs["fav_maker_no"]["filled"] == 0 and bs["fav_maker_no"]["fill_rate"] == 0
assert bs["gas_weekly"]["record"] == "1-0" and bs["gas_weekly"]["roi"] == round(100 * 15 / 85, 1)
assert v["all"]["orders"] == sum(x["orders"] for x in v["by_strategy"]) and v["all"]["open_exposure"] == 0
json.dumps(v)
print("ok")
