"""Fair values for Kalshi's daily high / low temperature ladders, from public forecasts and the airport's own
readings (Thomas, 2026-12-18). Used by the new-series watcher (kalshi_new_series.py), whose paper taker rule trades
on these prices; the paper market-making test that shared it was scrapped on 2026-12-21. Public data only, read-only GETs, no credentials: Kalshi's market data, Open-Meteo's
forecast API (free, no key) and aviationweather.gov's METAR feed (free, no key). It places no orders.

The markets (22 series listed 2026-12-16, e.g. KXHIGHCEGLL / KXLOWCEGLL for London Heathrow): one event per city and
local calendar day, six markets in 2 degree C bands ("less than 6", "6 to 7.9", ..., "greater than 13.9"), settled on
The Weather Company's daily maximum / minimum at the named airport (weather.com/kalshi). Settled values so far are
whole degrees, so a band is a set of whole degrees: band().

MODEL (fair()), in whole degrees C:
- Forecast: Open-Meteo hourly 2 m temperature at the airport from MODELS (its own best match, ECMWF IFS, ICON).
  For each model, the extreme (max for a high, min for a low) over what is left of the station's local day; each hour
  is first moved by that model's gap to the airport's readings of the last NOWCAST_WINDOW (2 h), faded with
  exp(-lead / FADE). mu = the models' mean extreme + the station's bias (the far part of it only, 1 - exp(-lead /
  FADE), once readings correct the near part); sigma^2 = base(lead)^2 + the models'
  spread^2, where lead = hours until the forecast extreme and base() comes from the calibration
  (research/kalshi_temp/REPORT.md): what is still to come is Normal(mu, sigma), rounded to a whole degree.
- Readings: the airport's METARs (whole degrees, every 30 or 60 min). M = the day's extreme so far. The METAR day
  = max(M, what is still to come) for a high (min for a low).
- The official value could differ from the METAR extreme by a degree (an extreme between two reports): official =
  METAR day + d, d in {-1, 0, +1} with weights MISMATCH, updated from every settled day (learned()). On the first
  settled day (2026-12-17) the two were equal on all 20 events.
CALIBRATION (research/kalshi_temp/REPORT.md, 2026-12-18): 45 days of readings at the ten airports against the
forecasts as they stood. SIG0 / SIG_SLOPE / SIG_MAX / LOW_MULT, BIAS_SEED, FADE and MODELS come from it by a rule fixed
before the result; with them, bands the model put at 20-35% happened 23-26% of the time and bands at 65-80% happened
69-76% (day-old forecasts, held-out days).
- No price when the forecast is over FC_MAX_AGE old, or, once the local day is OBS_GRACE in, when the last reading is
  over OBS_MAX_AGE old or the readings have a hole of more than GAP_MAX (the day's extreme could be in the hole).

Learning, by fixed formula, from the tracker's own settled days (tracking/kalshi_temp_cal.json): the station bias adds
sum(official - mu at the start of the day) / (n + BIAS_N), capped at BIAS_CAP; the mismatch weights are the prior
counted as W_N days plus the days seen."""
import gzip, json, math, os, re, sys, threading, time, urllib.error, urllib.parse, urllib.request
from statistics import NormalDist

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import stale_lines as S

KB = "https://api.elections.kalshi.com/trade-api/v2"
OM = "https://api.open-meteo.com/v1/forecast"
AW = "https://aviationweather.gov/api/data/metar"
UA = "Mozilla/5.0 (paper research; read-only)"  # nothing that names the project goes to outside sites
MODELS = ["best_match", "ecmwf_ifs025", "icon_seamless"]  # GFS was the worst of four here and is left out
# ICAO -> (latitude, longitude, city). A station not listed here gets its position from its first METAR.
STATIONS = {"EBBR": (50.9014, 4.4844, "Brussels"), "EDDB": (52.3667, 13.5033, "Berlin"),
            "EGLL": (51.4775, -0.4614, "London"), "EHAM": (52.3086, 4.7639, "Amsterdam"),
            "LSGG": (46.2381, 6.1089, "Geneva"), "LTFM": (41.2753, 28.7519, "Istanbul"),
            "MMMX": (19.4363, -99.0721, "Mexico City"), "RJTT": (35.5533, 139.7811, "Tokyo"),
            "RKSI": (37.4692, 126.4505, "Seoul"), "SBGR": (-23.4356, -46.4731, "Sao Paulo"),
            "VHHH": (22.3089, 113.9146, "Hong Kong")}
PACE = {"kalshi": 1.0, "om": 1.0, "aw": 1.5}  # seconds between calls, per site
FC_EVERY, FC_MAX_AGE = 1800, 6 * 3600
OBS_EVERY, OBS_FULL_EVERY, OBS_HOURS, OBS_KEEP = 240, 6 * 3600, 36, 60 * 3600
OBS_BATCH = 3  # stations a call: the METAR feed answers 400 rows at most, 3 stations x 36 h fits
OBS_GRACE, OBS_MAX_AGE, GAP_MAX = 2 * 3600, 100 * 60, 3.1 * 3600
NOWCAST_WINDOW, FADE = 2 * 3600, 6 * 3600.0
# base sigma (degrees C) of what is still to come, by hours until the forecast extreme: calibration, REPORT.md
SIG0, SIG_SLOPE, SIG_MAX, LOW_MULT = 0.45, 0.019, 0.8, 1.15
# "ICAO|high" -> degrees C added to the models' mean: the airport's readings minus the models over 45 days
BIAS_SEED = {"EBBR|high": -0.03, "EBBR|low": -0.37, "EDDB|high": 0.32, "EDDB|low": -0.36, "EGLL|high": 0.45,
             "EGLL|low": 0.06, "EHAM|high": 0.12, "EHAM|low": -0.49, "LSGG|high": -0.01, "LSGG|low": -0.06,
             "LTFM|high": 0.09, "LTFM|low": -0.03, "RJTT|high": 0.7, "RJTT|low": 1.12, "RKSI|high": 0.49,
             "RKSI|low": 0.02, "SBGR|high": 0.43, "SBGR|low": 0.22, "VHHH|high": 0.64, "VHHH|low": 1.01}
# official value minus the readings' extreme: equal on all 20 settled events of 2026-12-17, hence 96% as the prior
MISMATCH = {"high": {-1: 0.02, 0: 0.96, 1: 0.02}, "low": {-1: 0.02, 0: 0.96, 1: 0.02}}
W_N, BIAS_N, BIAS_CAP = 20, 4, 1.0
CAL_FILE = os.path.join(S.TRACK, "kalshi_temp_cal.json")
N = NormalDist()
FC = {"t": 0.0, "by": {}, "error": None}       # ICAO -> {"t": [epoch], "m": {model: [C]}, "at": fetched}
OBS = {"t": 0.0, "full": 0.0, "by": {}, "error": None}  # ICAO -> {epoch: C}
COORD = {k: v[:2] for k, v in STATIONS.items()}
CALLS = {"kalshi": 0, "om": 0, "aw": 0}
_LAST, _PLOCK, _DLOCK = {}, threading.Lock(), threading.RLock()
clock = time.time


# ---------------------------------------------------------------- public data (read-only GETs)
def fetch(url, lane, timeout=40, back=3):
    """One GET, JSON back, None if it can't be read. Calls to one site keep PACE seconds apart across threads;
    429 and 5xx are tried again, after back, 2 x back, ... seconds."""
    for i in range(4):
        with _PLOCK:
            slot = max(time.time(), _LAST.get(lane, 0.0) + PACE[lane])
            _LAST[lane] = slot
        if slot > time.time():
            time.sleep(slot - time.time())
        CALLS[lane] = CALLS.get(lane, 0) + 1
        try:
            req = urllib.request.Request(url, headers={"Accept": "application/json", "Accept-Encoding": "gzip",
                                                       "User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                b = r.read()
                return json.loads(gzip.decompress(b) if (r.headers.get("Content-Encoding") or "").lower() == "gzip" else b)
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                time.sleep(back * (i + 1)); continue
            if e.code != 404:
                S.log(f"kalshi temp HTTP {e.code} {url.split('?')[0]}")
            return None
        except Exception as e:
            S.log(f"kalshi temp {type(e).__name__}: {e} {url.split('?')[0]}"); time.sleep(3)
    return None


def kget(path):
    return fetch(KB + path, "kalshi")


def num(v, d=0.0):
    """v as a number, or d when it isn't a finite one: a settled value of "nan" in the learning file would stop every
    later price, each cycle, until someone took it out by hand (self-audit 2026-12-30)."""
    try:
        x = float(v) if v not in ("", None) else d
    except (TypeError, ValueError, OverflowError):
        return d
    return x if x is None or math.isfinite(x) else d


def markets(tickers):
    """{ticker: market} for these tickers, open or settled, 50 a call."""
    out, tk = {}, sorted(set(tickers))
    for i in range(0, len(tk), 50):
        d = kget("/markets?limit=100&tickers=" + ",".join(urllib.parse.quote(t) for t in tk[i:i + 50]))
        out.update((m["ticker"], m) for m in S.dicts((d or {}).get("markets")) if isinstance(m.get("ticker"), str))
    return out


def open_events(series):
    """Open events of a series with their markets, or None if the listing can't be read."""
    d = kget(f"/events?series_ticker={urllib.parse.quote(series)}&status=open&with_nested_markets=true&limit=200")
    return None if d is None else S.dicts(d.get("events"))


def book(ticker):
    """{"yes": [(price, size)], "no": [(price, size)]} resting bids from the public order book, or None."""
    d = kget(f"/markets/{urllib.parse.quote(ticker)}/orderbook")
    if d is None:
        return None
    ob = d.get("orderbook_fp") or d.get("orderbook") or {}
    lv = lambda k: [(num(p), num(q)) for p, q in (ob.get(k) or []) if num(q) > 0]
    return {"yes": lv("yes_dollars"), "no": lv("no_dollars")}


def parse_forecast(d):
    """{"t": [epoch], "m": {model: [C or None]}} from one Open-Meteo location, or None."""
    h = (d or {}).get("hourly") or {}
    ts, ms = h.get("time") or [], {}
    for k, v in h.items():
        if k.startswith("temperature_2m") and isinstance(v, list) and len(v) == len(ts) and any(x is not None for x in v):
            ms[k[len("temperature_2m"):].lstrip("_") or "best_match"] = v
    return {"t": ts, "m": ms} if ts and ms else None


def forecasts(icaos, now, force=False):
    """Hourly forecasts for these stations (FC["by"]), read again every FC_EVERY in one call. A failed read keeps
    the last good ones; fair() refuses a forecast older than FC_MAX_AGE."""
    with _DLOCK:
        return _forecasts(icaos, now, force)


def _forecasts(icaos, now, force):
    want = [i for i in sorted(set(icaos)) if i in COORD]
    if not force and now - FC["t"] < FC_EVERY and all(i in FC["by"] for i in want):
        return FC["by"]
    FC["t"] = now  # a failed read waits FC_EVERY too
    if not want:
        return FC["by"]
    d = fetch(f"{OM}?latitude={','.join(f'{COORD[i][0]:.4f}' for i in want)}"
              f"&longitude={','.join(f'{COORD[i][1]:.4f}' for i in want)}&hourly=temperature_2m"
              f"&models={','.join(MODELS)}&past_days=1&forecast_days=3&timeformat=unixtime", "om")
    rows = d if isinstance(d, list) else [d] if isinstance(d, dict) else []
    if len(rows) != len(want):
        FC["error"] = "forecast read failed"
        return FC["by"]
    FC["error"] = None
    for i, x in zip(want, rows):
        f = parse_forecast(x)
        if f:
            FC["by"][i] = dict(f, at=now)
    return FC["by"]


def add_metars(rows):
    """File METAR rows under their station; a station's position is learned from its first row."""
    n = 0
    for x in rows or []:
        i, t, v = x.get("icaoId"), x.get("obsTime"), x.get("temp")
        if not i or not isinstance(t, (int, float)) or isinstance(v, bool) or not isinstance(v, (int, float)):
            continue
        OBS["by"].setdefault(i, {})[int(t)] = v
        if i not in COORD and isinstance(x.get("lat"), (int, float)) and isinstance(x.get("lon"), (int, float)):
            COORD[i] = (x["lat"], x["lon"])
        n += 1
    return n


def observations(icaos, now, force=False):
    """The stations' METAR temperatures of the last OBS_HOURS (OBS["by"]). Every OBS_FULL_EVERY (and for a station
    seen for the first time) the whole window, OBS_BATCH stations a call; in between, one call for the last 3 h of
    every station, every OBS_EVERY. Readings are kept OBS_KEEP."""
    with _DLOCK:
        return _observations(icaos, now, force)


def _observations(icaos, now, force):
    want = sorted(set(icaos))
    new = [i for i in want if i not in OBS["by"]]
    full = force or now - OBS["full"] >= OBS_FULL_EVERY
    if not full and not new and now - OBS["t"] < OBS_EVERY:
        return OBS["by"]
    OBS["t"], ok = now, True
    if full or new:
        todo = want if full else new
        for k in range(0, len(todo), OBS_BATCH):
            d = fetch(f"{AW}?ids={','.join(todo[k:k + OBS_BATCH])}&format=json&hours={OBS_HOURS}", "aw")
            ok = ok and isinstance(d, list)
            add_metars(d if isinstance(d, list) else [])
        for i in todo:
            OBS["by"].setdefault(i, {})  # asked for: don't ask for the whole window again until the next full read
        if full and ok:
            OBS["full"] = now
    if not full:
        rest = [i for i in want if i not in new]
        for k in range(0, len(rest), 40):
            d = fetch(f"{AW}?ids={','.join(rest[k:k + 40])}&format=json&hours=3", "aw")
            ok = ok and isinstance(d, list)
            add_metars(d if isinstance(d, list) else [])
    OBS["error"] = None if ok else "airport readings read failed"
    for i, o in OBS["by"].items():
        for t in [t for t in o if now - t > OBS_KEEP]:
            del o[t]
    return OBS["by"]


# ---------------------------------------------------------------- the ladder
def band(m):
    """Whole degrees (lo, hi), inclusive, that make a market YES; None = open on that side. "less" cap 6 -> (None, 5);
    "between" 6 and 7.9 -> (6, 7); "greater" 13.9 -> (14, None). None for a market that isn't a ladder strike."""
    st, f, c = m.get("strike_type"), m.get("floor_strike"), m.get("cap_strike")
    try:
        if st == "less" and c is not None:
            return None, math.ceil(float(c) - 1e-9) - 1
        if st == "less_or_equal" and c is not None:
            return None, math.floor(float(c) + 1e-9)
        if st == "greater" and f is not None:
            return math.floor(float(f) + 1e-9) + 1, None
        if st == "greater_or_equal" and f is not None:
            return math.ceil(float(f) - 1e-9), None
        if st == "between" and f is not None and c is not None:
            return math.ceil(float(f) - 1e-9), math.floor(float(c) + 1e-9)
    except (TypeError, ValueError):
        pass
    return None


def parse_event(ms):
    """{station, kind, unit, t0, t1, bands: [(ticker, lo, hi)]} of one temperature event from its markets, or None
    when it isn't a daily high / low ladder that splits the whole degrees cleanly. The day is the 24 h that end
    one minute after the scheduled close (11:59 PM station time)."""
    ms = [m for m in ms or [] if m.get("close_time")]
    if not ms:
        return None
    r = ms[0].get("rules_primary") or ""
    kind = "high" if re.search(r"maximum temperature", r, re.I) else "low" if re.search(r"minimum temperature", r, re.I) else None
    st = re.search(r"\(([A-Z]{4})\)", r)
    if not kind or not st or len({m["close_time"] for m in ms}) != 1:
        return None
    bands = []
    for m in ms:
        b = band(m)
        if b is None:
            return None
        if not S.plain(m["ticker"]):
            raise ValueError("a market's ticker isn't text")
        bands.append((m["ticker"], b[0], b[1]))
    bands.sort(key=lambda b: (b[1] is not None, b[1] or 0))
    if bands[0][1] is not None or bands[-1][2] is not None or any(b[2] is None for b in bands[:-1]) \
            or any(b[1] is None for b in bands[1:]):
        return None
    for a, b in zip(bands, bands[1:]):
        if b[1] != a[2] + 1 or (b[2] is not None and b[2] < b[1]):
            return None
    t1 = S.ts(ms[0]["close_time"]) + 60
    return {"station": st.group(1), "kind": kind, "unit": "F" if "°F" in r and "°C" not in r else "C",
            "t0": t1 - 86400, "t1": t1, "bands": bands}


# ---------------------------------------------------------------- learning from settled days
def load_cal():
    try:
        with open(CAL_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"days": {}}


def save_cal(cal):
    os.makedirs(S.TRACK, exist_ok=True)
    with open(CAL_FILE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(cal, f)
    os.replace(CAL_FILE + ".tmp", CAL_FILE)


def learned(cal):
    """{"bias": {"ICAO|kind": C}, "w": {kind: {d: weight}}, "n": {...}} from the settled days in cal: the online
    bias (on top of BIAS_SEED) and the official-minus-METAR weights."""
    err, cnt = {}, {"high": {}, "low": {}}
    for d in (cal or {}).get("days", {}).values():
        k, off = d.get("kind"), d.get("official")
        if k not in cnt or not isinstance(off, (int, float)):
            continue
        if isinstance(d.get("mu0"), (int, float)):
            err.setdefault(f"{d.get('station')}|{k}", []).append(off - d["mu0"])
        if isinstance(d.get("metar"), (int, float)):
            j = int(round(off - d["metar"]))
            if -1 <= j <= 1:
                cnt[k][j] = cnt[k].get(j, 0) + 1
    bias = {k: round(max(-BIAS_CAP, min(BIAS_CAP, sum(v) / (len(v) + BIAS_N))), 3) for k, v in err.items()}
    w = {}
    for k in ("high", "low"):
        n = sum(cnt[k].values())
        w[k] = {j: (MISMATCH[k][j] * W_N + cnt[k].get(j, 0)) / (W_N + n) for j in (-1, 0, 1)}
    return {"bias": bias, "w": w, "n": {"bias": {k: len(v) for k, v in err.items()},
                                        "mismatch": {k: sum(cnt[k].values()) for k in cnt}}}


# ---------------------------------------------------------------- the model
def interp(ts, vs, t):
    """Linear interpolation of an hourly series at time t; None outside it or next to a missing value."""
    if not ts or t < ts[0] or t > ts[-1]:
        return None
    lo, hi = 0, len(ts) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if ts[mid] <= t:
            lo = mid
        else:
            hi = mid
    a, b = vs[lo], vs[hi]
    if a is None or b is None:
        return a if b is None and t == ts[lo] else None
    return a if ts[hi] == ts[lo] else a + (b - a) * (t - ts[lo]) / (ts[hi] - ts[lo])


def to_come(ts, vs, kind, now, t0, t1, delta):
    """(extreme, its time) of one model over what is left of the day, each hour moved by delta (the model's gap to
    the latest readings), faded with the hour's distance from now. None if the model doesn't cover it."""
    r0, pts = max(now, t0), []
    for t in [r0] + [t for t in ts if r0 < t < t1] + [t1 - 1]:
        v = interp(ts, vs, t)
        if v is not None:
            pts.append((v + delta * math.exp(-max(0.0, t - now) / FADE), t))
    if not pts or pts[0][1] != r0:
        return None
    return max(pts) if kind == "high" else min(pts)


def base_sigma(lead_h, kind):
    return min(SIG_MAX, SIG0 + SIG_SLOPE * max(0.0, lead_h)) * (LOW_MULT if kind == "low" else 1.0)


def fair(ev, fc, obs, now, lrn=None):
    """Probability of each band of one event (parse_event) from the station's forecast (fc: {"t", "m", "at"}) and
    readings (obs: {epoch: C}). {"probs": {ticker: p}, "mu", "sigma", "lead_h", "obs", ...}, or {"skip": why}."""
    kind, t0, t1 = ev["kind"], ev["t0"], ev["t1"]
    if ev.get("unit", "C") != "C":
        return {"skip": "not a Celsius market"}
    hi = kind == "high"
    lrn = lrn or learned(None)
    key = f"{ev['station']}|{kind}"
    bias = BIAS_SEED.get(key, 0.0) + lrn["bias"].get(key, 0.0)
    W = lrn["w"][kind]
    day = sorted((t, v) for t, v in (obs or {}).items() if t0 <= t < t1 and t <= now)
    M = None
    if day:
        M = max(v for _, v in day) if hi else min(v for _, v in day)
        M = math.floor(M + 0.5)
    if now > t0 + OBS_GRACE:  # the day is under way: the readings must be complete enough to trust M
        if not day:
            return {"skip": "no airport reading today"}
        edges = [t0] + [t for t, _ in day] + [min(now, t1)]
        if now < t1 and now - day[-1][0] > OBS_MAX_AGE:
            return {"skip": "airport reading too old"}
        if max(b - a for a, b in zip(edges, edges[1:])) > GAP_MAX:
            return {"skip": "hole in the airport readings"}
    mu = sigma = lead = None
    exts = {}
    if now < t1:
        if not fc or now - fc.get("at", 0) > FC_MAX_AGE:
            return {"skip": "no fresh forecast"}
        recent = [(t, v) for t, v in (obs or {}).items() if now - NOWCAST_WINDOW <= t <= now]
        nowcast = False
        for name, vs in fc["m"].items():
            gaps = [v - f for t, v in recent for f in [interp(fc["t"], vs, t)] if f is not None]
            x = to_come(fc["t"], vs, kind, now, t0, t1, sum(gaps) / len(gaps) if gaps else 0.0)
            if x:
                exts[name], nowcast = x, nowcast or bool(gaps)
        if not exts:
            return {"skip": "forecast doesn't cover the day"}
        vals = [x[0] for x in exts.values()]
        m0 = sum(vals) / len(vals)
        spread = math.sqrt(sum((v - m0) ** 2 for v in vals) / len(vals)) if len(vals) > 1 else 0.0
        lead = max(0.0, sum(x[1] for x in exts.values()) / len(exts) - now) / 3600
        if nowcast:  # the readings already took the near part of the station's bias out
            bias *= 1 - math.exp(-lead * 3600 / FADE)
        mu, sigma = m0 + bias, math.sqrt(base_sigma(lead, kind) ** 2 + spread ** 2)
    elif M is None:
        return {"skip": "no airport reading for the day"}

    def below(j):
        """P(the METAR day is <= j): the readings so far and what is still to come."""
        if M is not None and hi and M > j:
            return 0.0
        if mu is None:
            return 1.0 if hi or M <= j else 0.0
        p = N.cdf((j + 0.5 - mu) / sigma)  # what is to come, rounded, is <= j
        if hi or M is None:
            return p
        return 1.0 if M <= j else p  # a low: min(M, to come) <= j

    def official_below(k):
        return sum(w * below(k - d) for d, w in W.items())

    probs = {}
    for tk, lo, up in ev["bands"]:
        probs[tk] = max(0.0, min(1.0, (1.0 if up is None else official_below(up))
                                 - (0.0 if lo is None else official_below(lo - 1))))
    return {"probs": probs, "mu": None if mu is None else round(mu, 2), "sigma": None if sigma is None else round(sigma, 2),
            "lead_h": None if lead is None else round(lead, 1), "obs": M, "obs_n": len(day),
            "obs_age_min": round((now - day[-1][0]) / 60) if day else None, "bias": round(bias, 2),
            "models": {k: round(v[0], 1) for k, v in exts.items()},
            "mu0": None if mu is None else round(m0 + BIAS_SEED.get(key, 0.0), 3)}


def metar_extreme(obs, t0, t1, kind):
    """The day's whole-degree extreme in the readings, or None when they have a hole of more than GAP_MAX."""
    day = sorted((t, v) for t, v in (obs or {}).items() if t0 <= t < t1)
    if not day:
        return None
    edges = [t0] + [t for t, _ in day] + [t1]
    if max(b - a for a, b in zip(edges, edges[1:])) > GAP_MAX:
        return None
    return math.floor((max(v for _, v in day) if kind == "high" else min(v for _, v in day)) + 0.5)


# ---------------------------------------------------------------- the event book
# The open events of every temperature series, priced by fair() each cycle of the new-series watcher, whose paper
# taker rule reads the fair values from here (tracking/kalshi_temp_events.json). Each settled day goes into the
# learning file (tracking/kalshi_temp_cal.json). Until 2026-12-21 this ran inside the paper market-making test
# (kalshi_temp_mm.py, scrapped by Thomas that day); the book is read over from that test's state file once.
PRE = ("KXHIGHC", "KXLOWC")
EVENTS_FILE = os.path.join(S.TRACK, "kalshi_temp_events.json")
OLD_STATE = os.path.join(S.TRACK, "kalshi_temp_mm_state.json")
EXTRA_FILE = os.path.join(S.TRACK, "kalshi_temp_series.json")  # more temperature series, found by the watcher
DISCOVER_EVERY, GRADE_EVERY, DROP_AFTER, METAR_WAIT = 1800, 3600, 4 * 86400, 1200
CLOSED = {"closed", "determined", "disputed", "amended", "finalized", "settled"}
TAKER = 0.07  # Kalshi's taker fee: TAKER x price x (1 - price) a contract, rounded up to the cent on the order
BOOK = {"last_run": None, "error": None, "events": 0, "priced": 0, "skips": {}, "learned": 0, "unparsed": 0}


def fee(p, n, r=TAKER):
    return math.ceil(round(100 * r * n * p * (1 - p), 6)) / 100 if n > 0 and r > 0 else 0.0


def quote(m):
    """(YES bid, YES ask) from a market listing; a missing bid is 0, a missing ask 1."""
    return num(m.get("yes_bid_dollars")), num(m.get("yes_ask_dollars")) or 1.0


def settle_value(m, side):
    """What one contract of `side` paid: (value, 'win'/'loss'/'void'), or None if the market hasn't settled."""
    res = m.get("result")
    if res in ("yes", "no"):
        return (1.0, "win") if res == side else (0.0, "loss")
    if m.get("status") in ("settled", "finalized") and res:
        sv = num(m.get("settlement_value_dollars"), 0.5)
        return (sv if side == "yes" else 1 - sv), "void"
    return None


def label(lo, hi):
    return f"{hi} or below" if lo is None else f"{lo} or above" if hi is None else f"{lo} to {hi}"


def series_list():
    out = [p + i for i in sorted(STATIONS) for p in PRE]
    try:
        with open(EXTRA_FILE, encoding="utf-8") as f:
            out += [s for s in json.load(f) if isinstance(s, str) and s not in out]
    except (OSError, ValueError):
        pass
    return out


def load_events():
    """{"events": {event ticker: {...}}, "discovered": epoch}; the market-making test's book on the first read."""
    for path in (EVENTS_FILE, OLD_STATE):
        try:
            with open(path, encoding="utf-8") as f:
                st = json.load(f)
            break
        except (OSError, ValueError):
            st = {}
    return {"events": st.get("events") or {}, "discovered": st.get("discovered", 0)}


def save_events(st):
    os.makedirs(S.TRACK, exist_ok=True)
    with open(EVENTS_FILE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(st, f)
    os.replace(EVENTS_FILE + ".tmp", EVENTS_FILE)


def discover(st, now):
    """Open events of every series into st["events"]; an event that doesn't parse as a ladder is counted, not used. One
    that won't read at all is left out the same way, with a line in the log: it used to stop the pricing of every city,
    each cycle, for as long as Kalshi listed it (self-audit 2026-12-30)."""
    bad = 0
    for s in series_list():
        evs = open_events(s)
        if evs is None:
            continue
        for x in evs:
            et = x.get("event_ticker")
            if not et or not isinstance(et, str) or et in st["events"]:
                continue
            try:
                e = parse_event(x.get("markets"))
            except Exception as ex:
                e = None
                S.log(f"kalshi temp: event {str(et)[:60]!r} left out, {type(ex).__name__}: {str(ex)[:200]}")
            if not e or e["unit"] != "C":
                bad += 1
                continue
            st["events"][et] = {"series": s, "station": e["station"], "kind": e["kind"], "unit": e["unit"],
                                "t0": e["t0"], "t1": e["t1"], "close": e["t1"] - 60, "title": x.get("title") or et,
                                "bands": [list(b) for b in e["bands"]], "mu0": None, "closed": False, "seen": now}
    st["discovered"] = now
    BOOK["unparsed"] = bad


def learn(st, now):
    """Closed events, every GRADE_EVERY: once all of an event's markets have settled, the official value, the
    readings' own extreme and the model's mean at the start of the day go into the learning file."""
    for et in [k for k, e in st["events"].items() if e.get("done") and now - e["close"] > DROP_AFTER]:
        del st["events"][et]
    todo = {k: e for k, e in st["events"].items() if e.get("closed") and not e.get("done")
            and now - e.get("graded", 0) >= GRADE_EVERY}
    if not todo:
        return 0
    mk = markets([b[0] for e in todo.values() for b in e["bands"]])
    cal, n = None, 0
    for et, e in todo.items():
        e["graded"] = now
        if e.get("metar") is None and now >= e["t1"] + METAR_WAIT:  # once the day's last readings are in
            e["metar"] = metar_extreme(OBS["by"].get(e["station"]), e["t0"], e["t1"], e["kind"])
        ms = [mk.get(b[0]) for b in e["bands"]]
        if any(m is None for m in ms) or not all(settle_value(m, "yes") for m in ms):
            if now - e["close"] > DROP_AFTER:
                e["done"] = True
            continue
        val = next((num(m.get("expiration_value"), None) for m in ms if m.get("expiration_value") not in (None, "")), None)
        if val is not None:
            cal = cal or load_cal()
            cal["days"][et] = {"station": e["station"], "kind": e["kind"], "official": val, "metar": e.get("metar"),
                               "mu0": e.get("mu0"), "t1": e["t1"]}
            n += 1
        e["done"], e["official"] = True, val
    if n:
        save_cal(cal)
    return n


def price_events(now):
    """One cycle: find new events, price every open one (fair values and the listing's bid / ask, for the taker
    rule), keep the model's mean at the start of each day, and learn from the days that have settled."""
    st = load_events()
    if now - st.get("discovered", 0) >= DISCOVER_EVERY or not st["events"]:
        discover(st, now)
    evs = st["events"]
    live = {k: e for k, e in evs.items() if not e.get("closed")}
    mk = markets([b[0] for e in live.values() for b in e["bands"]]) if live else {}
    icaos = sorted({e["station"] for e in live.values()})
    fc, obs = forecasts(icaos, now), observations(icaos, now)
    lrn = learned(load_cal())
    skips, priced = {}, 0
    for et, e in sorted(live.items(), key=lambda x: (x[1]["close"], x[0])):
        tks = [b[0] for b in e["bands"]]
        if now >= e["close"] or any(str((mk.get(tk) or {}).get("status")) in CLOSED for tk in tks):
            e["closed"] = True
            continue
        f = fair({"station": e["station"], "kind": e["kind"], "unit": e["unit"], "t0": e["t0"], "t1": e["t1"],
                  "bands": [tuple(b) for b in e["bands"]]}, fc.get(e["station"]), obs.get(e["station"]), now, lrn)
        e["fair"] = {"at": now, "skip": f.get("skip"), "mu": f.get("mu"), "sigma": f.get("sigma"),
                     "lead_h": f.get("lead_h"), "obs": f.get("obs"), "obs_age_min": f.get("obs_age_min"),
                     "probs": {k: round(v, 4) for k, v in (f.get("probs") or {}).items()},
                     "quotes": {tk: list(quote(mk[tk])) for tk in tks if tk in mk}}
        if "skip" in f:
            skips[f["skip"]] = skips.get(f["skip"], 0) + 1
        else:
            priced += 1
            if e.get("mu0") is None and now >= e["t0"] and f.get("mu0") is not None:
                e["mu0"] = f["mu0"]  # the model's mean at the start of the day, for the bias learning
    n = learn(st, now)
    save_events(st)
    BOOK.update(last_run=S.iso(now), error=FC["error"] or OBS["error"], skips=skips, priced=priced,
                events=sum(1 for e in evs.values() if not e.get("closed")), learned=BOOK["learned"] + n)
    return BOOK


def book_view():
    """The model's side of the new-series tab: its last cycle and what it has learned so far."""
    cal = load_cal()
    lrn = learned(cal)
    return {"state": BOOK, "settled_days": len(cal.get("days", {})), "bias": lrn["bias"], "mismatch": lrn["w"],
            "forecast_error": FC["error"], "readings_error": OBS["error"],
            "forecast_at": S.iso(FC["t"]) if FC["t"] else None, "calls": dict(CALLS)}
