"""Weekly performance report to Discord (Thomas, 2026-12-17). Read-only: it reads the logs, it changes nothing.

Every Monday at WEEKLY_HOUR:WEEKLY_MIN Eastern (9:30 AM, after the 9 AM daily results), one Discord message about the
week that just ended, Monday to Sunday Eastern. A stale-line play or late-scratch alert counts in the week its game
started (as in the daily message); a Kalshi paper result counts in the week it settled.
1. Stale lines, CLV first: average CLV, how often the play beat the close, then record, units and ROI, for the week
   and all time; units for each of the last 4 weeks; the CLV confidence band (stale_lines.signal: is the edge real
   yet?); and the late-scratch alerts' week (record, units, line CLV).
2. Markets (sport + market, as on the dashboard): best and worst of the week ranked by average CLV, among markets
   with MARKET_MIN+ plays with a close that week (one week of P/L is mostly luck; CLV is the honest read). Each line
   also shows the record and units. Then, all time: any market with DROP_N+ plays with a close whose average CLV is
   below zero (losing to the close: a drop candidate), or the market closest to DROP_N if none is there yet.
3. Kalshi paper test (kalshi_maker_paper.py): day N of the TEST_DAYS-day test from TEST_START, on / off / kill switch,
   P/L this week and since the start with the paper bankroll, each strategy (Longshot NO, Weekly gas, Nasdaq-100
   hourly): orders, fills, settled record, P/L, ROI, and the Longshot NO pre-set stop check.
Webhook: WEEKLY_WEBHOOK (environment), else the file WEEKLY_FILE, else the daily results webhook (STALE_DAILY_WEBHOOK
or its file), else the server's DISCORD_WEBHOOK. Sent once a week (STATE file). If the dashboard is down (or Discord
can't be reached) at 9:30 on Monday the report goes out when it is back, through the end of Tuesday; later than that it
waits for next week.
Runs as one thread inside the dashboard (start()). By hand:
  python weekly_report.py --preview [--week 2026-12-14]   print the message (JSON), send nothing
  python weekly_report.py --send [--week 2026-12-14]      post it now (doesn't touch the weekly schedule)"""
import json, math, os, sys, threading, time, traceback, urllib.request
from datetime import date, datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import stale_lines as S

WEEKLY_DOW, WEEKLY_HOUR, WEEKLY_MIN = 0, 9, 30  # Monday 9:30 AM Eastern
CATCH_UP_DAYS = 1                               # still send on Tuesday if Monday's was missed
CHECK_EVERY = 300
STATE = os.path.join(S.TRACK, "weekly_report_state.json")
WEEKLY_FILE = os.path.expanduser("~/.config/linesmith/weekly_webhook")  # never in git
MARKET_MIN = 3     # plays with a close in the week for a market to be ranked
DROP_N = 100       # plays with a close before a market's all-time CLV is called (Thomas: "about 100 plays")
TEST_START, TEST_DAYS = date(2026, 12, 17), 28  # Kalshi 4-week paper test (README)
STRAT_NAMES = {"fav_maker_no": "Longshot NO", "gas_weekly": "Weekly gas", "ndx_hourly": "Nasdaq-100 hourly"}
FOOTER = {"text": "linesmith · weekly report · paper"}
BLUE = 0x5B8CFF


def log(s):
    S.log("weekly report: " + s)


def et_midnight(d):
    """Unix time of midnight Eastern at the start of date d."""
    from zoneinfo import ZoneInfo
    return datetime(d.year, d.month, d.day, tzinfo=ZoneInfo("America/New_York")).timestamp()


def last_week(now):
    """Monday of the most recent full Monday-Sunday week (Eastern) before now."""
    d = S.et(now).date()
    return d - timedelta(days=d.weekday() + 7)


def due(now):
    """Monday of the week to report if the report is due now and not sent yet, else None."""
    d = S.et(now)
    days_in = (d.weekday() - WEEKLY_DOW) % 7
    if days_in > CATCH_UP_DAYS or (days_in == 0 and (d.hour, d.minute) < (WEEKLY_HOUR, WEEKLY_MIN)):
        return None
    wk = last_week(now)
    try:
        with open(STATE, encoding="utf-8") as f:
            if json.load(f).get("sent") == wk.isoformat():
                return None
    except (OSError, ValueError):
        pass
    return wk


def url():
    return (os.environ.get("WEEKLY_WEBHOOK") or S.webhook_file(WEEKLY_FILE) or os.environ.get("STALE_DAILY_WEBHOOK")
            or S.webhook_file(S.DAILY_FILE) or os.environ.get("DISCORD_WEBHOOK"))


def post(hook, msg):
    """S.post, but True only if Discord took it (S.post logs a failure and carries on), so a report that didn't go
    out isn't marked sent: it is tried again at the next check, through Tuesday."""
    try:
        req = urllib.request.Request(hook, data=json.dumps({**msg, "allowed_mentions": S.NO_PINGS}).encode(),
                                     headers={"Content-Type": "application/json", "User-Agent": "linesmith-server"})
        urllib.request.urlopen(req, timeout=15).close()
        return True
    except Exception as e:
        log(f"post failed: {type(e).__name__}: {e}")
        return False


# ---------------------------------------------------------------- formatting
def u(x):
    return f"{x:+.2f}u"


def pct(x, k=2):
    return "–" if x is None else f"{x:+.{k}f}%"


def usd(x):
    return f"{'-' if x < 0 else '+'}${abs(x):,.2f}"


def n_of(n, one, many=None):
    return f"{n} {one if n == 1 else many or one + 's'}"


def span(mon):
    sun = mon + timedelta(days=6)
    return f"{mon:%b %-d} – {sun:%-d}" if mon.month == sun.month else f"{mon:%b %-d} – {sun:%b %-d}"


def tone(x, have=True):
    return (S.GREEN if x > 0 else S.RED if x < 0 else S.AMBER) if have else S.GREY


# ---------------------------------------------------------------- 1. stale lines
def in_week(r, mon):
    """The play's game started in the Monday-Sunday week from `mon` (Eastern dates)."""
    return 0 <= (S.et(S.ts(r["commence"])).date() - mon).days < 7


def stale_card(rows, mon, now):
    started = [r for r in rows if S.ts(r["commence"]) <= now]
    wk = [r for r in started if in_week(r, mon)]
    s, tot = S.summarise(wk), S.summarise(started)
    have = s.get("graded", 0) > 0
    rec = lambda x: x["record"] if x.get("graded") else "0-0"
    f = [{"name": "Avg CLV", "value": f"`{pct(s.get('avg_clv'))}`", "inline": True},
         {"name": "Beat the close", "value": "–" if s.get("beat_close") is None else f"`{s['beat_close']:.0f}%`",
          "inline": True},
         {"name": "Plays", "value": f"`{s['n']}`" + (f" ({s['with_close']} with a close)" if s["n"] else ""),
          "inline": True},
         {"name": "Record", "value": f"`{rec(s)}`", "inline": True},
         {"name": "Units", "value": f"`{u(s['units'])}`", "inline": True},
         {"name": "ROI", "value": "–" if s.get("roi") is None else f"`{s['roi']:+.1f}%`", "inline": True}]
    if s.get("void") or s.get("open"):
        f.append({"name": "Not graded", "value": f"`{s.get('void', 0)}` void · `{s.get('open', 0)}` open",
                  "inline": True})
    weeks = []
    for k in range(3, -1, -1):
        m = mon - timedelta(days=7 * k)
        g = [r for r in started if in_week(r, m) and r.get("result") in ("win", "loss", "push")]
        weeks.append(f"{m:%b %-d} " + (f"`{u(sum(S._f(r.get('profit')) or 0 for r in g))}`" if g else "–"))
    f.append({"name": "Units, last 4 weeks", "value": " · ".join(weeks), "inline": False})
    f.append({"name": "All time",
              "value": f"CLV `{pct(tot.get('avg_clv'))}` · beat the close "
                       + ("–" if tot.get("beat_close") is None else f"`{tot['beat_close']:.0f}%`")
                       + f" · `{rec(tot)}` · `{u(tot['units'])}` · ROI "
                       + ("–" if tot.get("roi") is None else f"`{tot['roi']:+.1f}%`"), "inline": False})
    sig = S.signal(started)
    c = sig.get("clv")
    if c:
        f.append({"name": f"Is it a real edge yet? CLV {c['mean']:+.2f}% · {c['n']}/{sig['target']} plays",
                  "value": f"```{S.band_bar(c)}\n{c['lo']:+.2f}% to {c['hi']:+.2f}% (95% band)```", "inline": False})
    try:
        f.append(scratch_field(mon, now))
    except Exception as e:
        log(f"late scratch section skipped: {type(e).__name__}: {e}")
    return ({"color": tone(s["units"], have), "title": f"Stale lines · week of {span(mon)}", "fields": f,
             "footer": FOOTER}, s)


def scratch_field(mon, now):
    import late_scratch as L
    rs = [r for r in L.load_rows().values() if S.ts(r["commence"]) <= now and in_week(r, mon)]
    if not rs:
        return {"name": "Late scratch", "value": "No alerts this week.", "inline": False}
    s = L.summary(rs)
    lc = s.get("avg_line_clv")
    return {"name": "Late scratch",
            "value": f"{n_of(s['n'], 'alert')} · `{s['record'] if s['graded'] else '0-0'}` · `{u(s['units'])}`"
                     + ("" if lc is None else f" · line CLV `{lc:+.2f}`")
                     + ("" if s.get("avg_clv") is None else f" · CLV `{pct(s['avg_clv'])}`"), "inline": False}


# ---------------------------------------------------------------- 2. markets
def by_market(rs):
    groups = {}
    for r in rs:
        groups.setdefault(f"{r['sport']} {S.MKT.get(r['market'], r['market'])}", []).append(r)
    return {k: S.summarise(v) for k, v in groups.items()}


def market_line(name, s):
    return (f"`{pct(s['avg_clv'])}` **{name}** · {n_of(s['with_close'], 'play')}"
            + (f" · {s['record']} · `{u(s['units'])}`" if s.get("graded") else ""))


def markets_card(rows, mon, now):
    started = [r for r in rows if S.ts(r["commence"]) <= now]
    wk = by_market([r for r in started if in_week(r, mon)])
    ranked = sorted([(k, v) for k, v in wk.items() if v.get("with_close", 0) >= MARKET_MIN and v.get("avg_clv") is not None],
                    key=lambda kv: (-kv[1]["avg_clv"], kv[0]))
    nb = min(3, math.ceil(len(ranked) / 2))
    best, worst = ranked[:nb], ranked[nb:][::-1][:3]
    none = f"No market had {MARKET_MIN}+ plays with a close this week."
    f = [{"name": "Best this week (by CLV)", "value": "\n".join(market_line(k, v) for k, v in best) or none,
          "inline": False}]
    if ranked:
        f.append({"name": "Worst this week (by CLV)",
                  "value": "\n".join(market_line(k, v) for k, v in worst) or "Only one market qualified.",
                  "inline": False})
    allm = by_market(started)
    drop = sorted([(k, v) for k, v in allm.items() if v.get("with_close", 0) >= DROP_N and (v.get("avg_clv") or 0) < 0],
                  key=lambda kv: kv[1]["avg_clv"])
    if drop:
        val = "\n".join(market_line(k, v) for k, v in drop[:5])
    elif allm:
        k, v = max(allm.items(), key=lambda kv: kv[1].get("with_close", 0))
        val = (f"None. Every market with {DROP_N}+ plays with a close beats it on average."
               if v.get("with_close", 0) >= DROP_N else
               f"None yet: no market has {DROP_N} plays with a close. Closest: **{k}**, {v.get('with_close', 0)} "
               f"plays, CLV `{pct(v.get('avg_clv'))}`.")
    else:
        val = "No plays yet."
    f.append({"name": f"Losing to the close (all time, {DROP_N}+ plays)", "value": val[:1024], "inline": False})
    return {"color": S.AMBER, "title": "Markets", "fields": f, "footer": FOOTER}


# ---------------------------------------------------------------- 3. Kalshi paper test
def settled_in(rs, lo, hi):
    return [r for r in rs if r.get("result") in ("win", "loss", "void") and lo <= S.ts(r.get("graded_at") or r["placed_at"]) < hi]


def kalshi_card(mon, now):
    import kalshi_maker_paper as M
    rows, nrows = list(M.load().values()), list(M.load(M.NDX_ORDERS).values())
    lo, hi = et_midnight(mon), et_midnight(mon + timedelta(days=7))
    end = TEST_START + timedelta(days=TEST_DAYS - 1)
    day = min(TEST_DAYS, (min(S.et(now).date(), mon + timedelta(days=6)) - TEST_START).days + 1)
    status = "kill switch on" if M.killed() else "running" if M.on() else "off"
    if day < 1:
        prog = f"Starts {TEST_START:%a %b %-d}"
    elif day >= TEST_DAYS and S.et(now).date() > end:
        prog = f"Done: {TEST_DAYS} days, {TEST_START:%b %-d} – {end:%b %-d}"
    else:
        prog = f"Day {day} of {TEST_DAYS} · ends {end:%a %b %-d}"
    filled = [r for r in rows if M.num(r["filled"]) > 0]  # a bid filled only at our price (optimistic) settles at $0
    wk = settled_in(filled, lo, hi) + settled_in(nrows, lo, hi)
    wk_pl = sum(M.num(r["profit"]) for r in wk)
    every = [r for r in filled + nrows if r.get("result") in ("win", "loss", "void")]
    pl = sum(M.num(r["profit"]) for r in every)
    rk = M.risk({r["id"]: r for r in rows})
    f = [{"name": "Test", "value": f"{prog} · {status}", "inline": False},
         {"name": "This week", "value": f"`{usd(wk_pl)}` on {len(wk)} settled", "inline": True},
         {"name": "Since the start", "value": f"`{usd(pl)}` on {len(every)} settled", "inline": True},
         {"name": "Paper bankroll", "value": f"`${rk['start'] + pl:,.2f}` of `${rk['start']:,.0f}`", "inline": True}]
    lines = []
    for st in M.STRATS:
        x = M.summarise([r for r in rows if r["strategy"] == st])
        w = [r for r in wk if r.get("strategy") == st]
        lines.append(f"**{STRAT_NAMES.get(st, st)}** · {n_of(x['orders'], 'order')}, {x['filled']} filled, {x['settled']} settled"
                     + (f" ({x['record']})" if x["settled"] else "") + f" · `{usd(x['pl'])}`"
                     + ("" if x.get("roi") is None else f" · ROI {x['roi']:+.1f}%")
                     + (f" · week `{usd(sum(M.num(r['profit']) for r in w))}`" if w else ""))
    n = M.ndx_summary(nrows)
    w = [r for r in wk if r.get("strategy") == "ndx_hourly"]
    lines.append(f"**{STRAT_NAMES['ndx_hourly']}** · {n_of(n['entries'], 'entry', 'entries')}, {n['settled']} settled"
                 + (f" ({n['record']})" if n["settled"] else "") + f" · `{usd(n['pl'])}`"
                 + ("" if n.get("pl_per_contract_c") is None else f" · {n['pl_per_contract_c']:+.1f}c a contract")
                 + (f" · week `{usd(sum(M.num(r['profit']) for r in w))}`" if w else ""))
    f.append({"name": "By strategy (since the start)", "value": "\n".join(lines)[:1024], "inline": False})
    sc = M.stop_check(rows)
    f.append({"name": "Longshot NO stop check" + (" · STOP" if sc["flag"] == "STOP" else ""),
              "value": f"{sc['settled_fills']}/{M.STOP_N} settled fills · {sc['losses']} lost"
                       + ("" if sc["loss_rate"] is None else f" ({sc['loss_rate']:.1f}%)")
                       + f" · stops above {100 * M.STOP_RATE:g}%", "inline": False})
    col = S.RED if sc["flag"] == "STOP" else tone(wk_pl, bool(wk))
    return {"color": col, "title": "Kalshi paper test", "fields": f, "footer": FOOTER}, wk_pl, bool(wk)


# ---------------------------------------------------------------- message
def payload(mon=None, now=None):
    """The whole Discord message for the week starting Monday `mon` (default: the last full week)."""
    now = now or time.time()
    mon = mon or last_week(now)
    rows = list(S.load_log().values())
    embeds, head = [], [f"Weekly report, {span(mon)}"]
    try:
        e, s = stale_card(rows, mon, now)
        embeds.append(e)
        head.append(f"stale lines {s['record'] if s.get('graded') else '0-0'} {u(s['units'])}, CLV {pct(s.get('avg_clv'))}")
    except Exception as e:
        log(f"stale section failed: {type(e).__name__}: {e}")
    try:
        embeds.append(markets_card(rows, mon, now))
    except Exception as e:
        log(f"markets section failed: {type(e).__name__}: {e}")
    try:
        e, pl, have = kalshi_card(mon, now)
        embeds.append(e)
        head.append(f"Kalshi paper {usd(pl)}" if have else "Kalshi paper: nothing settled")
    except Exception as e:
        log(f"kalshi section failed: {type(e).__name__}: {e}")
    return {"content": (head[0] + ": " + " · ".join(head[1:]))[:1900], "embeds": embeds}


def send(now=None):
    """Post the report if it is due (Monday 9:30 AM ET, catch-up through Tuesday) and not sent yet."""
    now = now or time.time()
    wk = due(now)
    if wk is None:
        return False
    hook = url()
    if not hook:
        return False
    if not post(hook, payload(wk, now)):
        return False
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump({"sent": wk.isoformat(), "at": S.iso(now)}, f)
    log(f"sent for the week of {wk}")
    return True


def loop():
    while True:
        try:
            send()
        except Exception:
            log("crashed: " + traceback.format_exc().replace("\n", " | "))
        time.sleep(CHECK_EVERY)


def start():
    threading.Thread(target=loop, daemon=True, name="weekly_report").start()


if __name__ == "__main__":
    wk = date.fromisoformat(sys.argv[sys.argv.index("--week") + 1]) if "--week" in sys.argv else None
    if wk is not None and wk.weekday() != 0:
        sys.exit("--week takes a Monday (YYYY-MM-DD)")
    msg = payload(wk)
    if "--send" in sys.argv:
        hook = url()
        if not hook:
            sys.exit("no webhook: set WEEKLY_WEBHOOK or write one to " + WEEKLY_FILE)
        print("sent" if post(hook, msg) else "failed: see " + S.LOG)
    else:
        print(json.dumps(msg, indent=1, ensure_ascii=False))
