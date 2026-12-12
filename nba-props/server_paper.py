"""Nightly server run of the paper test (experiment log row 9). Started by the dashboard each morning (05:30 ET)
as its own process, so its memory is freed when it ends. Steps, each logged to <data>/paper/status.json:

  1. box scores: hoopR 2016-17 .. 2025-26 once, 2026-27 every run
  2. odds: 3s main lines for finished game days since Dec 11 2026 (paper_pull.py, capped at the 18,000 credits
     Thomas approved on Dec 12)
  3. injury reports for those game days (official NBA PDFs, text only)
  4. score every paper game again with the frozen model and rule (paper.py), so late box scores fill in

Data stays in nba-props/data on the server (git-ignored). The frozen model is nba-props/frozen/model_for_2027.pkl.
"""
import os, sys, json, time, traceback, datetime as dt
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("NBA_DATA", os.path.join(HERE, "data"))
os.environ.setdefault("NBA_MODELS", os.path.join(HERE, "frozen"))
sys.path.insert(0, HERE)
DATA = os.environ["NBA_DATA"]
PAPER = os.path.join(DATA, "paper"); INJ = os.path.join(DATA, "injury")
STATUS = os.path.join(PAPER, "status.json")


def run():
    os.makedirs(PAPER, exist_ok=True); os.makedirs(INJ, exist_ok=True)
    st = {"started": dt.datetime.now(dt.timezone.utc).isoformat(), "steps": {}, "ok": True}
    def step(name, f):
        t = time.time()
        try:
            st["steps"][name] = {"ok": True, "result": f(), "secs": round(time.time() - t)}
        except BaseException as e:
            st["ok"] = False
            st["steps"][name] = {"ok": False, "error": f"{type(e).__name__}: {e}", "secs": round(time.time() - t)}
            traceback.print_exc()
        json.dump(st, open(STATUS, "w"), indent=1, default=str)
    import paper, paper_pull
    from nbaprops import injury_fetch
    def box():
        for y in range(2017, 2027):
            paper.refresh_box(y, only_missing=True)
        paper.refresh_box(2027)
        return "ok"
    step("box_scores", box)
    step("odds", lambda: paper_pull.main(PAPER, INJ))
    def inj():
        ev = os.path.join(PAPER, "paper_events.json")
        days = sorted({e["slate"] for e in json.load(open(ev)).values()}) if os.path.exists(ev) else []
        n_days, n_rep, blocked = injury_fetch.fetch(days, os.path.join(INJ, "injury_reports.jsonl"), log=print)
        if blocked:
            raise RuntimeError("injury CDN refused a known report; retrying next run")
        return {"days_done": n_days, "new_reports": n_rep}
    step("injury_reports", inj)
    step("score", lambda: paper.main(refresh=False))
    st["finished"] = dt.datetime.now(dt.timezone.utc).isoformat()
    json.dump(st, open(STATUS, "w"), indent=1, default=str)
    return st


if __name__ == "__main__":
    s = run()
    print(json.dumps({k: v for k, v in s.items() if k != "steps"}))
    sys.exit(0 if s["ok"] else 1)
