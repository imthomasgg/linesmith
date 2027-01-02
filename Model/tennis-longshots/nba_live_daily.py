"""Daily results of the live NBA plays, posted to their own Discord channel (Thomas, 2026-12-23: "I want a daily update
sent to the live plays as well"). The live counterpart of the stale lines' daily message (stale_lines.daily): once a
morning at 9 AM Eastern, not after noon, never twice (STATE); if Discord doesn't take it, tried again at the next check.
Runs as one thread inside the dashboard (start()). Read-only: it reads the two live logs and changes nothing.

- The day: yesterday's games, by the dashboard's day (nba_live_fav.day_of: the day the game started, to 3 AM Eastern).
- First card, the plays alerted in the channel: those whose side of a market was on the Discord alert list (clv.added())
  by that day, not on a side or at a book that was off (nba_live_alerts.alerts_off(): no live prop Overs and nothing at
  Fanatics since 2026-12-27, no threes Unders and no favourites since 2026-12-28; those get lines of their own, the
  books last, so a Fanatics Over is under Overs). Totals, one line per market (a
  night has 100+ plays, too many to list), the plays still up at the next check about a minute later, and the sides
  logged but not alerted yet, each with its own count. 1 unit a play at the logged price.
- Second card, so far: every alert, the ones still up a minute later, and every live play logged, with a 95% range on
  the ROI of the last (nba_live_props.roi_band: one game counts once).
- The props' second log (nba_live_props.py, SECOND LOG: a bet at FanDuel or DraftKings that Fanatics had taken in the log)
  counts among the alerts, because it was one, and never among the plays logged.
- With it goes the graphic of the alerted plays (stale-lines/results_card.py; Thomas, 2026-12-27: "New pair every morning",
  "Only alerted plays"): the same plays, record and units as the first card.
- CLV: Kalshi's fair 5 minutes after the play times our price, minus 1, voids left out, as on the CLV tab.
`python nba_live_daily.py [--day YYYY-MM-DD]` prints the message without sending it; `--png FILE` saves its graphic."""
import json, os, sys, threading, time, traceback
from datetime import date, timedelta

import nba_live_alerts as A
import nba_live_fav as F
import nba_live_props as N

STATE = os.path.join(F.TRACK, "nba_live_daily_state.json")
CHECK_EVERY = 300
FOOTER = {"text": "linesmith · live plays · paper"}


def play(tracker, r, second=False):
    """A row of a live log in one shape: tracker, market (as on the CLV tab), side (props only), book, day, at (when it was
    logged), game, result, pl, clv (%, None without one), up (still up at the next check), told (whether the next check
    could say) and second (from the second log). For the Alerted tab (stale-lines/alerted.py): start, pick and matchup as
    on the alert, price, fair, edge and key (the bet, whatever its book and line)."""
    if tracker == N.TRACKER:
        market, game, key = N.market_name(r["stat"]), r["game"], N.play_key(r)
        pick = f"{r['player']} {r['side']} {r['line']} {N.STAT_NAMES.get(r['stat'], r['stat'])}"
    else:
        market, game, key, pick = F.MARKET, r["event"].split("-")[-1], (r["event"], r["team"]), f"{r['team']} ML"
    e = N._num(r["edge_5m"])
    return {"tracker": tracker, "market": market, "side": r.get("side", ""), "book": r["book"], "day": F.day_of(r),
            "at": r["logged_at"], "game": game, "result": r["result"], "pl": r["pl"],
            "clv": None if e is None or r["result"] == "void" else 100 * e, "up": r["still_offered"] == "1",
            "told": r["still_offered"] in ("0", "1"), "second": second, "start": r["tip"], "pick": pick, "key": key,
            "matchup": f"{game[7:10]} @ {game[10:13]}",  # 26DEC27LACMIA, the end of a Kalshi event's name
            "price": N._num(r["american"]), "fair": N._num(r["kalshi_fair"]), "edge": N._num(r["edge"])}


def plays():
    """Every play of the two live logs and the props' second log, as play() has them."""
    return ([play(N.TRACKER, r) for r in N.load_rows()] + [play(F.TRACKER, r) for r in F.load_rows()]
            + [play(N.TRACKER, r, True) for r in N.load_rows(N.second_csv())])


def total(ps):
    """Record, units, ROI and CLV of some plays. open: no result yet."""
    s = [p for p in ps if p["result"] in ("won", "lost")]
    w, pl = sum(p["result"] == "won" for p in s), sum(N._num(p["pl"]) or 0 for p in s)
    c = [p["clv"] for p in ps if p["clv"] is not None]
    return {"n": len(ps), "settled": len(s), "record": f"{w}-{len(s) - w}", "units": round(pl, 2),
            "roi": round(100 * pl / len(s), 1) if s else None, "clv": round(sum(c) / len(c), 2) if c else None,
            "beat": round(100 * sum(x > 0 for x in c) / len(c)) if c else None,
            "open": sum(p["result"] == "" for p in ps), "void": sum(p["result"] == "void" for p in ps)}


def line(name, t, clv=True):
    """One market or record as a line: record, units, ROI and (clv) CLV."""
    if not t["settled"]:
        return f"**{name}** · " + (f"{t['open']} not settled" if t["open"] else "none settled")
    return (f"**{name}** · {t['record']} · `{t['units']:+.2f}u` · ROI {t['roi']:+.1f}%"
            + (f" · CLV {round(t['clv'], 1) + 0.0:+.1f}%" if clv and t["clv"] is not None else ""))


def off(p):
    """What kept a play from being alerted though its market is listed: "Moneyline", "Overs", "Threes Unders",
    "Fanatics" or None."""
    return A.alerts_off(p["tracker"], p["market"], p["side"], p["book"], p["day"])


def was_alerted(p, added):
    """Whether a play was sent to the channel: its side was on the alert list (added, see payload()) and nothing was off."""
    A._stale()
    import clv
    return clv.since(added, p["tracker"], p["market"], p["side"]) <= p["day"] and not off(p)


def payload(ps, day, added, need=100):
    """The Discord message for the games of `day` (a date). added: clv.added(), since when each side alerts."""
    S = A._stale()
    iso = day.isoformat()
    ps = [p for p in ps if p["day"] and p["day"] <= iso]
    on = lambda p: was_alerted(p, added)
    alerted, ps = [p for p in ps if on(p)], [p for p in ps if not p["second"]]
    today = [p for p in ps if p["day"] == iso]
    sent, muted = [p for p in alerted if p["day"] == iso], [p for p in today if off(p)]
    rest = [p for p in today if not on(p) and not off(p)]
    t, name = total(sent), lambda m: m.replace("In-game ", "").capitalize()
    of = lambda xs, k: [p for p in xs if (p["tracker"], p["market"]) == k]
    groups = lambda xs: sorted({(p["tracker"], p["market"]) for p in xs}, key=lambda k: (-len(of(xs, k)), k))
    when = f"{day:%a %b} {day.day}"
    e = {"color": S.GREY if not t["settled"] else S.GREEN if t["units"] > 0 else S.RED if t["units"] < 0 else S.AMBER,
         "title": f"Daily results · {when}", "footer": FOOTER, "fields": []}
    if sent:
        e["description"] = (f"{t['n']} live play{'' if t['n'] == 1 else 's'} alerted here\n"
                            + "\n".join(line(name(k[1]), total(of(sent, k))) for k in groups(sent)))
        e["fields"] = [{"name": "Record", "value": f"`{t['record']}`", "inline": True},
                       {"name": "Units", "value": f"`{t['units']:+.2f}u`", "inline": True},
                       {"name": "ROI", "value": "–" if t["roi"] is None else f"`{t['roi']:+.1f}%`", "inline": True}]
        if t["clv"] is not None:
            e["fields"] += [{"name": "Avg CLV, 5 min later", "value": f"`{t['clv']:+.2f}%`", "inline": True},
                            {"name": "Beat that price", "value": f"`{t['beat']}%`", "inline": True}]
        if t["open"] or t["void"]:
            e["fields"].append({"name": "Not graded", "value": f"`{t['open'] + t['void']}`", "inline": True})
        up = [p for p in sent if p["up"]]
        e["fields"].append({"name": f"Still up a minute later: {len(up)} of {len(sent)}",
                            "value": line("Those only", total(up)) if up else "None of them", "inline": False})
    else:
        e["description"] = "No live plays alerted for yesterday's games." if today else "No live plays logged for yesterday's games."
    if rest:  # side by side, as the alert list judges them
        key = lambda p: (p["tracker"], p["market"], p["side"])
        have = lambda k: sum(p["clv"] is not None and key(p) == k for p in ps)
        n = lambda k: sum(key(p) == k for p in rest)
        e["fields"].append({"name": "Logged, not alerted yet", "inline": False, "value": "\n".join(
            line(name(k[1]) + (f" {k[2]}s" if k[2] else ""), total([p for p in rest if key(p) == k]), clv=False)
            + (f" · {have(k)} of {need} plays" if have(k) < need else "") for k in sorted({key(p) for p in rest}, key=lambda k: (-n(k), k)))})
    if muted:
        books = {A.BOOK.get(b, b) for b in A.BOOKS_OFF}  # last, with what the sides above leave
        e["fields"].append({"name": "Logged, alerts off", "inline": False, "value": "\n".join(
            line(f"{k}, all other plays" if k in books else k, total([p for p in muted if off(p) == k]))
            for k in sorted({off(p) for p in muted}, key=lambda k: (k in books, k)))})
    so_far = [line("Alerts here", total(alerted)), line("Of those, still up a minute later", total([p for p in alerted if p["up"]])),
              line("Every live play logged", total(ps))] if ps else ["No live plays yet."]
    a = {"color": S.AMBER, "title": "So far", "footer": FOOTER, "description": "\n".join(so_far)}
    lo, hi = N.roi_band(ps)
    if lo is not None:
        m = total(ps)["roi"]
        a["fields"] = [{"name": f"Is it a real edge yet? ROI {m:+.1f}% on every live play", "inline": False,
                        "value": f"```{S.band_bar({'lo': lo, 'hi': hi, 'mean': m})}\n{lo:+.1f}% to {hi:+.1f}% (95% range)```"}]
    head = f"Live plays, {when}: " + (f"{t['record']}, {t['units']:+.2f}u" if sent else "no alerts")
    return {"content": head, "embeds": [e, a]}


def message(day, graphic=False):
    """The message for the games of `day`; with graphic, (message, png): its image (None without one), its note in the text."""
    A._stale()
    import clv
    ps, added = plays(), clv.added()
    msg = payload(ps, day, added, clv.FLAG_N)
    if not graphic:
        return msg
    import results_card
    sent = [p for p in ps if p["day"] == day.isoformat() and was_alerted(p, added)]
    return msg, results_card.attach(msg, lambda: results_card.live(sent, day), N.log)


def daily(now=None):
    """Post yesterday's results if it is between 9 AM and noon Eastern and today's haven't gone out. True if sent."""
    S = A._stale()
    d = S.et(now or time.time())
    if not S.DAILY_HOUR <= d.hour < S.DAILY_UNTIL:
        return False
    try:
        with open(STATE, encoding="utf-8") as f:
            if json.load(f).get("sent") == d.date().isoformat():
                return False
    except (OSError, ValueError):
        pass
    url = A.webhook()
    if not url:
        return False
    msg, png = message(d.date() - timedelta(days=1), graphic=True)
    if not S.post(url, msg, "live daily results failed", png=png):
        return False
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump({"sent": d.date().isoformat()}, f)
    N.log(f"daily results sent for {d.date() - timedelta(days=1)}" + ("" if png else ", no graphic"))
    return True


def loop():
    while True:
        try:
            daily()
        except Exception:
            N.log("daily results error: " + traceback.format_exc().strip().splitlines()[-1])
        time.sleep(CHECK_EVERY)


def start():
    threading.Thread(target=loop, daemon=True, name="nba_live_daily").start()


if __name__ == "__main__":
    if "--day" in sys.argv:
        when = date.fromisoformat(sys.argv[sys.argv.index("--day") + 1])
    else:
        when = A._stale().et(time.time()).date() - timedelta(days=1)
    m, image = message(when, graphic=True)
    print(json.dumps(m, indent=1, ensure_ascii=False))
    if "--png" in sys.argv and image:
        with open(sys.argv[sys.argv.index("--png") + 1], "wb") as f:
            f.write(image)
