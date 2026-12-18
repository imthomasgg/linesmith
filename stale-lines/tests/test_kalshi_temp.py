"""Offline test for the temperature fair-value model (fake feeds, temp files). Paper only, read-only."""
import json, math, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.LOG = os.path.join(tmp, "l.log")
import kalshi_temp as T
T.CAL_FILE = os.path.join(tmp, "cal.json")

# read-only: no POST / DELETE, no request body, no auth headers, no credentials; nothing names the project outside
src = open(T.__file__.replace(".pyc", ".py")).read()
for bad in ("method=", "POST", "DELETE", "data=", "KALSHI-ACCESS", "private_key", "Authorization", "api_key"):
    assert bad not in src, bad
assert "linesmith" not in T.UA.lower() and "@" not in T.UA
assert T.KB == "https://api.elections.kalshi.com/trade-api/v2"

H = 3600
T1 = S.ts("2026-12-20T00:00:00Z")  # London: the local day ends at midnight UTC
T0 = T1 - 86400
CL = S.iso(T1 - 60)


def mkt(tk, st, f=None, c=None, kind="maximum", **kw):
    return dict({"ticker": tk, "strike_type": st, "floor_strike": f, "cap_strike": c, "close_time": CL,
                 "rules_primary": f"If the {kind} temperature recorded at London (EGLL) for Dec 19, 2026 is ... "
                                  f"\u00b0C according to The Weather Company, then the market resolves to Yes."}, **kw)


def ladder(kind="maximum"):
    return [mkt("E-B9.95", "between", 9, 10.9, kind), mkt("E-T6", "less", None, 6, kind), mkt("E-B7.95", "between", 7, 8.9, kind),
            mkt("E-B5.95", "between", 6, 6.9, kind), mkt("E-B11.95", "between", 11, 12.9, kind), mkt("E-T12.9", "greater", 12.9, None, kind)]


# bands are sets of whole degrees
assert T.band(mkt("a", "less", None, 6)) == (None, 5)
assert T.band(mkt("a", "between", 6, 7.9)) == (6, 7)
assert T.band(mkt("a", "greater", 13.9)) == (14, None)
assert T.band(mkt("a", "greater_or_equal", 14)) == (14, None) and T.band(mkt("a", "less_or_equal", None, 5)) == (None, 5)
assert T.band(mkt("a", "between", -3, -1.1)) == (-3, -2)
assert T.band(mkt("a", "structured")) is None and T.band(mkt("a", "between", 6, None)) is None

ev = T.parse_event(ladder())
assert ev["station"] == "EGLL" and ev["kind"] == "high" and ev["unit"] == "C" and ev["t1"] == T1 and ev["t0"] == T0
assert ev["bands"] == [("E-T6", None, 5), ("E-B5.95", 6, 6), ("E-B7.95", 7, 8), ("E-B9.95", 9, 10), ("E-B11.95", 11, 12),
                       ("E-T12.9", 13, None)]
assert T.parse_event(ladder("minimum"))["kind"] == "low"
assert T.parse_event(ladder()[:-1]) is None           # no open top band
assert T.parse_event(ladder()[1:]) is None            # a hole in the ladder
assert T.parse_event([dict(m, rules_primary="something else") for m in ladder()]) is None
assert T.parse_event([]) is None and T.parse_event(None) is None
two = ladder(); two[0] = dict(two[0], close_time=S.iso(T1))
assert T.parse_event(two) is None                     # the markets of one event close together

# interpolation and what is still to come
ts = [T0 + i * H for i in range(-24, 49)]
assert T.interp(ts, [float(i) for i in range(len(ts))], ts[3] + 1800) == 3.5
assert T.interp(ts, [1.0] * len(ts), ts[0] - 1) is None and T.interp(ts, [None] * len(ts), ts[3] + 5) is None
curve = [8 + 4 * math.exp(-((t - (T0 + 14 * H)) / (4 * H)) ** 2) for t in ts]  # peaks at 12.0 at 14:00
x = T.to_come(ts, curve, "high", T0 - 5 * H, T0, T1, 0.0)
assert abs(x[0] - 12.0) < 1e-6 and x[1] == T0 + 14 * H
x = T.to_come(ts, curve, "high", T0 + 20 * H, T0, T1, 0.0)        # after the peak: only what is left
assert x[1] == T0 + 20 * H and x[0] < 9.5
x = T.to_come(ts, curve, "high", T0 + 13 * H, T0, T1, 1.0)        # a +1 gap to the readings, faded over the hour
assert 12.8 < x[0] < 13.0
assert T.to_come(ts, curve, "low", T0, T0, T1, 0.0)[0] < 8.01
assert T.to_come(ts[:10], curve[:10], "high", T0, T0, T1, 0.0) is None

fc = {"t": ts, "m": {"a": curve, "b": [v + 0.4 for v in curve], "c": [v - 0.4 for v in curve]}, "at": T0 - 5 * H}
T.BIAS_SEED = {}
T.SIG0, T.SIG_SLOPE, T.SIG_MAX, T.LOW_MULT = 0.45, 0.02, 0.8, 1.15   # the test's own constants
T.MISMATCH = {"high": {-1: 0.03, 0: 0.9, 1: 0.07}, "low": {-1: 0.07, 0: 0.9, 1: 0.03}}
lrn = T.learned(None)
assert lrn["bias"] == {} and abs(sum(lrn["w"]["high"].values()) - 1) < 1e-9 and lrn["w"]["high"][0] >= 0.8

# before the day: the forecast alone
f = T.fair(ev, fc, {}, T0 - 5 * H, lrn)
p = f["probs"]
assert abs(sum(p.values()) - 1) < 1e-9 and max(p, key=p.get) == "E-B11.95" and f["mu"] == 12.0 and f["obs"] is None
assert 0.8 < f["sigma"] < 0.9 and f["lead_h"] == 19.0 and p["E-T6"] < 1e-6 and f["mu0"] == 12.0
# a station bias moves the mean
T.BIAS_SEED = {"EGLL|high": 1.0}
f2 = T.fair(ev, fc, {}, T0 - 5 * H, lrn)
assert f2["mu"] == 13.0 and f2["probs"]["E-T12.9"] > p["E-T12.9"] + 0.2 and f2["mu0"] == 13.0
T.BIAS_SEED = {}
f3 = T.fair(ev, fc, {}, T0 - 5 * H, {"bias": {"EGLL|high": -1.0}, "w": lrn["w"]})   # the learned bias too
assert f3["mu"] == 11.0 and f3["mu0"] == 12.0

# a stale forecast, no readings once the day is under way, old readings, a hole in them: no price
assert T.fair(ev, dict(fc, at=T0 - 5 * H - T.FC_MAX_AGE - 1), {}, T0 - 5 * H, lrn) == {"skip": "no fresh forecast"}
assert T.fair(ev, None, {}, T0 - 5 * H, lrn) == {"skip": "no fresh forecast"}
now = T0 + 15 * H
fresh = dict(fc, at=now)
assert T.fair(ev, fresh, {}, now, lrn) == {"skip": "no airport reading today"}
obs = {T0 + i * 1800 + 1200: round(T.interp(ts, curve, T0 + i * 1800 + 1200)) for i in range(0, 30)}
assert T.fair(ev, fresh, {t: v for t, v in obs.items() if t < now - 2 * H}, now, lrn) == {"skip": "airport reading too old"}
assert T.fair(ev, fresh, {t: v for t, v in obs.items() if not (T0 + 5 * H < t < T0 + 9 * H)}, now, lrn) \
    == {"skip": "hole in the airport readings"}
assert T.fair(dict(ev, unit="F"), fresh, obs, now, lrn) == {"skip": "not a Celsius market"}

# mid-afternoon, 12 already seen: the day's high can't end below it (bar the official one-degree mismatch)
f = T.fair(ev, fresh, obs, now, lrn)
p = f["probs"]
assert f["obs"] == 12 and abs(sum(p.values()) - 1) < 1e-9 and p["E-B11.95"] > 0.85
assert p["E-B9.95"] < 1e-9 and p["E-T6"] == 0 and 0 < p["E-T12.9"] < 0.15
# a low: once 8 is seen it can't end above it
evl = T.parse_event(ladder("minimum"))
fl = T.fair(evl, fresh, obs, now, lrn)
assert fl["obs"] == 8 and fl["probs"]["E-B11.95"] < 1e-9 and fl["probs"]["E-B9.95"] <= 0.03 + 1e-9 and fl["probs"]["E-B7.95"] > 0.9

# the day is over: the readings decide, spread by the official-vs-readings weights
done = {T0 + i * 1800 + 1200: round(T.interp(ts, curve, T0 + i * 1800 + 1200)) for i in range(0, 48)}
done[T0 + 14 * H + 1200] = 13   # one reading of 13: the METAR high
f = T.fair(ev, None, done, T1 + 600, lrn)
w = lrn["w"]["high"]
assert f["mu"] is None and f["obs"] == 13 and abs(f["probs"]["E-T12.9"] - (w[0] + w[1])) < 1e-9
assert abs(f["probs"]["E-B11.95"] - w[-1]) < 1e-9
assert T.fair(ev, None, {}, T1 + 600, lrn) == {"skip": "no airport reading today"}
assert T.metar_extreme(done, T0, T1, "high") == 13 and T.metar_extreme(done, T0, T1, "low") == 8
assert T.metar_extreme({t: v for t, v in done.items() if t < T0 + 12 * H}, T0, T1, "high") is None
assert T.metar_extreme({}, T0, T1, "high") is None

# learning from settled days: the bias shrinks towards 0 and is capped; the mismatch weights follow the counts
cal = {"days": {f"d{i}": {"station": "EGLL", "kind": "high", "official": 11, "metar": 11, "mu0": 10.0} for i in range(4)}}
cal["days"]["x"] = {"station": "RJTT", "kind": "low", "official": 3, "metar": 4, "mu0": None}
cal["days"]["y"] = {"station": "RJTT", "kind": "low", "official": None, "metar": 4, "mu0": 2.0}
L = T.learned(cal)
assert L["bias"] == {"EGLL|high": round(4 / (4 + T.BIAS_N), 3)} and L["n"]["mismatch"] == {"high": 4, "low": 1}
assert abs(L["w"]["high"][0] - (T.MISMATCH["high"][0] * T.W_N + 4) / (T.W_N + 4)) < 1e-9
assert L["w"]["low"][-1] > T.MISMATCH["low"][-1] and abs(sum(L["w"]["low"].values()) - 1) < 1e-9
big = {"days": {f"d{i}": {"station": "EGLL", "kind": "high", "official": 20, "metar": 20, "mu0": 10.0} for i in range(30)}}
assert T.learned(big)["bias"]["EGLL|high"] == T.BIAS_CAP
T.save_cal(cal)
assert T.load_cal() == cal

# the feeds: one forecast call for every station, cached; METARs filed by station; a failed read keeps the old data
CALLS = []


def fake_fetch(url, lane):
    CALLS.append((lane, url))
    if lane == "om":
        n = url.split("latitude=")[1].split("&")[0].count(",") + 1
        one = {"hourly": {"time": ts, "temperature_2m_best_match": curve, "temperature_2m_icon_seamless": curve,
                          "temperature_2m_gfs_seamless": [None] * len(ts)}}
        return [one] * n if n > 1 else one
    if lane == "aw":
        ids = url.split("ids=")[1].split("&")[0].split(",")
        return [{"icaoId": i, "obsTime": T0 + 1200, "temp": 7, "lat": 1.0, "lon": 2.0} for i in ids] + [{"icaoId": "BAD"}]
    return None


T.fetch = fake_fetch
by = T.forecasts(["EGLL", "RJTT", "ZZZZ"], T0)
assert set(by) == {"EGLL", "RJTT"} and set(by["EGLL"]["m"]) == {"best_match", "icon_seamless"} and by["EGLL"]["at"] == T0
assert len(CALLS) == 1 and "models=" in CALLS[0][1] and "timeformat=unixtime" in CALLS[0][1]
T.forecasts(["EGLL", "RJTT"], T0 + 60)
assert len(CALLS) == 1                                   # cached for FC_EVERY
T.forecasts(["EGLL"], T0 + T.FC_EVERY + 1)
assert len(CALLS) == 2 and T.FC["by"]["EGLL"]["at"] == T0 + T.FC_EVERY + 1   # one station: a dict, not a list
T.fetch = lambda url, lane: None
T.forecasts(["EGLL"], T0 + 3 * T.FC_EVERY)
assert T.FC["error"] and T.FC["by"]["EGLL"]["at"] == T0 + T.FC_EVERY + 1     # kept
T.fetch = fake_fetch
del CALLS[:]
o = T.observations(["EGLL", "RJTT", "VHHH", "ZZZZ"], T0 + 2000)
assert o["EGLL"] == {T0 + 1200: 7} and "BAD" not in o and T.COORD["ZZZZ"] == (1.0, 2.0)
assert len(CALLS) == 2 and all(f"hours={T.OBS_HOURS}" in u for _, u in CALLS)  # the whole window, 3 stations a call
T.observations(["EGLL", "RJTT", "VHHH", "ZZZZ"], T0 + 2000 + T.OBS_EVERY - 1)
assert len(CALLS) == 2
T.observations(["EGLL", "RJTT", "VHHH", "ZZZZ"], T0 + 2000 + T.OBS_EVERY + 1)
assert len(CALLS) == 3 and "hours=3" in CALLS[2][1] and T.OBS["error"] is None
T.observations(["EGLL", "LTFM"], T0 + 2000 + T.OBS_EVERY + 2)                # a new station: its whole window
assert len(CALLS) == 5 and "ids=LTFM" in CALLS[3][1]
T.observations(["EGLL"], T0 + 1200 + T.OBS_KEEP + T.OBS_FULL_EVERY)
assert T0 + 1200 not in T.OBS["by"]["RJTT"]                                  # old readings dropped
print("kalshi_temp ok")
