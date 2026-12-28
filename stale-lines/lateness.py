"""How late is each stale-line alert? (Thomas, 2026-12-18.) A measurement only: it changes no flag, alert or grade.

A stale line lives a few minutes, so what matters is how old the news is when the alert lands. Per alert, measured:
- fair price age: how long before our pull the feed last saw the fair-price book's market. (The Odds API's
  last_update is "the last time our system saw odds for that market from the bookmaker", not when the price changed.)
- book price age: the same for the book the play is at. An old one means the price may already be gone.
- poll wait: seconds since our previous pull of the same game and kind of line (game lines, props, alternate lines).
  The line went stale somewhere in that gap.
- alert time: from the pull that found the play to Discord taking the message.
Not measurable from here: how long the feed itself takes to see a book's new price (its refresh interval).

Lateness = how long the edge had been there when the alert went out:
  at least  fair price age + alert time               (it appeared just before the feed last looked)
  at most   fair price age + poll wait + alert time   (it appeared just after our previous pull)
  typical   fair price age + half the poll wait + alert time
A push feed would remove the poll wait and most of the fair price age, so these numbers say what one could buy.

One row per alerted play in tracking/stale_lateness.csv, written by stale_lines.alert() once Discord has answered.
view() feeds /api/stale under "lateness" (Stale lines, Live board); taken() is the record of what was sent, for the daily
results graphic (results_card.py)."""
import csv, os, threading, time

import stale_lines as S

COLS = ["id", "first_seen", "alerted_at", "sent", "sport", "kind", "feed", "market", "book", "loop", "commence",
        "sharp_age_s", "book_age_s", "gap_s", "alert_s"]
FEEDS = {"game": "Game lines", "prop": "Props", "alt": "Alternate lines"}
SETTLE = 900  # a play this old has been checked again, so "seen once" means the line was gone by the next check
_lock = threading.Lock()


def path():
    return os.path.join(S.TRACK, "stale_lateness.csv")


def _r1(v):
    return "" if v is None else round(float(v), 1)


def sent(plays, ok, at=None):
    """Log the lateness of the plays one alert message carried. plays: stale_lines.NEW entries (their "late" dict is
    filled in by stale_lines.record). ok: Discord took the message. at: when it answered."""
    at = at or time.time()
    out = []
    for r in plays:
        m = r.get("late") or {}
        seen = m.get("seen") or S.ts(r["first_seen"])
        out.append({"id": r["id"], "first_seen": r["first_seen"], "alerted_at": S.iso(at), "sent": 1 if ok else 0,
                    "sport": r.get("sport", ""), "kind": r.get("kind", ""), "feed": m.get("feed") or r.get("kind", ""),
                    "market": r.get("market", ""), "book": r.get("book", ""), "loop": m.get("loop", ""),
                    "commence": r.get("commence", ""), "sharp_age_s": _r1(m.get("sharp_age")),
                    "book_age_s": _r1(m.get("book_age")), "gap_s": _r1(m.get("gap")), "alert_s": _r1(max(0.0, at - seen))})
    if not out:
        return
    with _lock:
        p = path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        fresh = not os.path.exists(p) or os.path.getsize(p) == 0
        with open(p, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=COLS)
            if fresh:
                w.writeheader()
            w.writerows(out)


def load():
    p = path()
    if not os.path.exists(p):
        return []
    with open(p, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def taken():
    """The ids of the plays Discord took an alert for, since the record began (2026-12-18): what was really sent, whatever
    the alert rules say today."""
    return {r["id"] for r in load() if r["sent"] == "1"}


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def dist(xs):
    """Median and 90th percentile (nearest rank) of the values that are there, or None."""
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    return {"n": len(xs), "median": round(xs[(len(xs) - 1) // 2], 1), "p90": round(xs[min(len(xs) - 1, int(0.9 * len(xs)))], 1)}


def parts(r):
    """(fair price age, book price age, poll wait, alert time) of one row, in seconds; None where not measured."""
    return _f(r.get("sharp_age_s")), _f(r.get("book_age_s")), _f(r.get("gap_s")), _f(r.get("alert_s"))


def bounds(r):
    """(at least, typical, at most) seconds of lateness for one row; None without a fair price age or an alert time.
    No previous pull to compare with (the first pull after a start): the poll wait counts as unknown, so only the
    least is given."""
    sa, _, gap, al = parts(r)
    if sa is None or al is None:
        return None, None, None
    return sa + al, (None if gap is None else sa + gap / 2 + al), (None if gap is None else sa + gap + al)


def summary(rs):
    b = [bounds(r) for r in rs]
    p = [parts(r) for r in rs]
    return {"n": len(rs), "least": dist(x[0] for x in b), "typical": dist(x[1] for x in b), "most": dist(x[2] for x in b),
            "fair_age": dist(x[0] for x in p), "book_age": dist(x[1] for x in p), "gap": dist(x[2] for x in p),
            "alert": dist(x[3] for x in p)}


def view(rows=None, now=None):
    """rows: the stale-lines log (list of dicts), for how long the alerted lines lasted afterwards."""
    now = now or time.time()
    rs = [r for r in load() if str(r.get("sent")) == "1"]
    out = dict(summary(rs), since=min((r["first_seen"] for r in rs), default=None),
               by_feed=[dict(feed=k, label=FEEDS.get(k, k), **summary(g)) for k, g in
                        sorted(_group(rs, "feed").items(), key=lambda x: -len(x[1]))])
    log = {r["id"]: r for r in rows or []}
    old = [log[r["id"]] for r in rs if r["id"] in log and now - S.ts(r["first_seen"]) >= SETTLE]
    life = [S.ts(r["last_seen"]) - S.ts(r["first_seen"]) for r in old if r.get("last_seen")]
    out["after"] = {"n": len(old), "life": dist(life),
                    "once_pct": round(100 * sum(int(_f(r.get("polls")) or 0) <= 1 for r in old) / len(old), 1) if old else None}
    return out


def _group(rs, key):
    g = {}
    for r in rs:
        g.setdefault(r.get(key) or "", []).append(r)
    return g
