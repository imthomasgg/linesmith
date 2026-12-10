"""Free data for the robustness check: out-of-sample Challenger (Oct 2-9) and ATP/WTA tour matches listed on Kalshi.
Free OddsPapi historical-odds (FanDuel + Pinnacle, one call per match, 5.3 s gap) + Kalshi public trades.
Input out/oos_targets.json. Output out/oos_data.jsonl (resumable). Log out/fetch_oos.log."""
import json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import lowtier as T
import fetch_kalshi as FK

OUTF = os.path.join(HERE, "out", "oos_data.jsonl")
LOGF = os.path.join(HERE, "out", "fetch_oos.log")


def log(s):
    with open(LOGF, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%H:%M:%S')} {s}\n")


def main():
    tg = json.load(open(os.path.join(HERE, "out", "oos_targets.json")))
    done = set()
    if os.path.exists(OUTF):
        for line in open(OUTF, encoding="utf-8"):
            try:
                done.add(json.loads(line)["id"])
            except Exception:
                pass
    todo = [t for t in tg if t["id"] not in done]
    log(f"start {len(todo)} to fetch")
    api = T.Api()
    for k, t in enumerate(todo, 1):
        try:
            hist = T.history(api, t["id"])  # free endpoint only
        except SystemExit as e:
            log(f"stopped: {e}"); break
        except Exception as e:
            log(f"{t['id']} {e}"); continue
        books = {slug: {o: [[int(T.ts(e["createdAt"]).timestamp()), float(e.get("price") or 0), 1 if e.get("active") else 0]
                            for e in v] for o, v in s.items()} for slug, s in hist.items()}
        a = FK.trades(t["m1"], t["t0"] - 24 * 3600, t["t0"])
        b = FK.trades(t["m2"], t["t0"] - 24 * 3600, t["t0"])
        if a is None or b is None:
            continue
        with open(OUTF, "a", encoding="utf-8") as f:
            f.write(json.dumps(t | {"books": books, "t1": a, "t2": b}) + "\n")
        if k % 50 == 0:
            log(f"{k}/{len(todo)}")
    log("done")


if __name__ == "__main__":
    main()
