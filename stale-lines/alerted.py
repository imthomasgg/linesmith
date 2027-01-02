"""The Alerted tab: every past play that fits today's Discord alert rules, stale lines (before the game) and live NBA plays
(Thomas, 2026-12-28: "Replace that tab with a “alerted” tab where only plays that fit the discord alert criteria are
tracked"; it took the place of the NBA late-scratch tab). Read only: it changes no log, rule or alert.

Which plays, since the same day (Thomas: "Remove all plays currently logged on the tab that would not meet the criteria
now"; until then a play counted by the rules of the day of its game):
- Today's rules on every play since SINCE[0], whenever it was logged. They are the alerts' own, never a copy, so a change
  there changes the tab: stale_lines.alerts_now() and nba_live_alerts.alerts_now(), the same calls that decide on a new
  play. Plus the live props log's longest price (MAX_DEC), which it has had only since 2026-12-26. The live check on
  Kalshi's order book, also from that day, can't be redone for older plays.
- The bets a Fanatics play hid from the live alerts before the second log caught them (nba_live_replay.py). They would alert
  now, so they count, though nothing logged them then.
- So this is not the record of what was sent: `sent` says which plays were, by the rules of their day. And the rules were
  chosen after seeing these results, which flatters every play from before the last change (`rules`). Only the plays from
  then on test them, so that day is one of the starts.

1 unit a play at the logged price. CLV: a stale line's against the sharp close, once the game has started; a live play's
against Kalshi's fair 5 minutes later. The two measure different things, so they are never averaged together. The 95% range
on the ROI counts the plays of one game once (nba_live_props.roi_band). A live price can be gone before anyone gets to it,
so the live plays still up have a record of their own (`up`): a prop at the book's next price update, as in the Unders test
(nba_live_replay.looked_at()), a favourite at the check about a minute later (none of those alert since 2026-12-28).
view() feeds /api/alerted; only the dashboard runs this file."""
import os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import clv as C
import stale_lines as S

SINCE = ("2026-12-13", "2026-12-20")  # the records start here (Thomas asked for these two), and at the last change of the rules
KINDS = ("pre", "props", "fav")
ROWS = 3000  # plays in the list, newest first; the figures count every one
RESULT = {"won": "win", "lost": "loss"}  # the live logs' words for the stale lines' ones


def stale(on, added, now):
    """The stale lines that fit, in the one shape this file and the page use."""
    out = []
    for r in S.load_log().values():
        if not S.alerts_now(r, on):
            continue
        name, start = S.market_name(r), S.ts(r["commence"])
        fair = S._f(r.get("fair"))
        out.append({"kind": "pre", "tracker": "Stale lines", "market": name, "at": r["first_seen"], "commence": r["commence"],
                    "day": S.bet_day(start).isoformat(), "game": r["event_id"], "matchup": r["game"],
                    "pick": S.pick_text(r), "book": S.NAMES.get(r["book"], r["book"]), "price": S._f(r["price"]),
                    "to": S.playable(fair, r["kind"]) if fair else None, "edge": S._f(r["ev"]),
                    "clv": S.play_clv(r), "final": start <= now, "result": r.get("result") or "", "pl": S._f(r.get("profit")),
                    "up": None, "sent": S.was_alerted(r, added),
                    "link": (r.get("link") or "") if start > now else ""})  # a started game's slip is no use
    return out


def live(on, added, now):
    """The live plays that fit, in the same shape, one a bet: the log's own first, then the second log's, then the ones
    nothing logged. up: whether it was still up (None when that can't be told, or not yet)."""
    C._path(C.TENNIS)
    import nba_live_alerts as A, nba_live_daily as D, nba_live_fav as F, nba_live_props as N, nba_live_replay as R
    saved, bar = R.load(), {N.TRACKER: N.EDGE, F.TRACKER: F.EDGE}
    found = R.looked_at(saved)
    logged = D.plays()
    for p in logged:
        if p["tracker"] == N.TRACKER:
            p["found"] = found.get("|".join(("second" if p["second"] else "log",) + p["key"][:3]))
    hidden = [dict(D.play(N.TRACKER, r, True), found=r["found"], hidden=True) for r in saved["hidden"].values() if r]
    out, seen = [], set()
    for p in logged + hidden:
        if not p["day"] or p["key"] in seen or not A.alerts_now(p["tracker"], p["market"], p["side"], p["book"], on) \
                or p["tracker"] == N.TRACKER and F.dec(p["price"]) > N.MAX_DEC:
            continue
        seen.add(p["key"])
        if p["tracker"] == N.TRACKER:
            up = None if p["found"] in (None, "none") else p["found"] == "up"
        else:
            up = p["up"] if p["told"] else None
        out.append({"kind": "props" if p["tracker"] == N.TRACKER else "fav", "tracker": p["tracker"], "market": p["market"],
                    "at": p["at"], "commence": p["start"], "day": p["day"], "game": p["game"], "matchup": p["matchup"],
                    "pick": p["pick"], "book": A.BOOK.get(p["book"], p["book"]), "price": p["price"],
                    "to": A.playable(p["fair"], bar[p["tracker"]]) if p["fair"] else None,
                    "edge": None if p["edge"] is None else round(100 * p["edge"], 1), "clv": p["clv"], "final": True,
                    "result": RESULT.get(p["result"], p["result"]), "pl": N._num(p["pl"]), "up": up,
                    "sent": not p.get("hidden") and D.was_alerted(p, added), "link": ""})
    return out


SOURCES = (("Stale lines", stale), ("Live plays", live))


def total(ps):
    """Record, units, ROI and CLV of some plays. open: no result yet. No CLV for more than one kind of play."""
    g = [p for p in ps if p["result"] in ("win", "loss", "push")]
    w, l, d = (sum(p["result"] == k for p in g) for k in ("win", "loss", "push"))
    units, clv = sum(p["pl"] or 0 for p in g), [p["clv"] for p in ps if p["final"] and p["clv"] is not None]
    if len({p["kind"] for p in ps}) > 1:
        clv = []
    return {"n": len(ps), "graded": len(g), "record": f"{w}-{l}" + (f"-{d}" if d else ""), "units": round(units, 2),
            "roi": round(100 * units / len(g), 1) if g else None, "open": sum(not p["result"] for p in ps),
            "void": sum(p["result"] in ("void", "no result") for p in ps), "with_clv": len(clv),
            "clv": round(sum(clv) / len(clv), 2) if clv else None,
            "beat": round(100 * sum(c > 0 for c in clv) / len(clv)) if clv else None}


def band(ps):
    """95% range of the ROI in %, one game counted once; (None, None) with under two graded games."""
    C._path(C.TENNIS)
    import nba_live_props as N
    # roi_band() leaves out what isn't won or lost: a push is graded too, at 0
    return N.roi_band([{"game": p["game"], "pl": p["pl"], "result": "won"} for p in ps if p["result"] in ("win", "loss", "push")])


def summed(ps):
    lo, hi = band(ps)
    return dict(total(ps), roi_lo=lo, roi_hi=hi)


def record(ps, now):
    """Everything the tab shows of one set of plays. up: the ones still up, None for a mix, or when none could be told."""
    day = S.bet_day(now)
    g = sorted((p for p in ps if p["result"] in ("win", "loss", "push")), key=lambda p: (p["commence"], p["at"]))
    told = [p for p in ps if p["up"] is not None] if len({p["kind"] for p in ps}) == 1 else []
    return dict(summed(ps), sent=sum(p["sent"] for p in ps), curve=[round(p["pl"] or 0, 4) for p in g],
                today=dict(total([p for p in ps if p["day"] == day.isoformat()]), label=f"{day:%a %b} {day.day}"),
                up=dict(summed([p for p in told if p["up"]]), told=len(told)) if told else None)


def view(now=None):
    """{starts, by: {start: {views: {all, pre, props, fav}, markets: one row a market that alerts}}, rows, logged, day, rules
    (the day the rules last changed: a side or book turned off, or one added to the list, whose plays until then are what
    got it there), errors, ...}. A log that can't be read is named under errors, so the totals never look
    whole when they aren't."""
    now = now or time.time()
    on, added, plays, errors = C.alerting(), C.added(), [], []
    for name, source in SOURCES:
        try:
            plays += source(on, added, now)
        except Exception as e:
            errors.append(f"{name}: {type(e).__name__}: {e}")
    plays = sorted((p for p in plays if p["day"] >= SINCE[0]), key=lambda p: p["at"], reverse=True)
    sides, books = C.sides_off(), C.books_off()
    rules = max([x["since"] for x in sides + books] + list(added.values()), default=None)
    starts, by = sorted({*SINCE, *([rules] if rules else [])}), {}
    for start in starts:
        since = [p for p in plays if p["day"] >= start]
        markets = []
        for tracker, market in {k[:2] for k in on}:
            alert = C.sides_on(on, sides, tracker, market)
            if not alert:
                continue
            ps = [p for p in since if (p["tracker"], p["market"]) == (tracker, market)]
            markets.append(dict(summed(ps), kind=KINDS[C.ALERT_TRACKERS.index(tracker)], market=market,
                                sides=[s for s in alert if s]))  # the sides that alert, [] for the whole market
        markets.sort(key=lambda m: (KINDS.index(m["kind"]), -m["n"], m["market"]))
        by[start] = {"views": {"all": record(since, now), **{k: record([p for p in since if p["kind"] == k], now) for k in KINDS}},
                     "markets": markets}
    return {"starts": starts, "by": by, "rules": rules, "sides_off": sides, "books_off": books, "need": C.FLAG_N,
            "logged": len(plays), "day": S.bet_day(now).isoformat(), "errors": errors,
            "rows": [dict({k: v for k, v in p.items() if k not in ("tracker", "game", "final")},
                          clv=None if p["clv"] is None else round(p["clv"], 2)) for p in plays[:ROWS]]}
