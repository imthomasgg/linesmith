"""Dashboard side of the NBA 3s paper test: starts the nightly run and serves what the NBA tab shows."""
import os, sys, json, csv, subprocess, threading, time, datetime as dt
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("NBA_DATA", os.path.join(HERE, "data"))
PAPER = os.path.join(DATA, "paper")
RUN_AT = (5, 30)            # Eastern, after the night's games and before the box scores are needed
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


def view():
    out = {"running": _state["running"], "status": None, "summary": None, "rows": [], "credits_cap": 18000}
    for k, f in (("status", "status.json"), ("summary", "paper_summary.json")):
        try:
            out[k] = json.load(open(os.path.join(PAPER, f)))
        except Exception:
            pass
    try:
        out["credits_used"] = int(open(os.path.join(PAPER, "paper_spent.txt")).read())
    except Exception:
        out["credits_used"] = 0
    try:
        with open(os.path.join(PAPER, "paper_bets.csv"), encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        rows.sort(key=lambda r: r.get("date", ""), reverse=True)
        keep = ("date", "name", "team", "opp", "side", "point", "best_dec", "med_dec", "best_book", "p_model", "p_fair",
                "y", "win", "pnl_best", "clv", "kelly_bet_stake", "kelly_bet_u")
        out["rows"] = [{k: (r.get(k) if k in ("date", "name", "team", "opp", "side", "best_book") else _num(r.get(k)))
                        for k in keep} for r in rows[:200]]
    except Exception:
        pass
    return out
