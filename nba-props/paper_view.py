"""Dashboard side of the NBA 3s paper test: starts the nightly run and serves what the NBA tab shows."""
import os, sys, json, csv, subprocess, threading, time, datetime as dt
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("NBA_DATA", os.path.join(HERE, "data"))
PAPER = os.path.join(DATA, "paper")
RUN_AT = (9, 30)            # Eastern: hoopR publishes the night's box scores around 7:30 ET, so run after that
_lock = threading.Lock()
_state = {"running": False, "thread": False}


def _et_now():
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo("America/New_York"))
    except Exception:
        return dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=5)


def run_now():
    if not _lock.acquire(blocking=False):
        return False
    try:
        _state["running"] = True
        os.makedirs(PAPER, exist_ok=True)
        with open(os.path.join(PAPER, "run.log"), "a", encoding="utf-8") as log:
            log.write(f"\n=== {dt.datetime.now(dt.timezone.utc).isoformat()} ===\n"); log.flush()
            subprocess.run([sys.executable, "-u", os.path.join(HERE, "server_paper.py")], cwd=HERE,
                           stdout=log, stderr=subprocess.STDOUT, timeout=3 * 3600)
    except Exception as e:
        print(f"nba 3s paper run failed: {e}")
    finally:
        _state["running"] = False; _lock.release()
    return True


def _last_start():
    try:
        return dt.datetime.fromisoformat(json.load(open(os.path.join(PAPER, "status.json")))["started"])
    except Exception:
        return None


def _loop():
    while True:
        try:
            now = _et_now(); last = _last_start()
            due = now.replace(hour=RUN_AT[0], minute=RUN_AT[1], second=0, microsecond=0)
            if now < due:
                due -= dt.timedelta(days=1)
            if last is None or last < due.astimezone(dt.timezone.utc):
                run_now()
        except Exception as e:
            print(f"nba 3s paper loop: {e}")
        time.sleep(300)


def start():
    if not _state["thread"]:
        _state["thread"] = True
        threading.Thread(target=_loop, daemon=True, name="nba_props_paper").start()


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


VARIANTS = (("blend25", "25% model blend", "paper_summary.json", "paper_bets.csv",
             "25% model / 75% no-vig market, edge 6%+, within 12 pts of the market (row 9)"),
            ("calib", "Calibration layer", "paper_summary_calib.json", "paper_bets_calib.csv",
             "about 42% model / 51% market on the logit scale, fit on 2023-26, edge 8%+, within 12 pts (row 13)"))
KEEP = ("date", "name", "team", "opp", "side", "point", "best_dec", "med_dec", "best_book", "p_model", "p_fair",
        "y", "win", "pnl_best", "clv", "kelly_bet_stake", "kelly_bet_u")
TEXT = ("date", "name", "team", "opp", "side", "best_book")


def _rows(path):
    """The newest 200 bets for the table, and the P/L of every settled bet, oldest first, for the Cumulative units
    chart (a chart summed from the 200 shown would leave out the oldest bets once there are more)."""
    try:
        with open(path, encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
    except Exception:
        return [], []
    old_first = sorted(rows, key=lambda r: r.get("date", ""))
    curve = [round(x, 4) for x in (_num(r.get("pnl_best")) for r in old_first) if x is not None]
    rows.sort(key=lambda r: r.get("date", ""), reverse=True)
    return [{k: (r.get(k) if k in TEXT else _num(r.get(k))) for k in KEEP} for r in rows[:200]], curve


def view():
    out = {"running": _state["running"], "status": None, "summary": None, "rows": [], "credits_cap": 18000, "variants": []}
    try:
        out["status"] = json.load(open(os.path.join(PAPER, "status.json")))
    except Exception:
        pass
    try:
        out["credits_used"] = int(open(os.path.join(PAPER, "paper_spent.txt")).read())
    except Exception:
        out["credits_used"] = 0
    for key, label, sf, bf, rule in VARIANTS:
        try:
            summ = json.load(open(os.path.join(PAPER, sf)))
        except Exception:
            summ = None
        rows, curve = _rows(os.path.join(PAPER, bf))
        out["variants"].append({"key": key, "label": label, "rule": rule, "summary": summ, "rows": rows, "curve": curve})
    out["summary"], out["rows"] = out["variants"][0]["summary"], out["variants"][0]["rows"]
    return out
