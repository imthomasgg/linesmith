"""Grade the locked plan's play types on held-out seasons.

  python run_grade.py dryrun   -> builds every offer and bet candidate, no outcomes touched (plumbing check)
  python run_grade.py grade    -> the real run: threshold pick on two seasons, graded on the third, rotated
  python run_grade.py sealed   -> opens 2026-27 once, for play types that passed
"""
import os, sys, glob, pickle, json
sys.path.insert(0, os.path.dirname(__file__))
import numpy as np, pandas as pd
from nbaprops import features as F, model as M, odds as O, grade as G
from nbaprops.injury import load_reports, status_at, key

DATA = os.environ.get("NBA_DATA", "/mnt/project-files/nba-props/data")
MODELS = os.environ.get("NBA_MODELS", "/mnt/project-files/nba-props/models")
P_IN = {"Out": 0.0, "Doubtful": 0.03, "Questionable": 0.55, "Probable": 0.94, "Available": 0.77}   # from 2021-22
GRADED = [2024, 2025, 2026]; SEALED = 2027


def availability(base, rep, seasons):
    """tonight_in for graded games from the last injury report before bet time (tip - 60 min, Eastern)."""
    b = base[base.season.isin(seasons)].copy()
    b["tip_et"] = pd.to_datetime(b.tip).dt.tz_convert("America/New_York").dt.tz_localize(None)
    bt = b.groupby(["game_id", "tid", "team_full"]).agg(game_date=("date", "first"), bet_et=("tip_et", "first")).reset_index()
    bt["bet_et"] -= pd.Timedelta(minutes=60)
    st = status_at(rep, bt.rename(columns={"team_full": "team"})[["game_date", "team", "bet_et"]])
    covered = set(map(tuple, st[["game_date", "team"]].drop_duplicates().to_numpy()))
    bt["has_report"] = [(d, t) in covered for d, t in zip(bt.game_date, bt.team_full)]
    # pkey -> pid for everyone who has played for that team (this or last season)
    ros = base[base.season.isin(set(seasons) | {s - 1 for s in seasons})][["tid", "pid", "name"]].dropna().drop_duplicates()
    ros["pkey"] = ros.name.map(key)
    st = st.merge(bt[["game_id", "tid", "team_full", "game_date"]].rename(columns={"team_full": "team"}), on=["game_date", "team"])
    st = st.merge(ros[["tid", "pkey", "pid"]].drop_duplicates(["tid", "pkey"]), on=["tid", "pkey"], how="left")
    unmatched = st.pid.isna().mean()
    st = st.dropna(subset=["pid"])
    st["p_in"] = st.status.map(P_IN)
    dressed = b[["game_id", "tid", "pid"]].assign(p_in=1.0)
    ti = pd.concat([st[["game_id", "tid", "pid", "p_in"]], dressed]).drop_duplicates(["game_id", "pid"], keep="first")
    return ti, st[["game_id", "pid", "status"]], bt[["game_id", "tid", "has_report"]], unmatched


def phi_for_market(model, base, season):
    """NB size matching the model's own spread on a training season (for the ladder fair-price benchmark)."""
    d, P3, PA = M.predict(model, base, (base.season == season) & base.played)
    out = {}
    for s, P in (("3pm", P3), ("ast", PA)):
        k = np.arange(P.shape[1]); mu = P @ k; var = P @ k ** 2 - mu ** 2
        out[s] = float(np.median(mu ** 2 / np.clip(var - mu, 1e-6, None)))
    return out


def build_season(season, base, rep, props):
    model = pickle.load(open(os.path.join(MODELS, f"model_for_{season}.pkl"), "rb"))
    ti, status, cov, unmatched = availability(base, rep, [season])
    b2 = F.teammate_availability(base.drop(columns=[c for c in base if c.startswith("freed_") or c in ("team_usg_recent", "usg_poss")]),
                                 tonight_in=ti[ti.game_id.isin(base[base.season == season].game_id)])
    cov_games = set(cov[cov.has_report].game_id)
    if not cov_games:
        print(json.dumps({"season": season, "games_with_report": 0}), flush=True)
        return None
    rows = (b2.season == season) & b2.game_id.isin(cov_games)
    d, P3, PA = M.predict(model, b2, rows)
    preds = {(g, p): {"3pm": P3[i], "ast": PA[i]} for i, (g, p) in enumerate(zip(d.game_id, d.pid))}
    # player guardrails: enough games, not questionable/doubtful/out at the snapshot
    q = set(map(tuple, status[status.status.isin(["Questionable", "Doubtful", "Out"])][["game_id", "pid"]].to_numpy()))
    ok = d[((d.n_season >= 5) | (d.gp_lastszn >= 20))]
    elig = {(g, p) for g, p in zip(ok.game_id, ok.pid) if (g, p) not in q}
    phi = phi_for_market(model, base, season - 1)
    df = props[props.game_id.isin(cov_games)]
    nv = O.main_novig(df)
    o = G.offers(df, preds, nv, phi)
    team = d.set_index(["game_id", "pid"]).tid
    o["team"] = [team.get((g, p)) for g, p in zip(o.game_id, o.pid)]
    o["season"] = season
    o["date"] = o.game_id.map(d.drop_duplicates("game_id").set_index("game_id").date)
    info = {"season": season, "games_with_odds": int(props[props.season == season].game_id.nunique()),
            "games_with_report": len(cov_games & set(props[props.season == season].game_id)),
            "listed_names_unmatched": round(float(unmatched), 4), "player_games_priced": len(preds),
            "eligible": len(elig), "offers": len(o), "phi_mkt": phi}
    actual = {(g, p): {"3pm": a, "ast": b} for g, p, a, b in zip(d.game_id, d.pid, d.fg3m, d.ast) if not np.isnan(a)}
    return o, elig, actual, G.close_fair(df, nv, phi), info


def main(mode):
    base = pd.read_pickle(os.path.join(MODELS, "base.pkl"))
    rep = load_reports(os.path.join(DATA, "injury", "injury_reports.jsonl"))
    props = pd.read_parquet(os.path.join(DATA, "odds", "props_matched.parquet"))
    props = props.dropna(subset=["game_id", "pid"])
    props["game_id"] = props.game_id.astype(int); props["pid"] = props.pid.astype(int)
    props["season"] = props.game_id.map(base.drop_duplicates("game_id").set_index("game_id").season)
    seasons = GRADED if mode != "sealed" else [SEALED]
    built = {s: build_season(s, base, rep, props) for s in seasons}
    built = {s: v for s, v in built.items() if v is not None}
    for s, (o, elig, actual, cf, info) in built.items():
        print(json.dumps(info), flush=True)
    if mode == "dryrun":
        for s, (o, elig, *_r) in built.items():
            o.to_parquet(f"/tmp/offers_{s}.parquet")
            for kind, edges in (("main", G.MAIN_EDGES), ("alt", G.LADDER_EDGES)):
                x = G.select(o, kind, edges[0], None, elig)
                print(s, kind, "candidates at the lowest edge, no cap:", len(x),
                      "| median model-minus-fair:", round(float((x.p_model - x.p_fair).median()), 4))
        return
    if mode == "grade":
        if "--force" not in sys.argv:
            short = [s for s in GRADED if s not in built]
            if short:
                raise SystemExit(f"injury reports missing for seasons {short}: not grading (see the plan)")
        # settle every candidate once per (kind, edge, cap); pick thresholds on the other two seasons
        settled = {}
        for kind, edges in (("main", G.MAIN_EDGES), ("alt", G.LADDER_EDGES)):
            for e in edges:
                for cap in G.CAPS:
                    parts = []
                    for s, (o, elig, actual, cf, info) in built.items():
                        x = G.select(o, kind, e, cap, elig)
                        if len(x):
                            parts.append(G.settle(x, actual, cf))
                    settled[(kind, e, cap)] = pd.concat(parts) if parts else pd.DataFrame()
        MINB = {"main": 300, "alt": 150}
        results, chosen = [], []
        for kind in ("main", "alt"):
            for stat in ("3pm", "ast"):
                graded = []
                for test in built:
                    pick = [s for s in built if s != test]
                    best, best_roi = None, -np.inf
                    for (k, e, cap), b in settled.items():
                        if k != kind or b.empty: continue
                        b = b[(b.stat == stat) & b.season.isin(pick)]
                        n = b.groupby("season").size()
                        if len(n) < len(pick) or n.min() < MINB[kind]: continue
                        r = b.pnl_best.mean()
                        if r > best_roi: best, best_roi = (e, cap), r
                    chosen.append({"kind": kind, "stat": stat, "graded_season": test, "edge": best and best[0],
                                   "cap": best and best[1], "roi_on_picking_seasons": best_roi})
                    if best is None: continue
                    b = settled[(kind, *best)]
                    graded.append(b[(b.stat == stat) & (b.season == test)])
                if graded:
                    g = pd.concat(graded)
                    per, pooled = G.summarize(g)
                    per["play_type"] = f"{stat} {kind}"; pooled["play_type"] = f"{stat} {kind}"
                    results.append((per, pooled))
                    g.to_csv(os.path.join(DATA, f"graded_bets_{stat}_{kind}.csv"), index=False)
        pd.DataFrame(chosen).to_csv(os.path.join(DATA, "graded_thresholds.csv"), index=False)
        for per, pooled in results:
            print("\n==", pooled["play_type"]); print(per.round(4).to_string()); print(pooled.drop("play_type").astype(float).round(4).to_string())
        return
    raise SystemExit("sealed mode: run only after the three-season results are logged")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "dryrun")
