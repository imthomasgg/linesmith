"""Kalshi lead-lag data (public read-only API: no account, no key, no trading).
1. All settled Kalshi match markets for ATP Challenger, ITF men, ITF women -> out/kalshi_markets.json
2. Match each Kalshi event to a match in the free all-markets pull (names + date +-1 day + tier)
3. Pre-start trades (24 h before the real start up to the start) for both markets of each matched event
   -> out/kalshi_trades.jsonl (resumable). Log: out/fetch_kalshi.log"""
import gzip, json, os, sys, time, urllib.error, urllib.request, unicodedata, re
from datetime import datetime, timezone
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE)); sys.path.insert(0, HERE)
from common import OUT, fixtures

B = "https://api.elections.kalshi.com/trade-api/v2"
SERIES = {"Challenger": "KXATPCHALLENGERMATCH", "ITF Men": "KXITFMATCH", "ITF Women": "KXITFWMATCH"}
MK = os.path.join(OUT, "kalshi_markets.json")
TR = os.path.join(OUT, "kalshi_trades.jsonl")
LOGF = os.path.join(OUT, "fetch_kalshi.log")


def log(s):
    with open(LOGF, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%H:%M:%S} {s}\n")


def g(path):
    for i in range(6):
        wait = 0.3 - (time.time() - g.last)
        if wait > 0:
            time.sleep(wait)
        g.last = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(B + path, headers={"Accept": "application/json",
                                        "User-Agent": "research (read-only)"}), timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(10 * (i + 1)); continue
            if e.code in (500, 502, 503, 504):
                time.sleep(20); continue
            log(f"HTTP {e.code} {path[:120]}"); return None
        except Exception as e:
            log(f"{e} {path[:120]}"); time.sleep(15)
    return None
g.last = 0


def toks(name):
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\(.*?\)", " ", s)
    return {t for t in re.split(r"[^a-z]+", s) if len(t) >= 3}


def name_ok(a, b):
    """Kalshi name vs fixture name: share the surname (any token of 3+ letters other than very common ones)."""
    ta, tb = toks(a), toks(b)
    return bool(ta & tb)


def fx_names(f):
    out = []
    for k in ("participant1Name", "participant2Name"):
        n = f.get(k) or ""
        if "," in n:
            a, b = n.split(",", 1); n = f"{b.strip()} {a.strip()}"
        out.append(n)
    return out


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def step1():
    if os.path.exists(MK):
        return json.load(open(MK, encoding="utf-8"))
    allm = []
    for tier, s in SERIES.items():
        cur = ""
        for _ in range(60):
            d = g(f"/markets?series_ticker={s}&status=settled&limit=1000" + (f"&cursor={cur}" if cur else ""))
            if d is None:
                break
            for m in d.get("markets") or []:
                allm.append({k: m.get(k) for k in ("ticker", "event_ticker", "yes_sub_title", "occurrence_datetime",
                                                   "close_time", "result", "volume_fp")} | {"tier": tier})
            cur = d.get("cursor")
            if not cur or not d.get("markets"):
                break
        log(f"{s}: {sum(1 for m in allm if m['tier'] == tier)} settled markets")
    json.dump(allm, open(MK, "w", encoding="utf-8"))
    return allm


def step2(allm):
    FX = fixtures()
    ids = []
    with gzip.open(os.path.join(OUT, "hist3.jsonl.gz"), "rt", encoding="utf-8") as f:
        for line in f:
            try:
                r = json.loads(line); ids.append((r["id"], r["t0"]))
            except Exception:
                pass
    ev = {}
    for m in allm:
        ev.setdefault(m["event_ticker"], []).append(m)
    ev = {k: v for k, v in ev.items() if len(v) == 2}
    by_tier = {}
    for k, v in ev.items():
        by_tier.setdefault(v[0]["tier"], []).append((k, v))
    matched = []
    for fid, t0 in ids:
        f = FX.get(fid)
        if not f or f.get("categoryName") not in SERIES:
            continue
        n1, n2 = fx_names(f)
        for k, v in by_tier.get(f["categoryName"], []):
            when = ts(v[0].get("occurrence_datetime") or v[0]["close_time"]).timestamp()
            if abs(when - t0) > 36 * 3600:
                continue
            a, b = v[0]["yes_sub_title"], v[1]["yes_sub_title"]
            if name_ok(n1, a) and name_ok(n2, b):
                matched.append({"id": fid, "t0": t0, "event": k, "m1": v[0]["ticker"], "m2": v[1]["ticker"]}); break
            if name_ok(n1, b) and name_ok(n2, a):
                matched.append({"id": fid, "t0": t0, "event": k, "m1": v[1]["ticker"], "m2": v[0]["ticker"]}); break
    n_el = sum(1 for fid, _ in ids if (FX.get(fid) or {}).get("categoryName") in SERIES)
    log(f"matched {len(matched)} of {n_el} Challenger/ITF matches in the pull")
    json.dump({"eligible": n_el, "matched": matched}, open(os.path.join(OUT, "kalshi_match.json"), "w"))
    return matched


def trades(ticker, t_from, t_to):
    out, cur = [], ""
    for _ in range(50):
        d = g(f"/markets/trades?ticker={ticker}&limit=1000&min_ts={int(t_from)}&max_ts={int(t_to)}" + (f"&cursor={cur}" if cur else ""))
        if d is None:
            return None
        for t in d.get("trades") or []:
            out.append([int(ts(t["created_time"]).timestamp()), float(t["count_fp"]), float(t["yes_price_dollars"]),
                        t.get("taker_side")])
        cur = d.get("cursor")
        if not cur or not d.get("trades"):
            break
    return sorted(out)


def main():
    log("start")
    allm = step1()
    matched = step2(allm)
    done = set()
    if os.path.exists(TR):
        for line in open(TR, encoding="utf-8"):
            try:
                done.add(json.loads(line)["id"])
            except Exception:
                pass
    todo = [m for m in matched if m["id"] not in done]
    log(f"trades: {len(todo)} to fetch")
    for k, m in enumerate(todo, 1):
        a = trades(m["m1"], m["t0"] - 24 * 3600, m["t0"] + 8 * 3600)
        b = trades(m["m2"], m["t0"] - 24 * 3600, m["t0"] + 8 * 3600)
        if a is None or b is None:
            continue
        with open(TR, "a", encoding="utf-8") as f:
            f.write(json.dumps(m | {"t1": a, "t2": b}) + "\n")
        if k % 100 == 0:
            log(f"{k}/{len(todo)}")
    log("done")


if __name__ == "__main__":
    main()
