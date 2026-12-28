"""Backtest of the NBA late-scratch alerts (stale-lines/late_scratch.py) on saved data. Research only; nothing live.
The alerts were removed on 2026-12-28 (Thomas), and late_scratch.py with them. To run this again, bring it back first:
  git show 9babaa8:stale-lines/late_scratch.py > stale-lines/late_scratch.py

Data (NBA_DATA, default /mnt/project-files/nba-props/data):
- injury/injury_reports.jsonl: the NBA's official injury reports (text), about 8-12 a day (hourly, half-hourly
  from 5 PM ET on some days).
- hoopr/player_box_<season>.parquet: ESPN box scores (starters, minutes, stats; who sat).
- odds/props_<season>_r1.csv.gz + events_<season>.json: FanDuel, DraftKings, Fanatics (and others) player 3s and
  assists, two snapshots a game: about 64 min before tip ("bet") and 10 min before ("close").
- LATE_SCRATCH_DATA/props_ptsreb.csv.gz: points and rebounds at the same two snapshots, scratch games only.

A scratch = a player turning Out in the official report (the team was already listed earlier that day), within 3 h
of tip, who is a regular starter by late_scratch.is_starter on the box scores before that game, and who then sat.
Teammates and their projected bumps come from late_scratch.beneficiaries on the same box scores (no look-ahead).

Two cases, by when the report showed him Out:
- A "news after the 64-min snapshot": that snapshot is before the news, the 10-min one after. The simulated alert is
  the over at the snapshot before the news (lowest line of FanDuel, DraftKings and Fanatics), flagged by the live
  rule (bump, edge, price). That is what an alert gets when the book hasn't moved yet, the only time it fires.
  Graded at that price; CLV against FanDuel's devigged close (moved to our line when FanDuel's line moved).
- B "news 1-3 h before tip": the 64-min snapshot is already after the news. Overs the live rule would still flag
  there (projection clears the line) are graded the same way: a read on the projection after books have adjusted.
3s and assists come from the saved snapshots for every game; points and rebounds were pulled for the scratch games
only (pull_pts_reb.py, same snapshot times and books, about 44k credits).

Usage: python research/late_scratch/backtest.py [outdir]   (writes alerts.csv, scratches.csv, summary.json)
"""
import gzip, json, os, sys
from datetime import datetime, timezone
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "stale-lines"))
sys.path.insert(0, os.path.join(REPO, "nba-props"))
import late_scratch as L
import stale_lines as S
from nbaprops import injury

DATA = os.environ.get("NBA_DATA", "/mnt/project-files/nba-props/data")
SEASONS = {"2023-24": 2024, "2024-25": 2025, "2025-26": 2026, "2026-27": 2027}
BOOKS = ["fanduel", "draftkings", "fanatics"]
MK = {"player_assists": "AST", "player_threes": "3PT", "player_points": "PTS", "player_rebounds": "REB"}
# Points and rebounds for the scratch games only (pull_pts_reb.py, Dec 2026); without them the backtest is 3s/assists.
PTSREB = os.path.join(os.environ.get("LATE_SCRATCH_DATA", "/mnt/project-files/late-scratch/data"), "props_ptsreb.csv.gz")
STAT = {"PTS": "points", "REB": "rebounds", "AST": "assists", "3PT": "three_point_field_goals_made", "MIN": "minutes"}


def reports(path):
    """Official report rows (report_time naive Eastern), from 2023-24 on."""
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            if r["date"] >= "2023-10-01":
                out += injury.parse_report(r)
    df = pd.DataFrame(out)
    df["team"] = df.team.map(L.nick)
    return df.drop_duplicates(["report_time", "game_date", "team", "pkey"])


def transitions(rep):
    """First 'Out' per (game day, team, player) after the team was listed earlier that day, as the live watcher sees
    it: was = his latest earlier status that day (or 'not listed')."""
    out = []
    for (gd, team), g in rep.groupby(["game_date", "team"]):
        last = {}
        for i, (rt, x) in enumerate(g.groupby("report_time")):
            st = dict(zip(x.pkey, x.status))
            nm = dict(zip(x.pkey, x.name))
            if i:
                for k, s in st.items():
                    if s == "Out" and last.get(k) != "Out":
                        out.append({"game_date": gd, "team": team, "k": k, "name": nm[k], "news_et": rt,
                                    "before": last.get(k, "not listed"), "prev_report_et": prev_rt})
            last.update(st)
            prev_rt = rt
    return pd.DataFrame(out)


def boxes():
    frames = []
    for y in range(min(SEASONS.values()) - 1, max(SEASONS.values()) + 1):
        p = os.path.join(DATA, "hoopr", f"player_box_{y}.parquet")
        if os.path.exists(p):
            frames.append(pd.read_parquet(p, columns=["game_id", "season", "season_type", "game_date_time", "athlete_display_name",
                                                       "team_id", "team_display_name", "athlete_position_abbreviation",
                                                       "starter", "did_not_play", *STAT.values()]))
    b = pd.concat(frames)
    b = b[(b.season_type == 2) & b.athlete_display_name.notna()].copy()
    b["k"] = b.athlete_display_name.map(L.pkey)
    b["team"] = b.team_display_name.map(L.nick)
    b["tip"] = pd.to_datetime(b.game_date_time, utc=True)
    b["date_et"] = b.tip.dt.tz_convert("America/New_York").dt.date
    return b


def team_games(b):
    """{team nick: [{id, date, season, tip, rows}]} in late_scratch's format, oldest first."""
    out = {}
    for (team, gid), g in b.groupby(["team", "game_id"]):
        rows = []
        for r in g.itertuples():
            d = {"k": r.k, "n": r.athlete_display_name, "pos": r.athlete_position_abbreviation or "", "st": bool(r.starter)}
            for s, c in STAT.items():
                v = getattr(r, c)
                d[s] = None if pd.isna(v) else float(v)
            d["dnp"] = bool(r.did_not_play) or not d["MIN"]
            rows.append(d)
        t = g.tip.iloc[0]
        out.setdefault(team, []).append({"id": str(gid), "date": t.isoformat(), "season": int(g.season.iloc[0]), "tip": t,
                                         "date_et": g.date_et.iloc[0], "rows": rows})
    for v in out.values():
        v.sort(key=lambda x: x["tip"])
    return out


def props():
    """{(date_et, home nick, away nick): {snap: (snap_time, {(book, pkey, market, side, point): price})}}."""
    out = {}
    for p in [os.path.join(DATA, "odds", f"props_{season}_r1.csv.gz") for season in SEASONS] + [PTSREB]:
        if not os.path.exists(p):
            continue
        d = pd.read_csv(p, dtype={"point": float, "price": float})
        d = d[d.point.notna() & d.price.notna() & d.player.notna()]
        d = d[d.market.isin(list(MK)) & d.book.isin(BOOKS)]
        d["tip"] = pd.to_datetime(d.commence, utc=True)
        d["date_et"] = d.tip.dt.tz_convert("America/New_York").dt.date
        d["k"] = d.player.map(L.pkey)
        for (de, home, away, snap), g in d.groupby(["date_et", "home", "away", "snap"]):
            q = {(r.book, r.k, r.market, r.side, round(r.point, 1)): r.price for r in g.itertuples()}
            cur = out.setdefault((de, L.nick(home), L.nick(away)), {})
            if snap in cur:  # second file for the same game (points/rebounds): add its quotes
                cur[snap][1].update(q)
            else:
                cur[snap] = (pd.Timestamp(g.snap_time.iloc[0]), q)
    return out


def book_quotes(q, book):
    """One book's quotes in stale_lines.quotes' shape: {(market, player key, side, point): (price, 0)}."""
    return {(m, k, side, pt): (pr, 0) for (b, k, m, side, pt), pr in q.items() if b == book}


def close_fair(q, market, k, point):
    """FanDuel's devigged close at our line (moved there when its line differs), like late_scratch.update_close."""
    f, at, _ = L.close_fair_of(book_quotes(q, "fanduel"), market, k, point)
    if f is None:
        for b in ("draftkings", "fanatics"):
            f, at, _ = L.close_fair_of(book_quotes(q, b), market, k, point)
            if f is not None:
                return f, f"{b} {at:g}"
    return f, None if at is None else f"fanduel {at:g}"


def main(outdir):
    os.makedirs(outdir, exist_ok=True)
    print("reports"); rep = reports(os.path.join(DATA, "injury", "injury_reports.jsonl"))
    tr = transitions(rep)
    print("transitions to Out:", len(tr))
    print("box scores"); b = boxes(); tg = team_games(b)
    print("props"); P = props()
    scr, alerts = [], []
    for t in tr.itertuples():
        games = tg.get(t.team, [])
        g = next((x for x in games if x["date_et"] == t.game_date), None)
        if g is None:
            continue
        tip = g["tip"]
        news = pd.Timestamp(t.news_et).tz_localize("America/New_York").tz_convert("UTC")
        hrs = (tip - news).total_seconds() / 3600
        if not 0 < hrs <= L.WATCH_HOURS:
            continue
        me = next((r for r in g["rows"] if r["k"] == t.k), None)
        if me is not None and not me["dnp"]:
            continue  # he played after all (report misread or reversed): not a scratch
        before = [x for x in games if x["tip"] < tip and x["season"] >= g["season"] - 1]  # live: this season and last
        ok, why = L.is_starter(before, t.k, g["season"])
        s = {"date": str(t.game_date), "team": t.team, "player": t.name, "before": t.before,
             "news_et": str(t.news_et), "prev_report_et": str(t.prev_report_et), "hours_before_tip": round(hrs, 2),
             "starter": ok, "why": why}
        if not ok:
            scr.append(s); continue
        tm = L.beneficiaries(before, t.k, g["season"])
        key = next((kk for kk in P if kk[0] == t.game_date and t.team in kk[1:]), None)
        s.update(teammates=len(tm), props=bool(key))
        if not key or "bet" not in P[key] or "close" not in P[key]:
            scr.append(s); continue
        bet_t, bq = P[key]["bet"]
        _, cq = P[key]["close"]
        case = "A" if news > bet_t else "B"
        strict = pd.Timestamp(t.prev_report_et).tz_localize("America/New_York").tz_convert("UTC") >= bet_t - pd.Timedelta(minutes=30)
        s.update(case=case, prev_near_bet=bool(strict))
        scr.append(s)
        game_rows = {r["k"]: r for r in g["rows"]}
        for x in tm:
            for mkt, st in MK.items():
                ss = x["stats"].get(st)
                if not ss:
                    continue
                best = None
                for book in BOOKS:
                    o = [(pt, pr) for (bk, k, m, side, pt), pr in bq.items() if bk == book and k == x["k"] and m == mkt and side == "Over"]
                    if not o:
                        continue
                    pt, pr = min(o)
                    # live: each book is filtered first, then the lowest line taken (else the lowest line, unflagged)
                    bad = ss["bump"] < L.MIN_BUMP[st] or pr < L.MIN_PRICE or ss["proj"] - pt < L.MIN_EDGE[st]
                    if best is None or (bad, pt, -pr) < (best[3], best[1], -best[2]):
                        best = (book, pt, pr, bad)
                if not best:
                    continue
                book, pt, pr, _ = best
                edge = ss["proj"] - pt
                flagged = ss["bump"] >= L.MIN_BUMP[st] and edge >= L.MIN_EDGE[st] and pr >= L.MIN_PRICE
                c_same = [p2 for (bk, k, m, side, p2), _ in cq.items() if bk == book and k == x["k"] and m == mkt and side == "Over"]
                f, how = close_fair(cq, mkt, x["k"], pt)
                gr = game_rows.get(x["k"])
                actual = None if not gr or gr["dnp"] else gr.get(st)
                res = "void" if actual is None else S.settle({"market": mkt, "pick": "Over", "point": pt}, actual)
                profit = 0.0 if res in ("void", "push") else (S.dec(pr) - 1) if res == "win" else -1.0
                alerts.append({**{k: s[k] for k in ("date", "team", "player", "before", "news_et", "hours_before_tip", "case",
                                                    "prev_near_bet")},
                               "teammate": x["player"], "market": st, "flagged": flagged, "book": book, "point": pt, "price": pr,
                               "bump": ss["bump"], "projection": ss["proj"], "edge": round(edge, 2), "n_without": x["n_without"],
                               "close_point": min(c_same) if c_same else None,
                               "line_clv": round(min(c_same) - pt, 1) if c_same else None,
                               "close_fair": None if f is None else round(f, 4), "clv_how": how,
                               "clv": None if f is None else round(100 * (f * S.dec(pr) - 1), 2),
                               "actual": actual, "result": res, "profit": round(profit, 4)})
    sc, al = pd.DataFrame(scr), pd.DataFrame(alerts)
    if len(al):  # two scratches in one game: the same line once, as live logs one alert per game, teammate and market
        al = (al.sort_values(["flagged", "news_et"], ascending=[False, True], kind="stable")
              .drop_duplicates(["date", "team", "case", "teammate", "market"]).sort_index())
    sc.to_csv(os.path.join(outdir, "scratches.csv"), index=False)
    al.to_csv(os.path.join(outdir, "alerts.csv"), index=False)
    summ = {"made": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "from": al.date.min(), "to": al.date.max(),
            "markets": "points, rebounds, 3s and assists" if set(al.market) >= {"PTS", "REB"} else "3s and assists",
            "scratches": len(sc), "starters": int(sc.starter.sum()) if len(sc) else 0,
            "starter_games_with_props": int((sc.starter & sc.props.fillna(False).astype(bool)).sum()) if len(sc) else 0,
            "groups": [dict(key=k, label=lab, **stats(sub)) for k, lab, sub in groups(al)]}
    with open(os.path.join(outdir, "summary.json"), "w") as f:
        json.dump(summ, f, indent=1, default=str)
    for g in summ["groups"]:
        c, r = g["clv_ci"] or {}, g["roi_ci"] or {}
        print(f"{g['label'][:60]:60} n={g['n']:5} {g['record']:>11} ROI {g['roi']:+6.1f} ({r.get('lo', 0):+.1f} to {r.get('hi', 0):+.1f})"
              f"  CLV {g['avg_clv']:+.2f} ({c.get('lo', 0):+.2f} to {c.get('hi', 0):+.2f})  line up {g['line_up']}%")


def groups(al):
    """(key, label, rows) for the summary: the headline cuts first, then by market, status before and season."""
    if not len(al):
        return []
    al = al.assign(season=al.date.map(lambda d: f"{int(d[:4]) - (d[5:7] < '08')}-{str(int(d[:4]) + (d[5:7] >= '08'))[2:]}"))
    a, b = al[al.case == "A"], al[al.case == "B"]
    out = [("A", "Alerted at the line from before the report", a[a.flagged]),
           ("A_strict", "Same, report came within 30 min of that line", a[a.flagged & a.prev_near_bet]),
           ("A_strict_nd", "Same, and he wasn't Doubtful before", a[a.flagged & a.prev_near_bet & (a.before != "Doubtful")]),
           ("B", "Alerted 1-3 h after the report (books had the news)", b[b.flagged]),
           ("A_skip", "Teammates the rule skipped (before the report)", a[~a.flagged])]
    for m in MK.values():
        out.append((f"A_{m}", f"Before the report, {m}", a[a.flagged & (a.market == m)]))
    for st in ("Questionable", "Doubtful", "not listed"):
        out.append((f"A_{st}", f"Before the report, was {st}", a[a.flagged & (a.before == st)]))
    for s in sorted(a.season.unique()):
        out.append((f"A_{s}", f"Before the report, {s}", a[a.flagged & (a.season == s)]))
    return out


def stats(d):
    g = d[d.result.isin(["win", "loss", "push"])]
    clv = d.clv.dropna()
    lc = d.line_clv.dropna()
    ci = S.ci95(list(clv))
    pl = S.ci95(list(100 * g.profit))
    if not len(d):
        return {"n": 0, "graded": 0, "record": "0-0-0", "units": 0, "roi": 0.0, "roi_ci": None, "avg_clv": 0.0, "clv_ci": None,
                "beat_clv": None, "avg_line_clv": None, "line_up": None, "avg_edge": None}
    return {"n": len(d), "graded": len(g), "record": f"{(g.result == 'win').sum()}-{(g.result == 'loss').sum()}-{(g.result == 'push').sum()}",
            "units": round(float(g.profit.sum()), 2), "roi": 0.0 if not len(g) else round(100 * g.profit.sum() / len(g), 1),
            "roi_ci": pl, "avg_clv": 0.0 if not len(clv) else round(clv.mean(), 2), "clv_ci": ci, "with_clv": len(clv),
            "beat_clv": None if not len(clv) else round(100 * (clv > 0).mean(), 1),
            "avg_line_clv": None if not len(lc) else round(lc.mean(), 2),
            "line_up": None if not len(lc) else round(100 * (lc > 0).mean(), 1),
            "avg_edge": None if not len(d) else round(d.edge.mean(), 2)}


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/mnt/project-files/late-scratch/backtest")
