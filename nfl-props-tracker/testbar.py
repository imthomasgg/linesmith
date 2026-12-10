"""Testing discipline borrowed from the NBA model.

Every rule/model idea is logged to tracking/experiments.csv, failures included. An idea only goes
live if it is profitable in EVERY held-out season it has data for (2024-2026, at least two, 30+ bets each). Separately, the
evidence bar rises with the number of ideas tried: the z-score needed is sqrt(2 ln N), the size of
the best result you'd expect from N ideas that are pure noise. Clearing it marks a rule "proven".
"""
import os
from datetime import datetime, timezone
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, "tracking", "experiments.csv")
SEASONS = (2024, 2025, 2026)

def load():
    return pd.read_csv(LOG) if os.path.exists(LOG) else pd.DataFrame()

def z_needed(n_tests):
    return float(np.sqrt(2 * np.log(max(n_tests, 2))))

def evaluate(b, idea, notes="", log=True):
    """b: bets with columns season, result (+1/0/-1), profit (per 1 unit)."""
    row = {"logged_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "idea": idea,
           "bets": len(b), "win_pct": round(((b.result > 0).sum() / max((b.result != 0).sum(), 1)), 4),
           "roi": round(b.profit.mean(), 4) if len(b) else np.nan}
    for s in SEASONS:
        x = b[b.season == s]
        row[f"roi_{s}"] = round(x.profit.mean(), 4) if len(x) else np.nan
        row[f"bets_{s}"] = len(x)
    row["z"] = round(b.profit.mean() / (b.profit.std() / np.sqrt(len(b))), 2) if len(b) > 30 else np.nan
    prev = load()
    n = len(prev) + 1
    row["tests_so_far"], row["z_needed"] = n, round(z_needed(n), 2)
    have = [s for s in SEASONS if row[f"bets_{s}"] >= 30]  # some props have no FanDuel/consensus history in 2024
    row["every_season"] = bool(len(have) >= 2 and all(row[f"roi_{s}"] > 0 for s in have))
    row["proven"] = bool(row["every_season"] and row["z"] >= row["z_needed"])
    row["notes"] = notes
    if log:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        pd.concat([prev, pd.DataFrame([row])], ignore_index=True).to_csv(LOG, index=False)
    return row
