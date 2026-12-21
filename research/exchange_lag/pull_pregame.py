"""Pre-game snapshots for the exchange-lag test: Pinnacle, the four recommended US books, Kalshi and Polymarket in one
Odds API historical call (9 books = 1 region), moneylines only, every STEP minutes in the WINDOW minutes before each
game's start. Credits go through research/odds_budget.Budget (25,000 a run at most).

Usage: python pull_pregame.py plan               # schedule only (1 credit a day a sport) and the credit estimate
       python pull_pregame.py pull [cap]         # pulls the snapshots, resumable; writes OUT/snaps_<sport>.jsonl.gz
"""
import gzip, json, os, sys, time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "research"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from odds_budget import Budget, Stop  # noqa: E402

OUT = os.environ.get("XLAG_OUT", "/mnt/project-files/exchange-lag/data")
BOOKS = "pinnacle,kalshi,polymarket,polymarket_us,fanduel,draftkings,fanatics,williamhill_us,novig"
# sport key: (first day, last day, step minutes, window minutes before the start)
PLAN = {"basketball_nba": ("2026-12-07", "2026-12-20", 5, 120),
        "icehockey_nhl": ("2026-12-07", "2026-12-20", 10, 120),
        "basketball_ncaab": ("2026-12-14", "2026-12-20", 10, 120),
        "americanfootball_nfl": ("2026-12-07", "2026-12-20", 10, 120)}


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def schedule(B, sport, d0, d1):
    path = os.path.join(OUT, f"events_{sport}.json")
    if os.path.exists(path):
        return json.load(open(path))
    ev = {}
    day = datetime.fromisoformat(d0).replace(tzinfo=timezone.utc)
    end = datetime.fromisoformat(d1).replace(tzinfo=timezone.utc)
    while day <= end:
        d = B.get(f"/historical/sports/{sport}/events", cost=1, date=iso((day + timedelta(hours=15)).timestamp()))
        for e in (d or {}).get("data") or []:
            ev[e["id"]] = {"id": e["id"], "home": e["home_team"], "away": e["away_team"], "commence": e["commence_time"]}
        day += timedelta(days=1)
    json.dump(ev, open(path, "w"))
    return ev


def grid(ev, d0, d1, step, window):
    lo = datetime.fromisoformat(d0).replace(tzinfo=timezone.utc).timestamp() + 12 * 3600
    hi = datetime.fromisoformat(d1).replace(tzinfo=timezone.utc).timestamp() + 36 * 3600
    times = set()
    for e in ev.values():
        c = ts(e["commence"])
        if not (lo <= c < hi):
            continue
        t = (c // (step * 60)) * step * 60
        while t >= c - window * 60:
            times.add(int(t)); t -= step * 60
    return sorted(times)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "plan"
    os.makedirs(OUT, exist_ok=True)
    B = Budget(cap=int(sys.argv[2]) if len(sys.argv) > 2 else None)
    plans = {}
    only = [x for x in os.environ.get("XLAG_SPORTS", "").split(",") if x]
    for sport, (d0, d1, step, window) in PLAN.items():
        if only and sport not in only:
            continue
        ev = schedule(B, sport, d0, d1)
        times = grid(ev, d0, d1, step, window)
        plans[sport] = times
        print(f"{sport}: {len(ev)} events listed, {len(times)} snapshots, {10 * len(times)} credits")
    print("total snapshot credits:", 10 * sum(len(v) for v in plans.values()), "|", B.note())
    if cmd != "pull":
        return
    try:
        for sport, times in plans.items():
            path = os.path.join(OUT, f"snaps_{sport}.jsonl.gz")
            done = set()
            if os.path.exists(path):
                with gzip.open(path, "rt") as f:
                    done = {json.loads(x)["at"] for x in f if x.strip()}
            todo = [t for t in times if iso(t) not in done]
            print(sport, len(todo), "to pull", flush=True)
            for i, t in enumerate(todo):
                d = B.get(f"/historical/sports/{sport}/odds", cost=10, date=iso(t), bookmakers=BOOKS, markets="h2h",
                          oddsFormat="decimal")
                if d is None:
                    continue
                with gzip.open(path, "at") as f:
                    f.write(json.dumps({"at": iso(t), "snap": d.get("timestamp"), "data": d.get("data") or []},
                                       separators=(",", ":")) + "\n")
                if i % 50 == 0:
                    print(f"  {sport} {i}/{len(todo)} {B.note()}", flush=True)
    except Stop as e:
        print("budget stop:", e)
    print(B.note())


if __name__ == "__main__":
    main()
