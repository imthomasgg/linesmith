"""Free Betfair Exchange history (historical-odds, bookmaker betfair-ex, one outcome per call) for the Challenger and
WTA 125K matches in the all-markets pull. Two free calls per match, ~5.3 s apart. Resumable.
Writes out/betfair_hist.jsonl: {id, s1: [[unix, price, size]...], s2: [...]} (match winner, active points only)."""
import json, os, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import lowtier as T
import leadlag as L

OUTF = os.path.join(HERE, "out", "betfair_hist.jsonl")
LOGF = os.path.join(HERE, "out", "fetch_betfair.log")


def log(s):
    with open(LOGF, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%H:%M:%S} {s}\n")


def get(api, fid, oid):
    """Free endpoint only. Returns list of points, [] if none, None on a hard error."""
    p = {"fixtureId": fid, "bookmakers": "betfair-ex", "outcomeId": oid, "apiKey": api.key}
    url = f"{T.BASE}/historical-odds?{urllib.parse.urlencode(p)}"
    for i in range(4):
        wait = 5.3 - (time.time() - get.last)
        if wait > 0:
            time.sleep(wait)
        get.last = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/json",
                                        "User-Agent": "Mozilla/5.0 (tennis research)"}), timeout=90) as r:
                b = json.load(r)
            m = ((b.get("bookmakers") or {}).get("betfair-ex") or {}).get("markets") or {}
            pts = (((m.get("121") or {}).get("outcomes") or {}).get(str(oid)) or {}).get("players", {}).get("0") or []
            out = []
            for e in sorted(pts, key=lambda e: e["createdAt"]):
                if e.get("active") and float(e.get("price") or 0) > 1:
                    out.append([int(T.ts(e["createdAt"]).timestamp()), float(e["price"]), e.get("limit")])
            return out
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return []
            if e.code in (429, 403, 500, 502, 503):
                log(f"{fid} {oid} HTTP {e.code}, retry"); time.sleep(60); continue
            log(f"{fid} {oid} HTTP {e.code}"); return None
        except Exception as e:
            log(f"{fid} {oid} {e}"); time.sleep(30)
    return None
get.last = 0


def main():
    api = T.Api()
    X = [x for x in L.load() if x["tier"] in ("Challenger", "WTA 125K") and x["dog_won"] is not None]
    X.sort(key=lambda x: -x["t0"])  # newest first
    done = set()
    if os.path.exists(OUTF):
        for line in open(OUTF, encoding="utf-8"):
            try:
                done.add(json.loads(line)["id"])
            except Exception:
                pass
    todo = [x for x in X if x["id"] not in done]
    log(f"start: {len(todo)} to fetch ({len(done)} done)")
    for k, x in enumerate(todo, 1):
        s1 = get(api, x["id"], 121)
        s2 = get(api, x["id"], 122) if s1 else []
        if s1 is None or s2 is None:
            continue
        with open(OUTF, "a", encoding="utf-8") as f:
            f.write(json.dumps({"id": x["id"], "s1": s1, "s2": s2}) + "\n")
        if k % 25 == 0:
            log(f"{k}/{len(todo)}")
    log("done")


if __name__ == "__main__":
    main()
