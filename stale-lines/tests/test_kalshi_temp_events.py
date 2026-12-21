"""Offline test for kalshi_temp's event book: the temperature events the new-series taker rule trades on, priced each
cycle, and the settled days the model learns from (fake Kalshi, fake weather, fake clock, temp files)."""
import json, math, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.LOG = os.path.join(tmp, "l.log")
import kalshi_temp as T
T.CAL_FILE, T.EVENTS_FILE, T.OLD_STATE, T.EXTRA_FILE = (os.path.join(tmp, f) for f in ("cal.json", "e.json", "old.json", "x.json"))

# paper only: no POST / DELETE, no request body, no auth headers, no credentials
src = open(T.__file__.replace(".pyc", ".py")).read()
for bad in ("method=", "POST", "DELETE", "data=", "KALSHI-ACCESS", "private_key", "Authorization", "api_key"):
    assert bad not in src, bad
assert "kalshi_temp_mm" not in sys.modules and "kalshi_maker_paper" not in sys.modules

# ---- pieces
assert len(T.series_list()) == 2 * len(T.STATIONS) and "KXHIGHCEGLL" in T.series_list() and "KXLOWCRJTT" in T.series_list()
json.dump(["KXHIGHCZZZZ", "KXHIGHCEGLL", 5], open(T.EXTRA_FILE, "w"))
assert T.series_list()[-1] == "KXHIGHCZZZZ" and len(T.series_list()) == 2 * len(T.STATIONS) + 1
os.remove(T.EXTRA_FILE)
assert T.label(None, 5) == "5 or below" and T.label(6, 7) == "6 to 7" and T.label(14, None) == "14 or above"
assert T.fee(0.33, 5) == 0.08 and T.fee(0.5, 0) == 0 and T.fee(0.5, 3, 0.0) == 0
assert T.quote({"yes_bid_dollars": "0.2000", "yes_ask_dollars": ""}) == (0.2, 1.0)
assert T.settle_value({"result": "yes"}, "yes") == (1.0, "win") and T.settle_value({"result": "yes"}, "no") == (0.0, "loss")
assert T.settle_value({"result": "", "status": "active"}, "yes") is None
assert T.settle_value({"result": "void", "status": "finalized", "settlement_value_dollars": "0.3"}, "no") == (0.7, "void")

# the book the market-making test kept is read over once, then the event book's own file is used
json.dump({"events": {"OLD-EV": {"closed": True, "done": True, "close": 0}}, "discovered": 5, "quotes": {"x": 1}},
          open(T.OLD_STATE, "w"))
assert T.load_events() == {"events": {"OLD-EV": {"closed": True, "done": True, "close": 0}}, "discovered": 5}
T.save_events({"events": {}, "discovered": 7})
assert T.load_events() == {"events": {}, "discovered": 7}
os.remove(T.OLD_STATE); os.remove(T.EVENTS_FILE)

# ---- a fake Kalshi and fake weather
iso = S.iso
H = 3600
T1 = S.ts("2026-12-20T00:00:00Z")
T0 = T1 - 86400
EV = "KXHIGHCEGLL-26DEC19"
BANDS = [("T6", "less", None, 6), ("B5.95", "between", 6, 6.9), ("B7.95", "between", 7, 8.9), ("B9.95", "between", 9, 10.9),
         ("B11.95", "between", 11, 12.9), ("T12.9", "greater", 12.9, None)]
MK, CALLS = {}, []
for sfx, stt, f, c in BANDS:
    tk = f"{EV}-{sfx}"
    MK[tk] = {"ticker": tk, "event_ticker": EV, "strike_type": stt, "floor_strike": f, "cap_strike": c,
              "close_time": iso(T1 - 60), "status": "active", "yes_bid_dollars": "0.0100", "yes_ask_dollars": "0.9900",
              "volume_fp": "0.00", "result": "", "expiration_value": "",
              "rules_primary": "If the maximum temperature recorded at London (EGLL) for Dec 19, 2026 is ... \u00b0C"}
B11 = f"{EV}-B11.95"


def kget(path):
    CALLS.append(path)
    if path.startswith("/events?"):
        if "KXHIGHCEGLL" not in path:
            return {"events": []}
        open_ = [m for m in MK.values() if m["status"] == "active"]
        return {"events": [{"event_ticker": EV, "title": "London high Dec 19", "markets": list(MK.values())}] if open_ else []}
    if path.startswith("/markets?"):
        return {"markets": [MK[t] for t in path.split("tickers=")[1].split(",") if t in MK]}
    raise AssertionError(path)


T.kget = kget
T.series_list = lambda: ["KXHIGHCEGLL", "KXLOWCRJTT"]
ts = [T0 + i * H for i in range(-24, 49)]
curve = [8 + 4 * math.exp(-((t - (T0 + 14 * H)) / (4 * H)) ** 2) for t in ts]
FCS = {"t": ts, "m": {"a": curve, "b": [v + 0.4 for v in curve], "c": [v - 0.4 for v in curve]}}
OBS = {}
T.forecasts = lambda icaos, now, force=False: {"EGLL": dict(FCS, at=now)}
T.observations = lambda icaos, now, force=False: {"EGLL": OBS}
T.BIAS_SEED = {}
T.SIG0, T.SIG_SLOPE, T.SIG_MAX, T.LOW_MULT = 0.45, 0.02, 0.8, 1.15
T.MISMATCH = {"high": {-1: 0.03, 0: 0.9, 1: 0.07}, "low": {-1: 0.07, 0: 0.9, 1: 0.03}}


def event():
    return T.load_events()["events"][EV]


def fair_now(now):
    e = event()
    ev = {"station": "EGLL", "kind": "high", "unit": "C", "t0": e["t0"], "t1": e["t1"], "bands": [tuple(b) for b in e["bands"]]}
    return T.fair(ev, dict(FCS, at=now), OBS, now, T.learned(T.load_cal()))["probs"]


# cycle 1: the event is found and every band priced, with the listing's bid and ask beside it for the taker rule
now = T0 - 5 * H
st = T.price_events(now)
assert st["events"] == 1 and st["priced"] == 1 and st["error"] is None and st["skips"] == {}, st
e = event()
assert e["station"] == "EGLL" and e["kind"] == "high" and e["close"] == T1 - 60 and e["mu0"] is None and not e["closed"]
assert e["fair"]["at"] == now and e["fair"]["probs"] == {k: round(v, 4) for k, v in fair_now(now).items()}
assert abs(sum(e["fair"]["probs"].values()) - 1) < 1e-3 and e["fair"]["quotes"][B11] == [0.01, 0.99]
assert T.load_events()["discovered"] == now
# the next cycle re-prices without looking for new events (every 30 min) and moves the price with the clock
n0 = len([c for c in CALLS if c.startswith("/events?")])
now += 600
MK[B11]["yes_bid_dollars"] = "0.2500"
T.price_events(now)
assert len([c for c in CALLS if c.startswith("/events?")]) == n0 and event()["fair"]["at"] == now
assert event()["fair"]["quotes"][B11] == [0.25, 0.99]
now += T.DISCOVER_EVERY
T.price_events(now)
assert len([c for c in CALLS if c.startswith("/events?")]) == n0 + 2       # both series looked at again

# the day starts: the model's mean is kept for the bias learning; no readings for hours: no price, and said why
now = T0 + 600
OBS.update({T0 + 300: 9})
T.price_events(now)
assert event()["mu0"] is not None and T.BOOK["priced"] == 1
mu0 = event()["mu0"]
now = T0 + 5 * H
st = T.price_events(now)
assert st["priced"] == 0 and st["skips"] == {"airport reading too old": 1} and event()["fair"]["skip"] == "airport reading too old"
assert event()["mu0"] == mu0

# the day ends with a high of 12: the event closes, settles, and the day goes into the learning file
OBS.update({T0 + i * 1800 + 1200: round(T.interp(ts, curve, T0 + i * 1800 + 1200)) for i in range(48)})
now = T1 + 30
st = T.price_events(now)
assert event()["closed"] and event().get("metar") is None and st["events"] == 0 and not event().get("done")
T.OBS["by"]["EGLL"] = OBS               # the readings' own extreme is taken once the day's last reports are in
now += T.GRADE_EVERY + 1
T.price_events(now)
assert not event().get("done") and event()["metar"] == 12            # closed, not settled yet: nothing learned
for tk, m in MK.items():
    m.update(status="finalized", result="yes" if tk == B11 else "no", expiration_value="12.00")
now += 600
T.price_events(now)
assert not event().get("done")                                        # looked at once an hour at most
now += T.GRADE_EVERY
st = T.price_events(now)
cal = T.load_cal()
assert cal["days"][EV] == {"station": "EGLL", "kind": "high", "official": 12, "metar": 12, "mu0": mu0, "t1": T1}
assert event()["done"] and event()["official"] == 12 and st["learned"] == 1
assert T.learned(cal)["n"]["mismatch"]["high"] == 1 and "EGLL|high" in T.learned(cal)["bias"]
v = T.book_view()
json.dumps(v, allow_nan=False)
assert v["settled_days"] == 1 and "EGLL|high" in v["bias"] and v["state"]["last_run"] == iso(now)
now += T.DROP_AFTER + 1
T.price_events(now)
assert EV not in T.load_events()["events"]
print("kalshi_temp events ok")
