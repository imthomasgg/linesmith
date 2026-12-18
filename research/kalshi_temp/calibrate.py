"""Calibration of stale-lines/kalshi_temp.py (the fair values behind the paper temperature market-making test).
Read-only, public data, no credentials, writes nothing but its printed report:

    python research/kalshi_temp/calibrate.py [days=45] [models, comma separated]

- Airport readings (METAR, whole degrees C): Iowa State's archive (mesonet.agron.iastate.edu); if that can't be
  read, aviationweather.gov's last two weeks.
- Forecasts as they stood a day earlier ("previous_day1") and as they stand now ("previous_day0"): Open-Meteo's
  previous-runs API, the same four models the tracker reads.
- Kalshi: each station's local day (from its open events) and the official values of the days settled so far.

It replays kalshi_temp.fair() at eleven moments of every station-day, from nine hours before the local day starts
to three hours before it ends, and compares "what is still to come" (mu, sigma) with what the airport then reported.
It prints: the error by hours-to-the-extreme, the station biases, a likelihood fit of SIG0 / SIG_SLOPE / SIG_MAX /
LOW_MULT on the even days, the reliability of the band probabilities on the odd days, and the official value against
the METAR extreme for the settled days. REPORT.md has the run the constants were set from."""
import calendar, csv, io, json, math, os, sys, tempfile, time, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "stale-lines"))
import stale_lines as S
S.TRACK = tempfile.mkdtemp(prefix="kalshi_temp_cal_")
S.LOG = os.path.join(S.TRACK, "log")
import kalshi_temp as T

DAYS = int(sys.argv[1]) if len(sys.argv) > 1 else 45
if len(sys.argv) > 2:
    T.MODELS = sys.argv[2].split(",")
IEM = "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py"
PREV = "https://previous-runs-api.open-meteo.com/v1/forecast"
T.PACE.update({"iem": 2.5, "prev": 1.5})
NOW = time.time()
H = 3600


def text(url, lane):
    for i in range(3):
        slot = max(time.time(), T._LAST.get(lane, 0.0) + T.PACE[lane])
        T._LAST[lane] = slot
        time.sleep(max(0.0, slot - time.time()))
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": T.UA}), timeout=90) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:
            print(f"  ! {type(e).__name__}: {e} {url.split('?')[0]}")
            time.sleep(5)
    return None


def iem(icao, t_from):
    a, b = time.gmtime(t_from), time.gmtime(NOW + 86400)
    q = (f"station={icao}&data=tmpc&year1={a.tm_year}&month1={a.tm_mon}&day1={a.tm_mday}&year2={b.tm_year}"
         f"&month2={b.tm_mon}&day2={b.tm_mday}&tz=Etc%2FUTC&format=onlycomma&latlon=no&elev=no&missing=M&trace=T"
         f"&direct=no&report_type=3&report_type=4")
    s = text(f"{IEM}?{q}", "iem")
    out = {}
    if not s or not s.lower().startswith("station"):
        return out
    for row in csv.DictReader(io.StringIO(s)):
        try:
            out[calendar.timegm(time.strptime(row["valid"], "%Y-%m-%d %H:%M"))] = float(row["tmpc"])
        except (KeyError, ValueError, TypeError):
            continue
    return out


def aw(icao):
    """Fallback: the last two weeks from aviationweather.gov, 150 h a page (the feed answers 400 rows at most)."""
    out = {}
    for k in range(3):
        end = time.strftime("%Y%m%d_%H%M", time.gmtime(NOW - k * 150 * H))
        d = T.fetch(f"{T.AW}?ids={icao}&format=json&hours=150" + (f"&date={end}" if k else ""), "aw")
        for x in d if isinstance(d, list) else []:
            if isinstance(x.get("obsTime"), (int, float)) and isinstance(x.get("temp"), (int, float)):
                out[int(x["obsTime"])] = x["temp"]
    return out


def previous(icao):
    """{vintage: {"t": [...], "m": {model: [...]}}} for vintage 0, 1, 2 days."""
    la, lo = T.COORD[icao]
    d = T.fetch(f"{PREV}?latitude={la:.4f}&longitude={lo:.4f}&hourly=temperature_2m,temperature_2m_previous_day1,"
                f"temperature_2m_previous_day2&models={','.join(T.MODELS)}&past_days={DAYS + 2}&forecast_days=1"
                f"&timeformat=unixtime", "prev")
    h = (d or {}).get("hourly") or {}
    ts, out = h.get("time") or [], {}
    for k, v in h.items():
        if not k.startswith("temperature_2m") or not isinstance(v, list) or not any(x is not None for x in v):
            continue
        rest, vint = k[len("temperature_2m"):].lstrip("_"), 0
        if rest.startswith("previous_day"):
            vint, rest = int(rest[len("previous_day")]), rest[len("previous_dayN"):].lstrip("_")
        out.setdefault(vint, {"t": ts, "m": {}})["m"][rest or T.MODELS[0]] = v
    return out


def rest_extreme(obs, a, b, kind):
    """The whole-degree extreme of the readings in (a, b), None when they leave a hole of more than GAP_MAX."""
    day = sorted((t, v) for t, v in obs.items() if a < t < b)
    if not day:
        return None
    e = [a] + [t for t, _ in day] + [b]
    if max(y - x for x, y in zip(e, e[1:])) > T.GAP_MAX:
        return None
    return math.floor((max(v for _, v in day) if kind == "high" else min(v for _, v in day)) + 0.5)


def stats(v):
    n = len(v)
    if not n:
        return "    0"
    m = sum(v) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in v) / n)
    return f"{n:5d} mean {m:+.2f} sd {sd:.2f} mae {sum(abs(x) for x in v) / n:.2f} rmse {math.sqrt(sum(x * x for x in v) / n):.2f}"


LEADS = [(0, 1), (1, 3), (3, 6), (6, 12), (12, 18), (18, 24), (24, 36), (36, 99)]
OFFS = [-9, -3, 0, 3, 6, 9, 12, 15, 18, 21]


def replay(st, vint, fade, window=2 * H):
    """Samples of fair() over every station-day: dicts with lead, err (actual to come - mu), spread, kind, ..."""
    T.FADE, T.NOWCAST_WINDOW = fade, window
    out = []
    for icao, x in st.items():
        fc = x["fc"].get(vint)
        if not fc:
            continue
        for d in range(1, DAYS + 1):
            t1 = x["t1"] - d * 86400
            t0 = t1 - 86400
            for kind in ("high", "low"):
                ev = {"station": icao, "kind": kind, "unit": "C", "t0": t0, "t1": t1, "bands": []}
                for off in OFFS:
                    now = t0 + off * H
                    actual = rest_extreme(x["obs"], max(now, t0) - 1, t1, kind)
                    if actual is None:
                        continue
                    f = T.fair(ev, dict(fc, at=now), x["obs"], now)
                    if f.get("mu") is None:
                        continue
                    sp2 = max(0.0, f["sigma"] ** 2 - T.base_sigma(f["lead_h"], kind) ** 2)
                    out.append({"icao": icao, "kind": kind, "d": d, "off": off, "lead": f["lead_h"], "mu": f["mu"],
                                "err": actual - f["mu"], "sp2": sp2, "actual": actual, "M": f["obs"],
                                "models": f["models"]})
    return out


def by_lead(samples, label):
    print(f"\n{label}")
    for kind in ("high", "low"):
        for a, b in LEADS:
            v = [s["err"] for s in samples if s["kind"] == kind and a <= s["lead"] < b]
            if v:
                print(f"  {kind:4s} lead {a:2d}-{b:2d} h {stats(v)}")


def loglik(samples, p):
    s0, sl, mx, lm = p
    ll = 0.0
    for s in samples:
        sg = math.sqrt((min(mx, s0 + sl * s["lead"]) * (lm if s["kind"] == "low" else 1.0)) ** 2 + s["sp2"])
        z = s["err"]
        ll += math.log(max(1e-6, T.N.cdf((z + 0.5) / sg) - T.N.cdf((z - 0.5) / sg)))
    return ll


def fit(samples):
    grid = [[x / 20 for x in range(4, 41)], [x / 200 for x in range(0, 25)], [x / 10 for x in range(4, 41)],
            [x / 20 for x in range(14, 33)]]
    p = [0.7, 0.035, 1.8, 1.15]
    for _ in range(4):
        for i in range(4):
            p[i] = max(grid[i], key=lambda v: loglik(samples, p[:i] + [v] + p[i + 1:]))
    return p


def reliability(st, vint):
    """How often 2-degree bands of the METAR day happened against the model's probability, odd days only."""
    # reliability of 2-degree band probabilities of the METAR day on the odd days
    keep = T.MISMATCH
    T.MISMATCH = {"high": {-1: 0.0, 0: 1.0, 1: 0.0}, "low": {-1: 0.0, 0: 1.0, 1: 0.0}}
    buckets = {}
    edges = [0, 0.03, 0.1, 0.2, 0.35, 0.5, 0.65, 0.8, 0.9, 0.97, 1.0001]
    for icao, x in st.items():
        fc = x["fc"].get(vint)
        for d in range(1, DAYS + 1, 2):
            t1 = x["t1"] - d * 86400
            t0 = t1 - 86400
            for kind in ("high", "low"):
                whole = rest_extreme(x["obs"], t0 - 1, t1, kind)
                if whole is None or not fc:
                    continue
                f0 = T.fair({"station": icao, "kind": kind, "unit": "C", "t0": t0, "t1": t1, "bands": []},
                            dict(fc, at=t0 - 9 * H), x["obs"], t0 - 9 * H)
                if f0.get("mu") is None:
                    continue
                c = 2 * round(f0["mu"] / 2)
                for off in OFFS:
                    now = t0 + off * H
                    bands = [("a", None, c - 5), ("b", c - 4, c - 3), ("c", c - 2, c - 1), ("d", c, c + 1),
                             ("e", c + 2, c + 3), ("f", c + 4, None)]
                    f = T.fair({"station": icao, "kind": kind, "unit": "C", "t0": t0, "t1": t1, "bands": bands},
                               dict(fc, at=now), x["obs"], now)
                    if "probs" not in f:
                        continue
                    grp = "before the day" if off < 0 else "first half" if off < 12 else "second half"
                    for tk, lo, hi in bands:
                        pr = f["probs"][tk]
                        hit = (lo is None or whole >= lo) and (hi is None or whole <= hi)
                        k = next(i for i in range(len(edges) - 1) if edges[i] <= pr < edges[i + 1])
                        b = buckets.setdefault((grp, k), [0, 0.0, 0])
                        b[0] += 1; b[1] += pr; b[2] += hit
    T.MISMATCH = keep
    print(f"  RELIABILITY on odd days (vintage {vint}): bucket, n, mean model p, how often it happened")
    for grp in ("before the day", "first half", "second half"):
        row = [f"{edges[k]:.2f}+ n{b[0]} p{b[1] / b[0]:.3f} hit{b[2] / b[0]:.3f}" for (g, k), b in sorted(buckets.items()) if g == grp]
        print(f"   {grp}: " + " | ".join(row))


def main():
    print(f"calibration run {S.iso(NOW)}, {DAYS} days back")
    st = {}
    for icao in sorted(T.STATIONS):
        t1 = None
        for pre in ("KXHIGHC", "KXLOWC"):
            for e in T.open_events(pre + icao) or []:
                ev = T.parse_event(e.get("markets"))
                if ev:
                    t1 = ev["t1"]
            if t1:
                break
        if not t1:
            print(f"{icao}: no open Kalshi event, skipped")
            continue
        while t1 > NOW:
            t1 -= 86400
        obs = iem(icao, NOW - (DAYS + 3) * 86400)
        src = "iem"
        if len(obs) < 24 * DAYS / 2:
            more = aw(icao)
            src = f"aviationweather (iem gave {len(obs)})"
            obs.update(more)
        fc = previous(icao)
        ts = sorted(obs)
        gaps = sorted(b - a for a, b in zip(ts, ts[1:]))
        print(f"{icao}: day ends {S.iso(t1)[11:16]}Z, {len(obs)} readings from {src}, "
              f"{S.iso(ts[0])[:10] if ts else '-'} to {S.iso(ts[-1])[:16] if ts else '-'}, median step "
              f"{gaps[len(gaps) // 2] / 60 if gaps else 0:.0f} min, whole degrees "
              f"{sum(1 for v in obs.values() if abs(v - round(v)) < 1e-6)}/{len(obs)}, forecast vintages "
              f"{ {k: sorted(v['m']) for k, v in fc.items()} }")
        st[icao] = {"t1": t1, "obs": obs, "fc": fc}
    if not st:
        print("no data"); return

    # 1. each model on its own: the whole day's extreme, seen from the start of the day, day-old forecast
    T.FADE, T.NOWCAST_WINDOW = 6 * H, 0
    print("\nEACH MODEL, day-old forecast, no readings, at the start of the local day (actual - model):")
    base = [s for s in replay(st, 1, 6 * H, 0) if s["off"] == 0]
    for kind in ("high", "low"):
        for m in T.MODELS:
            v = [s["actual"] - s["models"][m] for s in base if s["kind"] == kind and m in s["models"]]
            print(f"  {kind:4s} {m:14s} {stats(v)}")
        print(f"  {kind:4s} {'mean of models':14s} {stats([s['err'] for s in base if s['kind'] == kind])}")

    # 2. error of "what is still to come" by lead, for each forecast vintage and nowcast fade
    runs = {}
    for vint in (1, 0):
        for fade, win in ((6 * H, 0), (3 * H, 2 * H), (6 * H, 2 * H), (12 * H, 2 * H)):
            key = (vint, fade if win else 0)
            runs[key] = replay(st, vint, fade, win)
            if key in ((1, 0), (1, 6 * H), (0, 6 * H)):
                by_lead(runs[key], f"ERROR BY LEAD: forecast {'a day old' if vint else 'latest (looks ahead a little)'}, "
                                   f"{'no nowcast' if not win else f'nowcast fade {fade // H} h'} (actual - mu)")
    for key, v in runs.items():
        e = [s["err"] for s in v]
        print(f"  summary vintage {key[0]} fade {key[1] // H:2d} h: rmse {math.sqrt(sum(x * x for x in e) / max(1, len(e))):.3f} n {len(e)}")

    # 3. station bias: mean error at 12 h or more to the extreme, day-old forecast, fade 6 h
    print("\nSTATION BIAS (actual - mu at lead >= 12 h, day-old forecast; and latest forecast):")
    seed, seed0, fits = {}, {}, {}
    for icao in sorted(st):
        for kind in ("high", "low"):
            v1 = [s["err"] for s in runs[(1, 6 * H)] if s["icao"] == icao and s["kind"] == kind and s["lead"] >= 12]
            v0 = [s["err"] for s in runs[(0, 6 * H)] if s["icao"] == icao and s["kind"] == kind and s["lead"] >= 12]
            if v1:
                seed[f"{icao}|{kind}"] = round(max(-1.5, min(1.5, sum(v1) / (len(v1) + 4))), 2)
            if v0:
                seed0[f"{icao}|{kind}"] = round(max(-1.5, min(1.5, sum(v0) / (len(v0) + 4))), 2)
            print(f"  {icao} {kind:4s} day-old {stats(v1)} | latest {stats(v0)}")
    print("  day-old:", json.dumps(seed, sort_keys=True))
    print("  latest: ", json.dumps(seed0, sort_keys=True))

    # 4. fit on even days with the bias in, reliability on odd days
    for vint in (1, 0):
        T.BIAS_SEED = seed if vint else seed0
        full = replay(st, vint, 6 * H, 2 * H)
        even, odd = [s for s in full if s["d"] % 2 == 0], [s for s in full if s["d"] % 2]
        p = fit(even)
        print(f"\nFIT (vintage {vint}, fade 6 h, even days n={len(even)}): SIG0 {p[0]} SIG_SLOPE {p[1]} SIG_MAX {p[2]} "
              f"LOW_MULT {p[3]}  loglik/n even {loglik(even, p) / max(1, len(even)):.4f} odd "
              f"{loglik(odd, p) / max(1, len(odd)):.4f}; with the placeholders odd "
              f"{loglik(odd, [0.7, 0.035, 1.8, 1.15]) / max(1, len(odd)):.4f}")
        by_lead(full, f"  error by lead with the bias in (vintage {vint})")
        fits[vint] = p
        T.SIG0, T.SIG_SLOPE, T.SIG_MAX, T.LOW_MULT = p
        reliability(st, vint)
    # the constants to ship: the tracker's forecasts are hours old, between the two vintages. Zero-lead sigma from the
    # latest vintage, the day-old vintage's level at 18 h, a straight line between; biases the mean of the two.
    p1, p0 = fits[1], fits[0]
    top = max(p0[0], min(p1[2], p1[0] + p1[1] * 18))
    ship = [p0[0], round(max(0.0, top - p0[0]) / 18, 3), round(top, 2), round((p1[3] + p0[3]) / 2, 2)]
    T.BIAS_SEED = {k: round((seed.get(k, 0.0) + seed0.get(k, 0.0)) / 2, 2) for k in sorted(set(seed) | set(seed0))}
    T.SIG0, T.SIG_SLOPE, T.SIG_MAX, T.LOW_MULT = ship
    print(f"\nSHIPPED: MODELS {T.MODELS} SIG0 {ship[0]} SIG_SLOPE {ship[1]} SIG_MAX {ship[2]} LOW_MULT {ship[3]}")
    print("  BIAS_SEED =", json.dumps(T.BIAS_SEED, sort_keys=True))
    for vint in (1, 0):
        full = replay(st, vint, 6 * H, 2 * H)
        odd = [x for x in full if x["d"] % 2]
        print(f"  vintage {vint}: loglik/n odd {loglik(odd, ship) / max(1, len(odd)):.4f}, rmse "
              f"{math.sqrt(sum(x['err'] ** 2 for x in full) / max(1, len(full))):.3f}")
        reliability(st, vint)
    # 5. official value against the METAR extreme, settled Kalshi days
    print("\nOFFICIAL vs METAR extreme (settled Kalshi days):")
    cnt = {"high": {}, "low": {}}
    for icao, x in sorted(st.items()):
        for pre in ("KXHIGHC", "KXLOWC"):
            d = T.kget(f"/events?series_ticker={pre + icao}&status=settled&with_nested_markets=true&limit=50")
            for e in (d or {}).get("events") or []:
                ev = T.parse_event(e.get("markets"))
                val = next((T.num(m.get("expiration_value"), None) for m in e.get("markets") or []
                            if m.get("expiration_value") not in (None, "")), None)
                if not ev or val is None:
                    continue
                me = T.metar_extreme(x["obs"], ev["t0"], ev["t1"], ev["kind"])
                raw = sorted(v for t, v in x["obs"].items() if ev["t0"] <= t < ev["t1"])
                print(f"  {e.get('event_ticker')}: official {val:g}, METAR {me}, readings {len(raw)}"
                      + (f" ({raw[0]:g} to {raw[-1]:g})" if raw else ""))
                if me is not None:
                    j = int(round(val - me))
                    cnt[ev["kind"]][j] = cnt[ev["kind"]].get(j, 0) + 1
    print("  official - METAR counts:", json.dumps({k: {str(j): n for j, n in sorted(v.items())} for k, v in cnt.items()}))
    print("calls:", T.CALLS)


if __name__ == "__main__":
    main()
