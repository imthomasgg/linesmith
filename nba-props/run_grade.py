"""Grade the locked plan's play types on held-out seasons.

  python run_grade.py dryrun   -> builds every offer and bet candidate, no outcomes touched (plumbing check)
  python run_grade.py grade    -> the real run: threshold pick on two seasons, graded on the third, rotated
  python run_grade.py extra    -> rows 5-7: no-model baseline, teammates-out redistribution off, model blended with market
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
BLEND_W = [0.25, 0.5, 0.75]     # row 7 grid, fixed before the run


def bet_times(props):
    """Eastern (naive) time of each game's bet snapshot, taken from the odds themselves."""
    b = props[props.snap == "bet"].groupby("game_id").snap_time.max()
    return pd.to_datetime(b, utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None)


def availability(base, rep, seasons, bet_et=None):
    """tonight_in for graded games from the last injury report at or before the odds bet snapshot (Eastern).
    Games with no snapshot fall back to the actual tip - 75 min (box-score tips run ~10 min after the listed start)."""
    b = base[base.season.isin(seasons)].copy()
    b["tip_et"] = pd.to_datetime(b.tip).dt.tz_convert("America/New_York").dt.tz_localize(None)
    bt = b.groupby(["game_id", "tid", "team_full"]).agg(game_date=("date", "first"), bet_et=("tip_et", "first")).reset_index()
    bt["bet_et"] -= pd.Timedelta(minutes=75)
    if bet_et is not None and len(bet_et):     # an empty mapping makes pandas cast datetimes to float
        snap = bt.game_id.map(bet_et)
        bt["bet_et"] = snap.where(snap.notna(), bt.bet_et)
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


def build_season(season, base, rep, props, redistribution=True):
    model = pickle.load(open(os.path.join(MODELS, f"model_for_{season}.pkl"), "rb"))
    ti, status, cov, unmatched = availability(base, rep, [season], bet_times(props))
    b2 = F.teammate_availability(base.drop(columns=[c for c in base if c.startswith("freed_") or c in ("team_usg_recent", "usg_poss")]),
                                 tonight_in=ti[ti.game_id.isin(base[base.season == season].game_id)])
    cov_games = set(cov[cov.has_report].game_id)
    if not cov_games:
        print(json.dumps({"season": season, "games_with_report": 0}), flush=True)
        return None
    rows = (b2.season == season) & b2.game_id.isin(cov_games)
    if not redistribution:      # row 6: teammates-out adjustment switched off at prediction time
        for c in ("freed_min", "freed_usg", "freed_ast", "freed_usg_share"):
            b2.loc[rows, c] = 0.0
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


def blended(o, w):
    """Row 7: p = w * model + (1 - w) * no-vig market; the cap still compares the blend with the market."""
    if w is None:
        return o
    o = o.copy()
    ok = o.p_fair.notna()
    o.loc[ok, "p_model"] = w * o.loc[ok, "p_model"] + (1 - w) * o.loc[ok, "p_fair"]
    o["ev_best"] = o.p_model * o.best_dec - 1
    o["ev_med"] = o.p_model * o.med_dec - 1
    return o


def grade_built(built, blend=None):
    """Rotated threshold pick: for each graded season, pick (edge, cap[, blend w]) on the other two, grade on it."""
    # settle every candidate once per (kind, edge, cap); pick thresholds on the other two seasons
    settled = {}
    for w in (blend or [None]):
        offers = {s: (blended(o, w), elig, actual, cf) for s, (o, elig, actual, cf, info) in built.items()}
        for kind, edges in (("main", G.MAIN_EDGES), ("alt", G.LADDER_EDGES)):
            for e in edges:
                for cap in G.CAPS:
                    parts = []
                    for s, (o, elig, actual, cf) in offers.items():
                        x = G.select(o, kind, e, cap, elig)
                        if len(x):
                            parts.append(G.settle(x, actual, cf).assign(blend_w=w))
                    settled[(kind, e, cap, w)] = pd.concat(parts) if parts else pd.DataFrame()
    MINB = {"main": 300, "alt": 150}
    results, chosen, graded_bets = [], [], {}
    for kind in ("main", "alt"):
        for stat in ("3pm", "ast"):
            graded = []
            for test in built:
                pick = [s for s in built if s != test]
                best, best_roi = None, -np.inf
                for (k, e, cap, w), b in settled.items():
                    if k != kind or b.empty: continue
                    b = b[(b.stat == stat) & b.season.isin(pick)]
                    n = b.groupby("season").size()
                    if len(n) < len(pick) or n.min() < MINB[kind]: continue
                    r = b.pnl_best.mean()
                    if r > best_roi: best, best_roi = (e, cap, w), r
                chosen.append({"kind": kind, "stat": stat, "graded_season": test, "edge": best and best[0],
                               "cap": best and best[1], "blend_w": best and best[2], "roi_on_picking_seasons": best_roi})
                if best is None: continue
                b = settled[(kind, *best)]
                graded.append(b[(b.stat == stat) & (b.season == test)])
            if graded:
                g = pd.concat(graded)
                per, pooled = G.summarize(g)
                per["play_type"] = f"{stat} {kind}"; pooled["play_type"] = f"{stat} {kind}"
                results.append((per, pooled))
                graded_bets[(stat, kind)] = g
    return results, chosen, graded_bets


CACHE = os.environ.get("NBA_CACHE", "/mnt/project-files/nba-props/cache")


def build_cached(season, base, rep, props, redistribution):
    """build_season, saved to disk so a container restart doesn't redo the pricing (the close-price lookup is rebuilt)."""
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, f"built_{season}_{'on' if redistribution else 'off'}.pkl")
    if os.path.exists(path):
        o, elig, actual, cf_args, info = pickle.load(open(path, "rb"))
    else:
        G_close = G.close_fair
        captured = {}
        G.close_fair = lambda df, nv, phi: captured.setdefault("a", (df, nv, phi))
        try:
            o, elig, actual, _, info = build_season(season, base, rep, props, redistribution)
        finally:
            G.close_fair = G_close
        cf_args = captured["a"]
        pickle.dump((o, elig, actual, cf_args, info), open(path + ".tmp", "wb")); os.replace(path + ".tmp", path)
    print(json.dumps({**info, "redistribution": redistribution}), flush=True)
    return o, elig, actual, G.close_fair(*cf_args), info


def baseline(built):
    """Row 5: no model. Every main line Over, then every Under (the most-posted point per player-stat), and every ladder rung."""
    out = {}
    for s, (o, elig, actual, cf, info) in built.items():
        x = o[(o.n_books >= 2) & o.p_fair.notna()]
        x = x[[(g, p) in elig for g, p in zip(x.game_id, x.pid)]]
        m = x[x.kind == "main"].sort_values("n_books", ascending=False)
        pts = m.drop_duplicates(["game_id", "pid", "stat"])[["game_id", "pid", "stat", "point"]]
        m = m.merge(pts, on=["game_id", "pid", "stat", "point"])
        for side in ("Over", "Under"):
            out.setdefault(("main", side), []).append(G.settle(m[m.side == side], actual, cf))
        out.setdefault(("alt", "Over"), []).append(G.settle(x[(x.kind == "alt") & (x.side == "Over")], actual, cf))
    rows = []
    for (kind, side), parts in out.items():
        b = pd.concat(parts)
        for stat in ("3pm", "ast"):
            per, pooled = G.summarize(b[b.stat == stat])
            rows.append({"test": "baseline", "play_type": f"{stat} {kind} every {side}", **pooled.to_dict(),
                         **{f"roi_best_{k}": v for k, v in per.roi_best.items()}})
    return rows


def summary_rows(test, results, chosen):
    rows = []
    for per, pooled in results:
        d = {"test": test, **pooled.to_dict(), **{f"roi_best_{k}": v for k, v in per.roi_best.items()}}
        rows.append(d)
    return rows


def main(mode):
    base = pd.read_pickle(os.path.join(MODELS, "base.pkl"))
    rep = load_reports(os.path.join(DATA, "injury", "injury_reports.jsonl"))
    props = pd.read_parquet(os.path.join(DATA, "odds", "props_matched.parquet"))
    props = props.dropna(subset=["game_id", "pid"])
    props["game_id"] = props.game_id.astype(int); props["pid"] = props.pid.astype(int)
    props["season"] = props.game_id.map(base.drop_duplicates("game_id").set_index("game_id").season)
    seasons = GRADED if mode != "sealed" else [SEALED]
    if mode == "extra":     # rows 5-7 of the experiment log
        on = {s: build_cached(s, base, rep, props, True) for s in seasons}
        off = {s: build_cached(s, base, rep, props, False) for s in seasons}
        rows = baseline(on)
        res, ch, gb = grade_built(on)
        rows += summary_rows("redistribution on", res, ch)
        pd.DataFrame(ch).to_csv(os.path.join(DATA, "graded_thresholds.csv"), index=False)
        for (stat, kind), g in gb.items():
            g.to_csv(os.path.join(DATA, f"graded_bets_{stat}_{kind}.csv"), index=False)
        res, ch, gb = grade_built(off)
        rows += summary_rows("redistribution off", res, ch)
        res, ch, gb = grade_built(on, blend=BLEND_W)
        rows += summary_rows("blend with market", res, ch)
        pd.DataFrame(ch).to_csv(os.path.join(DATA, "graded_thresholds_blend.csv"), index=False)
        for (stat, kind), g in gb.items():
            g.to_csv(os.path.join(DATA, f"graded_bets_blend_{stat}_{kind}.csv"), index=False)
        r = pd.DataFrame(rows)
        r.to_csv(os.path.join(DATA, "extra_rows_5_7.csv"), index=False)
        print(r.drop(columns=[c for c in r if c.startswith("logloss")]).round(4).to_string())
        return
    built = {} if mode == "sealed" else {s: build_season(s, base, rep, props) for s in seasons}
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
        results, chosen, graded_bets = grade_built(built)
        for (stat, kind), g in graded_bets.items():
            g.to_csv(os.path.join(DATA, f"graded_bets_{stat}_{kind}.csv"), index=False)
        pd.DataFrame(chosen).to_csv(os.path.join(DATA, "graded_thresholds.csv"), index=False)
        for per, pooled in results:
            print("\n==", pooled["play_type"]); print(per.round(4).to_string()); print(pooled.drop("play_type").astype(float).round(4).to_string())
        return
    if mode == "sealed":
        # usage: run_grade.py sealed 3pm:main:blend [...]   (only play types that passed on the three graded seasons)
        targets = [a.split(":") for a in sys.argv[2:] if ":" in a]
        if not targets:
            raise SystemExit("name the passing play types, e.g. 3pm:main:blend")
        graded = {s: build_cached(s, base, rep, props, True) for s in GRADED}
        sealed = build_cached(SEALED, base, rep, props, True)
        rows = []
        for stat, kind, variant in targets:
            blend = BLEND_W if variant == "blend" else None
            both = {**graded, SEALED: sealed}
            # pick on all three graded seasons only, grade on the sealed one
            settled = {}
            for w in (blend or [None]):
                for e in (G.MAIN_EDGES if kind == "main" else G.LADDER_EDGES):
                    for cap in G.CAPS:
                        parts = []
                        for s, (o, elig, actual, cf, info) in both.items():
                            x = G.select(blended(o, w), kind, e, cap, elig)
                            x = x[x.stat == stat]
                            if len(x):
                                parts.append(G.settle(x, actual, cf).assign(blend_w=w))
                        settled[(e, cap, w)] = pd.concat(parts) if parts else pd.DataFrame()
            MINB = {"main": 300, "alt": 150}[kind]
            best, best_roi = None, -np.inf
            for k, b in settled.items():
                if b.empty: continue
                t = b[b.season.isin(GRADED)]
                n = t.groupby("season").size()
                if len(n) < len(GRADED) or n.min() < MINB: continue
                if t.pnl_best.mean() > best_roi: best, best_roi = k, t.pnl_best.mean()
            g = settled[best]; g = g[g.season == SEALED]
            g.to_csv(os.path.join(DATA, f"sealed_bets_{stat}_{kind}_{variant}.csv"), index=False)
            per, pooled = G.summarize(g)
            rows.append({"play_type": f"{stat} {kind} {variant}", "edge": best[0], "cap": best[1], "blend_w": best[2],
                         **pooled.to_dict()})
        r = pd.DataFrame(rows)
        r.to_csv(os.path.join(DATA, "sealed_results.csv"), index=False)
        print(r.round(4).to_string())
        return
    raise SystemExit("unknown mode")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "dryrun")
