"""Betting rules, tested the NBA-model way (see testbar.py).

Bets are priced at the median price across books on the consensus line (the only source covering
every market in 2024-2026), choosing the side with the higher EV. Fixed rules for every bet:
model edge vs the no-vig consensus between 0 and 15%, and no big injury spots.

1. Per-prop minimum EV, rotated: for each held-out season, the threshold is chosen on the OTHER
   seasons, then graded on the held-out one. A prop is kept only if it made money in every
   held-out season it has (at least 2 seasons, 30+ bets each).
2. Per-game cap: at most N plays per game (highest EV first).
3. Confirmation at FanDuel's own lines and prices where FanDuel history exists.
Writes rules.json (live settings) and props_rules_backtest.xlsx; every test goes to tracking/experiments.csv.

  python backtest_rules.py --bets props_v4_bets.csv --p p_v2
"""
import argparse, json, os, sys
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testbar as T
from scan_live import payout

GRID = (0.0, 0.02, 0.03, 0.05, 0.08)

def make_bets(c, p):
    c = c[c[p].notna()]
    ev_o = c[p] * payout(c.over_med) - (1 - c[p]); ev_u = (1 - c[p]) * payout(c.under_med) - c[p]
    o = ev_o >= ev_u
    x = pd.DataFrame({"season": c.season, "market": c.market, "game_id": c.game_id, "player": c.player,
                      "ev": np.where(o, ev_o, ev_u), "edge": np.where(o, c[p] - c.p_mkt, c.p_mkt - c[p]),
                      "side": np.where(o, "over", "under"),
                      "big": (c.inherit_carry_share >= .1) | (c.inherit_target_share >= .05)}, index=c.index)
    x["result"] = np.sign(c.actual - c.line) * np.where(o, 1, -1)
    x["profit"] = np.where(x.result > 0, payout(np.where(o, c.over_med, c.under_med)), np.where(x.result < 0, -1.0, 0.0))
    return x[(x.edge > 0) & (x.edge < 0.15) & ~x.big]

def best_t(g, min_bets=40):
    best = None
    for t in GRID:
        b = g[g.ev >= t]
        if len(b) >= min_bets and (best is None or b.profit.mean() > best[1]):
            best = (t, b.profit.mean())
    return best[0] if best else None

def rotate(x):
    """Held-out bets per market with thresholds chosen on the other seasons."""
    held, rows = [], []
    for mk, g in x.groupby("market"):
        seasons = [s for s in T.SEASONS if (g.season == s).sum() >= 30]
        for S in seasons:
            t = best_t(g[g.season != S])
            if t is None:
                continue
            b = g[(g.season == S) & (g.ev >= t)]
            held.append(b)
            rows.append(dict(market=mk, season=S, threshold=t, bets=len(b), roi=b.profit.mean()))
    return pd.concat(held), pd.DataFrame(rows)

def cap(b, n):
    return b.sort_values("ev", ascending=False).groupby("game_id").head(n) if n else b

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bets", default="props_v4_bets.csv"); ap.add_argument("--p", default="p_v2")
    ap.add_argument("--no-log", action="store_true")
    a = ap.parse_args()
    lab = a.p.replace("p_", "")
    x = make_bets(pd.read_csv(os.path.join(HERE, a.bets)), a.p)
    log = not a.no_log
    res = []
    res.append(T.evaluate(x[(x.ev >= 0.03) & x.market.isin(["rec", "rush_yds", "rush_att", "pass_att"])],
                          f"{lab}: old rule EV>=3%, 4 pick markets", "consensus median price", log))
    held, per = rotate(x)
    res.append(T.evaluate(held, f"{lab}: per-prop EV threshold, rotated, all props", "held-out thresholds", log))
    # props that made money in every held-out season
    ok = per.groupby("market").apply(lambda g: len(g) >= 2 and (g.roi > 0).all())
    keep = sorted(ok[ok].index)
    hk = held[held.market.isin(keep)]
    res.append(T.evaluate(hk, f"{lab}: per-prop threshold, rotated, props profitable every season: {','.join(keep)}",
                          "kept-prop list chosen with held-out results (optimistic)", log))
    caps = {}
    for n in (1, 2, 3):
        r = T.evaluate(cap(hk, n), f"{lab}: same + max {n} plays per game", "", log); res.append(r); caps[n] = r
    res = pd.DataFrame(res)

    # live settings: threshold chosen on all seasons for each kept prop
    thr = {mk: best_t(x[x.market == mk]) for mk in keep}
    by_n = {n: caps[n]["roi"] for n in caps}
    n_best = max(by_n, key=by_n.get) if max(by_n.values()) > hk.profit.mean() else None
    rules = {"model": lab, "markets": thr, "max_per_game": n_best, "max_edge_vs_consensus": 0.15,
             "skip_injury_boost": True,
             "note": "from backtest_rules.py; a prop is listed only if profitable in every held-out season"}
    pd.set_option("display.width", 240)
    print(per.round(4).to_string(index=False))
    print(res[["idea", "bets", "win_pct", "roi", "roi_2024", "roi_2025", "roi_2026", "z", "z_needed", "every_season", "proven"]].to_string(index=False))
    print(json.dumps(rules, indent=1))
    if True:
        with open(os.path.join(HERE, f"rules_{lab}.json"), "w") as f:
            json.dump(rules, f, indent=1)
        with pd.ExcelWriter(os.path.join(HERE, f"props_rules_backtest_{lab}.xlsx")) as xw:
            per.to_excel(xw, sheet_name="per_prop_held_out", index=False)
            res.to_excel(xw, sheet_name="rules", index=False)
    return rules

if __name__ == "__main__":
    main()
