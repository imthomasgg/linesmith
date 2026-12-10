"""Backtest the props model against REAL historical prop lines (The Odds API, 2023+).

Walk-forward: for each test season S the model is trained on seasons < S-1 and its
outcome distribution calibrated on S-1, so it never sees the games it is graded on.
Lines are the consensus line ~1 hour before kickoff (see fetch_odds.py).

  python backtest_props.py            -> props_realline_backtest.csv + printed summary
"""
import glob, os, sys
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import props as P

TEAMS = {"Arizona Cardinals": "ARI", "Atlanta Falcons": "ATL", "Baltimore Ravens": "BAL",
         "Buffalo Bills": "BUF", "Carolina Panthers": "CAR", "Chicago Bears": "CHI",
         "Cincinnati Bengals": "CIN", "Cleveland Browns": "CLE", "Dallas Cowboys": "DAL",
         "Denver Broncos": "DEN", "Detroit Lions": "DET", "Green Bay Packers": "GB",
         "Houston Texans": "HOU", "Indianapolis Colts": "IND", "Jacksonville Jaguars": "JAX",
         "Kansas City Chiefs": "KC", "Las Vegas Raiders": "LV", "Los Angeles Chargers": "LAC",
         "Los Angeles Rams": "LA", "Miami Dolphins": "MIA", "Minnesota Vikings": "MIN",
         "New England Patriots": "NE", "New Orleans Saints": "NO", "New York Giants": "NYG",
         "New York Jets": "NYJ", "Philadelphia Eagles": "PHI", "Pittsburgh Steelers": "PIT",
         "San Francisco 49ers": "SF", "Seattle Seahawks": "SEA", "Tampa Bay Buccaneers": "TB",
         "Tennessee Titans": "TEN", "Washington Commanders": "WAS"}

def load_lines():
    fs = sorted(glob.glob(os.path.join(HERE, "data", "odds", "hist_*.csv")))
    o = pd.concat(pd.read_csv(f) for f in fs).drop_duplicates(["event_id", "market", "player"])
    o["home_abbr"] = o.home.map(TEAMS); o["away_abbr"] = o.away.map(TEAMS)
    # kickoff in US time: the game's local date is the UTC date minus a few hours
    o["gameday"] = (pd.to_datetime(o.commence) - pd.Timedelta(hours=8)).dt.strftime("%Y-%m-%d")
    g = pd.read_csv(os.path.join(HERE, "data", "games.csv"), usecols=["game_id", "season", "gameday", "home_team", "away_team"])
    o = o.merge(g, left_on=["home_abbr", "away_abbr", "gameday"], right_on=["home_team", "away_team", "gameday"])
    o["key"] = o.player.map(P.norm)
    return o

def outcome(stat_row, market):
    return stat_row[P.MARKETS[market][0]]

def main():
    stats, ctx = P.load_stats(), P.game_context()
    d = P.features(stats, ctx)
    hist = d[d.is_future == 0].copy()
    hist["key"] = hist.player_display_name.map(P.norm)
    lines = load_lines()
    print(f"{len(lines):,} historical props matched to {lines.game_id.nunique()} games")

    out = []
    for S in sorted(lines.season.unique()):
        ls = lines[lines.season == S]
        for mk, m_ in P.MARKETS.items():
            m = P.PropModel(mk)
            e = m.eligible(hist)
            tr, ca = e[e.season < S - 1], e[e.season == S - 1]
            if tr.empty or ca.empty:
                continue
            m.fit(tr, ca)
            cand = e[e.season == S]
            cand = cand[~((cand.position == "QB") & (cand.attempts_ewm < 20))]
            lcols = ["game_id", "key", "player", "line", "over_med", "under_med", "over_best", "under_best"]
            j = ls[ls.market == mk][lcols].merge(cand, on=["game_id", "key"])
            if j.empty:
                continue
            mean = m.predict(j)
            p = m.p_over(mean, j.line.values)
            p = 0.5 + P.SHRINK.get(mk, 1.0) * (p - 0.5)
            po = j.over_med.map(P.american_to_prob)
            pu = j.under_med.map(lambda x: P.american_to_prob(x) if pd.notna(x) else np.nan)
            mkt = np.where(pu.notna(), po / (po + pu), po / 1.07)
            y = j[m.stat].values
            res = pd.DataFrame({"season": S, "game_id": j.game_id, "player": j.player, "market": mk,
                                "line": j.line, "proj": mean, "actual": y, "p_model": p, "p_mkt": mkt,
                                "over_med": j.over_med, "under_med": j.under_med,
                                "over_best": j.over_best, "under_best": j.under_best})
            out.append(res)
    r = pd.concat(out, ignore_index=True)

    # pick the side the model prefers
    r["over_won"] = np.sign(r.actual - r.line)  # 1 over, -1 under, 0 push
    over_side = r.p_model >= r.p_mkt
    r["side"] = np.where(over_side, "over", "under")
    r["edge"] = np.where(over_side, r.p_model - r.p_mkt, (1 - r.p_model) - (1 - r.p_mkt))
    r["result"] = np.where(over_side, r.over_won, -r.over_won)
    for kind in ("med", "best"):
        price = np.where(over_side, r[f"over_{kind}"], r[f"under_{kind}"]).astype(float)
        win = np.where(price < 0, 100 / np.abs(price), price / 100)
        r[f"profit_{kind}"] = np.where(r.result > 0, win, np.where(r.result < 0, -1.0, 0.0))
        r.loc[np.isnan(price), f"profit_{kind}"] = np.nan
    r.to_csv(os.path.join(HERE, "props_realline_bets.csv"), index=False)

    # calibration vs market: Brier on P(over) for two-sided props without pushes
    c = r[(r.over_won != 0) & r.under_med.notna()]
    yo = (c.over_won > 0).astype(float)
    cal = c.assign(bm=(c.p_model - yo) ** 2, bk=(c.p_mkt - yo) ** 2).groupby("market")[["bm", "bk"]].mean()
    cal.columns = ["brier_model", "brier_market"]

    rows = []
    for mk, g in r.groupby("market"):
        for lo, hi in ((0.0, 1), (0.03, 0.15), (0.05, 0.15), (0.08, 0.15), (0.15, 1)):
            b = g[(g.edge >= lo) & (g.edge < hi) & g.profit_med.notna()]
            if b.empty:
                continue
            w, l = (b.result > 0).sum(), (b.result < 0).sum()
            rows.append(dict(market=mk, edge=f"{lo:.0%}-{hi:.0%}" if hi < 1 else f">={lo:.0%}",
                             bets=len(b), win_pct=round(w / max(w + l, 1), 3),
                             roi_median_price=round(b.profit_med.mean(), 3),
                             roi_best_price=round(b.profit_best.mean(), 3)))
    rep = pd.DataFrame(rows)
    allb = r[(r.edge >= 0.03) & (r.edge < 0.15) & r.profit_med.notna()]
    by_season = allb.groupby("season").agg(bets=("result", "size"), win_pct=("result", lambda x: round((x > 0).sum() / max((x != 0).sum(), 1), 3)),
                                           roi_med=("profit_med", "mean"), roi_best=("profit_best", "mean")).round(3)
    pd.set_option("display.width", 200)
    print("\nModel vs market calibration (lower Brier is better):\n", cal.round(4).to_string())
    print("\nBets by market and edge band:\n", rep.to_string(index=False))
    print("\nAll markets, edge 3-15%, by season:\n", by_season.to_string())
    rep.to_csv(os.path.join(HERE, "props_realline_backtest.csv"), index=False)
    cal.to_csv(os.path.join(HERE, "props_realline_calibration.csv"))

if __name__ == "__main__":
    main()
