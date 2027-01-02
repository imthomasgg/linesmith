"""Discord alerts for the live NBA plays, in a channel of their own (Thomas, 2026-12-22: "add the live plays that clear
the 100 play threshold to alerts but in their own channel"). The two live paper logs (nba_live_props.py and
nba_live_fav.py) call alert() with each poll's newly logged plays, right after saving them, so a play is sent once.

- Which plays: only what is on the Discord alert list (stale-lines/alert_markets.json, clv.alerting()), the same rule
  as the stale lines: 100+ plays with a close and an average CLV of 0 or more, each side of a market by itself (Thomas,
  2027-01-02), added by the nightly self-audit. A live play has no closing line, so Kalshi's fair 5 minutes after the play stands in for it, as on the
  CLV tab. Every other play is still logged and graded. A list that can't be read sends nothing and says so in the log.
- Never: Overs of the live props (Thomas, 2026-12-27: "Off"). They are still logged and graded as before; only their
  alerts stopped, Unders go on. Threes Unders of the live props neither (Thomas, 2026-12-28: "Turn them off"), so no live
  threes alert at all; they are logged, graded and in the Unders test (nba_live_unders.py) as before. Nor the live
  favourites (Thomas, 2026-12-28: "Do 2 and 3", 2 being these off), logged and graded as before. And live plays at
  Fanatics, props and favourites (Thomas, 2026-12-27: "Turn off fanatics live alerts until they're proven"): logged and
  graded too, so they can prove themselves. SIDES_OFF and BOOKS_OFF are the switches, here and not in the alert list, and
  they come first, so nothing the nightly self-audit adds can bring them back. A play count is no proof: only Thomas
  turns a side or a book on again.
- Where: LIVE_WEBHOOK from the environment, else the file WEBHOOK_FILE (one line, read at every alert, so it can be set
  without root or a restart). Never another channel: without one of its own nothing is sent, and the log says so.
- When: in a thread of its own, so a slow Discord never holds up the next game's check.
Alerts only: nothing here places a bet, and the locked rules and pass bars of the two logs are unchanged."""
import math, os, sys, threading, traceback

HERE = os.path.dirname(os.path.abspath(__file__))
STALE = os.path.join(os.path.dirname(os.path.dirname(HERE)), "stale-lines")
WEBHOOK_FILE = os.path.expanduser("~/.config/linesmith/live_webhook")  # never in git
BOOK = {"fanduel": "FanDuel", "draftkings": "DraftKings", "fanatics": "Fanatics"}
# (tracker, market as the CLV tab names it or None for all of them, side or None for the whole market) and book, in both
# logs: the first day of games without alerts. Thomas's call only, never the nightly self-audit's. A market that is all off
# stays on the alert list, so the alerts it sent before still count in the 9 AM message's record. Threes Unders to
# 2026-12-27: 132-139, +6.8% ROI, +15.4% against Kalshi 5 minutes later; those still up at the book's next update 32-38,
# -1.0% ROI, +11.4%. Favourites: +20.3 units, but only 10 of 100 were still at that price about a minute later.
SIDES_OFF = {("NBA live props", None, "Over"): "2026-12-27",
             ("NBA live props", "In-game threes", "Under"): "2026-12-28",
             ("NBA live favourites", "In-game moneyline", None): "2026-12-28"}
BOOKS_OFF = {"fanatics": "2026-12-27"}


def _stale():
    if STALE not in sys.path:
        sys.path.append(STALE)
    import stale_lines
    return stale_lines


def webhook():
    """The live plays' own channel, or None while it isn't set up."""
    return os.environ.get("LIVE_WEBHOOK") or _stale().webhook_file(WEBHOOK_FILE)


def alerts_off(tracker, market, side, book, day=None):
    """What Thomas turned off that this play falls under, whatever the alert list says: its market ("Moneyline"), else a
    side ("Overs"), else a side of its market ("Threes Unders"), else its book ("Fanatics"), else None. market: as the CLV
    tab names it. With day, what was off by that day's games."""
    name = market.replace("In-game ", "").capitalize()
    for since, what in ((SIDES_OFF.get((tracker, market, None)), name), (SIDES_OFF.get((tracker, None, side)), f"{side}s"),
                        (SIDES_OFF.get((tracker, market, side)), f"{name} {side}s"),
                        (BOOKS_OFF.get(book), BOOK.get(book, book))):
        if since is not None and (day is None or since <= day):
            return what
    return None


def alerts_now(tracker, market, side, book, on):
    """Whether a play like this goes to Discord by today's rules: its side of its market is on the alert list (on:
    clv.alerting()) and nothing Thomas turned off covers it. send() asks it for a new play, the Alerted tab for every past
    one."""
    _stale()
    import clv
    return clv.listed(on, tracker, market, side) and not alerts_off(tracker, market, side, book)


def playable(fair, edge):
    """Worst American price still at least `edge` above a fair probability; worse than this, skip it."""
    d = (1 + edge) / fair
    return math.ceil(100 * (d - 1) - 1e-9) if d >= 2 else math.ceil(-100 / (d - 1) - 1e-9)


def still_up(rows):
    """Share (in %) of the logged plays still up at the next check, about a minute later; None under 100 checked."""
    so = [r for r in rows if r["still_offered"] in ("0", "1")]
    return round(100 * sum(r["still_offered"] == "1" for r in so) / len(so)) if len(so) >= 100 else None


def text(p):
    """Short plain line for the push notification (cards alone show no text there)."""
    return f"{p['pick']} {int(p['american']):+d} at {BOOK.get(p['book'], p['book'])} · edge +{100 * float(p['edge']):.1f}%"


def embed(p):
    """One Discord card per play, laid out like the stale-line ones, with the worst price still worth taking."""
    S = _stale()
    fair, link = float(p["kalshi_fair"]), S.bet_link(p)
    up = "" if p.get("up_pct") is None else f"Only {p['up_pct']}% of these are still up a minute later. "
    e = {"color": S.AMBER, "author": {"name": f"NBA live · {p['market_name']} · {p['min_in']} min after tip"},
         "title": f"{p['pick']}   {int(p['american']):+d}",
         "description": f"**{BOOK.get(p['book'], p['book'])}** · {p['matchup']}"
                        + (f"\n[Open bet slip ↗]({link})" if link else ""),
         "fields": [{"name": "Edge", "value": f"`+{100 * float(p['edge']):.1f}%`", "inline": True},
                    {"name": "Playable to", "value": f"`{playable(fair, p['bar']):+d}`", "inline": True},
                    {"name": "Kalshi fair", "value": f"`{S.amer(fair):+d}` ({100 * fair:.1f}%)", "inline": True},
                    {"name": "Act fast", "value": f"{up}Skip it if the price is worse than playable to.", "inline": False}],
         "footer": {"text": "linesmith · live plays · paper"}, "timestamp": p["logged_at"]}
    if link:
        e["url"] = link
    return e


def send(tracker, plays, log):
    """The plays on a listed side of a market, not on a side or at a book that is off, biggest edge first, to the live channel.
    Returns how many Discord took. plays: logged rows (side and book included) plus pick, matchup, market_name (as on the
    CLV tab), bar (the log's edge bar), link, up_pct."""
    try:
        S = _stale()
        import clv
        on = clv.alerting()
    except Exception as e:
        log(f"alert list unreadable, {len(plays)} alert(s) not sent: {type(e).__name__}: {e}")
        return 0
    plays = sorted((p for p in plays if alerts_now(tracker, p["market_name"], p.get("side"), p["book"], on)),
                   key=lambda p: -float(p["edge"]))
    if not plays:
        return 0
    url, sent = webhook(), 0
    if not url:
        log(f"no live channel set up, {len(plays)} alert(s) not sent")
        return 0
    for part, cards in S.messages(plays, embed):
        head = (f"Live: {text(part[0])}" if len(plays) == 1
                else f"{len(plays)} live plays: " + " | ".join(text(p) for p in part))
        if S.post(url, {"content": head[:1900], "embeds": cards}, "live alert failed"):
            sent += len(part)
    log(f"sent {sent} of {len(plays)} alert(s) to Discord")
    return sent


def _run(tracker, plays, log):
    try:
        send(tracker, plays, log)
    except Exception:
        log("alert error: " + traceback.format_exc().strip().splitlines()[-1])


def alert(tracker, plays, log):
    """send() in the background: the paper log carries on whatever Discord does."""
    if plays:
        threading.Thread(target=_run, args=(tracker, plays, log), daemon=True, name="nba_live_alerts").start()
