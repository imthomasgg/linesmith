"""Real-time mispriced prop scanner.

Turns the v2 model's probability for every prop into fair odds, then compares those
fair odds to EVERY sportsbook's actual price (not just the consensus) and ranks the
offers by expected value.

  python scan_live.py                     one scan, writes props_live_scan.csv
  python scan_live.py --watch 10          rescan every 10 minutes, printing only new alerts
  python scan_live.py --min-ev 0.04 --all-markets --books all   (default: FanDuel only)

Implied probability of an American price:  -150 -> 150/250 = 60.0%,  +130 -> 100/230 = 43.5%
Fair odds of a probability p:              p >= 50%: -100*p/(1-p)   p < 50%: +100*(1-p)/p
Expected value per $1:                     p * payout - (1 - p)

Credits: about 100 per game per scan (10 prop markets, US books).
"""
import argparse, os, sys, time
from datetime import datetime, timezone
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import props as P, props2 as Q, props3 as R, fetch_odds as F

# markets where v2 made money at typical prices in the 2024-26 walk-forward backtest
PICK_MARKETS = ["rec", "rush_yds", "rush_att", "pass_att"]

def implied(price):
    p = np.asarray(price, float)
    return np.where(p < 0, -p / (-p + 100), 100 / (p + 100))

def fair_american(p):
    p = np.clip(np.asarray(p, float), 0.01, 0.99)
    return np.where(p >= 0.5, -100 * p / (1 - p), 100 * (1 - p) / p).round()

def payout(price):
    p = np.asarray(price, float)
    return np.where(p < 0, 100 / np.abs(p), p / 100)

class Scanner:
    def __init__(self, refresh=False):
        P.fetch(refresh); Q.fetch(refresh)
        # v3 features = v2 features + injury-redistributed volume; the v2 models use the v2 subset,
        # the extra columns only flag players inheriting a big share from an Out/Doubtful teammate
        d = R.features_v3(P.load_stats(), P.game_context())
        hist, fut = d[d.is_future == 0], d[d.is_future == 1]
        self.fut = fut[~fut.status.isin(["Out", "Doubtful"])]
        self.fut = self.fut[~((self.fut.position == "QB") & (self.fut.attempts_ewm < 20))]
        self.fut = self.fut.assign(key=self.fut.player_display_name.map(P.norm),
                                   injury_boost=R.big_injury_spot(self.fut))
        bets = pd.read_csv(os.path.join(HERE, "props_v2_bets.csv"))
        self.models, self.s2 = {}, {}
        for mk in P.MARKETS:
            m = Q.PropModel2(mk); e = m.eligible(hist)
            m.fit(e[e.season < P.CUR], e[e.season == P.CUR])
            tr = bets[(bets.market == mk) & (bets.actual != bets.line)]
            if len(tr) >= 300:
                self.models[mk], self.s2[mk] = m, Q.Stage2().fit(tr)
        self.last_day = pd.to_datetime(self.fut.gameday).max() + pd.Timedelta(days=1)

    def scan(self, books=None, hours=None):
        rows, rem, n_games = F.live_books(hours=hours)
        if not rows:
            self.credits_left, self.n_games = rem, n_games
            return pd.DataFrame()
        o = pd.DataFrame(rows, columns=F.BOOK_HEADER)
        # compare on the US calendar date: night games kick off after midnight UTC (e.g. MNF 01:15Z Tuesday)
        o = o[pd.to_datetime(o.commence).dt.tz_localize(None) - pd.Timedelta(hours=8) <= self.last_day]
        o["key"] = o.player.map(P.norm)
        o["imp"] = implied(o.price)
        if o.empty:
            self.credits_left, self.n_games = rem, n_games
            return pd.DataFrame()

        # consensus no-vig probability of OVER at each (game, market, player, line)
        piv = o.pivot_table(index=["event_id", "market", "key", "line"], columns="side", values="imp", aggfunc="median")
        if not {"over", "under"} <= set(piv.columns):
            # nothing two-sided on the board (e.g. only games beyond the model's week, or books not posted yet)
            self.credits_left, self.n_games = rem, n_games
            return pd.DataFrame()
        piv = piv.dropna(subset=["over", "under"])
        piv["p_mkt"] = piv.over / (piv.over + piv.under)
        nb = o.groupby(["event_id", "market", "key", "line"]).book.nunique().rename("n_books")
        cons = piv[["p_mkt"]].join(nb).reset_index()

        out = []
        for mk, m in self.models.items():
            lines = o[o.market == mk][["event_id", "market", "key", "player", "line"]].drop_duplicates()
            j = lines.merge(m.eligible(self.fut), on="key")
            if j.empty:
                continue
            j["proj"] = m.predict(j)
            j["p_s1"] = m.p_over(j.proj.values, j.line.values, j.position.values)
            j = j.merge(cons, on=["event_id", "market", "key", "line"], how="left")
            # a line only some books hang (one-sided / alt): borrow the main line's market
            # probability and shift it by what the model says the line difference is worth
            main = j.dropna(subset=["p_mkt"]).sort_values("n_books").groupby("key").tail(1)[["key", "line", "p_mkt", "p_s1"]]
            main.columns = ["key", "main_line", "p_mkt_main", "p_s1_main"]
            j = j.merge(main, on="key", how="left")
            # the main line is the one the most books hang; everything else is an alternate line
            j["alt_line"] = j.line != j.main_line
            j["p_mkt"] = j.p_mkt.fillna((j.p_mkt_main + j.p_s1 - j.p_s1_main).clip(0.02, 0.98))
            j = j.dropna(subset=["p_mkt"])
            if j.empty:  # early in the week a market can have lines but nothing two-sided yet
                continue
            j["p_v2"] = self.s2[mk].predict(j)
            out.append(j[["event_id", "market", "key", "player", "team", "position", "line", "proj",
                          "p_v2", "p_mkt", "questionable", "alt_line", "injury_boost"]])
        if not out:
            self.credits_left, self.n_games = rem, n_games
            return pd.DataFrame()
        pr = pd.concat(out, ignore_index=True)

        # compare every book's price to the model's fair odds
        # the consensus above uses every book; only the books you bet at are compared to fair odds
        offers = o[o.book.isin(books)] if books else o
        x = offers.merge(pr, on=["event_id", "market", "key", "line"], suffixes=("", "_m"))
        x["p_side"] = np.where(x.side == "over", x.p_v2, 1 - x.p_v2)
        x["p_side_mkt"] = np.where(x.side == "over", x.p_mkt, 1 - x.p_mkt)
        x["fair_odds"] = fair_american(x.p_side)
        x["ev"] = x.p_side * payout(x.price) - (1 - x.p_side)
        x["edge_vs_book"] = x.p_side - x.imp
        x["edge_vs_consensus"] = x.p_side - x.p_side_mkt
        x["suspect"] = x.edge_vs_consensus > 0.15
        x["scanned_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        x = x.sort_values("ev", ascending=False)
        self.credits_left, self.n_games = rem, n_games
        return x

COLS = ["player", "team", "market", "side", "line", "book", "price", "fair_odds", "p_side", "imp", "ev",
        "edge_vs_consensus", "proj", "questionable"]

def show(x, min_ev, all_markets, alt_lines=False):
    # skip players inheriting big injury volume: v2 and v3 both lost there in the backtest
    a = x[(x.ev >= min_ev) & ~x.suspect & (x.edge_vs_consensus > 0) & ~x.injury_boost]
    if not alt_lines:  # the backtest only covered main lines; alt-line fair odds are extrapolated
        a = a[~a.alt_line]
    if not all_markets:
        a = a[a.market.isin(PICK_MARKETS)]
    t = a[COLS].copy()
    t["p_side"] = (100 * t.p_side).round(1); t["imp"] = (100 * t.imp).round(1)
    t["ev"] = (100 * t.ev).round(1); t["edge_vs_consensus"] = (100 * t.edge_vs_consensus).round(1)
    t["proj"] = t.proj.round(1)
    t.columns = ["player", "team", "prop", "side", "line", "book", "price", "fair odds", "model %",
                 "book implied %", "EV %", "edge vs consensus %", "projection", "questionable"]
    return t

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--watch", type=float, help="rescan every N minutes")
    ap.add_argument("--min-ev", type=float, default=0.03)
    ap.add_argument("--all-markets", action="store_true", help="include props that didn't backtest well")
    ap.add_argument("--books", default="fanduel", help="books you bet at (comma-separated keys); 'all' for every book")
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--alt-lines", action="store_true", help="also show alternate lines (untested, extrapolated)")
    a = ap.parse_args()
    books = None if a.books == "all" else a.books.split(",")
    sc = Scanner(a.refresh)
    seen = set()
    while True:
        x = sc.scan(books)
        x.round(4).to_csv(os.path.join(HERE, "props_live_scan.csv"), index=False)
        t = show(x, a.min_ev, a.all_markets, a.alt_lines)
        new = t[[k not in seen for k in zip(t.player, t.prop, t.side, t.line, t.book, t.price)]]
        seen |= set(zip(t.player, t.prop, t.side, t.line, t.book, t.price))
        if not new.empty:
            log = os.path.join(HERE, "props_live_alerts.csv")
            new.assign(scanned_at=x.scanned_at.iloc[0]).to_csv(log, mode="a", header=not os.path.exists(log), index=False)
        stamp = datetime.now().strftime("%H:%M")
        print(f"\n[{stamp}] {sc.n_games} games, {x.groupby(['player', 'market', 'line', 'book']).ngroups} book offers priced, "
              f"{len(t)} at EV >= {a.min_ev:.0%} ({len(new)} new). Credits left: {sc.credits_left}")
        if not new.empty:
            print(new.head(40).to_string(index=False))
        if not a.watch:
            break
        time.sleep(a.watch * 60)

if __name__ == "__main__":
    main()
