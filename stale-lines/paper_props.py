"""Paper log of props at books and in markets the alerts don't cover (Thomas, 2026-12-29: "Paper logs only"). No Discord
message, no line on the board, nothing in the main log or its totals; no bets.

Why: a backtest of past prices (Dec 28, project folder expansion-research/: 213 NBA, WNBA and MLB games, one look at each)
found plays at other books, some of them not at the four recommended ones (BetRivers: 34, average CLV +4.9%; theScore Bet:
6, +0.5%), and a few in NBA combo props (14 plays, average CLV +3.1%, range +0.3 to +5.1). Too few to bet on: this log
finds out. BetMGM is left out (Thomas), and bet365 isn't in the Odds API's feed.

Two parts, both on the scanner's own prop rule (scan_event(): FanDuel devigged as the fair price, Pinnacle or Novig also
+EV, EV of 3% to 25%):
- Books (stale_lines.PAPER_BOOKS): every prop the scanner pulls anyway, at the paper books. They ride in the same pulls (8
  books, still one region), so they cost no credits. Both loops only put what they pulled in a queue (stale_lines.PAPER):
  nothing here can hold up or lose an alert.
- Combos (COMBOS): points + assists, points + rebounds, rebounds + assists in the NBA, at the recommended and the paper
  books. A pull of their own, 3 credits a game: every COMBO_HOT s in the last HOT_HOURS, every 5 min from PROPS_HOURS
  before the start, about 720 credits a game and 165k a month. Paused below CREDIT_FLOOR credits, or when the measured pace
  passes ALT_CAP: the alerts come first.

One row per play and book, the first time that book shows it (the bar is judged book by book), so the same play can be
here at two books. The close is FanDuel's last fair price before the start, moved to our number once FanDuel left it;
grading is stale_lines.grade() (ESPN, 1 unit). The bar: 100 plays with a close and an average CLV of 0 or more, Overs and
Unders counted together (the alerts judge each side by itself since 2027-01-02). Passing it changes nothing by itself: adding a book or a market to the alerts is Thomas's call.
Runs in its own thread of the scanner (start()). Log: tracking/paper_props.csv. The CLV tab shows view();
`python paper_props.py` prints it."""
import csv, json, os, threading, time, traceback
import stale_lines as S

LOG_CSV = os.path.join(S.TRACK, "paper_props.csv")
COMBOS = {"basketball_nba": {"player_points_assists": "Pts+Ast", "player_points_rebounds": "Pts+Reb",
                             "player_rebounds_assists": "Reb+Ast"}}
COMBO_NAMES = {m: n for c in COMBOS.values() for m, n in c.items()}
COMBO_HOT = 60    # seconds between combo pulls of a game within HOT_HOURS of its start (S.EVERY before that)
TICK = 5          # seconds between passes
SAVE_EVERY = 60   # a new play is saved at once; fresher closes at most this often
LAST = {}         # event id -> last combo pull tried
_t = {"grade": 0.0, "save": 0.0, "paused": -1e18}


def load(path=None):
    """The log as {id: row}. path: another paper log of the same columns (paper_nfl_alts.py)."""
    path = path or LOG_CSV
    if not os.path.exists(path):
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        return {r["id"]: r for r in csv.DictReader(f)}


def save(rows, path=None, cols=None):
    """cols: a log with columns of its own beside S.COLS (paper_corners.py)."""
    path, cols = path or LOG_CSV, cols or S.COLS
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in sorted(rows.values(), key=lambda r: r["first_seen"]):
            w.writerow({c: r.get(c, "") for c in cols})
    os.replace(tmp, path)


def see(rows, ev, sport, q, now, targets):
    """Log this event's new plays at `targets` and refresh the close of the ones already logged. Returns how many are new."""
    if S.ts(ev["commence_time"]) <= now:
        return 0
    q = dict(q, _links={}, _pages={})  # no alert, so no bet slip links
    # the scanner's own rule, its 10-minute limit on the book's price included (Thomas, 2026-12-30). For one day this log
    # took a price of any age, on the belief that the feed reads BetRivers every 8-15 minutes: that was measured during
    # games. Before them it reads it like the others: median 0.3 min, none of 515 over 5 (project folder betrivers-check/)
    flags, _ = S.scan_event(ev, "prop", now, targets, q=q)
    seen = {(r["book"],) + S.play(r) for r in rows.values() if r["event_id"] == ev["id"]}
    new = 0
    for fl in sorted(flags, key=lambda f: -f["ev"]):  # the same play at two numbers of one book: the best price
        if (sport, fl["market"]) in S.OFF_MARKETS:
            continue
        i, k = S.fid(ev["id"], fl["book"], fl["key"]), (fl["book"],) + S.play({"event_id": ev["id"], **fl})
        r = rows.get(i)
        if r is None:
            if k in seen:
                continue
            ev_pct = round(100 * fl["ev"], 2)
            r = rows[i] = {"id": i, "sport": sport, "sport_key": "", "kind": "prop", "event_id": ev["id"],
                           "game": f"{ev['away_team']} @ {ev['home_team']}", "commence": ev["commence_time"],
                           "market": fl["market"], "player": fl["player"], "pick": fl["pick"], "point": fl["point"],
                           "book": fl["book"], "price": int(fl["price"]), "fair": round(fl["fair"], 4), "ev": ev_pct,
                           "confirm": json.dumps(fl["confirm"]), "first_seen": S.iso(now), "polls": 0,
                           "best_price": int(fl["price"]), "best_ev": ev_pct, "link": ""}
            seen.add(k)
            new += 1
        r["last_seen"], r["polls"] = S.iso(now), int(r.get("polls") or 0) + 1
        if 100 * fl["ev"] > float(r["best_ev"]):
            r["best_price"], r["best_ev"] = int(fl["price"]), round(100 * fl["ev"], 2)
    for r in rows.values():  # the latest fair price stands as the close until the start, as in the main log (record())
        if r["event_id"] != ev["id"]:
            continue
        if r["commence"] != ev["commence_time"] and not r.get("result"):  # delayed or moved
            r["commence"] = ev["commence_time"]
        key = (r["market"], r["player"], r["pick"], round(float(r["point"]), 1))
        f, at = S.fair(q.get(S.PROP_SHARP), key), key[3]
        if f is None:
            f, at = S.prop_close(q.get(S.PROP_SHARP), key, r["sport"])
        if f is not None:
            r["close_fair"], r["close_at"], r["close_point"] = round(f, 4), S.iso(now), at
            r["clv"] = round(100 * (f * S.dec(float(r["price"])) - 1), 2)
    return new


def paused(now):
    """True while the combos aren't pulled: few credits left, or the key's measured pace is over ALT_CAP. Logged hourly."""
    if not (S.saver() or S.alt_capped(now)):
        return False
    if now - _t["paused"] >= 3600:
        _t["paused"] = now
        S.log("paper props: combo pulls paused to keep credits for the alerts")
    return True


def combos_due(now):
    """[(sport key, event)] whose combos are due, the soonest start first."""
    out = []
    for sk in COMBOS:
        for e in (S.EVENTS.get(sk) or (0, []))[1] or []:  # the free events list the 5-minute poll reads
            left = S.ts(e["commence_time"]) - now
            if 0 < left <= S.PROPS_HOURS * 3600:
                every = COMBO_HOT if left <= S.HOT_HOURS * 3600 else S.EVERY
                if now - LAST.get(e["id"], -1e18) >= every - 1:
                    out.append((left, sk, e))
    return [(sk, e) for _, sk, e in sorted(out, key=lambda x: x[0])]


def step(rows, now=None):
    """One pass: what the two loops queued, the combo pulls that are due, grading. Returns how many plays are new."""
    fixed, new, touched = now is not None, 0, False
    now = now or time.time()

    def take(*a):
        nonlocal new, touched
        try:
            new += see(rows, *a)
            touched = True
        except Exception:  # one event that won't read costs that event
            S.log("paper props: " + traceback.format_exc().replace("\n", " | "))

    while S.PAPER:
        ev, sport, q, t = S.PAPER.popleft()
        take(ev, sport, q, t, S.PAPER_BOOKS)
    due = combos_due(now)
    for sk, e in [] if due and paused(now) else due:
        LAST[e["id"]] = now
        ev = S.get(f"{sk}/events/{e['id']}/odds", bookmakers=",".join(S.PROP_BOOKS), markets=",".join(COMBOS[sk]),
                   oddsFormat="american")
        if ev:
            take(ev, S.PROPS[sk]["sport"], S.quotes(ev, "prop", COMBOS[sk]), now if fixed else time.time(),
                 S.TARGETS + S.PAPER_BOOKS)
    if len(LAST) > 500:  # games long over
        for k in [k for k, t in LAST.items() if t < now - 86400]:
            del LAST[k]
    graded = 0
    if now - _t["grade"] >= S.GRADE_EVERY:
        _t["grade"] = now
        graded = S.grade(rows, now)
    if new or graded or (touched and now - _t["save"] >= SAVE_EVERY):
        _t["save"] = now
        save(rows)
    if new:
        S.log(f"paper props: {new} new")
    return new


def loop():
    S._TL.quick = S._TL.paper = True  # short waits; and its pulls don't stand in for the alerts' feed in the health check
    rows = None
    while True:
        try:
            rows = load() if rows is None else rows
            step(rows)
        except Exception:
            S.log("paper props crashed: " + traceback.format_exc().replace("\n", " | "))
            time.sleep(60)
        time.sleep(TICK)


def start():
    threading.Thread(target=loop, daemon=True, name="paper_props").start()


# ---------------------------------------------------------------- the CLV tab
def view(now=None):
    """One row per paper book and per combo, shaped like clv.market(), for games that have started. extra: the plays the
    main log never had, so ones the recommended books didn't show. A combo row counts a play once, at the first book.
    The page lists each row by side (clv.by_side()); the bar is still judged on both sides together."""
    import clv
    now = now or time.time()
    done = sorted((r for r in load().values() if S.ts(r["commence"]) <= now), key=lambda r: r["first_seen"])
    ours = {S.play(r) for r in S.load_log().values()}
    pl = lambda r: clv._f(r.get("profit")) if r.get("result") in ("win", "loss", "push") else None

    def row(name, rs, book=False):
        new = lambda rs: sum(S.play(r) not in ours for r in rs) if book else None
        m = dict(clv.market("Paper", name, [(S.play_clv(r), pl(r), r["pick"]) for r in rs], "clv", "FanDuel devigged"),
                 extra=new(rs))
        for s in m["sides"]:
            s["extra"] = new([r for r in rs if r["pick"] == s["side"]])
        return m

    out = []
    for b in S.PAPER_BOOKS:
        out.append(row(S.NAMES.get(b, b), [r for r in done if r["book"] == b and r["market"] not in COMBO_NAMES], True))
    for m, name in COMBO_NAMES.items():
        first = {}
        for r in done:
            if r["market"] == m:
                first.setdefault(S.play(r), r)
        out.append(row(f"NBA {name}", list(first.values())))
    return out


if __name__ == "__main__":
    for r in view():
        c = r["clv"]
        mean = "" if c["mean"] is None else f"{c['mean']:+.2f}%"
        print(f"{r['market']:16} {r['plays']:5} plays {c['n']:5} with a close {mean:>8} {r['units']:+8.2f}u {c['status']}")
