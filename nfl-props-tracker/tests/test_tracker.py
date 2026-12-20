"""Offline test for the NFL play tracker's log and grader. Temp files, fake ESPN, no network."""
import os, sys, tempfile, threading
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np, pandas as pd
import tracker as T

tmp = tempfile.mkdtemp()
T.LOG = os.path.join(tmp, "plays.csv")

# ---- the log is swapped in whole: a reader (the dashboard, health check) never sees a half-written file
n = 3000
big = pd.DataFrame({c: ["x"] * n for c in T.COLS})
for c in ("line", "price", "ev_pct", "last_price", "last_line", "profit"):
    big[c] = 1.5
big["result"] = np.nan
T.save(big)
stop, bad = [], []
def writer():
    while not stop:
        T.save(big)
th = threading.Thread(target=writer); th.start()
for _ in range(200):
    try:
        if len(T.load()) != n:
            bad.append("short")
    except Exception as e:
        bad.append(repr(e))
stop.append(1); th.join()
assert not bad, bad[:3]
assert not os.path.exists(T.LOG + ".tmp")

# ---- grading: one ESPN lookup per game per pass (not one per play), results as before
import time, types
T._last_nflverse = time.time()  # keep the nflverse backup (a download) out of the test
now = pd.Timestamp.now(tz="UTC")
A, B = "Buffalo Bills @ Miami Dolphins", "Detroit Lions @ Chicago Bears"
ka, kb = (now - pd.Timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ"), (now - pd.Timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
def play(pid, game, kick, player, market, side, line, price):
    return dict(play_id=pid, commence=kick, game=game, player=player, market=market, side=side, line=line, price=price,
                ev_pct=4.0, tier="paper")
T.save(pd.DataFrame([play("a1", A, ka, "James Cook", "rush_yds", "under", 70.5, -110),
                     play("a2", A, ka, "Josh Allen", "pass_att", "over", 32.5, +120),
                     play("a3", A, ka, "Tyreek Hill", "rec", "under", 6.0, -120),
                     play("a4", A, ka, "Khalil Shakir", "rec", "under", 4.5, -105),
                     play("b1", B, kb, "Jahmyr Gibbs", "rush_yds", "over", 80.5, -115),
                     play("b2", B, kb, "Amon-Ra St. Brown", "rec", "over", 7.5, +100)]).reindex(columns=T.COLS))
calls = []
def final_stats(away, home, commence):
    calls.append(home)
    if home == "Miami Dolphins":  # final
        return {"james cook": {"rush_yds": 88.0}, "josh allen": {"pass_att": 40.0}, "tyreek hill": {"rec": 6.0}}
    return None  # Bears game not final yet
sys.modules["espn"] = types.SimpleNamespace(final_stats=final_stats)
T._grade(quiet=True)
assert sorted(calls) == ["Chicago Bears", "Miami Dolphins"], calls
g = T.load().set_index("play_id")
assert [None if pd.isna(x) else x for x in g.result] == ["loss", "win", "push", "void (did not play)", None, None], g.result
assert g.profit.tolist()[:4] == [-1.0, 1.2, 0.0, 0.0]
assert g.actual.tolist()[:3] == [88.0, 40.0, 6.0]

# ESPN down: one failed lookup per game, the plays stay open for the next pass
def down(away, home, commence):
    calls.append(home); raise OSError("timed out")
sys.modules["espn"] = types.SimpleNamespace(final_stats=down)
calls.clear()
T.save(T.load().assign(result=np.nan).astype({"result": object}))
T._grade(quiet=True)
assert sorted(calls) == ["Chicago Bears", "Miami Dolphins"], calls
assert T.load().result.isna().all()

print("tracker tests passed")

# CLV is worked out once per row in load() (self-audit 2026-12-20): a FanDuel price that never moved gives no
# beat_close and clv_pct 0, and was recomputed on every load (about 1 ms a row, ten loads every 15 minutes)
T.LOG = os.path.join(tmp, "clv.csv")
base = dict(game="A @ B", kickoff="2026-12-20T18:00:00Z", market="rec_yds", side="over", line=50.5, price=-110)
rows = [dict(base, play_id="same", player="P1", last_price=-110, last_line=50.5),       # price never moved
        dict(base, play_id="worse", player="P2", last_price=-130, last_line=50.5),      # price moved against
        dict(base, play_id="line", player="P3", last_price=-110, last_line=52.5),       # line moved
        dict(base, play_id="unseen", player="P4", last_price=np.nan, last_line=np.nan)]  # never seen again
pd.DataFrame(rows).reindex(columns=T.COLS).to_csv(T.LOG, index=False)
first = T.load().set_index("play_id")
assert pd.isna(first.at["same", "beat_close"]) and first.at["same", "clv_pct"] == 0.0
assert first.at["worse", "beat_close"] == True and first.at["worse", "clv_pct"] > 0
assert first.at["line", "beat_close"] == True and pd.isna(first.at["unseen", "clv_pct"])
T.save(first.reset_index())
calls, real_clv = [], T.clv
T.clv = lambda *a: calls.append(a) or real_clv(*a)
again = T.load().set_index("play_id")
T.clv = real_clv
assert calls == [], calls   # nothing left to work out: the unmoved price isn't redone
for c in ("beat_close", "clv_pct"):
    assert again[c].astype(object).where(again[c].notna(), None).to_dict() == \
        first[c].astype(object).where(first[c].notna(), None).to_dict(), c
print("clv once OK")
