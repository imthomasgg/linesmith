"""Pull in-play NFL prop snapshots (main and alternate lines) from the Odds API history. Resumable.
Credits: the research rules in research/odds_budget.py. Thomas approved this pull on 2026-12-25 (224 games, about
360,000 credits), so it was run once with RESEARCH_CREDITS=360000; without that it stops at 25,000 a run.
Per game: one snapshot 10 minutes before kickoff, then every 10 minutes to kickoff + 190. 80 credits a snapshot.
Usage: python pull.py OUTDIR FIRST_WEDNESDAY WEEKS CAP   (weeks run Wednesday to Tuesday, newest pulled first)"""
import gzip, json, os, sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # research/
from odds_budget import Budget, Stop

SPORT = "americanfootball_nfl"
BOOKS = "fanduel,draftkings,fanatics,novig,pinnacle,betmgm,williamhill_us,espnbet,hardrockbet,betrivers"
STATS = ["player_pass_yds", "player_rush_yds", "player_reception_yds", "player_receptions"]
MARKETS = ",".join(STATS + [s + "_alternate" for s in STATS])
OFFSETS = [-10] + list(range(10, 191, 10))
COST = 80
iso = lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ")
parse = lambda s: datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def main():
    out, first, weeks, cap = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
    os.makedirs(out, exist_ok=True)
    bud = Budget(cap=cap)
    state = {"stop": False, "n": 0}

    def get(path, cost, **q):
        if state["stop"]:
            return None
        try:
            return bud.get(path, cost=cost, **q)
        except Stop as e:
            if not state["stop"]:
                print("stopping:", e, flush=True)
            state["stop"] = True

    ef = os.path.join(out, "events.json")
    if os.path.exists(ef):
        events = json.load(open(ef))
    else:
        events, now = {}, datetime.now(timezone.utc)
        for w in range(weeks):
            a = parse(first + "T12:00:00Z") + timedelta(days=7 * w)
            # a Wednesday and a Sunday list, so a game moved during the week is still found; the later list wins
            for at in (a, a + timedelta(days=4)):
                r = get(f"/historical/sports/{SPORT}/events", 1, date=iso(min(at, now - timedelta(hours=1))))
                for e in (r or {}).get("data", []):
                    t = parse(e["commence_time"])
                    if a <= t < a + timedelta(days=7) and t < now - timedelta(hours=5):
                        events[e["id"]] = dict(e, week=w + 1)
        json.dump(events, open(ef, "w"))
    games = sorted(events.values(), key=lambda e: e["commence_time"], reverse=True)
    print(len(games), "games", flush=True)

    def game(e):
        f = os.path.join(out, e["id"] + ".jsonl.gz")
        if os.path.exists(f) or state["stop"]:
            return
        rows, empty = [], 0
        for off in OFFSETS:
            d = get(f"/historical/sports/{SPORT}/events/{e['id']}/odds", COST,
                    date=iso(parse(e["commence_time"]) + timedelta(minutes=off)), regions="us", markets=MARKETS,
                    oddsFormat="decimal", bookmakers=BOOKS)
            if state["stop"]:
                return  # never write a partial game
            bk = ((d or {}).get("data") or {}).get("bookmakers", [])
            if bk:
                rows.append({"off": off, "snap": d["timestamp"], "commence": d["data"]["commence_time"], "books": bk})
            empty = 0 if bk else empty + 1
            if off >= 160 and empty >= 2:
                break
        with gzip.open(f + ".tmp", "wt") as g:
            for r in rows:
                g.write(json.dumps(r) + "\n")
        os.replace(f + ".tmp", f)
        state["n"] += 1
        if state["n"] % 10 == 0:
            print(state["n"], "games", bud.note(), flush=True)

    with ThreadPoolExecutor(8) as ex:
        list(ex.map(game, games))
    print("done", state, bud.note(), flush=True)


if __name__ == "__main__":
    main()
