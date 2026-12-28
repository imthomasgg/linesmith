"""The Alerted tab (Thomas, 2026-12-28: "Replace that tab with a “alerted” tab where only plays that fit the discord alert
criteria are tracked"; it took the place of the NBA late-scratch tab). The record of the plays that went to Discord, stale
lines (before the game) and live NBA plays, each on its own and together. Read only: it changes no log, rule or alert.

Which plays: the alerts' own rules, never a copy of them, so a change there shows here by itself.
- Stale lines: stale_lines.was_alerted(). Live plays: nba_live_daily.was_alerted(), as in the 9 AM message of the live
  channel, with the bets alerted at a second book (nba_live_props.py, SECOND LOG).
- A play counts by the rules of the day its game was played: its market was on the alert list by then (`added` in
  alert_markets.json) and its side and book weren't off. So the record is what was alerted at the time. Plays from before
  their market joined the list don't count (they are why it joined, so counting them would flatter the record), and a side
  turned off later keeps the alerts it had sent until then.

1 unit a play at the logged price. CLV: a stale line's against the sharp close, once the game has started; a live play's
against Kalshi's fair 5 minutes later. The two measure different things, so they are never averaged together. The 95% range
on the ROI counts the plays of one game once (nba_live_props.roi_band). A live price can be gone before anyone gets to it,
so the live plays still up at the next check, about a minute later, have a record of their own (`up`).
view() feeds /api/alerted; only the dashboard runs this file."""
import os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import clv as C
import stale_lines as S

ROWS = 3000  # plays in the list, newest first; the figures count every one
RESULT = {"won": "win", "lost": "loss"}  # the live logs' words for the stale lines' ones


def stale(added, now):
    """The alerted stale lines, in the one shape this file and the page use."""
    out = []
    for r in S.load_log().values():
        if not S.was_alerted(r, added):
            continue
        name, start = S.market_name(r), S.ts(r["commence"])
        fair = S._f(r.get("fair"))
        out.append({"kind": "pre", "tracker": "Stale lines", "market": name, "at": r["first_seen"], "commence": r["commence"],
                    "day": S.bet_day(start).isoformat(), "game": r["event_id"], "matchup": r["game"],
                    "pick": S.pick_text(r), "book": S.NAMES.get(r["book"], r["book"]), "price": S._f(r["price"]),
                    "to": S.playable(fair, r["kind"]) if fair else None, "edge": S._f(r["ev"]),
                    "clv": S.play_clv(r), "final": start <= now, "result": r.get("result") or "", "pl": S._f(r.get("profit")),
                    "up": None, "link": (r.get("link") or "") if start > now else ""})  # a started game's slip is no use
    return out


def live(added, now):
    """The alerted live plays (nba_live_daily.plays()), in the same shape. up: still up at the next check about a minute
    later (None when that check couldn't tell)."""
    C._path(C.TENNIS)
    import nba_live_alerts as A, nba_live_daily as D, nba_live_fav as F, nba_live_props as N
    bar = {N.TRACKER: N.EDGE, F.TRACKER: F.EDGE}
    return [{"kind": "live", "tracker": p["tracker"], "market": p["market"], "at": p["at"], "commence": p["start"],
             "day": p["day"], "game": p["game"], "matchup": p["matchup"], "pick": p["pick"],
             "book": A.BOOK.get(p["book"], p["book"]), "price": p["price"],
             "to": A.playable(p["fair"], bar[p["tracker"]]) if p["fair"] else None,
             "edge": None if p["edge"] is None else round(100 * p["edge"], 1), "clv": p["clv"], "final": True,
             "result": RESULT.get(p["result"], p["result"]), "pl": N._num(p["pl"]), "up": p["up"] if p["told"] else None,
             "link": ""} for p in D.plays() if p["day"] and D.was_alerted(p, added)]


SOURCES = (("Stale lines", stale), ("Live plays", live))


def total(ps):
    """Record, units, ROI and CLV of some plays. open: no result yet. No CLV for a mix of stale lines and live plays."""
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


def record(ps, now):
    """Everything the tab shows of one set of plays."""
    day = S.bet_day(now)
    g = sorted((p for p in ps if p["result"] in ("win", "loss", "push")), key=lambda p: (p["commence"], p["at"]))
    lo, hi = band(ps)
    told = [p for p in ps if p["up"] is not None]
    up = [p for p in told if p["up"]]
    up_lo, up_hi = band(up)
    return dict(total(ps), roi_lo=lo, roi_hi=hi, curve=[round(p["pl"] or 0, 4) for p in g],
                today=dict(total([p for p in ps if p["day"] == day.isoformat()]), label=f"{day:%a %b} {day.day}"),
                up=dict(total(up), told=len(told), roi_lo=up_lo, roi_hi=up_hi) if told else None)


def view(now=None):
    """{views: {all, pre, live}, markets: one row a market on the alert list, rows, logged, day, errors, ...}. A log that
    can't be read is named under errors, so the totals never look whole when they aren't."""
    now = now or time.time()
    added, plays, errors = C.added(), [], []
    for name, source in SOURCES:
        try:
            plays += source(added, now)
        except Exception as e:
            errors.append(f"{name}: {type(e).__name__}: {e}")
    plays.sort(key=lambda p: p["at"], reverse=True)
    of = lambda kind: [p for p in plays if p["kind"] == kind]
    by = {}
    for p in plays:
        by.setdefault((p["tracker"], p["market"]), []).append(p)
    markets, sides = [], C.sides_off()
    for (tracker, market), since in added.items():
        ps = by.get((tracker, market), [])
        lo, hi = band(ps)
        off = next((o for o in sides if o["tracker"] == tracker and o["market"] in (None, market)), None)
        markets.append(dict(total(ps), kind="live" if tracker in C.LIVE_TRACKERS else "pre", tracker=tracker, market=market,
                            since=since, side_off=off and {"side": off["side"], "since": off["since"]}, roi_lo=lo, roi_hi=hi))
    markets.sort(key=lambda m: (m["kind"] != "pre", -m["n"], m["market"]))
    return {"views": {"all": record(plays, now), "pre": record(of("pre"), now), "live": record(of("live"), now)},
            "markets": markets, "books_off": C.books_off(), "need": C.FLAG_N, "since": min(added.values(), default=None),
            "logged": len(plays), "day": S.bet_day(now).isoformat(), "errors": errors,
            "rows": [dict({k: v for k, v in p.items() if k not in ("tracker", "game", "final")},
                          clv=None if p["clv"] is None else round(p["clv"], 2)) for p in plays[:ROWS]]}
