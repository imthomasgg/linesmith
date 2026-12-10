"""Free historical-odds pull, all markets (FanDuel + Pinnacle), for the matches already in out/hist2.jsonl.
Keeps, per book/market/outcome, the pre-match price series (up to the start) plus the last entry (for settlement).
Output: out/hist3.jsonl.gz (gzip members appended; resumable). No billable calls."""
import gzip, json, os, sys, time, urllib.error, urllib.parse, urllib.request
from common import OUT, fixtures, ts

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY = open(os.path.join(ROOT, "oddspapi_key.txt")).read().strip()
URL = "https://api.oddspapi.io/v4/historical-odds"
DST = os.path.join(OUT, "hist3.jsonl.gz")
last = [0.0]


def call(fid):
    wait = 5.3 - (time.time() - last[0])
    if wait > 0:
        time.sleep(wait)
    last[0] = time.time()
    u = URL + "?" + urllib.parse.urlencode({"fixtureId": fid, "bookmakers": "fanduel,pinnacle", "apiKey": KEY})
    req = urllib.request.Request(u, headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0 (tennis-longshots research)"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return 200, json.load(r)
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read() or b"{}")
        except Exception:
            body = {}
        if e.code == 429 and (body.get("error") or {}).get("code") == "RATE_LIMITED":
            time.sleep((body["error"].get("retryMs", 3000)) / 1000 + 0.5)
            return call(fid)
        return e.code, body
    except Exception as e:
        return 0, {"error": str(e)}


def compact(h, t0):
    out = {}
    for slug, b in (h.get("bookmakers") or {}).items():
        mk = {}
        for mid, m in (b.get("markets") or {}).items():
            oc = {}
            for oid, o in (m.get("outcomes") or {}).items():
                pts = sorted(((o.get("players") or {}).get("0") or []), key=lambda e: e["createdAt"])
                if not pts:
                    continue
                ser = [[int(ts(e["createdAt"]).timestamp()), float(e.get("price") or 0), 1 if e.get("active") else 0]
                       for e in pts]
                pre = [x for x in ser if x[0] <= t0]
                oc[oid] = {"pre": pre, "last": ser[-1]}
            if oc:
                mk[mid] = oc
        if mk:
            out[slug] = mk
    return out


def main():
    ids = []
    for line in open(os.path.join(OUT, "hist2.jsonl"), encoding="utf-8"):
        try:
            ids.append(json.loads(line)["id"])
        except Exception:
            pass
    done = set()
    if os.path.exists(DST):
        try:
            with gzip.open(DST, "rt", encoding="utf-8") as f:
                for line in f:
                    try:
                        done.add(json.loads(line)["id"])
                    except Exception:
                        pass
        except (EOFError, OSError):
            pass  # a truncated last member from an interrupted run; the rest was read
    FX = fixtures()
    todo = [i for i in ids if i not in done and i in FX]
    print(f"{len(ids)} matches, {len(todo)} to fetch (~{len(todo) * 5.3 / 3600:.1f} h)", flush=True)
    bad = 0
    for i, fid in enumerate(todo, 1):
        f = FX[fid]
        t0 = int(ts(f.get("trueStartTime") or f["startTime"]).timestamp())
        rec = None
        for t in range(3):
            code, h = call(fid)
            if code == 200:
                rec = {"id": fid, "t0": t0, "books": compact(h or {}, t0)}
                break
            if code in (400, 403, 404):
                rec = {"id": fid, "t0": t0, "books": {}, "err": code}
                break
            time.sleep(10)
        if rec is None:
            bad += 1
            print(f"  failed {fid} ({code}: {str(h)[:120]})", flush=True)
            if bad >= 25:
                print("25 failures in a row, stopping; rerun to resume", flush=True)
                sys.exit(3)
            continue
        bad = 0
        with gzip.open(DST, "at", encoding="utf-8") as out:
            out.write(json.dumps(rec, separators=(",", ":")) + "\n")
        if i % 100 == 0:
            print(f"  {i}/{len(todo)} {time.strftime('%H:%M')}", flush=True)
    print("done", flush=True)


if __name__ == "__main__":
    main()
