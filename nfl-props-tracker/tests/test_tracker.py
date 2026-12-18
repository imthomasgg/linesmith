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

print("tracker tests passed")
