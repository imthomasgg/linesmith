"""Play tracker: logs every FanDuel prop the model's fair value shows as +EV, then grades it.

A "play" = a FanDuel main-line prop where the model's probability for one side, priced at
FanDuel's odds, has expected value > 0 (and the model's edge over the all-book no-vig
consensus is between 0 and 15%, so obvious missing-news cases are excluded).
Each play is logged once, at the first scan that finds it (that time, line and price are the
bet). Later scans before kickoff record the latest FanDuel price for closing-line value.

  python tracker.py scan [--hours 30]   scan games starting in the next N hours and log plays
  python tracker.py grade               grade finished games from nflverse stats
  python tracker.py report              results so far
  python tracker.py close               record the no-vig market close for started games (grade does this too)

Log: tracking/plays.csv  (1 unit per play)
"""
import argparse, json, os, sys, threading, time, urllib.request
from datetime import datetime, timezone
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import props as P
from scan_live import Scanner, PICK_MARKETS, payout, implied

LOG = os.path.join(HERE, "tracking", "plays.csv")
MIN_EV = 0.03  # only log plays with expected value of at least 3%
LOCK = threading.RLock()  # scan and grade run in separate threads; one writer at a time
COLS = ["play_id", "logged_at", "commence", "game", "player", "team", "market", "side", "line", "price",
        "fair_odds", "model_pct", "book_implied_pct", "ev_pct", "edge_vs_consensus_pct", "projection",
        "questionable", "backtested_market", "last_price", "last_line", "last_seen_at",
        "actual", "result", "profit", "tier", "min_ev_pct", "playable_to", "beat_close", "clv_pct",
        "close_line", "close_fair_pct", "close_books", "mkt_clv_pts", "close_checked_at"]
RULES = os.path.join(HERE, "rules.json")

def rules():
    with open(RULES) as f:
        return json.load(f)

def playable_to(p, min_ev):
    """Worst American price that still has EV >= min_ev at win probability p."""
    b = (1 + np.asarray(min_ev, float)) / np.asarray(p, float) - 1  # profit per 1 unit staked
    return np.where(b >= 1, 100 * b, -100 / b).round()

def clv(side, line, price, last_line, last_price):
    """Closing-line value vs the last FanDuel price seen before kickoff. Line moves count first."""
    if pd.isna(last_price):
        return np.nan, np.nan
    if last_line != line:
        beat = (last_line > line) if side == "over" else (last_line < line)
        return bool(beat), np.nan
    pts = float(implied(last_price) - implied(price)) * 100  # >0: price got worse after we took it
    return (pts > 0) if pts != 0 else np.nan, round(pts, 1)

def load():
    if os.path.exists(LOG):
        # result is text ("win"/"loss"/...); read it as object so grading works while the column is still empty
        df = pd.read_csv(LOG, dtype={"result": object, "tier": object}).reindex(columns=COLS)
        df["tier"] = df.tier.fillna("paper")
        for c in ("result", "tier", "last_seen_at", "beat_close", "close_checked_at"):  # text columns: keep as text even when empty (pandas 3)
            df[c] = df[c].astype(object)
        # rows whose CLV was never worked out (_scan recomputes it whenever the last price changes); a price that
        # never moved has clv_pct 0 and no beat_close, so beat_close alone redid it on every load (self-audit 2026-12-20)
        todo = df.beat_close.isna() & df.clv_pct.isna() & df.last_price.notna()
        for i in df[todo].index:
            df.loc[i, ["beat_close", "clv_pct"]] = clv(df.at[i, "side"], df.at[i, "line"], df.at[i, "price"],
                                                       df.at[i, "last_line"], df.at[i, "last_price"])
        return df
    return pd.DataFrame(columns=COLS)

def save(df):
    # write a temp file and swap it in: the dashboard reads the log while the scan / grader write it, and a
    # restart mid-write must not leave a cut-off log
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    df[COLS].to_csv(LOG + ".tmp", index=False)
    os.replace(LOG + ".tmp", LOG)

def scan(hours, sc=None):
    with LOCK:
        return _scan(hours, sc)

def _scan(hours, sc=None):
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    sc = sc or Scanner()
    x = sc.scan(["fanduel"], hours=hours)
    log = load()
    if x.empty:
        n = getattr(sc, "n_games", 0) or 0
        print(f"[{now}] " + (f"{n} games in the next {hours:g}h, no two-sided props posted yet. Credits left: {sc.credits_left}"
                             if n else f"no games in the next {hours:g}h")); return
    # injury_boost: player inherits a big share from an Out/Doubtful teammate. In the 2024-26
    # FanDuel backtest those plays went -10.9% ROI (175 bets) vs +1.3% for everything else.
    x = x[~x.alt_line & ~x.suspect & (x.edge_vs_consensus > 0) & ~x.injury_boost]
    x = x[pd.to_datetime(x.commence, utc=True) > pd.Timestamp.now(tz="UTC")]  # pregame props only
    x["play_id"] = (x.event_id + "|" + x.market + "|" + x.key + "|" + x.side)
    x["game"] = x.away + " @ " + x.home
    # refresh last-seen price for open plays still on the board (closing-line value)
    cur = x.set_index("play_id")
    open_ = log.result.isna() & log.play_id.isin(cur.index)
    for i in log[open_].index:
        r = cur.loc[log.at[i, "play_id"]]
        r = r.iloc[0] if isinstance(r, pd.DataFrame) else r
        log.loc[i, ["last_price", "last_line", "last_seen_at"]] = [r.price, r.line, now]
        log.loc[i, ["beat_close", "clv_pct"]] = clv(log.at[i, "side"], log.at[i, "line"], log.at[i, "price"], r.line, r.price)
    # tiers: 'play' = a play type that passed the backtest bar (rules.json); 'paper' = any other +EV prop.
    # Either way nothing under MIN_EV (3%) is logged.
    ru = rules()
    thr = x.market.map(ru["markets"])
    x["tier"] = np.where(thr.notna() & (x.ev >= thr.fillna(9)), "play", "paper")
    x["min_ev"] = np.maximum(np.where(x.tier == "play", thr, ru.get("paper_min_ev", 0.0)), MIN_EV)
    new = x[(x.ev >= x.min_ev - 1e-9) & ~x.play_id.isin(log.play_id)]
    new = new.sort_values("ev", ascending=False).drop_duplicates("play_id")
    if ru.get("max_per_game"):  # cap plays per game, counting plays already logged for that game
        have = log[log.tier == "play"].play_id.str.split("|").str[0].value_counts()
        pl = new[new.tier == "play"].copy()
        pl["n"] = pl.groupby("event_id").cumcount() + pl.event_id.map(have).fillna(0)
        new = new.drop(pl[pl.n >= ru["max_per_game"]].index)
    add = pd.DataFrame({
        "play_id": new.play_id, "logged_at": now, "commence": new.commence, "game": new.game,
        "player": new.player, "team": new.team, "market": new.market, "side": new.side, "line": new.line,
        "price": new.price, "fair_odds": new.fair_odds, "model_pct": (100 * new.p_side).round(1),
        "book_implied_pct": (100 * new.imp).round(1), "ev_pct": (100 * new.ev).round(1),
        "edge_vs_consensus_pct": (100 * new.edge_vs_consensus).round(1), "projection": new.proj.round(1),
        "questionable": new.questionable, "backtested_market": new.market.isin(PICK_MARKETS + ["rec_yds"]),
        "last_price": new.price, "last_line": new.line, "last_seen_at": now,
        "tier": new.tier, "min_ev_pct": (100 * new.min_ev).round(1), "playable_to": playable_to(new.p_side, new.min_ev)})
    log = pd.concat([log, add], ignore_index=True)
    save(log)
    print(f"[{now}] {sc.n_games} games scanned, {len(add)} new plays, {int(log.result.isna().sum())} open. "
          f"Credits left: {sc.credits_left}")
    if len(add):
        print(add[["player", "market", "side", "line", "price", "fair_odds", "ev_pct"]].to_string(index=False))

_last_nflverse = 0.0
CLOSE_LOOKBACK = pd.Timedelta(days=21)  # backfill the market close for plays up to 3 weeks old

def _fair(v, side):
    """No-vig probability of `side` from one book's two-sided quote."""
    o, u = float(implied(v["over"])), float(implied(v["under"]))
    return (o if side == "over" else u) / (o + u)

def close_quotes(ev):
    """{(short market, player key): {line: {book: {"over": price, "under": price}}}} from an Odds API event."""
    import fetch_odds as F
    q = {}
    for b in (ev or {}).get("bookmakers", []):
        for m in b["markets"]:
            if m["key"] not in F.MARKETS:
                continue
            for o in m["outcomes"]:
                side = "over" if o["name"] in ("Over", "Yes") else "under"
                k = (F.MARKETS[m["key"]], P.norm(o.get("description")))
                q.setdefault(k, {}).setdefault(o.get("point", 0.5), {}).setdefault(b["key"], {})[side] = o["price"]
    return q

def market_close(market, side, line, price, lines):
    """Closing no-vig consensus (median across books) for our side at OUR line, and CLV in points:
    closing fair probability minus the break-even probability of the price we took.
    Anytime TD is one-sided at most books: those use the median 'Yes' price less a typical 6% hold."""
    out = {"close_line": np.nan, "close_fair_pct": np.nan, "close_books": 0, "mkt_clv_pts": np.nan}
    if not lines:
        return out
    main = max(lines, key=lambda ln: len(lines[ln]))
    out["close_line"] = main
    at = lines.get(line, {})
    two = [v for v in at.values() if "over" in v and "under" in v]
    if two:
        fair = float(np.median([_fair(v, side) for v in two]))
        out["close_line"], out["close_books"] = line, len(two)
    elif market == "anytime_td" and side == "over" and at:  # Yes only
        fair = float(np.median([implied(v["over"]) for v in at.values() if "over" in v])) / 1.06
        out["close_line"], out["close_books"] = line, len(at)
    else:
        return out
    out["close_fair_pct"] = round(100 * fair, 1)
    out["mkt_clv_pts"] = round(100 * (fair - float(implied(price))), 1)
    return out

def close_check(log=None):
    """Once per game, a few minutes after kickoff: pull The Odds API snapshot from 5 minutes before kickoff
    (US + EU books, Pinnacle included) and record the no-vig closing consensus for every play in that game.
    About 10 credits per market per region per game. Returns the number of plays updated."""
    import fetch_odds as F
    with LOCK:
        log = load() if log is None else log
        now = pd.Timestamp.now(tz="UTC")
        kick = pd.to_datetime(log.commence, utc=True)
        todo = log[log.close_checked_at.isna() & (kick < now - pd.Timedelta(minutes=10)) & (kick > now - CLOSE_LOOKBACK)]
        if todo.empty:
            return 0
        rev = {v: k for k, v in F.MARKETS.items()}
        n = 0
        for (eid, commence), g in todo.groupby([todo.play_id.str.split("|").str[0], "commence"]):
            when = (pd.Timestamp(commence) - pd.Timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
            mk = sorted({rev[m] for m in g.market if m in rev})
            try:
                d, _ = F.get(f"/historical/sports/{F.SPORT}/events/{eid}/odds", regions="us,eu", markets=",".join(mk),
                             oddsFormat="american", date=when)
            except Exception as e:  # network/API trouble: leave unchecked, retry next grade cycle
                print(f"closing odds unavailable for {g.game.iloc[0]}: {e}"); continue
            q = close_quotes((d or {}).get("data"))
            stamp = now.strftime("%Y-%m-%d %H:%M UTC")
            for i, r in g.iterrows():
                c = market_close(r.market, r.side, r.line, r.price, q.get((r.market, P.norm(r.player)), {}))
                for k, v in c.items():
                    log.at[i, k] = v
                log.at[i, "close_checked_at"] = stamp
                n += 1
        if n:
            save(log); print(f"recorded market close for {n} plays")
        return n

def _settle(log, i, r, actual):
    diff = (actual - r.line) * (1 if r.side == "over" else -1)
    res = "win" if diff > 0 else "loss" if diff < 0 else "push"
    log.loc[i, ["actual", "result", "profit"]] = [actual, res,
                                                  float(payout(r.price)) if res == "win" else -1.0 if res == "loss" else 0.0]

def grade(quiet=False):
    try:
        close_check()
    except SystemExit as e:  # no ODDS_API_KEY: skip the market close, still grade
        if not quiet: print(f"market close skipped: {e}")
    _grade(quiet)

def _grade(quiet=False):
    """Grade open plays. ESPN's box score first (final stats minutes after the game ends);
    nflverse as a backup, at most hourly, for plays ESPN couldn't grade 4+ hours after kickoff."""
    global _last_nflverse
    with LOCK:
        log = load()
        now = pd.Timestamp.now(tz="UTC")
        kick = pd.to_datetime(log.commence, utc=True)
        todo = log[log.result.isna() & (kick < now - pd.Timedelta(hours=2, minutes=30))]  # no game ends sooner
        if todo.empty:
            if not quiet: print("nothing to grade")
            return
        import espn
        n, left, box = 0, [], {}
        for i, r in todo.iterrows():
            if (r.game, r.commence) not in box:  # one ESPN lookup per game, not per play (this holds the lock)
                away, home = r.game.split(" @ ")
                try:
                    box[r.game, r.commence] = espn.final_stats(away, home, r.commence)
                except Exception as e:
                    print(f"ESPN unavailable for {r.game}: {e}"); box[r.game, r.commence] = None
            st = box[r.game, r.commence]
            if st is None:  # not final yet, or ESPN failed
                left.append(i); continue
            s = st.get(P.norm(r.player))
            if s is None:  # not in the box score: did not play (books void these)
                log.loc[i, ["result", "profit"]] = ["void (did not play)", 0.0]
            else:
                _settle(log, i, r, float(s[r.market]))
            n += 1
        if n:
            save(log); print(f"[{now:%Y-%m-%d %H:%M} UTC] graded {n} plays from ESPN")
        old = [i for i in left if kick[i] < now - pd.Timedelta(hours=4)]
        if old and time.time() - _last_nflverse > 3600:
            _last_nflverse = time.time()
            _grade_nflverse(log, log.loc[old])
        elif not n and not quiet:
            print("nothing final yet")

def _grade_nflverse(log, todo):
    p = os.path.join(P.PDIR, f"stats_player_week_{P.CUR}.csv")
    P.download(f"{P.REL}/stats_player/stats_player_week_{P.CUR}.csv", p)
    st = P.load_stats()
    st = st[st.season == P.CUR]
    st["key"] = st.player_display_name.map(P.norm)
    g = pd.read_csv(os.path.join(HERE, "data", "games.csv"), usecols=["game_id", "gameday", "home_team", "away_team"])
    from backtest_props import TEAMS
    n = 0
    for i, r in todo.iterrows():
        home, away = r.game.split(" @ ")[1], r.game.split(" @ ")[0]
        day = (pd.Timestamp(r.commence) - pd.Timedelta(hours=8)).strftime("%Y-%m-%d")
        gid = g[(g.home_team == TEAMS.get(home)) & (g.away_team == TEAMS.get(away)) & (g.gameday == day)].game_id
        if gid.empty:
            continue
        s = st[(st.game_id == gid.iloc[0]) & (st.key == P.norm(r.player))]
        if s.empty:
            # stats not posted yet, or the player didn't play (books usually void these)
            if (st.game_id == gid.iloc[0]).any():
                log.loc[i, ["result", "profit"]] = ["void (did not play)", 0.0]; n += 1
            continue
        _settle(log, i, r, float(s.iloc[0][P.MARKETS[r.market][0]]))
        n += 1
    if n:
        save(log)
    print(f"graded {n} plays from nflverse (backup)")

def report():
    log = load()
    d = log[log.result.isin(["win", "loss", "push"])]
    print(f"{len(log)} plays logged, {len(d)} graded, {int(log.result.isna().sum())} open")
    if d.empty:
        return
    def agg(x):
        w, l = (x.result == "win").sum(), (x.result == "loss").sum()
        bc = x.beat_close.dropna().astype(bool)
        mc = x.mkt_clv_pts.dropna()
        return pd.Series({"plays": len(x), "record": f"{w}-{l}", "units": round(x.profit.sum(), 2),
                          "roi_pct": round(100 * x.profit.mean(), 1), "avg_ev_pct": round(x.ev_pct.mean(), 1),
                          "beat_close_pct": round(100 * bc.mean(), 1) if len(bc) else np.nan,
                          "mkt_clv_pts": round(mc.mean(), 2) if len(mc) else np.nan,
                          "beat_mkt_close_pct": round(100 * (mc > 0).mean(), 1) if len(mc) else np.nan})
    print(d.groupby("tier").apply(agg).to_string())
    print(d.groupby(["tier", "market"]).apply(agg).to_string())

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["scan", "grade", "report", "close"])
    ap.add_argument("--hours", type=float, default=30)
    a = ap.parse_args()
    {"scan": lambda: scan(a.hours), "grade": grade, "report": report, "close": close_check}[a.cmd]()
