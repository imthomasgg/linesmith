"""Bet sizing on the FanDuel-only backtest: flat 1% vs half / quarter Kelly (2% cap per play).

Plays settle by slate (same game day): stakes are sized from the bankroll at the start of the day,
so simultaneous bets can't use each other's winnings.   python backtest_kelly.py
"""
import os, sys
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from scan_live import PICK_MARKETS, payout

def kelly(p, price):
    b = payout(price)
    return np.clip((b * p - (1 - p)) / b, 0, None)

def simulate(b, stake_fn, start=100.0):
    bank, curve = start, []
    for day, g in b.groupby("gameday", sort=True):
        stakes = stake_fn(g) * bank
        bank += float((stakes * g.profit.values).sum())
        curve.append((day, bank))
    c = pd.DataFrame(curve, columns=["day", "bank"])
    peak = c.bank.cummax()
    return c, float(((c.bank - peak) / peak).min())

def main():
    r = pd.read_csv(os.path.join(HERE, "props_fanduel_bets.csv"))
    g = pd.read_csv(os.path.join(HERE, "data", "games.csv"), usecols=["game_id", "gameday"])
    r = r.merge(g, on="game_id")
    b = r[(r.ev >= 0.03) & (r.edge_cons > 0) & (r.edge_cons < 0.15) & r.market.isin(PICK_MARKETS)].copy()
    b["p_side"] = np.where(b.side == "over", b.p_v2, 1 - b.p_v2)
    b["kelly"] = kelly(b.p_side.values, b.price.values)
    cap = 0.02
    rules = {"Flat 1% of starting bankroll": None,
             "Half Kelly, 2% cap": lambda x: np.minimum(0.5 * x.kelly.values, cap),
             "Quarter Kelly, 2% cap": lambda x: np.minimum(0.25 * x.kelly.values, cap)}
    rows, seasons = [], []
    for name, fn in rules.items():
        for scope, sub in [("2024-26", b)] + [(str(s), b[b.season == s]) for s in sorted(b.season.unique())]:
            if fn is None:  # flat: 1 unit = 1% of the starting bankroll, never resized
                c = sub.groupby("gameday").profit.sum().cumsum().rename("pl").reset_index()
                c["bank"] = 100 + c.pl
                staked = len(sub) * 1.0
                dd = float(((c.bank - c.bank.cummax()) / c.bank.cummax()).min())
                end = float(c.bank.iloc[-1])
                avg = 1.0
            else:
                c, dd = simulate(sub, fn)
                end = float(c.bank.iloc[-1])
                avg = float(100 * np.mean(fn(sub)))
            row = dict(sizing=name, period=scope, plays=len(sub), avg_stake_pct=round(avg, 2),
                       end_bankroll=round(end, 1), growth_pct=round(end - 100, 1), max_drawdown_pct=round(100 * dd, 1))
            (rows if scope == "2024-26" else seasons).append(row)
    out, by_s = pd.DataFrame(rows), pd.DataFrame(seasons)
    flat_roi = b.profit.mean()
    cap_hit = {n: float((np.minimum(k * b.kelly, cap) >= cap).mean()) for n, k in (("half", 0.5), ("quarter", 0.25))}
    pd.set_option("display.width", 200)
    print(f"{len(b)} plays, flat ROI per play {100*flat_roi:.2f}%. Share of plays at the 2% cap: half {cap_hit['half']:.0%}, quarter {cap_hit['quarter']:.0%}")
    print(out.to_string(index=False)); print(by_s.to_string(index=False))
    # does the model's EV estimate rank plays well? (Kelly depends on it)
    b["ev_band"] = pd.cut(b.ev, [0.03, 0.05, 0.08, 0.12, 1])
    band = b.groupby("ev_band").agg(plays=("profit", "size"), predicted_ev=("ev", "mean"), actual_roi=("profit", "mean")).round(3)
    print(band.to_string())
    with pd.ExcelWriter(os.path.join(HERE, "props_kelly_backtest.xlsx")) as xw:
        out.to_excel(xw, sheet_name="overall", index=False); by_s.to_excel(xw, sheet_name="by_season", index=False)
        band.reset_index().astype({"ev_band": str}).to_excel(xw, sheet_name="ev_bands", index=False)

if __name__ == "__main__":
    main()
