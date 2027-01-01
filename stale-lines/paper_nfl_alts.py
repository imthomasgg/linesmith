"""Paper log of NFL alternate lines at BetRivers: receptions, receiving yards and rushing yards, before the game (Thomas,
2026-12-31: "Yes both", to paper-logging them from that weekend's games). No Discord message, no line on the board, nothing
in the main log or its totals; no bets.

Why: a backtest of this season's first 240 games (project folder nfl-alts-pregame/, prices 24 h, 6 h, 3 h, 60 min and 5 min
before kickoff) found no proven edge at the four recommended books, but BetRivers stood out: 688 plays, average CLV +6.8%
(range +5.6 to +8.4), ROI +6.8% (range -7 to +22). It was picked as the best of six books after the results were seen, so
only new games can confirm it. This log is that test.

The rule is the backtest's (locked: a change would start the test over):
- Fair price: the vig-free two-way prices at the exact alternate number from Kalshi, Novig, ProphetX and Pinnacle, averaged
  in log-odds, at least MIN_SHARPS of them, each read in the last MAX_AGE seconds. Never a main line moved to the number:
  in the backtest that lost 8.6% on 3,282 plays.
- Play: a BetRivers alternate (not its own main number, its price read in the last MAX_AGE seconds too) with an EV of 3% to
  25%. One play per player, stat, side and game, the first time it shows, at the best EV then.
- Close: the same average at the same number, as last read before kickoff. It counts when it was read in the last CLOSE_MAX
  seconds before the start; else the play has no CLV.
- Grading is stale_lines.grade() (ESPN, 1 unit; a player who didn't play is void).
The bar: 100 plays with a close and an average CLV whose 95% band is above zero ("beating" on the CLV tab). Passing changes
nothing by itself: alerts at BetRivers are Thomas's call.

Pulls: its own, 6 credits a game (5 books, one region): every 15 min from 24 h before kickoff, every 5 min in the last 3 h,
so about 720 credits a game and 12k a week. Paused below CREDIT_FLOOR credits or when the measured pace passes ALT_CAP: the
alerts come first. These markets stay switched off in the alerts and the main log (stale_lines.OFF_MARKETS).
Runs in its own thread of the scanner (start()). Log: tracking/paper_nfl_alts.csv; the CLV tab shows view() under "Paper
log"; `python paper_nfl_alts.py` prints it."""
import json, math, os, threading, time, traceback
import paper_props
import stale_lines as S

LOG_CSV = os.path.join(S.TRACK, "paper_nfl_alts.csv")
SPORT_KEY, BOOK = "americanfootball_nfl", "betrivers"
SHARPS = ["kalshi", "novig", "prophetx", "pinnacle"]  # Novig, ProphetX and Pinnacle list every number in the main market
STATS = ["player_receptions", "player_reception_yds", "player_rush_yds"]
MARKETS = STATS + [m + "_alternate" for m in STATS]
MIN_SHARPS, MAX_AGE, CLOSE_MAX = 2, 600, 600
EV = (0.03, 0.25)
FROM, NEAR = 24 * 3600, 3 * 3600   # seconds before kickoff: the first pull, and the faster ones
SLOW, FAST = 900, 300              # seconds between a game's pulls before and after NEAR
TICK, SAVE_EVERY = 10, 60
LAST = {}                          # event id -> last pull tried
_t = {"grade": 0.0, "save": 0.0, "paused": -1e18}


def tidy(q):
    """{book: {(stat, player, side, number): (price, read at)}} with one name per player (the books spell some apart) and
    each book's main and alternate markets together, plus BetRivers' alternates by themselves and its own spelling of the
    names. Where a book shows a number twice the main market's price stands, except for BetRivers' alternates."""
    out, alts, own, names = {}, {}, set(), {}
    for b in SHARPS + [BOOK]:
        for (m, player, side, pt), v in (q.get(b) or {}).items():
            if pt is None or pt % 1 == 0 or side not in ("Over", "Under"):  # a whole number can push: no alternate has one
                continue
            stat = m.replace("_alternate", "")
            k = (stat, S.norm(player), side, pt)
            if b != BOOK:
                if m == stat or k not in out.setdefault(b, {}):
                    out.setdefault(b, {})[k] = v
            elif m == stat:
                own.add(k[:2] + (pt,))
            else:
                alts[k], names[k] = v, player
    return out, {k: v for k, v in alts.items() if k[:2] + (k[3],) not in own}, names


def blend(sharp, key, now):
    """(fair chance of a pick, {source: its own fair chance}) from the sources that quote that number both ways. None with
    fewer than MIN_SHARPS."""
    f = {}
    for b in SHARPS:
        p = S.fair1(sharp.get(b), key, now, MAX_AGE)
        if p is not None:
            f[b] = min(max(p, 0.001), 0.999)
    if len(f) < MIN_SHARPS:
        return None, f
    x = sum(math.log(p / (1 - p)) for p in f.values()) / len(f)
    return 1 / (1 + math.exp(-x)), f


def flags(q, now):
    """Every BetRivers alternate that passes the rule in this event's quotes, the best EV first."""
    sharp, alts, names = tidy(q)
    out = []
    for k, (price, up) in alts.items():
        if now - up > MAX_AGE:
            continue
        f, src = blend(sharp, k, now)
        if f is None:
            continue
        e = f * S.dec(price) - 1
        if EV[0] <= e <= EV[1]:
            out.append({"key": k, "player": names[k], "price": price, "fair": f, "ev": e,
                        "confirm": {b: round(100 * (p * S.dec(price) - 1), 1) for b, p in src.items()}})
    return sorted(out, key=lambda x: -x["ev"]), sharp


def see(rows, ev, q, now):
    """Log this game's new plays and refresh the close of the ones already logged. Returns how many are new."""
    if S.ts(ev["commence_time"]) <= now:
        return 0
    found, sharp = flags(q, now)
    who = lambda r: (r["market"], S.norm(r["player"]), r["pick"])
    mine = {who(r): r for r in rows.values() if r["event_id"] == ev["id"]}
    new = 0
    for fl in found:
        stat, player, side, pt = fl["key"]
        r, ev_pct = mine.get((stat, player, side)), round(100 * fl["ev"], 2)
        if r is None:
            i = S.fid(ev["id"], BOOK, (stat + "_alternate", fl["player"], side, pt))
            r = rows[i] = mine[(stat, player, side)] = {
                "id": i, "sport": "NFL", "sport_key": SPORT_KEY, "kind": "prop", "event_id": ev["id"],
                "game": f"{ev['away_team']} @ {ev['home_team']}", "commence": ev["commence_time"], "market": stat,
                "player": fl["player"], "pick": side, "point": pt, "book": BOOK, "price": int(fl["price"]),
                "fair": round(fl["fair"], 4), "ev": ev_pct, "confirm": json.dumps(fl["confirm"]), "first_seen": S.iso(now),
                "polls": 0, "best_price": int(fl["price"]), "best_ev": ev_pct, "link": ""}
            new += 1
        if round(float(r["point"]), 1) != pt:  # another number of the same play
            continue
        r["last_seen"], r["polls"] = S.iso(now), int(r.get("polls") or 0) + 1
        if ev_pct > float(r["best_ev"]):
            r["best_price"], r["best_ev"] = int(fl["price"]), ev_pct
    for (stat, player, side), r in mine.items():
        if r["commence"] != ev["commence_time"] and not r.get("result"):  # moved
            r["commence"] = ev["commence_time"]
        f, _ = blend(sharp, (stat, player, side, round(float(r["point"]), 1)), now)
        if f is not None:
            r["close_fair"], r["close_at"], r["close_point"] = round(f, 4), S.iso(now), r["point"]
            r["clv"] = round(100 * (f * S.dec(float(r["price"])) - 1), 2)
    return new


def due(now):
    """The games to pull now, the soonest kickoff first."""
    out = []
    for e in S.events_list(SPORT_KEY, now, 1800) or []:  # free
        left = S.ts(e["commence_time"]) - now
        if 0 < left <= FROM and now - LAST.get(e["id"], -1e18) >= (FAST if left <= NEAR else SLOW) - 1:
            out.append((left, e["id"], e))
    return [e for _, _, e in sorted(out, key=lambda x: x[:2])]


def paused(now):
    """True while nothing is pulled: few credits left, or the key's measured pace is over ALT_CAP. Logged hourly."""
    if not (S.saver() or S.alt_capped(now)):
        return False
    if now - _t["paused"] >= 3600:
        _t["paused"] = now
        S.log("paper NFL alts: pulls paused to keep credits for the alerts")
    return True


def step(rows, now=None):
    """One pass: the pulls that are due, grading, saving. Returns how many plays are new."""
    fixed, new, touched = now is not None, 0, False
    now = now or time.time()
    todo = due(now)
    for e in [] if todo and paused(now) else todo:
        LAST[e["id"]] = now
        try:  # one game that won't read costs that game
            ev = S.get(f"{SPORT_KEY}/events/{e['id']}/odds", bookmakers=",".join([BOOK] + SHARPS), markets=",".join(MARKETS),
                       oddsFormat="american")
            if ev:
                new += see(rows, ev, S.quotes(ev, "prop", MARKETS), now if fixed else time.time())
                touched = True
        except Exception:
            S.log("paper NFL alts: " + traceback.format_exc().replace("\n", " | "))
    for k in [k for k, t in LAST.items() if t < now - 2 * 86400]:  # games long over
        del LAST[k]
    graded = 0
    if now - _t["grade"] >= S.GRADE_EVERY:
        _t["grade"] = now
        graded = S.grade(rows, now)
    if new or graded or (touched and now - _t["save"] >= SAVE_EVERY):
        _t["save"] = now
        paper_props.save(rows, LOG_CSV)
    if new:
        S.log(f"paper NFL alts: {new} new")
    return new


def loop():
    S._TL.quick = S._TL.paper = True  # short waits; and its pulls don't stand in for the alerts' feed in the health check
    rows = None
    while True:
        try:
            rows = paper_props.load(LOG_CSV) if rows is None else rows
            step(rows)
        except Exception:
            S.log("paper NFL alts crashed: " + traceback.format_exc().replace("\n", " | "))
            time.sleep(60)
        time.sleep(TICK)


def start():
    threading.Thread(target=loop, daemon=True, name="paper_nfl_alts").start()


# ---------------------------------------------------------------- the CLV tab
def closing(r):
    """A play's CLV %, or None: a void, or no close read in the last CLOSE_MAX seconds before the start."""
    if not r.get("close_at") or S.ts(r["commence"]) - S.ts(r["close_at"]) > CLOSE_MAX:
        return None
    return S.play_clv(r)


def view(now=None):
    """One row shaped like clv.market(), for games that have started. Overs only so far (BetRivers lists no alternate
    Unders), so it isn't split by side."""
    import clv
    now = now or time.time()
    done = [r for r in paper_props.load(LOG_CSV).values() if S.ts(r["commence"]) <= now]
    pl = lambda r: clv._f(r.get("profit")) if r.get("result") in ("win", "loss", "push") else None
    return [dict(clv.market("Paper", "BetRivers NFL alts", [(closing(r), pl(r)) for r in done], "clv", "2+ sharp books devigged"),
                 extra=None, note="Receptions, receiving and rushing yards, priced off 2+ sharp books at the same number")]


if __name__ == "__main__":
    for r in view():
        c = r["clv"]
        mean = "" if c["mean"] is None else f"{c['mean']:+.2f}% ({c['lo']} to {c['hi']})"
        print(f"{r['market']} {r['plays']} plays {c['n']} with a close {mean} {r['units']:+.2f}u on {r['graded']} graded, {c['status']}")
