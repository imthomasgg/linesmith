"""Local dashboard for tracked FanDuel plays.

  python dashboard.py                 scans every 15 min, grades hourly, serves http://localhost:8050
  python dashboard.py --view-only     just show tracking/plays.csv (no scanning, no credits)
  python dashboard.py --every 30 --hours 72 --port 8050

Tab 1 "Active plays": open plays (not graded yet), with the logged price, latest FanDuel price and EV.
Tab 2 "Graded plays": results, units, ROI, by prop.
"""
import argparse, gzip, json, math, os, re, sys, threading, time, traceback, webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tracker as T

# Money view of results: flat $50 a play; quarter Kelly on a fixed $5,000 bankroll, capped at $100 a play
FLAT_STAKE, KELLY_BANK, KELLY_FRAC, KELLY_CAP = 50.0, 5000.0, 0.25, 100.0

# The NFL props scan (worker) and its grader are OFF unless NFL_SCAN=1 (Thomas, 2026-12-20): no page or report has
# shown their plays since the Dec 15 redesign, and each scan cost about 10 credits a game within 72 h, every 15 min.
# plays.csv and /api stay as they are. The stale-line scanner's NFL props are separate and unaffected.
NFL_SCAN = os.environ.get("NFL_SCAN") == "1"
STATE = {"last_scan": None, "last_error": None, "next_scan": None, "scanning": False, "off": not NFL_SCAN}

def worker(every, hours):
    from scan_live import Scanner
    sc, built_on, last_grade = None, None, 0
    while True:
        STATE["scanning"] = True
        try:
            today = datetime.now().date()
            if sc is None or built_on != today:  # refit models once a day with fresh data
                # only re-download this season's data if it wasn't already fetched today
                g = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "games.csv")
                fresh = os.path.exists(g) and datetime.fromtimestamp(os.path.getmtime(g)).date() == today
                sc, built_on = Scanner(refresh=not fresh), today
            T.scan(hours, sc)
            STATE["last_scan"], STATE["last_error"] = datetime.now().strftime("%I:%M %p"), None
        except BaseException as e:  # also catch sys.exit() (e.g. missing ODDS_API_KEY) so the status shows it
            STATE["last_error"] = f"{type(e).__name__}: {e}"
            traceback.print_exc()
        STATE["scanning"] = False
        STATE["next_scan"] = datetime.fromtimestamp(time.time() + every * 60).strftime("%I:%M %p")
        time.sleep(every * 60)

def grader(every_min=5):
    """Check for finished games every few minutes and grade them from ESPN (nflverse as backup)."""
    while True:
        try:
            T.grade(quiet=True)
        except Exception:
            traceback.print_exc()
        time.sleep(every_min * 60)

def data():
    log = T.load()
    if log.empty:
        return {"active": [], "graded": [], "summary": {}, "by_market": [], "by_tier": [], "weekly": None, "state": STATE}
    log["kickoff"] = pd.to_datetime(log.commence, utc=True).dt.tz_convert(None)
    # full-Kelly fraction of bankroll = edge / net odds = EV per unit staked / profit per unit won
    from scan_live import payout
    log["kelly"] = ((log.ev_pct / 100) / payout(log.price)).clip(lower=0).round(5)
    settled = log.result.isin(["win", "loss", "push"])
    log["flat_stake"] = FLAT_STAKE
    log["kelly_stake"] = (KELLY_BANK * KELLY_FRAC * log.kelly).clip(upper=KELLY_CAP).round(2)
    log["flat_pl"] = (log.flat_stake * log.profit).where(settled).round(2)
    log["kelly_pl"] = (log.kelly_stake * log.profit).where(settled).round(2)
    log["kickoff_local"] = pd.to_datetime(log.commence, utc=True).dt.tz_convert(datetime.now().astimezone().tzinfo).dt.strftime("%a %I:%M %p")
    act = log[log.result.isna()].sort_values(["kickoff", "ev_pct"], ascending=[True, False])
    gr = log[log.result.notna()].sort_values(["kickoff", "ev_pct"], ascending=[True, False])  # soonest start first
    done = gr[gr.result.isin(["win", "loss", "push"])]
    def summ(x):
        w, l, p = (x.result == "win").sum(), (x.result == "loss").sum(), (x.result == "push").sum()
        bc = x.beat_close.dropna().astype(bool)
        mc = x.mkt_clv_pts.dropna()
        return {"plays": int(len(x)), "record": f"{w}-{l}" + (f"-{p}" if p else ""), "units": round(float(x.profit.sum()), 2),
                "roi": round(100 * float(x.profit.mean()), 1) if len(x) else 0.0,
                "avg_ev": round(float(x.ev_pct.mean()), 1) if len(x) else 0.0,
                "beat_close": round(100 * float(bc.mean()), 1) if len(bc) else None,
                "mkt_clv": round(float(mc.mean()), 2) if len(mc) else None,
                "beat_mkt_close": round(100 * float((mc > 0).mean()), 1) if len(mc) else None,
                "flat_pl": round(float(x.flat_pl.sum()), 2), "kelly_pl": round(float(x.kelly_pl.sum()), 2),
                "kelly_staked": round(float(x.kelly_stake.sum()), 2)}
    bym = [dict(market=m, **summ(g)) for m, g in done.groupby("market")]
    bytier = [dict(market="Plays (passed testing)" if t == "play" else "Paper (+EV, not yet proven)", **summ(g))
              for t, g in done.groupby("tier")]
    clean = lambda df: json.loads(df.drop(columns=["kickoff"]).to_json(orient="records"))
    return {"active": clean(act), "graded": clean(gr), "summary": summ(done), "by_market": bym, "by_tier": bytier,
            "weekly": weekly(log), "state": STATE}

def implied(price):
    p = pd.to_numeric(price, errors="coerce")
    return (-p / (-p + 100)).where(p < 0, 100 / (p + 100))

def weekly(log):
    """Weekly summary: record/units/ROI from graded plays, closing-line value from every play whose game has started.
    CLV = the market's no-vig closing probability for our side at our line minus the break-even % of the price we took,
    in percentage points (tracker.close_check, all US+EU books). Where that is missing (no closing quote at our line),
    a play beats the close if the consensus line moved our way. Plays without a market close yet fall back to
    FanDuel's last pregame implied % minus the implied % we logged at (same line), or FanDuel's line move."""
    x = log.copy()
    local = pd.to_datetime(x.commence, utc=True).dt.tz_convert(datetime.now().astimezone().tzinfo).dt.tz_localize(None)
    x["week_start"] = (local.dt.normalize() - pd.to_timedelta((local.dt.weekday - 1) % 7, unit="D"))  # NFL week: Tue-Mon
    started = pd.to_datetime(x.commence, utc=True) <= pd.Timestamp.now(tz="UTC")
    same = x.last_line == x.line
    x["clv_pts"] = (100 * (implied(x.last_price) - implied(x.price))).where(same & started)
    moved = (x.last_line - x.line) * x.side.map({"over": 1, "under": -1})
    x["beat"] = ((same & (x.clv_pts > 0)) | (~same & (moved > 0))).where(started).astype(float).where(started)
    chk = x.close_checked_at.notna()  # market close recorded: use it, and only it, for these plays
    mkt = pd.to_numeric(x.mkt_clv_pts, errors="coerce")
    cl = pd.to_numeric(x.close_line, errors="coerce")
    mmoved = ((cl - x.line) * x.side.map({"over": 1, "under": -1})).where(mkt.isna() & cl.notna() & (cl != x.line))
    x["clv_pts"] = mkt.where(chk, x.clv_pts)
    x["beat"] = (mkt > 0).astype(float).where(mkt.notna(), (mmoved > 0).astype(float).where(mmoved.notna())).where(chk, x.beat)
    x["graded"] = x.result.isin(["win", "loss", "push"])
    def agg(g):
        d = g[g.graded]; w, l, p = (d.result == "win").sum(), (d.result == "loss").sum(), (d.result == "push").sum()
        num = lambda v, k=1: None if pd.isna(v) else round(float(v), k)
        return {"plays": int(len(g)), "graded": int(len(d)), "open": int(g.result.isna().sum()),
                "record": f"{w}-{l}" + (f"-{p}" if p else ""), "units": round(float(d.profit.sum()), 2),
                "roi": num(100 * d.profit.mean()) if len(d) else None, "avg_ev": num(g.ev_pct.mean()),
                "avg_clv": num(g.clv_pts.mean(), 2), "beat_close": num(100 * g.beat.mean()) if g.beat.notna().any() else None,
                "flat_pl": round(float(d.flat_pl.sum()), 2), "kelly_pl": round(float(d.kelly_pl.sum()), 2),
                "kelly_staked": round(float(d.kelly_stake.sum()), 2)}
    weeks, run_f, run_k = [], 0.0, 0.0
    for k, g in sorted(x.groupby("week_start")):  # oldest first, so the running totals add up over time
        r = dict(week=f"Week of {k:%b %d}", **agg(g))
        run_f += r["flat_pl"]; run_k += r["kelly_pl"]
        r["flat_to_date"], r["kelly_to_date"] = round(run_f, 2), round(run_k, 2)
        weeks.append(r)
    weeks.reverse()  # newest week on top
    props = [dict(market=m, **agg(g)) for m, g in x.groupby("market")]
    return {"total": agg(x), "weeks": weeks, "props": sorted(props, key=lambda r: -r["plays"])}

# The page itself is app.html (one responsive page for desktop and phone), read on each request,
# so a change to it goes live without restarting the dashboard.
APP_HTML = os.path.join(HERE, "app.html")

NBA_PROPS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "nba-props")
STALE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "stale-lines")

def _finite(v):
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, dict):
        return {k: _finite(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_finite(x) for x in v]
    return v

def _json(v):
    """Strict JSON for the page: NaN / Infinity (e.g. a pandas mean over no closes) become null, because the
    browser's JSON.parse rejects them and the whole tab would fail to load."""
    try:
        return json.dumps(v, allow_nan=False).encode()
    except ValueError:
        return json.dumps(_finite(v), allow_nan=False).encode()

def _gzip_ok(accept):
    """The browser takes gzip: listed in Accept-Encoding and not refused with q=0."""
    for part in (accept or "").lower().split(","):
        name, _, params = part.strip().partition(";")
        if name.strip() == "gzip":
            return not re.search(r"(^|;)\s*q\s*=\s*0(\.0*)?\s*(;|$)", params)
    return False

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/api/tennis_results"):
            import tennis
            try:
                body = _json(tennis.results())
            except Exception as e:
                body = json.dumps({"available": True, "error": f"{type(e).__name__}: {e}", "live": {}, "graded": []}).encode()
            ctype = "application/json"
        elif self.path.startswith("/api/tennis_retire"):
            try:  # tennis retirement logger: a read-only measurement on Kalshi and Polymarket US (no orders, no logins)
                import tennis
                if tennis.DIR not in sys.path:
                    sys.path.insert(0, tennis.DIR)
                import tennis_retire_log
                v = tennis_retire_log.view()
            except Exception as e:
                v = {"error": f"{type(e).__name__}: {e}"}
            body, ctype = _json(v), "application/json"
        elif self.path.startswith("/api/nba"):
            try:
                import tennis
                if tennis.DIR not in sys.path:
                    sys.path.insert(0, tennis.DIR)
                import nba_live_fav
                v = nba_live_fav.view()
            except Exception as e:
                v = {"error": f"{type(e).__name__}: {e}", "rows": []}
            try:  # NBA live player props vs Kalshi paper log (paper only)
                import tennis
                if tennis.DIR not in sys.path:
                    sys.path.insert(0, tennis.DIR)
                import nba_live_props
                v["live_props"] = nba_live_props.view()
            except Exception as e:
                v["live_props"] = {"error": f"{type(e).__name__}: {e}", "rows": []}
            try:  # NBA 3s main-line paper test (experiment row 9)
                if NBA_PROPS not in sys.path:
                    sys.path.insert(0, NBA_PROPS)
                import paper_view
                v["props3"] = paper_view.view()
            except Exception as e:
                v["props3"] = {"error": f"{type(e).__name__}: {e}", "rows": []}
            body, ctype = _json(v), "application/json"
        elif self.path.startswith("/api/stale_kalshi"):
            try:  # Kalshi stale-line paper bot (paper only)
                if STALE not in sys.path:
                    sys.path.insert(0, STALE)
                import kalshi_bot
                v = kalshi_bot.view()
            except Exception as e:
                v = {"error": f"{type(e).__name__}: {e}"}
            body, ctype = _json(v), "application/json"
        elif self.path.startswith("/api/scratch"):
            try:  # NBA late-scratch prop alerts (paper only)
                if STALE not in sys.path:
                    sys.path.insert(0, STALE)
                import late_scratch
                v = late_scratch.view()
            except Exception as e:
                v = {"error": f"{type(e).__name__}: {e}"}
            body, ctype = _json(v), "application/json"
        elif self.path.startswith("/api/stale"):
            try:
                if STALE not in sys.path:
                    sys.path.insert(0, STALE)
                import stale_lines
                v = stale_lines.view()
            except Exception as e:
                v = {"error": f"{type(e).__name__}: {e}"}
            body, ctype = _json(v), "application/json"
        elif self.path.startswith("/api/clv"):
            try:  # CLV by market across the trackers, losing markets flagged (Thomas, 2026-12-17)
                if STALE not in sys.path:
                    sys.path.insert(0, STALE)
                import clv
                v = clv.view()
            except Exception as e:
                v = {"error": f"{type(e).__name__}: {e}", "markets": []}
            body, ctype = _json(v), "application/json"
        elif self.path.startswith("/api/kalshi_temp"):
            try:  # paper market-making test on Kalshi's international temperature markets (paper only)
                if STALE not in sys.path:
                    sys.path.insert(0, STALE)
                import kalshi_temp_mm
                v = kalshi_temp_mm.view()
            except Exception as e:
                v = {"error": f"{type(e).__name__}: {e}"}
            body, ctype = _json(v), "application/json"
        elif self.path.startswith("/api/kalshi_new"):
            try:  # Kalshi new-series watcher and its paper taker rule (paper only)
                if STALE not in sys.path:
                    sys.path.insert(0, STALE)
                import kalshi_new_series
                v = kalshi_new_series.view()
            except Exception as e:
                v = {"error": f"{type(e).__name__}: {e}"}
            body, ctype = _json(v), "application/json"
        elif self.path.startswith("/api/kalshi_maker"):
            try:  # Kalshi maker paper tracker (paper only; view says whether it is on)
                if STALE not in sys.path:
                    sys.path.insert(0, STALE)
                import kalshi_maker_paper
                v = kalshi_maker_paper.view()
            except Exception as e:
                v = {"error": f"{type(e).__name__}: {e}"}
            body, ctype = _json(v), "application/json"
        elif self.path.startswith("/api/kalshi"):
            try:
                import tennis
                if tennis.DIR not in sys.path:
                    sys.path.insert(0, tennis.DIR)
                import kalshi_tracker
                body = _json(kalshi_tracker.view())
            except Exception as e:
                body = json.dumps({"error": f"{type(e).__name__}: {e}", "summary": [], "recent": []}).encode()
            ctype = "application/json"
        elif self.path.startswith("/api/tennis"):
            import tennis
            body, ctype = _json(tennis.data()), "application/json"
        elif self.path.startswith("/api"):
            body, ctype = _json(data()), "application/json"
        else:
            with open(APP_HTML, encoding="utf-8") as f:  # same page for /, /m and /desktop: it adapts to the screen
                body = f.read().encode()
            ctype = "text/html; charset=utf-8"
        # gzip what the phone downloads every minute (/api/kalshi_maker is about 1.3 MB, /api/stale 0.6 MB; JSON
        # shrinks 5-10x) when the browser asks for it; health.py, update.sh and curl don't ask and get it plain
        gz = len(body) > 2048 and _gzip_ok(self.headers.get("Accept-Encoding"))
        if gz:
            body = gzip.compress(body, 6)
        self.send_response(200); self.send_header("Content-Type", ctype)
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Vary", "Accept-Encoding"); self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        # endpoints that write: hand-entered UTR ratings for a tennis match; the Kalshi paper bots' kill switches;
        # the Polymarket US key box (stores a key for the market-data stream, never returns it).
        # Only JSON, and never from another site: a web page Thomas opens elsewhere could otherwise send a plain form
        # POST here through his browser (no login on the tailnet). A JSON POST from another site needs a CORS
        # preflight, which this server never grants; Sec-Fetch-Site is the browser's own word on where it came from.
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json" or (self.headers.get("Sec-Fetch-Site") or "").lower() == "cross-site":
            self.send_response(403); self.send_header("Content-Type", "application/json"); self.end_headers()
            self.wfile.write(b'{"ok":false,"error":"JSON from this page only"}')
            return
        if self.path.startswith("/api/stale_kalshi/kill"):
            try:
                if STALE not in sys.path:
                    sys.path.insert(0, STALE)
                import kalshi_bot
                n = int(self.headers.get("Content-Length") or 0)
                b = json.loads(self.rfile.read(min(n, 1000)) or b"{}")
                code, body = 200, json.dumps({"ok": True, "killed": kalshi_bot.set_kill(bool(b.get("on")))}).encode()
            except Exception as e:
                code, body = 400, json.dumps({"ok": False, "error": str(e)}).encode()
        elif self.path.startswith("/api/kalshi_maker/kill"):
            try:
                if STALE not in sys.path:
                    sys.path.insert(0, STALE)
                import kalshi_maker_paper
                n = int(self.headers.get("Content-Length") or 0)
                b = json.loads(self.rfile.read(min(n, 1000)) or b"{}")
                code, body = 200, json.dumps({"ok": True, "killed": kalshi_maker_paper.set_kill(bool(b.get("on")))}).encode()
            except Exception as e:
                code, body = 400, json.dumps({"ok": False, "error": str(e)}).encode()
        elif self.path.startswith("/api/tennis_retire/key"):
            # Thomas's Polymarket US key for the live order book (pmus_stream: market data only, no order code). It is
            # stored on the server and never sent back, logged or echoed: the answer says only whether one is saved.
            try:
                import tennis
                if tennis.DIR not in sys.path:
                    sys.path.insert(0, tennis.DIR)
                import pmus_stream
                n = int(self.headers.get("Content-Length") or 0)
                try:
                    b = json.loads(self.rfile.read(min(n, 4000)) or b"{}")
                except ValueError:
                    raise ValueError("Could not read that. Try again.")
                k = pmus_stream.clear_key() if b.get("clear") else pmus_stream.save_key(b.get("key_id"), b.get("secret"))
                code, body = 200, json.dumps({"ok": True, "key": k}).encode()
            except ValueError as e:
                code, body = 400, json.dumps({"ok": False, "error": str(e)}).encode()
            except Exception as e:
                code, body = 400, json.dumps({"ok": False, "error": type(e).__name__}).encode()
        elif self.path.startswith("/api/utr"):
            import tennis
            try:
                n = int(self.headers.get("Content-Length") or 0)
                b = json.loads(self.rfile.read(min(n, 10000)) or b"{}")
                tennis.save_utr(b.get("source"), b.get("match_id"), b.get("fav_utr"), b.get("dog_utr"))
                code, body = 200, b'{"ok":true}'
            except Exception as e:
                code, body = 400, json.dumps({"ok": False, "error": str(e)}).encode()
        else:
            code, body = 404, b"{}"
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a):
        pass

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--every", type=float, default=15, help="minutes between scans")
    ap.add_argument("--hours", type=float, default=72, help="scan games starting within this many hours")
    ap.add_argument("--port", type=int, default=8050)
    ap.add_argument("--view-only", action="store_true")
    a = ap.parse_args()
    if not a.view_only:
        if NFL_SCAN:
            threading.Thread(target=worker, args=(a.every, a.hours), daemon=True).start()
            threading.Thread(target=grader, daemon=True).start()
        import tennis; tennis.start()
        # NBA spread-fade paper log removed (Thomas, 2026-12-18); its old CSV stays in tracking/
        if tennis.DIR not in sys.path:
            sys.path.insert(0, tennis.DIR)
        try:  # NBA live favourites vs Kalshi paper log (Thomas, 2026-12-11): Odds API every 60 s during games
            import nba_live_fav; nba_live_fav.start()
        except Exception as e:
            print(f"nba_live_fav not started: {e}")
        try:  # NBA live player props vs Kalshi paper log (Thomas, 2026-12-18): 4 credits a live game a minute
            import nba_live_props; nba_live_props.start()
        except Exception as e:
            print(f"nba_live_props not started: {e}")
        try:  # tennis retirement logger (Thomas, 2026-12-20): read-only, public GETs to Kalshi and Polymarket US
            import tennis_retire_log; tennis_retire_log.start()
        except Exception as e:
            print(f"tennis_retire_log not started: {e}")
        try:  # NBA 3s main-line paper test (Thomas, 2026-12-12): nightly run at 09:30 ET in its own process
            if NBA_PROPS not in sys.path:
                sys.path.insert(0, NBA_PROPS)
            import paper_view; paper_view.start()
        except Exception as e:
            print(f"nba 3s paper test not started: {e}")
        # The stale-line scanner and the late-scratch alerts do NOT start here any more (Thomas, 2026-12-18): they run
        # in their own service (linesmith-scanner, stale-lines/scanner.py), so a dashboard restart no longer stops the
        # alerts. This process only reads what they write (/api/stale, /api/scratch).
        try:  # Kalshi paper tracker (Thomas, 2026-12-17): paper only, OFF unless KALSHI_MAKER_ON=1 (start() checks)
            if STALE not in sys.path:
                sys.path.insert(0, STALE)
            import kalshi_maker_paper; kalshi_maker_paper.start()
        except Exception as e:
            print(f"kalshi_maker_paper not started: {e}")
        try:  # paper market making on Kalshi's temperature ladders + new-series watcher (Thomas, 2026-12-18): paper only
            if STALE not in sys.path:
                sys.path.insert(0, STALE)
            import kalshi_temp_mm; kalshi_temp_mm.start()
            import kalshi_new_series; kalshi_new_series.start()
        except Exception as e:
            print(f"kalshi temperature paper tests not started: {e}")
        try:  # weekly Discord report (Thomas, 2026-12-17): Mondays 9:30 AM ET, stale lines + CLV + Kalshi paper test
            if STALE not in sys.path:
                sys.path.insert(0, STALE)
            import weekly_report; weekly_report.start()
        except Exception as e:
            print(f"weekly_report not started: {e}")
    url = f"http://localhost:{a.port}"
    print(f"Dashboard at {url}  (Ctrl+C to stop)")
    ThreadingHTTPServer(("127.0.0.1", a.port), H).serve_forever()
