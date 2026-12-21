"""Shadow test: prop flags priced off Pinnacle, each paired with one random play (Thomas, 2026-12-16). Paper only.

Why: an offline backtest (NBA 3s and assists, 2023-26, outside-box/idea8-random-control) found that prop flags priced
off FanDuel did not beat random plays, while the same rule priced off Pinnacle beat them by about 7 points of ROI.
This checks that live, at the 5-minute scanner's timing, without changing any alert, the board or the main log.

Each poll, for every pre-game prop event the scanner already pulled (no extra API credits):
- Flag: a FanDuel, DraftKings or Fanatics price with EV of MIN_EV["prop"] to MAX_EV against Pinnacle's devigged price
  at the same line (same fair() as the scanner, including the overround and 1-hour age checks).
- Control: one random unflagged price from the same poll at the same book, market and side (Over/Under), within
  CTRL_WIN decimal odds of the flag and with a Pinnacle fair price too. Picked at random, never by EV.
- Only the first sighting of a play (game, market, player, side) is logged, as flag or control, never both.
- Pinnacle's fair price is refreshed every poll until the start, so CLV is against Pinnacle's close. Once Pinnacle
  moves off our number, its nearest line is moved to ours (stale_lines.prop_close). Voids are left out of CLV.
- Graded with stale_lines.grade() (ESPN box scores, 1 unit at the logged price).
Log: tracking/shadow_pin.csv. `python shadow_pin.py` prints flags vs controls."""
import csv, json, os, random, sys, time
import stale_lines as sl

SHARP = "pinnacle"
BOOKS = ["fanduel", "draftkings", "fanatics"]
CTRL_WIN = 0.08   # control within 0.08 decimal odds of its flag (about -110 vs -122), as in the backtest
LOG_CSV = os.path.join(sl.TRACK, "shadow_pin.csv")
COLS = sl.COLS + ["role", "pair"]
RNG = random.Random()
_last_grade = [0.0]


def load():
    if not os.path.exists(LOG_CSV):
        return {}
    with open(LOG_CSV, newline="", encoding="utf-8") as f:
        return {r["id"]: r for r in csv.DictReader(f)}


def save(rows):
    os.makedirs(os.path.dirname(LOG_CSV), exist_ok=True)
    tmp = LOG_CSV + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        for r in sorted(rows.values(), key=lambda r: (r["first_seen"], r["role"] != "flag")):
            w.writerow({c: r.get(c, "") for c in COLS})
    os.replace(tmp, LOG_CSV)


def candidates(ev, q, now):
    """Every target-book quote with a Pinnacle fair price: (book, key, price, fair, ev)."""
    out = []
    for book in BOOKS:
        for key, (price, _) in q.get(book, {}).items():
            if key[2] not in ("Over", "Under"):
                continue
            f = sl.fair(q.get(SHARP), key, now)
            if f is not None:
                out.append((book, key, price, f, f * sl.dec(price) - 1))
    return out


def row(ev, sport, c, role, pair, now):
    book, (mkt, player, name, pt), price, f, e = c
    return {"id": sl.fid(ev["id"], book, c[1]), "sport": sport, "kind": "prop", "event_id": ev["id"],
            "game": f"{ev['away_team']} @ {ev['home_team']}", "commence": ev["commence_time"], "market": mkt,
            "player": player, "pick": name, "point": "" if pt is None else pt, "book": book, "price": int(price),
            "fair": round(f, 4), "ev": round(100 * e, 2), "confirm": "{}", "first_seen": sl.iso(now),
            "last_seen": sl.iso(now), "polls": 1, "best_price": int(price), "best_ev": round(100 * e, 2),
            "link": "", "role": role, "pair": pair}


def run(scanned, now, rows=None):
    """scanned: stale_lines.poll()'s list of (event, sport, kind, quotes). Returns (new flags, new controls)."""
    rows = load() if rows is None else rows
    seen = {(r["event_id"], r["market"], r["player"], r["pick"]) for r in rows.values()}
    flags, pool = [], []
    props = [(ev, sport, q) for ev, sport, kind, q in scanned if kind == "prop" and sl.ts(ev["commence_time"]) > now]
    for ev, sport, q in props:
        for c in candidates(ev, q, now):
            p = (ev["id"], c[1][0], c[1][1], c[1][2])
            if sl.MIN_EV["prop"] <= c[4] <= sl.MAX_EV:
                flags.append((ev, sport, c, p))
            elif c[4] < sl.MIN_EV["prop"]:
                pool.append((ev, sport, c, p))
    flagged = {p for *_, p in flags}
    pool = [x for x in pool if x[3] not in flagged and x[3] not in seen]
    nf = nc = 0
    for ev, sport, c, p in sorted(flags, key=lambda x: -x[2][4]):  # same play at two books: log the best price
        if p in seen:
            continue
        seen.add(p)
        fr = row(ev, sport, c, "flag", "", now)
        rows[fr["id"]] = fr
        nf += 1
        book, key, price = c[0], c[1], c[2]
        match = [x for x in pool if x[3] not in seen and x[2][0] == book and x[2][1][0] == key[0]
                 and x[2][1][2] == key[2] and abs(sl.dec(x[2][2]) - sl.dec(price)) <= CTRL_WIN]
        if match:
            m = RNG.choice(match)
            seen.add(m[3])
            cr = row(m[0], m[1], m[2], "control", fr["id"], now)
            rows[cr["id"]] = cr
            fr["pair"] = cr["id"]
            nc += 1
    for ev, sport, q in props:  # refresh Pinnacle's fair for this event's logged rows: the last one is the close
        for r in rows.values():
            if r["event_id"] != ev["id"]:
                continue
            if r["commence"] != ev["commence_time"] and not r.get("result"):  # delayed or moved, as in the main log
                r["commence"] = ev["commence_time"]
            pt = None if r["point"] in ("", None) else round(float(r["point"]), 1)
            key = (r["market"], r["player"], r["pick"], pt)
            f, at = sl.fair(q.get(SHARP), key), pt
            if f is None:  # Pinnacle moved off our number: its nearest line, moved to ours (as the main log does)
                f, at = sl.prop_close(q.get(SHARP), key, r["sport"])
            if f is not None:
                r["close_fair"], r["close_at"] = round(f, 4), sl.iso(now)
                r["close_point"] = "" if at is None else at
                r["clv"] = round(100 * (f * sl.dec(float(r["price"])) - 1), 2)
    if now - _last_grade[0] > sl.GRADE_EVERY:
        _last_grade[0] = now
        sl.grade(rows, now)
    save(rows)
    if nf:
        sl.log(f"shadow (Pinnacle fair): {nf} flags, {nc} controls")
    return nf, nc


def summary(rows=None):
    rows = load() if rows is None else rows
    out = {}
    for role in ("flag", "control"):
        rs = [r for r in rows.values() if r["role"] == role]
        g = [r for r in rs if r.get("result") in ("win", "loss", "push")]
        cl = [c for c in map(sl.play_clv, rs) if c is not None]  # a void (the player sat) is no bet
        units = sum(float(r["profit"]) for r in g)
        out[role] = {"logged": len(rs), "graded": len(g), "wins": sum(r["result"] == "win" for r in g),
                     "units": round(units, 2), "roi": round(100 * units / len(g), 1) if g else None,
                     "clv": round(sum(cl) / len(cl), 2) if cl else None}
    return out


if __name__ == "__main__":
    print(json.dumps(summary(), indent=2))
