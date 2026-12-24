"""Second look at a finished venues.py run: reads the logs and the prices already in the scratch folder, no pulls, no
network. Same arguments as venues.py. Prints the quotes far above fair, the plays as logged with their range, and each
book's live row split into plays it was flagged on and plays flagged elsewhere."""
import json, os
import venues as V


def live():
    lv, have = V.live_plays(), json.load(open(os.path.join(V.TMP, "live.json")))
    ids = {}
    for k, d in have.items():
        e = (d or {}).get("data") or {}
        a, h = (V.F.CODE.get(V.F.nick(e.get(x) or "?")) for x in ("away_team", "home_team"))
        for p in lv:
            if a and h and p["game"][7:] == a + h and abs(V.S.ts(e["commence_time"]) - p["start"]) < 6 * 3600:
                ids[p["game"]] = (k.split("|")[0], e["away_team"], e["home_team"])
    for p in lv:
        p["at"] = V.math.ceil((p["t"] - 36) / 300) * 300 + 45
        if p["game"] in ids:
            p["eid"], p["away"], p["home"] = ids[p["game"]]
    V.price_from(have, [p for p in lv if "eid" in p], live=True, rename={"draftkings": "draftkings, next snapshot", "novig": "novig, next snapshot"})
    print("games matched", len(ids), "of", len({p["game"] for p in lv}))
    return lv


def main():
    lv, st = live(), V.stale_plays()
    for p in lv + st:
        p["cost"]["as logged"] = 1 / p["d"]
    V.report("live", lv, ["as logged"], raw=True)
    V.report("live, still up a minute later", [p for p in lv if p["still"]], ["as logged"])
    V.report("live, gone a minute later", [p for p in lv if not p["still"]], ["as logged"])
    V.report("stale, from the cutoff", st, ["as logged"], raw=True)
    vs = V.BOOKS + ["kalshi", "novig", "prophetx", "polymarket", "draftkings, next snapshot", "novig, next snapshot"]
    for v in vs:
        far = sorted((p for p in lv if p["cost"].get(v) and p["f"] / p["cost"][v] > 1.5), key=lambda p: -p["f"] / p["cost"][v])
        print(f"\n{v}: quotes 50% or more above fair {len(far)}, won {sum(p['w'] for p in far)}, units {sum((1 / p['cost'][v] if p['w'] else 0) - 1 for p in far):+.1f}")
        for p in far[:4]:
            print("  ", V.S.iso(p["t"]), p["game"], p["player"], p["stat"], p["pick"], p["point"], "flagged", p["book"], "at", round(p["d"], 2), "| there", round(1 / p["cost"][v], 2), "fair", p["f"], "5 min later", p["cf"], "won" if p["w"] else "lost")
        V.report("live, no far quotes", [p for p in lv if not (p["cost"].get(v) and p["f"] / p["cost"][v] > 1.5)], [v])
    print()
    for v in V.BOOKS:
        V.report("live, flagged at this book", [p for p in lv if p["book"] == v], [v])
        V.report("live, flagged elsewhere", [p for p in lv if p["book"] != v], [v])
    V.report("live, not at the flagged book", [dict(p, cost={"best other book": min([c for b, c in p["cost"].items() if b in V.BOOKS and b != p["book"]] or [0])}) for p in lv], ["best other book"])


if __name__ == "__main__":
    main()
