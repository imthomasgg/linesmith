"""Fetch full price histories (free historical-odds endpoint only) for items 1, 2 and 4.

Targets: every cached match where FanDuel had a side at +300 or longer at open, entry or close (covers the 1702
backtest longshots plus matches that were longshots at other entry times). Saves a compact copy per match:
match-winner prices for every bookmaker returned, and the 'to win a set' markets (12245-12248) for FanDuel and
Pinnacle. Output: out/hist2.jsonl (one line per match, resumable).

OddsPapi's history endpoint stopped accepting bookmakers on 2026-12-08 ('Valid bookmakers are: '). This script
probes first and, while it fails, retries every 30 minutes for up to 6 hours before giving up. No billable calls."""
import json, os, sys, time, urllib.error, urllib.parse, urllib.request
from common import OUT, backtest_rows, hist_cache, ts

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
KEY = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "oddspapi_key.txt")).read().strip()
URL = "https://api.oddspapi.io/v4/historical-odds"
WIDE = "fanduel,pinnacle,bet365,draftkings,betmgm,williamhill,unibet,betway,1xbet,marathonbet"
NARROW = "fanduel,pinnacle"
SET_MKTS = ("12245", "12246", "12247", "12248")
DST = os.path.join(OUT, "hist2.jsonl")
last = [0.0]


def call(fid, books):
    wait = 5.3 - (time.time() - last[0])
    if wait > 0:
        time.sleep(wait)
    last[0] = time.time()
    u = URL + "?" + urllib.parse.urlencode({"fixtureId": fid, "bookmakers": books, "apiKey": KEY})
    req = urllib.request.Request(u, headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0 (tennis-longshots research)"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return 200, json.load(r)
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read() or b"{}")
        except Exception:
            body = {}
        if e.code == 429 and (body.get("error") or {}).get("code") == "RATE_LIMITED":
            time.sleep((body["error"].get("retryMs", 3000)) / 1000 + 0.5)
            return call(fid, books)
        return e.code, body
    except urllib.error.URLError as e:
        return 0, {"error": str(e)}


def series(oc):
    pts = sorted(((oc.get("players") or {}).get("0") or []), key=lambda e: e["createdAt"])
    return [[int(ts(e["createdAt"]).timestamp()), float(e.get("price") or 0), 1 if e.get("active") else 0] for e in pts]


def compact(h):
    out = {}
    for slug, b in (h.get("bookmakers") or {}).items():
        ms = b.get("markets") or {}
        d = {}
        ml = (ms.get("121") or {}).get("outcomes") or {}
        if "121" in ml and "122" in ml:
            d["ml"] = [series(ml["121"]), series(ml["122"])]
        if slug in ("fanduel", "pinnacle"):
            for m in SET_MKTS:
                oc = ((ms.get(m) or {}).get("outcomes") or {}).get(m)
                if oc:
                    d[m] = series(oc)
        if d:
            out[slug] = d
    return out


def targets():
    H = hist_cache()
    ids = {r["match_id"] for r in backtest_rows()}
    for k, d in H.items():
        ps = [p for x in ("entry", "open", "close") for p in (d.get(x) or []) if p]
        if ps and max(ps) >= 4.0:  # winner may be unknown in the cache (mostly dog wins); inferred later
            ids.add(k)
    return sorted(ids)


def main():
    todo_all = targets()
    done = set()
    if os.path.exists(DST):
        for line in open(DST, encoding="utf-8"):
            try:
                done.add(json.loads(line)["id"])
            except Exception:
                pass
    todo = [i for i in todo_all if i not in done]
    print(f"{len(todo_all)} target matches, {len(todo)} to fetch (~{len(todo) * 5.3 / 3600:.1f} h)", flush=True)
    if not todo:
        return
    books = None
    for attempt in range(13):
        code, h = call(todo[0], WIDE)
        if code == 200:
            books = WIDE; break
        code2, h2 = call(todo[0], NARROW)
        if code2 == 200:
            books = NARROW; break
        print(f"{time.strftime('%H:%M')} probe failed ({code}/{code2}: {str(h2)[:160]}); retry in 30 min", flush=True)
        if attempt < 12:
            time.sleep(1800)
    if not books:
        print("history endpoint still refusing after 6 h; giving up", flush=True)
        sys.exit(2)
    print(f"{time.strftime('%H:%M')} endpoint OK, bookmakers={books}", flush=True)
    bad = 0
    with open(DST, "a", encoding="utf-8") as f:
        for i, fid in enumerate(todo, 1):
            rec = None
            for t in range(3):
                code, h = call(fid, books)
                if code == 200:
                    rec = {"id": fid, "books": compact(h or {})}
                    break
                if code in (400, 404) and "Invalid bookmaker" not in str(h):
                    rec = {"id": fid, "books": {}, "err": code}
                    break
                time.sleep(60 if code == 403 else 5)
            if rec is None:
                bad += 1
                print(f"  failed {fid} ({code}: {str(h)[:120]})", flush=True)
                if bad >= 25:
                    print("25 failures, stopping; rerun to resume", flush=True)
                    sys.exit(3)
                continue
            bad = 0
            f.write(json.dumps(rec, separators=(",", ":")) + "\n"); f.flush()
            if i % 100 == 0:
                print(f"  {i}/{len(todo)} {time.strftime('%H:%M')}", flush=True)
    print("done", flush=True)


if __name__ == "__main__":
    main()
