"""CLV scorecard (Thomas, 2026-12-17): closing-line value on every play and every market, across the trackers.

CLV of a play = the closing fair probability x the decimal price we took - 1, in % (the EV of our price at the close).
Positive means the play beat the close, whatever the result. A void (the player sat) has no CLV: the bet never
stood (Thomas, 2026-12-18); the NBA 3s model already leaves players who didn't play out. What "the close" is, per tracker:
- Stale lines: the sharp book's last devigged fair price before the start (Pinnacle for game lines, FanDuel for props).
- NBA 3s model: the no-vig closing probability at our line (nba-props/nbaprops/grade.py).
- Live favourites: in-game bets have no close, so Kalshi's fair 5 minutes after the bet stands in for it.
- Live props: the same, on our player and exact line (1 or 0 when the Kalshi market had already finished).
The Kalshi paper test is left out: its markets finish at the result, so their last price is the result itself. Late scratch
is gone since 2026-12-28 (Thomas); its alerts stay in tracking/scratch_alerts.csv.

A market is flagged "losing to the close" once it has FLAG_N plays with a close and their average CLV is below 0.
Flag only: nothing is switched off automatically (Thomas decides). view() feeds /api/clv. The stale-line markets he
switched off (stale_lines.OFF_MARKETS; on 2026-12-28 the twenty with a negative ROI here) have no row and count in no
total: their plays are in stale_lines.OFF_CSV.

By side (Thomas, 2026-12-30): a market with Overs and Unders is listed as two rows, one a side, each with its own CLV,
units, ROI and status (by_side()). So each side is flagged on its own plays, and a market whose two sides are only losing
together is still flagged, as a whole (losing()). Moneylines and spreads are split into Favourites and Underdogs the same
way (team_side()), with a soccer market's Draws on a row of their own once it has one; the live favourites are favourites
by their rule and stay one row. The rows in view()'s "markets" stay whole, with the sides inside ("sides"). Alerts go by
side too (below).

Combined P/L (Thomas, 2026-12-21): stale lines, live favourites and live props added together (COMBINED), 1 unit a
play in all three, so the ROI is the total units over the total graded plays.

Discord alerts (Thomas, 2026-12-21): only plays on the alert list (ALERTS, alert_markets.json, by tracker, market and
side as named here) go to Discord; every play is still logged and graded, so the rest keeps building toward FLAG_N. Each
side of a market earns its own place, with FLAG_N+ plays with a close and an average CLV of 0 or more (ready()), whatever
the other side has (Thomas, 2027-01-02: "have each side start when it hits 100. Do this for all markets that have been
split into two sides"). Until that day a market earned it as a whole: those entries have no side and cover both. The
nightly self-audit reads alert_check() (in /api/clv under "alerts"), adds the sides that have earned it (add_alerts())
and asks Thomas about any listed one that is now losing to the close: nothing is taken off the list automatically.
Stale lines and, since 2026-12-22 (Thomas), the two NBA live logs send alerts (ALERT_TRACKERS); the live plays go to a
channel of their own (LIVE_TRACKERS, nba_live_alerts.py). The 3s model sends none. The sides Thomas turned off are not
in the list but in stale_lines.SIDES_OFF and nba_live_alerts.SIDES_OFF (sides_off()), which come first: they aren't up for
adding, and an entry here can't bring one back. The Alerted tab (alerted.py) shows every past play that these rules, as
they are now, let through.

Polymarket check (Thomas, 2026-12-20): stale-line game-line plays split by Polymarket's view at the moment of the flag
(it agrees = +EV at our price too, disagrees, or no quote), from WATCH_SINCE on. Polymarket is watch only in the
scanner (stale_lines.GAME_WATCH): this split is the record that says whether it should ever gate alerts."""
import csv, json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
NBA_PROPS = os.path.join(ROOT, "nba-props")
TENNIS = os.path.join(ROOT, "Model", "tennis-longshots")  # nba_live_fav.py, nba_live_props.py
FLAG_N = 100  # plays with a close before a market is judged
ALERTS = os.path.join(HERE, "alert_markets.json")  # what goes to Discord, by market and side (Thomas, 2026-12-21)
LIVE_TRACKERS = ("NBA live props", "NBA live favourites")  # alerts in their own channel (Thomas, 2026-12-22)
ALERT_TRACKERS = ("Stale lines",) + LIVE_TRACKERS  # the trackers that send Discord alerts

# status: early = fewer than FLAG_N plays with a close; losing = FLAG_N+ and average CLV below 0 (the flag);
# ahead = FLAG_N+ and average at or above 0, but the 95% band still includes 0; beating = band above 0.
ORDER = {"losing": 0, "ahead": 1, "beating": 2, "early": 3}
# a market with plays on one of these is listed by side (Thomas, 2026-12-30); "Draw" has a row only once it has a play
SIDES = (("Over", "Under"), ("Favourite", "Underdog", "Draw"))
NO_SIDES = ("NBA live favourites",)  # the alerting tracker whose market has no sides: always the favourite, by its own rule
SOCCER_EVEN = 0.37  # a team's fair chance in an even soccer game: half of what a typical draw (26%) leaves


def _f(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return None if x != x else x


def stats(xs):
    """CLV of one market's plays (in %): count, mean, 95% band (mean +/- 1.96 standard errors), share that beat the
    close, and the status above."""
    xs = [x for x in (_f(v) for v in xs) if x is not None]
    n = len(xs)
    out = {"n": n, "mean": None, "lo": None, "hi": None, "beat": None, "status": "early", "need": max(0, FLAG_N - n)}
    if not n:
        return out
    m = sum(xs) / n
    out["mean"], out["beat"] = round(m, 2), round(100 * sum(x > 0 for x in xs) / n, 1)
    if n >= 2:
        h = 1.96 * (sum((x - m) ** 2 for x in xs) / (n - 1)) ** 0.5 / n ** 0.5
        out["lo"], out["hi"] = round(m - h, 2), round(m + h, 2)
    if n >= FLAG_N:
        out["status"] = "losing" if m < 0 else "beating" if out["lo"] is not None and m - h > 0 else "ahead"
    return out


def market(tracker, name, plays, tab, close):
    """One scorecard row. plays: [(CLV in % or None, profit in units or None while not graded, the side taken if any)].
    Units are kept to 6 places (the page shows 2) so that combined() adds up to the same total as each tracker's own tab.
    sides: the same numbers for each side (SIDES), both always there once one has a play, plus the plays with no side on
    them, if any, so the sides add up to the row. Empty in a market without sides."""
    def nums(ps):
        g = [p[1] for p in ps if p[1] is not None]
        return {"plays": len(ps), "graded": len(g), "units": round(sum(g), 6),
                "roi": round(100 * sum(g) / len(g), 1) if g else None, "clv": stats([p[0] for p in ps])}
    by, known = {}, {s for g in SIDES for s in g}
    for p in plays:
        by.setdefault(p[2] if len(p) > 2 and p[2] in known else None, []).append(p)
    order = [s for g in SIDES if by.keys() & set(g) for s in g if s != "Draw" or s in by]
    order += [None] if order and None in by else []
    return {"tracker": tracker, "market": name, "tab": tab, "close": close, **nums(plays),
            "sides": [dict(side=s, **nums(by.get(s, []))) for s in order]}


def by_side(row):
    """A row as the CLV tab lists it: one row a side, or the row itself in a market without sides."""
    return [dict(row, **s, sides=[]) for s in row["sides"]] or [row]


def losing(rows):
    """What is flagged as losing to the close: each side on its own plays, and a market as a whole when only its two sides
    together are (each still under FLAG_N, say)."""
    out = []
    for r in rows:
        out += ([x for x in by_side(r) if x["clv"]["status"] == "losing"]
                or ([r] if r["clv"]["status"] == "losing" else []))
    return out


def _path(p):
    if p not in sys.path:
        sys.path.insert(0, p)


def play_side(r):
    """The side a stale-line play counts for and alerts by: Over, Under, Favourite, Underdog or Draw (its pick otherwise)."""
    return team_side(r) or r["pick"]


def team_side(r):
    """The side of a stale-line play on a team: a spread by its number (laying points or getting them, on an alternate line
    too), a moneyline or a pick'em by the sharp book's fair chance when the play was logged. The log has no price for the
    other team, so in soccer, where a favourite can be under 50%, the line is SOCCER_EVEN: a rough one, but it can only be
    wrong in a nearly even game. None for a play that isn't on a team."""
    if r["kind"] != "game" or r["pick"] in SIDES[0]:
        return None
    if r["pick"] == "Draw":
        return "Draw"
    pt, f = _f(r.get("point")), _f(r.get("fair"))
    if pt:
        return "Favourite" if pt < 0 else "Underdog"
    even = SOCCER_EVEN if (r.get("sport_key") or "").startswith("soccer") else 0.5
    return None if f is None else "Favourite" if f >= even else "Underdog"


# ---------------------------------------------------------------- sources
def stale(now):
    import stale_lines as S
    groups = {}
    for r in S.load_log().values():
        if S.ts(r["commence"]) > now:  # pre-game CLV is still moving; it counts once the game starts
            continue
        k = (S.market_name(r), r["kind"])
        p = _f(r.get("profit")) if r.get("result") in ("win", "loss", "push") else None
        groups.setdefault(k, []).append((S.play_clv(r), p, play_side(r)))
    return [market("Stale lines", name, v, "stale/log",
                   "FanDuel devigged" if kind == "prop" else "Pinnacle devigged") for (name, kind), v in groups.items()]


def threes(now):
    _path(NBA_PROPS)
    import paper_view as P
    out = []
    for key, label, _sf, bf, _rule in P.VARIANTS:
        try:
            with open(os.path.join(P.PAPER, bf), encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
        except OSError:
            continue
        plays = [(None if _f(r.get("clv")) is None else 100 * _f(r["clv"]), _f(r.get("pnl_best")), r.get("side"))
                 for r in rows]
        if plays:
            out.append(market("NBA 3PT model", f"3s, {label.lower()}", plays, "nba/threes", "no-vig close"))
    return out


def live(now):
    _path(TENNIS)
    import nba_live_fav as F
    plays = [(None if _f(r.get("edge_5m")) is None else 100 * _f(r["edge_5m"]),
              _f(r.get("pl")) if r.get("result") in ("won", "lost") else None) for r in F.load_rows()]
    return [market(F.TRACKER, F.MARKET, plays, "nba/live", "Kalshi fair 5 min later")] if plays else []


def liveprops(now):
    _path(TENNIS)
    import nba_live_props as L
    by = {}
    for r in L.load_rows():
        by.setdefault(r.get("stat") or "", []).append(
            (None if _f(r.get("edge_5m")) is None or r.get("result") == "void" else 100 * _f(r["edge_5m"]),
             _f(r.get("pl")) if r.get("result") in ("won", "lost") else None, r.get("side")))
    return [market(L.TRACKER, L.market_name(s), plays, "nba/lprops", "Kalshi fair 5 min later")
            for s, plays in by.items()]


COMBINED = ("Stale lines", "NBA live favourites", "NBA live props")


def combined(rows, errors=()):
    """P/L and ROI of the COMBINED trackers added up, from the scorecard rows, with each tracker's share. A tracker
    whose source failed is named under missing, so the total never looks whole when it isn't."""
    by = {t: {"tracker": t, "units": 0.0, "graded": 0} for t in COMBINED}
    for r in rows:
        if r["tracker"] in by:
            by[r["tracker"]]["units"] += r["units"]
            by[r["tracker"]]["graded"] += r["graded"]
    units, graded = sum(b["units"] for b in by.values()), sum(b["graded"] for b in by.values())
    for b in by.values():
        b["roi"] = round(100 * b["units"] / b["graded"], 1) if b["graded"] else None
        b["units"] = round(b["units"], 2)
    return {"units": round(units, 2), "graded": graded, "roi": round(100 * units / graded, 1) if graded else None,
            "by": list(by.values()), "missing": [t for t in COMBINED if any(e.startswith(t + ":") for e in errors)]}


def polymarket(now):
    """Game-line stale-line plays since stale_lines.WATCH_SINCE, by Polymarket's view at the flag: rows as market()."""
    import json
    import stale_lines as S
    since = S.ts(S.WATCH_SINCE)
    groups = {"agrees": [], "disagrees": [], "no quote": []}
    for r in S.load_log().values():
        if r.get("kind") != "game" or S.ts(r["commence"]) > now or S.ts(r["first_seen"]) < since:
            continue
        c = r.get("confirm") or {}
        c = json.loads(c) if isinstance(c, str) else c
        v = _f(c.get("polymarket"))
        k = "no quote" if v is None else "agrees" if v > 0 else "disagrees"
        p = _f(r.get("profit")) if r.get("result") in ("win", "loss", "push") else None
        groups[k].append((S.play_clv(r), p))
    return [dict(market("Stale lines", f"Game lines, Polymarket {k}", v, "stale/log", "Pinnacle devigged"), view=k)
            for k, v in groups.items()]


SOURCES = (("Stale lines", stale), ("NBA 3PT model", threes),
           ("NBA live favourites", live), ("NBA live props", liveprops))


def scorecard(now=None):
    """Every market of every tracker, losing markets (a side of them is enough) first, then the most plays with a close."""
    now = now or time.time()
    rows, errors = [], []
    for name, fn in SOURCES:
        try:
            rows += fn(now)
        except Exception as e:  # one broken tracker must not hide the others
            errors.append(f"{name}: {type(e).__name__}: {e}")
    rows.sort(key=lambda r: (not losing([r]), -r["clv"]["n"], r["tracker"], r["market"]))
    return rows, errors


# ---------------------------------------------------------------- Discord alert list (Thomas, 2026-12-21)
_AL = {"v": (None, frozenset())}  # the last read of the alert list: ((path, mtime), alerting()'s answer), swapped whole


def load_alerts(path=None):
    """The alert list's entries: [{tracker, market, side, added, with_close, clv}]. side: the one side the entry is for; no
    side (or null) for a whole market, both its sides or one without sides. Raises if the file can't be read."""
    with open(path or ALERTS, encoding="utf-8") as f:
        ms = json.load(f)["markets"]
    if not all(isinstance(m.get("tracker"), str) and isinstance(m.get("market"), str) for m in ms):
        raise ValueError("every entry needs a tracker and a market")
    if not all(m.get("side") is None or is_side(m["side"]) for m in ms):
        raise ValueError("a side is one of " + ", ".join(s for g in SIDES for s in g))
    return ms


def is_side(s):
    return any(s in g for g in SIDES)


def entry_key(m):
    return m["tracker"], m["market"], m.get("side")


def alerting(path=None):
    """{(tracker, market, side or None for the whole market)} whose plays go to Discord: ask listed(). Re-read only when the
    file changes (each alert asks). Raises if the file can't be read: the callers then send nothing and log it, never every
    market by default."""
    p = path or ALERTS
    key = (p, os.stat(p).st_mtime_ns)
    seen, on = _AL["v"]  # one read: both scanner threads ask, so the pair is replaced in one step, never cleared
    if seen != key:
        on = frozenset(entry_key(m) for m in load_alerts(p))
        _AL["v"] = (key, on)
    return on


def added(path=None):
    """{(tracker, market, side or None for the whole market): the date (YYYY-MM-DD) its alerts began}, for since(): which
    plays were alerted at the time, for the live plays' 9 AM message, the results graphics and the Alerted tab's "sent"
    mark."""
    return {entry_key(m): m["added"] for m in load_alerts(path)}


def listed(on, tracker, market, side):
    """Whether the alert list (on: alerting()) has a play on this side: an entry for the side, or one for the whole market."""
    return (tracker, market, side) in on or (tracker, market, None) in on


def since(began, tracker, market, side):
    """The date the alerts of this side began (began: added()), "9999" while it isn't listed."""
    return min(began.get((tracker, market, s), "9999") for s in (side, None))


def ready(row):
    """A scorecard row, one side's or a market's without sides, that has earned Discord alerts: FLAG_N+ plays with a close
    and an average CLV of 0 or more."""
    c = row["clv"]
    return c["n"] >= FLAG_N and c["mean"] is not None and c["mean"] >= 0


def judged(row):
    """What the alert list judges one by one in a market: each side's row, or the row itself in a market without sides.
    Plays with no side on them, in a market that has sides, are never judged: an entry for them would cover the whole
    market."""
    return [x for x in by_side(row) if x["side"]] if row["sides"] else [dict(row, side=None)]


def turned_off(off, tracker, market, side):
    """True for a side Thomas turned off (off: sides_off()), by itself, with its market or in the whole tracker."""
    return any(o["tracker"] == tracker and o["market"] in (None, market) and o["side"] in (None, side) for o in off)


def sides_on(on, off, tracker, market):
    """The sides of a market that alert by today's rules (on: alerting(), off: sides_off()): [] when it sends nothing, [None]
    for all of it."""
    if listed(on, tracker, market, None):
        gone = [s for g in SIDES for s in g if turned_off(off, tracker, market, s)]
        if not gone:
            return [None]
        return [s for g in SIDES if gone[0] in g for s in g if s not in gone]
    return [s for g in SIDES for s in g if (tracker, market, s) in on and not turned_off(off, tracker, market, s)]


def alert_check(rows, entries, now=None, sides=()):
    """What the nightly self-audit acts on, side by side (judged()). on: what alerts today, with its numbers; add: the
    sides in the alerting trackers that have earned alerts but aren't listed, as entries ready for add_alerts(); losing:
    the ones on that are now losing to the close (Thomas's call, never removed automatically); missing: listed markets
    the scorecard no longer has (renamed, or their tracker failed to load). sides: sides_off(); a side that is off is in
    none of on, add and losing. One that was listed before stays listed for the record of its past alerts."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    day = datetime.fromtimestamp(now or time.time(), ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
    began, have = {entry_key(m): m.get("added") or "" for m in entries}, {(r["tracker"], r["market"]) for r in rows}
    on, add = [], []
    for r in rows:
        for x in judged(r):
            k = (r["tracker"], r["market"], x["side"])
            if k[0] not in ALERT_TRACKERS or turned_off(sides, *k):
                continue
            e = {"tracker": k[0], "market": k[1], "side": k[2], "with_close": x["clv"]["n"], "clv": x["clv"]["mean"]}
            if listed(began, *k):
                on.append(dict(e, added=since(began, *k), status=x["clv"]["status"]))
            elif ready(x) and (is_side(k[2]) or k[0] in NO_SIDES):
                add.append(dict(e, added=day))
    missing = [{"tracker": t, "market": m, "side": s} for t, m, s in began if (t, m) not in have]
    for t, m in dict.fromkeys((x["tracker"], x["market"]) for x in missing):  # they still alert, without numbers here
        on += [{"tracker": t, "market": m, "side": s, "added": since(began, t, m, s)} for s in sides_on(began, sides, t, m)]
    return {"flag_n": FLAG_N, "trackers": list(ALERT_TRACKERS), "on": on, "add": add,
            "losing": [x for x in on if x.get("status") == "losing"], "missing": missing}


def add_alerts(add, path=None):
    """Append alert_check()'s add entries to the alert list (the nightly self-audit, in its checkout). What is listed
    already is left as it is. An entry has to name its side (null only in NO_SIDES) and show that it met the bar: any
    other, from an older answer or written by hand, is refused. Returns the entries added."""
    p = path or ALERTS
    with open(p, encoding="utf-8") as f:
        d = json.load(f)
    have = {entry_key(m) for m in d["markets"]}
    new = [{k: a[k] for k in ("tracker", "market", "side", "added", "with_close", "clv")} for a in add
           if a["tracker"] in ALERT_TRACKERS and "side" in a
           and (is_side(a["side"]) or a["side"] is None and a["tracker"] in NO_SIDES) and not listed(have, *entry_key(a))
           and (a.get("with_close") or 0) >= FLAG_N and a.get("clv") is not None and a["clv"] >= 0]
    if new:
        d["markets"] += new
        with open(p, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2)
            f.write("\n")
    return new


def live_channel():
    """True once the live plays' own Discord channel is set up (only that: never the webhook itself)."""
    _path(TENNIS)
    import nba_live_alerts
    return bool(nba_live_alerts.webhook())


def sides_off():
    """The sides Thomas turned alerts off for, whatever the alert list says: [{tracker, market, side, since}]; market None
    means every market of the tracker (the live props' Overs), side None the whole market (the live favourites)."""
    _path(TENNIS)
    import nba_live_alerts, stale_lines
    return ([{"tracker": "Stale lines", "market": m, "side": s, "since": d} for (m, s), d in stale_lines.SIDES_OFF.items()]
            + [{"tracker": t, "market": m, "side": s, "since": d} for (t, m, s), d in nba_live_alerts.SIDES_OFF.items()])


def books_off():
    """The books Thomas turned live alerts off for, in every live log: [{book, since}]."""
    _path(TENNIS)
    import nba_live_alerts as A
    return [{"book": A.BOOK.get(b, b), "since": d} for b, d in A.BOOKS_OFF.items()]


def view(now=None):
    now = now or time.time()
    rows, errors = scorecard(now)
    flagged = losing(rows)
    count = {s: sum(x["clv"]["status"] == s for r in rows for x in by_side(r)) for s in ORDER}  # as listed, by side
    count["losing"] = len(flagged)
    try:
        pm = polymarket(now)
    except Exception as e:
        pm = []
        errors.append(f"Polymarket check: {type(e).__name__}: {e}")
    try:
        lc, off, boff = live_channel(), sides_off(), books_off()
    except Exception as e:
        lc, off, boff = None, [], []
        errors.append(f"Live channel: {type(e).__name__}: {e}")
    try:
        al = alert_check(rows, load_alerts(), now, off)
    except Exception as e:
        al = None
        errors.append(f"Alert list: {type(e).__name__}: {e}")
    sent, ready_now = ({entry_key(m) for m in (al or {}).get(k, [])} for k in ("on", "add"))
    for r in rows:  # on: sent to Discord; ready: earned it, added at the next nightly audit; off: building, or turned
        # off; None: no alerts. Each side has its own; a market is on or ready when a side of it is
        say = lambda side: (None if r["tracker"] not in ALERT_TRACKERS or al is None else
                            "on" if (r["tracker"], r["market"], side) in sent else
                            "ready" if (r["tracker"], r["market"], side) in ready_now else "off")
        for s in r["sides"]:
            s["alerts"] = say(s["side"])
        r["alerts"] = next((a for a in ("on", "ready") if a in [s["alerts"] for s in r["sides"]]), say(None))
    try:  # the paper log (Thomas, 2026-12-29): beside the markets, in no total, and never up for alerts
        import paper_corners, paper_nfl_alts, paper_props, paper_sharp_tag
        paper = (paper_props.view(now) + paper_nfl_alts.view(now) + paper_corners.view(now)
                 + paper_sharp_tag.view(now))
    except Exception as e:
        paper = []
        errors.append(f"Paper log: {type(e).__name__}: {e}")
    import stale_lines as S
    return {"flag_n": FLAG_N, "soccer_even": SOCCER_EVEN, "paper": paper, "live_trackers": list(LIVE_TRACKERS), "live_channel": lc, "sides_off": off, "books_off": boff,
            "markets": rows, "losing": flagged, "count": count, "errors": errors,
            "with_close": sum(r["clv"]["n"] for r in rows), "plays": sum(r["plays"] for r in rows),
            "combined": combined(rows, errors), "polymarket": pm, "polymarket_since": S.WATCH_SINCE, "alerts": al}


if __name__ == "__main__":
    if "--alerts" in sys.argv:  # the nightly self-audit's check, as JSON (the same as /api/clv's "alerts")
        rows, errors = scorecard()
        print(json.dumps(dict(alert_check(rows, load_alerts(), sides=sides_off()), errors=errors), indent=2))
    elif "--add-alerts" in sys.argv:  # --add-alerts FILE [--to LIST]: FILE holds /api/clv's answer or its "alerts" part
        arg = lambda k: sys.argv[sys.argv.index(k) + 1] if k in sys.argv else None
        with open(arg("--add-alerts"), encoding="utf-8") as f:
            d = json.load(f)
        d = (d.get("alerts") or d) if isinstance(d, dict) else {}
        print(json.dumps(add_alerts(d.get("add") or [], arg("--to")), indent=2))
    else:
        for r in [x for m in scorecard()[0] for x in by_side(m)]:
            c, name = r["clv"], r["market"] + (f" {r['side']}s" if r.get("side") else "")
            mean = "" if c["mean"] is None else f"{c['mean']:+.2f}%"
            print(f"{r['tracker']:20} {name:28} {c['n']:5} {mean:>8} {c['status']}")
