"""Offline test for the paper temperature market-making test (fake Kalshi, fake weather, fake clock, temp files)."""
import json, math, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.LOG = os.path.join(tmp, "l.log")
import kalshi_temp as T
import kalshi_temp_mm as M
T.CAL_FILE = os.path.join(tmp, "cal.json")
M.FILLS, M.ACTIONS, M.STATE_FILE, M.KILL, M.EXTRA_FILE = (
    os.path.join(tmp, f) for f in ("f.csv", "a.jsonl", "s.json", "KILL", "x.json"))
os.environ.pop("KALSHI_TEMP_MM_OFF", None)

# paper only: no POST / DELETE, no request body, no auth headers, no credentials
src = open(M.__file__.replace(".pyc", ".py")).read()
for bad in ("method=", "POST", "DELETE", "data=", "KALSHI-ACCESS", "private_key", "Authorization", "api_key", "urlopen"):
    assert bad not in src, bad
# the locked rule
assert (M.EDGE, M.FAIR_MIN, M.FAIR_MAX, M.QTY, M.REQUOTE, M.COOLDOWN) == (0.05, 0.20, 0.80, 5, 0.02, 1800)
assert (M.BAR_EDGE, M.BAR_N, M.CHECKPOINT, M.BANKROLL) == (0.03, 300, "2027-01-09", 1000.0)
assert (M.EVENT_CAP, M.TOTAL_CAP, M.STOP_LOSS) == (0.015, 0.25, 0.10)
assert len(M.series_list()) == 2 * len(T.STATIONS) and "KXHIGHCEGLL" in M.series_list() and "KXLOWCRJTT" in M.series_list()
json.dump(["KXHIGHCZZZZ", "KXHIGHCEGLL", 5], open(M.EXTRA_FILE, "w"))
assert M.series_list()[-1] == "KXHIGHCZZZZ" and len(M.series_list()) == 2 * len(T.STATIONS) + 1
os.remove(M.EXTRA_FILE)

# ---- pieces
assert M.cents_down(0.6199) == 0.61 and M.cents_down(0.25) == 0.25 and M.cents_down(0.2999999) == 0.29
assert M.label(None, 5) == "5 or below" and M.label(6, 7) == "6 to 7" and M.label(14, None) == "14 or above"
iso = S.iso
A0 = S.ts("2026-12-18T12:00:00Z")


def tr(t, yes, n, side="no"):
    return {"created_time": iso(A0 + t), "yes_price_dollars": f"{yes:.4f}", "no_price_dollars": f"{1 - yes:.4f}",
            "count_fp": f"{n:.2f}", "taker_side": side}


def q0(side="yes", price=0.40):
    return {"id": "q", "side": side, "price": price, "qty": 5, "filled": 0.0, "strict": 0.0, "last_check": A0}


q = q0()
got = M.fill(q, [tr(10, 0.41, 9), tr(20, 0.40, 2), tr(30, 0.38, 1.5), tr(-5, 0.30, 9), tr(500, 0.30, 9)], A0 + 100)
assert got == 3.5 and q["filled"] == 3.5 and q["strict"] == 1.5 and q["last_check"] == A0 + 100
assert q["first_fill_at"] == iso(A0 + 20) and q["last_fill_at"] == iso(A0 + 30)
got = M.fill(q, [tr(500, 0.30, 9)], A0 + 600)            # the later print: capped at the quote's size
assert got == 1.5 and q["filled"] == 5 and q["strict"] == 5
assert M.fill(q, [tr(550, 0.30, 9)], A0 + 700) == 0
q = q0("no", 0.30)                                        # a NO bid at 30c fills on a NO print at 30c or less = YES at 70c+
assert M.fill(q, [tr(10, 0.69, 4), tr(20, 0.70, 1), tr(30, 0.75, 1)], A0 + 100) == 2 and q["strict"] == 1
q = q0()
assert M.fill(q, [tr(10, 0.39, 0.01)], A0 + 100) == 0.01 and q["filled"] == 0.01   # fractional lots

TK = ["a", "b", "c"]
assert M.worst(TK, [], []) == 0
assert M.worst(TK, [("a", "yes", 5, 2.0)], []) == 2.0                      # YES a at 40c: loses when a isn't the band
assert M.worst(TK, [("a", "no", 5, 3.0)], []) == 3.0                       # NO a at 60c: loses when a is
assert M.worst(TK, [("a", "yes", 5, 2.0), ("a", "no", 5, 2.75)], []) == 0       # both sides of a band: locked, never a loss
assert M.worst(TK, [("a", "yes", 5, 2.0), ("b", "yes", 5, 2.0)], []) == 4.0     # c happens: both lose
assert M.worst(TK, [("a", "yes", 5, 2.0)], [("b", "yes", 5, 0.30), ("b", "no", 5, 0.65)]) == 5.25  # b happens: a lost, and b's NO bid too
assert M.worst(TK, [], [("a", "yes", 5, 0.4), ("a", "no", 5, 0.55)]) == 2.75

# liquidity-reward scoring: levels to the target, discounted by the cents below the reference level
ok, sh = M.lip_side([(0.50, 100), (0.49, 100), (0.40, 1000)], 200, 0.5, (0.50, 100))
assert ok and abs(sh - 100 / 200) < 1e-9                                   # the best level alone reaches the target
ok, sh = M.lip_side([(0.50, 50), (0.49, 100), (0.40, 1000)], 200, 0.5, (0.49, 50))
assert ok and abs(sh - (0.5 * 50) / (50 + 0.5 * 150)) < 1e-9               # reference 50c, we sit a cent below
assert M.lip_side([(0.50, 50)], 200, 0.5, (0.50, 5)) == (False, 0.0)       # the side never reaches the target
ok, sh = M.lip_side([(0.50, 300)], 200, 0.5, None)
assert ok and sh == 0

# ---- a fake Kalshi and fake weather
H = 3600
T1 = S.ts("2026-12-20T00:00:00Z")
T0 = T1 - 86400
CLK = [T0 - 5 * H]
M.clock = lambda: CLK[0]
EV = "KXHIGHCEGLL-26DEC19"
BANDS = [("T6", "less", None, 6), ("B5.95", "between", 6, 6.9), ("B7.95", "between", 7, 8.9), ("B9.95", "between", 9, 10.9),
         ("B11.95", "between", 11, 12.9), ("T12.9", "greater", 12.9, None)]
MK, TRADES, BOOKS, PROGRAMS, CALLS = {}, {}, {}, [], []
for sfx, stt, f, c in BANDS:
    tk = f"{EV}-{sfx}"
    MK[tk] = {"ticker": tk, "event_ticker": EV, "strike_type": stt, "floor_strike": f, "cap_strike": c,
              "close_time": iso(T1 - 60), "status": "active", "yes_bid_dollars": "0.0100", "yes_ask_dollars": "0.9900",
              "volume_fp": "0.00", "result": "", "expiration_value": "",
              "rules_primary": "If the maximum temperature recorded at London (EGLL) for Dec 19, 2026 is ... \u00b0C"}
B11, B13, B9 = f"{EV}-B11.95", f"{EV}-T12.9", f"{EV}-B9.95"


def kget(path):
    CALLS.append(path)
    if path.startswith("/events?"):
        open_ = [m for m in MK.values() if m["status"] == "active"]
        return {"events": [{"event_ticker": EV, "title": "London high Dec 19", "markets": list(MK.values())}] if open_ else []}
    if path.startswith("/markets/trades?"):
        tk = path.split("ticker=")[1].split("&")[0]
        a, b = int(path.split("min_ts=")[1].split("&")[0]), int(path.split("max_ts=")[1].split("&")[0])
        return {"trades": [t for t in TRADES.get(tk, []) if a <= S.ts(t["created_time"]) <= b]}
    if path.startswith("/markets?"):
        return {"markets": [MK[t] for t in path.split("tickers=")[1].split(",") if t in MK]}
    if path.startswith("/series/"):
        return {"series": {"fee_type": "quadratic", "fee_multiplier": 1}}
    if path.startswith("/incentive_programs"):
        return {"incentive_programs": PROGRAMS}
    if path.endswith("/orderbook"):
        return {"orderbook_fp": BOOKS.get(path.split("/")[2], {})}
    raise AssertionError(path)


T.kget = kget
M.series_list = lambda: ["KXHIGHCEGLL"]
ts = [T0 + i * H for i in range(-24, 49)]
curve = [8 + 4 * math.exp(-((t - (T0 + 14 * H)) / (4 * H)) ** 2) for t in ts]
FCS = {"t": ts, "m": {"a": curve, "b": [v + 0.4 for v in curve], "c": [v - 0.4 for v in curve]}}
OBS = {}
T.forecasts = lambda icaos, now, force=False: {"EGLL": dict(FCS, at=now)}
T.observations = lambda icaos, now, force=False: {"EGLL": OBS}
T.BIAS_SEED = {}
T.SIG0, T.SIG_SLOPE, T.SIG_MAX, T.LOW_MULT = 0.45, 0.02, 0.8, 1.15
T.MISMATCH = {"high": {-1: 0.03, 0: 0.9, 1: 0.07}, "low": {-1: 0.07, 0: 0.9, 1: 0.03}}


def quotes():
    return M.load_state()["quotes"]


def fair_now():
    e = M.load_state()["events"][EV]
    ev = {"station": "EGLL", "kind": "high", "unit": "C", "t0": e["t0"], "t1": e["t1"], "bands": [tuple(b) for b in e["bands"]]}
    return T.fair(ev, dict(FCS, at=CLK[0]), OBS, CLK[0], T.learned(T.load_cal()))["probs"]


# cycle 1: the event is found, priced, and the two bands at 20-80c get a YES and a NO bid, 5c inside fair
st = M.run()
assert st["events"] == 1 and st["error"] is None, st
Q = quotes()
P = fair_now()
inwin = sorted(tk for tk, p in P.items() if 0.2 <= p <= 0.8)
assert inwin == [B11, B13], P
assert set(Q) == {f"{tk}|{s}" for tk in inwin for s in ("yes", "no")}
for tk in inwin:
    assert Q[f"{tk}|yes"]["price"] == M.cents_down(P[tk] - 0.05) and Q[f"{tk}|no"]["price"] == M.cents_down(1 - P[tk] - 0.05)
    assert Q[f"{tk}|yes"]["qty"] == 5 and Q[f"{tk}|yes"]["fair"] == round(P[tk], 4)
assert M.load() == {} and M.load_state()["counts"]["placed"] == 4
E0 = M.load_state()["events"][EV]
assert E0["station"] == "EGLL" and E0["kind"] == "high" and E0["close"] == T1 - 60 and E0["mu0"] is None
v = M.view()
json.dumps(v, allow_nan=False)
assert v["status"] == "running" and v["verdict"]["state"] == "running" and v["resting"] == 4 and v["rewards"]["earned"] == 0
b11 = next(b for b in v["events"][0]["bands"] if b["ticker"] == B11)
assert b11["band"] == "11 to 12" and b11["our_yes"] == Q[B11 + "|yes"]["price"] and b11["yes_ask"] == 0.99

# cycle 2: nothing traded, fair unchanged: the quotes stay put (same ids), no trade pulls
ids = {k: q["id"] for k, q in Q.items()}
CLK[0] += 300
n0 = len([c for c in CALLS if "trades" in c])
M.run()
assert {k: q["id"] for k, q in quotes().items()} == ids and len([c for c in CALLS if "trades" in c]) == n0

# post only: an ask at or below our YES bid keeps that bid off the book; the other side still rests
MK[B11]["yes_ask_dollars"] = f"{Q[B11 + '|yes']['price']:.4f}"
CLK[0] += 300
M.run()
assert B11 + "|yes" not in quotes() and B11 + "|no" in quotes() and M.load_state()["counts"]["would_cross"] == 1
MK[B11]["yes_ask_dollars"] = "0.9900"
CLK[0] += 300
M.run()
assert B11 + "|yes" in quotes()

# a print through our NO bid on the 13+ band (a YES print high enough), and one at exactly our YES bid on 11-12
Q = quotes()
pn, py = Q[B13 + "|no"]["price"], Q[B11 + "|yes"]["price"]
TRADES[B13] = [tr(0, 1 - pn + 0.02, 3)]
TRADES[B13][0]["created_time"] = iso(CLK[0] + 60)
TRADES[B11] = [dict(tr(0, py, 7), created_time=iso(CLK[0] + 90))]
MK[B13]["volume_fp"], MK[B11]["volume_fp"] = "3.00", "7.00"
CLK[0] += 300
st = M.run()
rows = M.load()
assert len(rows) == 2
rn = next(r for r in rows.values() if r["side"] == "no")
ry = next(r for r in rows.values() if r["side"] == "yes")
assert rn["ticker"] == B13 and float(rn["filled"]) == 3 and float(rn["strict_filled"]) == 3 and rn["status"] == "partial"
assert abs(float(rn["cost"]) - 3 * pn) < 1e-9 and float(rn["fees"]) == 0 and rn["band"] == "13 or above"
assert ry["ticker"] == B11 and float(ry["filled"]) == 5 and float(ry["strict_filled"]) == 0 and ry["status"] == "filled"
assert rn["station"] == "EGLL" and rn["kind"] == "high" and float(rn["fair"]) == Q[B13 + "|no"]["fair"]
# stand down: every quote of the event is pulled, none placed for 30 min
assert quotes() == {} and M.load_state()["events"][EV]["cool"] == CLK[0] + 1800
acts = [json.loads(x) for x in open(M.ACTIONS)]
assert [a["action"] for a in acts] == ["fill", "fill", "stand_down"]
CLK[0] += 1500
M.run()
assert quotes() == {}
CLK[0] += 301
M.run()
Q = quotes()
assert Q and all(q["filled"] == 0 for q in Q.values())
# the old trades don't fill the new quotes (they printed before these were placed)
CLK[0] += 300
MK[B13]["volume_fp"] = "3.01"
M.run()
assert len(M.load()) == 2 and quotes()

# risk: with the event cap at $1 nothing that adds to the worst case fits; what offsets it still does
cap = M.EVENT_CAP
M.EVENT_CAP = 0.001
CLK[0] += 300
M.run()
tks = [b[0] for b in M.load_state()["events"][EV]["bands"]]
pos = M.positions(M.load(), EV)
assert M.worst(tks, pos, []) > 1.0 and M.load_state()["counts"]["risk_blocks"] >= 1
for k, q in quotes().items():
    assert M.worst(tks, pos, [(q["ticker"], q["side"], q["qty"], q["price"])]) <= M.worst(tks, pos, []) + 1e-9
M.EVENT_CAP = cap
tot = M.TOTAL_CAP
M.TOTAL_CAP = 0.0001
CLK[0] += 300
M.run()
assert all(M.worst(tks, pos, [(q["ticker"], q["side"], q["qty"], q["price"])]) <= M.worst(tks, pos, []) + 1e-9
           for q in quotes().values())
M.TOTAL_CAP = tot

# the kill switch: no quotes; and no price (no readings once the day is under way): no quotes either
CLK[0] += 300
M.run()
assert quotes()
open(M.KILL, "w").write("x")
CLK[0] += 300
M.run()
assert quotes() == {} and M.view()["status"] == "kill switch on"
os.remove(M.KILL)
CLK[0] = T0 + 600                       # the day starts: the model's mean is kept for the bias learning
OBS.update({T0 + 300: 9})
M.run()
assert quotes() and M.load_state()["events"][EV]["mu0"] is not None
CLK[0] = T0 + 5 * H
M.run()
assert quotes() == {} and M.STATE["skips"] == {"airport reading too old": 1}
assert M.view()["events"][0]["skip"] == "airport reading too old"

# the day ends with a high of 12: the event closes, settles, and the fills are graded from Kalshi's result
OBS.update({T0 + i * 1800 + 1200: round(T.interp(ts, curve, T0 + i * 1800 + 1200)) for i in range(48)})
CLK[0] = T1 + 30
M.run()
e = M.load_state()["events"][EV]
assert e["closed"] and e.get("metar") is None and quotes() == {} and M.load()[rn["id"]]["result"] == ""
T.OBS["by"]["EGLL"] = OBS               # the readings' own extreme is taken once the day's last reports are in
for tk, m in MK.items():
    m.update(status="finalized", result="yes" if tk == B11 else "no", expiration_value="12.00")
CLK[0] += M.GRADE_EVERY + 1
M.run()
rows = M.load()
rn, ry = rows[rn["id"]], rows[ry["id"]]
assert rn["result"] == "win" and abs(float(rn["profit"]) - 3 * (1 - pn)) < 1e-6 and float(rn["official"]) == 12
assert ry["result"] == "win" and abs(float(ry["profit"]) - 5 * (1 - py)) < 1e-6 and float(ry["strict_profit"]) == 0
cal = T.load_cal()
assert cal["days"][EV]["official"] == 12 and cal["days"][EV]["metar"] == 12 and cal["days"][EV]["station"] == "EGLL"
assert cal["days"][EV]["mu0"] == e["mu0"] and M.load_state()["events"][EV]["done"] and M.load_state()["events"][EV]["metar"] == 12
assert T.learned(cal)["n"]["mismatch"]["high"] == 1 and "EGLL|high" in T.learned(cal)["bias"]
v = M.view()
json.dumps(v, allow_nan=False)
assert v["all"]["fills"] == 2 and v["all"]["contracts"] == 8 and v["all"]["wins"] == 2 and v["all"]["strict_contracts"] == 3
assert abs(v["all"]["per_contract"] - (3 * (1 - pn) + 5 * (1 - py)) / 8) < 1e-4
assert v["verdict"]["state"] == "running" and v["verdict"]["fills"] == 2 and v["verdict"]["need_fills"] == 300
assert v["by_side"][0]["side"] == "no" and v["by_day"][0]["fills"] == 2 and v["events"] == []
assert v["learning"]["settled_days"] == 1 and v["risk"]["bankroll"] == round(1000 + float(rn["profit"]) + float(ry["profit"]), 2)
CLK[0] += M.DROP_AFTER + 1
M.run()
assert EV not in M.load_state()["events"]

# ---- the verdict
def row(i, profit, filled=5.0, when="2026-12-25T00:00:00Z", result="win", event=None):
    return {"id": str(i), "placed_at": when, "first_fill_at": when, "event": event or f"E{i % 40}", "filled": filled,
            "cost": 2.0, "profit": profit, "strict_filled": 0, "strict_profit": 0, "fair": 0.45, "price": 0.40,
            "result": result, "side": "yes", "kind": "high", "station": "EGLL"}


after = S.ts(M.CHECK_AT) + 1
good = [row(i, 0.2) for i in range(300)]                                  # +4c a contract over 300 fills
assert M.verdict(good, after)["state"] == "PASS" and M.verdict(good, after - 10)["state"] == "running"
assert M.verdict(good[:299], after)["state"] == "FAIL"                    # too few fills
assert M.verdict([row(i, 0.1) for i in range(400)], after)["state"] == "FAIL"   # +2c: under the bar
tiny = good[:299] + [row(999, 0.2, filled=0.5)]
assert M.verdict(tiny, after)["state"] == "FAIL"                          # a half-contract fill doesn't count as a fill
late = good[:299] + [row(999, 0.2, when="2027-01-10T00:00:00Z")]
assert M.verdict(late, after)["state"] == "FAIL"                          # fills after the checkpoint don't count
pending = good + [row(1000, "", result="")]
assert M.verdict(pending, after)["state"] == "waiting for the last days to settle"
lost = [row(i, -1.0, result="loss") for i in range(100)]                  # -$100: the stop
assert M.stopped({r["id"]: r for r in lost}) and M.verdict(lost, after - 10)["state"].startswith("FAIL (stopped")
s = M.summarise(good)
assert s["fills"] == 300 and s["per_contract"] == 0.04 and s["ci95"] == 0 and s["model_edge"] == 0.05

# ---- rewards: a live program on a market where we rest both sides
for f in (M.FILLS, M.ACTIONS, M.STATE_FILE):
    os.remove(f)
for tk, m in MK.items():
    m.update(status="active", result="", expiration_value="", volume_fp="0.00")
OBS.clear()
CLK[0] = T0 - 5 * H
PROGRAMS.append({"market_ticker": B11, "incentive_type": "liquidity", "start_date": iso(CLK[0] - 86400),
                 "end_date": iso(CLK[0] + 86400), "period_reward": 1728000000, "target_size_fp": "20.00",
                 "discount_factor_bps": 5000})   # $172,800 over 2 days = $1 a second
M.run()
Q = quotes()
assert M.load_state()["lip"][B11]["pool"] == 172800 and M.load_state()["rewards"]["snaps"] == 1
assert M.load_state()["rewards"]["valid"] == 0                              # empty book: the target isn't reached
BOOKS[B11] = {"yes_dollars": [[f"{Q[B11 + '|yes']['price']:.4f}", "15.00"]], "no_dollars": [[f"{Q[B11 + '|no']['price']:.4f}", "45.00"]]}
CLK[0] += 300
M.run()
rw = M.load_state()["rewards"]
assert rw["valid"] == 1 and abs(rw["earned"] - 300 * 0.5 * (5 / 20 + 5 / 50)) < 1e-6, rw
assert M.view()["rewards"]["programs"] == 1
print("kalshi_temp_mm ok")
