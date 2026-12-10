"""How many losing longshot dogs won at least one set? Uses OddsPapi's free historical-odds endpoint
(no request quota), one call every ~5 seconds, reading FanDuel's settled set markets.

  python set_scores.py            fetch (resumable) and print the summary
  python set_scores.py --report   summary from what is already fetched

Reads every tracking/lowtier_backtest*.csv plus graded rows in tracking/lowtier.csv.
Cache: tracking/set_scores.jsonl
"""
import json, os, sys, time, urllib.error
from collections import defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lowtier as T

CACHE = os.path.join(T.TRACK, "set_scores.jsonl")
CS = {"12883": (2, 0), "12884": (2, 1), "12885": (0, 2), "12886": (1, 2)}  # correct score, participant1:participant2

def settled(entries, lo=1.05):
    return bool(entries) and float(entries[-1].get("price") or 0) <= lo

def parse(h):
    """Return dict(p1_sets, p2_sets, dog_side) from FanDuel (or Pinnacle) settled markets, where possible."""
    out = {}
    for slug in ("fanduel", "pinnacle"):
        b = (h.get("bookmakers") or {}).get(slug) or {}
        ms = b.get("markets") or {}
        def oc(mid, oid):
            o = ((ms.get(mid) or {}).get("outcomes") or {}).get(oid) or {}
            p = o.get("players") or {}
            return sorted(p.get("0") or [], key=lambda e: e["createdAt"])
        w = ms.get("121")
        if w and "dog_side" not in out:
            a, c = oc("121", "121"), oc("121", "122")
            pa = [e for e in a if e.get("active") and float(e["price"]) > 1]
            pc = [e for e in c if e.get("active") and float(e["price"]) > 1]
            if pa and pc:
                out["dog_side"] = 0 if float(pa[0]["price"]) > float(pc[0]["price"]) else 1
        if "score" not in out and "12883" in ms:
            for oid, sc in CS.items():
                if settled(oc("12883", oid)):
                    out["score"] = sc; out["src"] = slug + ":correct_score"; break
        if "score" not in out:
            p1set, p2set = oc("12245", "12245"), oc("12247", "12247")  # "participant N to win a set: Yes"
            p1no, p2no = oc("12245", "12246"), oc("12247", "12248")
            if (settled(p1set) or settled(p1no)) and (settled(p2set) or settled(p2no)):
                out["won_set"] = [settled(p1set), settled(p2set)]; out["src"] = slug + ":to_win_a_set"
        if "score" not in out and "won_set" not in out:
            ov, un = oc("12231", "12231"), oc("12231", "12232")  # total sets over/under 2.5
            if settled(ov) or settled(un):
                out["three_sets"] = settled(ov); out["src"] = slug + ":total_sets"
    return out

def rows():
    seen = {}
    for fn in sorted(os.listdir(T.TRACK)):
        if (fn.startswith("lowtier_backtest") and fn.endswith(".csv")) or fn == "lowtier.csv":
            for r in T.read_csv(os.path.join(T.TRACK, fn)):
                if r.get("result") in ("dog_won", "fav_won") and not r["match_id"].startswith("manual-"):
                    r["_file"] = "live" if fn == "lowtier.csv" else "backtest"
                    seen.setdefault(r["match_id"], r)
    return list(seen.values())

def fetch(rs):
    done = {}
    if os.path.exists(CACHE):
        for l in open(CACHE, encoding="utf-8"):
            try:
                d = json.loads(l); done[d["id"]] = d
            except Exception:
                pass
    todo = [r for r in rs if r["result"] == "fav_won" and r["match_id"] not in done]
    print(f"{len(todo)} losing dogs to fetch (~{len(todo) * 5.2 / 60:.0f} min, free endpoint, resumable)")
    api = T.Api()
    with open(CACHE, "a", encoding="utf-8") as f:
        for i, r in enumerate(todo, 1):
            h = None
            for attempt in range(4):  # OddsPapi sometimes answers 403 for a while; wait and retry
                try:
                    h = api.get("historical-odds", fixtureId=r["match_id"], bookmakers="fanduel,pinnacle") or {}
                    break
                except urllib.error.HTTPError as e:
                    if e.code != 403:
                        raise
                    print(f"  403 on {r['match_id']} (try {attempt + 1}/4), waiting 90s", flush=True)
                    time.sleep(90)
            if h is None:  # still refused: skip for now, a rerun picks it up
                print(f"  skipped {r['match_id']} after repeated 403", flush=True)
                continue
            d ={"id": r["match_id"], **parse(h)}
            f.write(json.dumps(d) + "\n"); f.flush(); done[d["id"]] = d
            if i % 100 == 0:
                print(f"  {i}/{len(todo)}", flush=True)
    return done

def dog_won_set(d):
    side = d.get("dog_side")
    if "score" in d and side is not None:
        return d["score"][side] >= 1
    if "won_set" in d and side is not None:
        return d["won_set"][side]
    if "three_sets" in d:  # dog lost; best of 3 went the distance only if the dog took a set
        return d["three_sets"]
    return None

def report(rs, done):
    losers = [r for r in rs if r["result"] == "fav_won"]
    def band(p):
        p = float(p)
        return "+500-700" if p <= 700 else "+701-1000" if p <= 1000 else "+1001-1500" if p <= 1500 else "+1500 up"
    groups = defaultdict(lambda: [0, 0, 0])
    for r in losers:
        v = dog_won_set(done.get(r["match_id"], {}))
        for g in ("all losing dogs", f"tier: {r['tier']}", f"price: {band(r['dog_price'])}", f"source: {r['_file']}"):
            groups[g][0] += 1
            if v is None:
                groups[g][2] += 1
            elif v:
                groups[g][1] += 1
    print(f"\n{'group':<26}{'losers':>8}{'won a set':>11}{'share':>8}{'unknown':>9}")
    for g in sorted(groups, key=lambda k: (k != "all losing dogs", k)):
        n, s, u = groups[g]
        k = n - u
        print(f"{g:<26}{n:>8}{s:>11}{(100 * s / k if k else 0):>7.1f}%{u:>9}")
    src = defaultdict(int)
    for r in losers:
        src[done.get(r["match_id"], {}).get("src", "none")] += 1
    print("\nsources:", dict(src))

if __name__ == "__main__":
    rs = rows()
    done = fetch(rs) if "--report" not in sys.argv else {
        json.loads(l)["id"]: json.loads(l) for l in open(CACHE, encoding="utf-8")} if os.path.exists(CACHE) else {}
    report(rs, done)
