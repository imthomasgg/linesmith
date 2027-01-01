"""Paper tag on the NBA props the scanner logs: does a sharp average also show an edge? (Thomas, 2027-01-01: "Yes", to
tagging the "no edge" plays on paper.) Tracking only: every play is flagged, alerted, logged and counted as before.

Why: a play's fair price is FanDuel's alone. A backtest of the 1,439 NBA props logged from Dec 13 to 31, 2026 (project
folder sharp-average-props/) priced each one again with an average of other sharp books. The 245 plays with no edge at that
average went 121-124, -5.6% ROI (range -17 to +6) with a CLV of +0.3%; the 892 with one made +8.7% (+3 to +15) with a CLV
of +3.0%. The cut was picked after the results were seen, and the no-edge plays won in the first half and lost in the
second, so only new games can confirm it. This tag is that test.

The rule is the backtest's (locked: a change would start the test over):
- Sharp average: the vig-free two-way prices at the play's exact number from Pinnacle, Novig and ProphetX, each read in the
  last 10 minutes, and the middle of Kalshi's bid and ask when they are MAX_SPREAD or less apart, averaged in log-odds.
  MIN_SHARPS of the four at least. FanDuel is left out: it made the play.
- Tag, when the play is first logged: "edge" when the average makes our price worth 0% or more, "no edge" below 0, "few"
  when there aren't enough sharp prices to say.
The pass mark (also fixed before the first tagged game): judged once, on the first BAR no-edge plays that have a result and
a closing price. verdict() says to leave such plays out only if all three hold: their ROI is below 0, their average CLV is
below CLV_MAX, and the edge plays logged over the same days beat their CLV with the 95% band of the gap above 0. If
the backtest is right that happens about 4 times in 5; if these plays are as good as the rest, almost never. Passing
changes nothing by itself: dropping them is Thomas's call.

How: record() in stale_lines.py puts each newly logged NBA prop, with the quotes it came from, in the queue TAGS. This
file's own thread prices it, so it can't hold up an alert. ProphetX rides in the NBA prop pulls (9 books, still one region, the
same credits; stale_lines.prop_books()) and backs no play. Kalshi is read from its public listing seconds after the play (no account, no key).
Log: tracking/paper_sharp_tag.csv, one row a play under the main log's id; results and closes are read from the main log.
The CLV tab shows view() under "Paper log"; `python paper_sharp_tag.py` prints it."""
import json, math, os, threading, time, traceback, urllib.request
import paper_props
import stale_lines as S

LOG_CSV = os.path.join(S.TRACK, "paper_sharp_tag.csv")
BOOKS = ["pinnacle", "novig", "prophetx"]
SERIES = {"player_points": "KXNBAPTS", "player_rebounds": "KXNBAREB", "player_assists": "KXNBAAST", "player_threes": "KXNBA3PT"}
MIN_SHARPS, MAX_AGE, MAX_SPREAD = 2, 600, 0.05
BAR, CLV_MAX = 300, 1.0          # the pass mark: no-edge plays judged, and the CLV in % they must stay under
COLS = ["id", "first_seen", "event_id", "market", "player", "pick", "point", "book", "price", "ev"] + BOOKS + [
    "kalshi", "kalshi_bid", "kalshi_ask", "kalshi_at", "kalshi_note", "n", "avg", "avg_ev", "tag"]
TICK, CACHE, WAIT = 5, 20, 90    # seconds between passes, a Kalshi listing is reused, and Kalshi is retried for a play
LISTED = {}                      # series -> (read at, its open markets)
TAG_NAMES = {"edge": "NBA props, sharp average agrees", "no edge": "NBA props, no edge at the sharp average",
             "few": "NBA props, too few sharp prices"}


# ---------------------------------------------------------------- Kalshi (public listing, read only)
def listing(series, now):
    """The open markets of one series, read at most CACHE seconds ago; None when Kalshi doesn't answer."""
    import kalshi_bot
    t, ms = LISTED.get(series, (-1e18, None))
    if now - t <= CACHE:
        return ms
    out, cur = [], ""
    for _ in range(5):
        url = f"{kalshi_bot.KB}/markets?series_ticker={series}&status=open&limit=1000" + (f"&cursor={cur}" if cur else "")
        try:
            req = urllib.request.Request(url, headers={"Accept": "application/json",
                                                       "User-Agent": "linesmith paper tracker (read-only)"})
            with urllib.request.urlopen(req, timeout=15) as r:
                d = json.load(r)
            out += S.dicts(d["markets"])
            cur = d.get("cursor")
        except Exception:  # busy or down: the play is tried again next pass
            return None
        if not cur:
            break
    LISTED[series] = (now, out)
    return out


def kalshi(r, now):
    """{kalshi, kalshi_bid, kalshi_ask, kalshi_at, kalshi_note} for one play, None while Kalshi can't be read. kalshi: the
    fair chance of our pick, left out when there is no market at our number or its bid and ask are too far apart."""
    import kalshi_bot
    series = SERIES.get(r["market"])
    ms = listing(series, now) if series else []
    if ms is None:
        return None
    day, who, pt = kalshi_bot.et_day(r["commence"]), S.norm(r["player"]), round(float(r["point"]), 1)
    for m in ms:
        try:
            if (m["event_ticker"].split("-")[1][:7] == day and round(float(m["floor_strike"]), 1) == pt
                    and m.get("strike_type", "greater") == "greater" and S.norm(m["yes_sub_title"].rsplit(":", 1)[0]) == who):
                bid, ask = float(m["yes_bid_dollars"]), float(m["yes_ask_dollars"])
                break
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            continue
    else:
        return {"kalshi_note": "no market"}
    out = {"kalshi_bid": bid, "kalshi_ask": ask, "kalshi_at": S.iso(LISTED[series][0])}
    if not (0 < bid < ask < 1 and round(ask - bid, 4) <= MAX_SPREAD):
        return dict(out, kalshi_note="too wide")
    mid = (bid + ask) / 2
    return dict(out, kalshi=round(mid if r["pick"] == "Over" else 1 - mid, 4), kalshi_note="")


# ---------------------------------------------------------------- the tag
def sharps(q, r, t):
    """{book: its own vig-free chance of the play} at the play's exact number, in the quotes the play came from."""
    key = (r["market"], r["player"], r["pick"], round(float(r["point"]), 1))
    got = {b: S.fair1(q.get(b), key, t, MAX_AGE) for b in BOOKS}
    return {b: round(f, 4) for b, f in got.items() if f is not None and 0.02 < f < 0.98}


def average(fairs):
    """The average of the fair chances in log-odds, None with fewer than MIN_SHARPS."""
    if len(fairs) < MIN_SHARPS:
        return None
    x = sum(math.log(p / (1 - p)) for p in fairs) / len(fairs)
    return 1 / (1 + math.exp(-x))


def tag(r, books, k):
    """The log row of one play. r: its row in the main log; books: sharps(); k: kalshi()."""
    row = {**{c: r.get(c, "") for c in COLS}, **books, **k}
    fairs = [float(row[b]) for b in BOOKS + ["kalshi"] if row[b] != ""]
    f = average(fairs)
    row["n"] = len(fairs)
    if f is None:
        row["tag"] = "few"
    else:
        e = f * S.dec(float(r["price"])) - 1
        row.update(avg=round(f, 4), avg_ev=round(100 * e, 2), tag="edge" if e >= 0 else "no edge")
    return row


def step(rows, waiting, now=None):
    """One pass: price what record() queued. waiting: plays Kalshi hasn't answered for yet. Returns how many were tagged."""
    now = now or time.time()
    while S.TAGS:
        r, q, t = S.TAGS.popleft()
        try:
            waiting.append((r, sharps(q, r, t), t))
        except Exception:  # one play that won't read costs that play
            S.log("sharp tag: " + traceback.format_exc().replace("\n", " | "))
    new, left = 0, []
    for r, books, t in waiting:
        try:
            k = kalshi(r, now)
            if k is None and now - t < WAIT:
                left.append((r, books, t))
                continue
            if r["id"] not in rows:
                rows[r["id"]] = tag(r, books, k or {"kalshi_note": "no answer"})
                new += 1
        except Exception:
            S.log("sharp tag: " + traceback.format_exc().replace("\n", " | "))
    waiting[:] = left
    if new:
        paper_props.save(rows, LOG_CSV, COLS)
    return new


def loop():
    rows, waiting = None, []
    while True:
        try:
            rows = paper_props.load(LOG_CSV) if rows is None else rows
            step(rows, waiting)
        except Exception:
            S.log("sharp tag crashed: " + traceback.format_exc().replace("\n", " | "))
            time.sleep(60)
        time.sleep(TICK)


def start():
    threading.Thread(target=loop, daemon=True, name="paper_sharp_tag").start()


# ---------------------------------------------------------------- the CLV tab
def results(now=None):
    """([(tag, CLV % or None, profit or None)] of the tagged plays whose game has started, in the order they were logged;
    how many NBA props were logged since the first tag without getting one, such as around a restart)."""
    import clv
    now = now or time.time()
    tags, main = paper_props.load(LOG_CSV), S.load_log()
    first = min((r["first_seen"] for r in tags.values()), default=None)
    out = []
    for r in sorted((main[i] for i in tags if i in main), key=lambda r: (r["first_seen"], r["id"])):
        if S.ts(r["commence"]) <= now:
            out.append((tags[r["id"]]["tag"], S.play_clv(r),
                        clv._f(r.get("profit")) if r.get("result") in ("win", "loss", "push") else None))
    missed = sum(r["sport"] == "NBA" and r["kind"] == "prop" and first is not None and r["first_seen"] >= first and i not in tags
                 for i, r in main.items())
    return out, missed


def verdict(plays):
    """The pass mark above: None until BAR no-edge plays have a result and a close, then {drop, roi, clv, gap, lo, hi} on
    the first BAR of them and the edge plays logged before the last of those: plays logged later don't move it."""
    full = [(i, p) for i, p in enumerate(plays) if p[1] is not None and p[2] is not None]
    no = [(i, p) for i, p in full if p[0] == "no edge"][:BAR]
    if len(no) < BAR:
        return None
    yes = [p for i, p in full if p[0] == "edge" and i < no[-1][0]]
    no = [p for _, p in no]
    mean = lambda xs: sum(xs) / len(xs)
    var = lambda xs: sum((x - mean(xs)) ** 2 for x in xs) / (len(xs) - 1) / len(xs)
    roi, c = 100 * mean([p[2] for p in no]), mean([p[1] for p in no])
    if len(yes) < 2:
        return {"drop": False, "roi": round(roi, 1), "clv": round(c, 2), "gap": None, "lo": None, "hi": None}
    gap = mean([p[1] for p in yes]) - c
    h = 1.96 * (var([p[1] for p in yes]) + var([p[1] for p in no])) ** 0.5
    return {"drop": roi < 0 and c < CLV_MAX and gap - h > 0, "roi": round(roi, 1), "clv": round(c, 2), "gap": round(gap, 2),
            "lo": round(gap - h, 2), "hi": round(gap + h, 2)}


def view(now=None):
    """One row per tag, shaped like clv.market(). bar: the plays a row needs before it is judged, 0 for never."""
    import clv
    plays, missed = results(now)
    v = verdict(plays)
    note = {"edge": "2+ sharp sources also show our price at 0% or better",
            "no edge": f"Judged at {BAR} plays with a close" if v is None else
                       f"Judged at {BAR}: " + ("leave them out, they failed all three checks" if v["drop"] else "no case for leaving them out"),
            "few": "Fewer than 2 sharp sources at our number" + (f"; {missed} more not tagged" if missed else "")}
    return [dict(clv.market("Paper", name, [(c, p) for t, c, p in plays if t == k], "clv", "FanDuel devigged"), extra=None,
                 note=note[k], bar=BAR if k == "no edge" else 0) for k, name in TAG_NAMES.items()]


if __name__ == "__main__":
    for r in view():
        c = r["clv"]
        mean = "" if c["mean"] is None else f"{c['mean']:+.2f}% ({c['lo']} to {c['hi']})"
        print(f"{r['market']:42} {r['plays']:5} plays {c['n']:5} with a close {mean} {r['units']:+.2f}u on {r['graded']} graded | {r['note']}")
    print("verdict:", verdict(results()[0]))
