"""Odds API prop rows -> matched to box-score games and players, with no-vig market probabilities."""
import re, unicodedata, difflib
import numpy as np
import pandas as pd
from scipy import optimize, stats

TEAM_ALIAS = {"Los Angeles Clippers": "LA Clippers"}
MAIN = {"player_threes": "3pm", "player_assists": "ast"}
ALT = {"player_threes_alternate": "3pm", "player_assists_alternate": "ast"}


# book spelling -> box-score spelling (normalized), for names fuzzy matching can't bridge
ALIAS = {"carlton carrington": "bub carrington", "nicolas claxton": "nic claxton", "moe wagner": "moritz wagner",
         "cameron thomas": "cam thomas", "mohamed bamba": "mo bamba", "cam johnson": "cameron johnson",
         "gregory jackson": "gg jackson", "murray dejounte": "dejounte murray", "b j boston": "brandon boston"}


def norm_name(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[.'`\-]", " ", s)
    s = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def american_to_dec(a):
    a = np.asarray(a, float)
    return np.where(a > 0, 1 + a / 100, 1 + 100 / np.abs(a))


def load_props(paths):
    df = pd.concat([pd.read_csv(p) for p in paths], ignore_index=True)
    df = df.drop_duplicates(["event_id", "snap", "book", "market", "player", "side", "point"])
    df["commence"] = pd.to_datetime(df.commence, utc=True)
    df["et_date"] = df.commence.dt.tz_convert("America/New_York").dt.tz_localize(None).dt.normalize()
    df["stat"] = df.market.map({**MAIN, **ALT})
    df["kind"] = np.where(df.market.isin(list(ALT)), "alt", "main")
    df["dec"] = american_to_dec(df.price)
    df["home"] = df.home.replace(TEAM_ALIAS); df["away"] = df.away.replace(TEAM_ALIAS)
    return df


def match(df, box):
    """Adds game_id and pid. Games by Eastern date + home/away team names; players by normalized name within the
    two teams' box-score players (inactive players aren't on the box: their bets are void anyway)."""
    g = box[box.home == 1][["game_id", "date", "team_full", "opp_full"]].drop_duplicates("game_id")
    g = g.rename(columns={"date": "et_date", "team_full": "home", "opp_full": "away"})
    df = df.merge(g, on=["et_date", "home", "away"], how="left")
    ros = box[["game_id", "pid", "name"]].dropna().drop_duplicates()
    ros["nn"] = ros.name.map(norm_name)
    look = {(r.game_id, r.nn): r.pid for r in ros.itertuples()}
    by_game = ros.groupby("game_id").nn.apply(list).to_dict()
    names = df[["game_id", "player"]].drop_duplicates().dropna()
    pid = {}
    for r in names.itertuples():
        nn = norm_name(r.player)
        nn = ALIAS.get(nn, nn)
        v = look.get((r.game_id, nn))
        if v is None and " " in nn:                      # "Huerter Kevin" -> "kevin huerter"
            t = nn.split(); v = look.get((r.game_id, " ".join(t[1:] + t[:1])))
        if v is None:
            c = difflib.get_close_matches(nn, by_game.get(r.game_id, []), n=1, cutoff=0.85)
            v = look.get((r.game_id, c[0])) if c else None
        pid[(r.game_id, r.player)] = v
    df["pid"] = [pid.get((a, b)) for a, b in zip(df.game_id, df.player)]
    return df


def devig_power(po, pu):
    """Power method: find k with po^k + pu^k = 1. Inputs are raw implied probs (1/decimal)."""
    po, pu = np.asarray(po, float), np.asarray(pu, float)
    out = np.full(po.shape, np.nan)
    for i, (a, b) in enumerate(zip(po, pu)):
        if not (0 < a < 1 and 0 < b < 1): continue
        k = optimize.brentq(lambda k: a ** k + b ** k - 1, 0.2, 5)
        out[i] = a ** k
    return out


def main_novig(df):
    """No-vig P(over) per game/player/stat/snap/point: Pinnacle when it posts that line, else the median across books."""
    m = df[df.kind == "main"]
    w = m.pivot_table(index=["game_id", "pid", "stat", "snap", "point", "book"], columns="side", values="dec", aggfunc="first")
    w = w.dropna(subset=["Over", "Under"]).reset_index()
    w["p_over_nv"] = devig_power(1 / w.Over, 1 / w.Under)
    keys = ["game_id", "pid", "stat", "snap", "point"]
    pin = w[w.book == "pinnacle"].set_index(keys).p_over_nv.rename("pin")
    med = w.groupby(keys).agg(med=("p_over_nv", "median"), n_books=("book", "nunique"))
    o = med.join(pin, how="left")
    o["p_over_nv"] = o.pin.fillna(o.med)
    o["nv_source"] = np.where(o.pin.notna(), "pinnacle", "median")
    return o.reset_index()


def consensus_line(nv):
    """The main line per player/stat/snap: the point posted by the most books (ties -> closest to 50/50)."""
    nv = nv.assign(d=(nv.p_over_nv - 0.5).abs())
    nv = nv.sort_values(["n_books", "d"], ascending=[False, True])
    return nv.drop_duplicates(["game_id", "pid", "stat", "snap"]).drop(columns="d")


def nb_fair_ladder(line, p_over, phi, ks):
    """Fair P(X >= k) for rungs ks from the main line's no-vig P(X > line), with NB(mean mu, size phi) and mu solved
    so the main line matches (plan: ladders are benchmarked this way because books post only overs)."""
    t = int(np.floor(line)) + 1
    f = lambda mu: stats.nbinom.sf(t - 1, phi, phi / (phi + mu)) - p_over
    try:
        mu = optimize.brentq(f, 1e-3, 40)
    except ValueError:
        return np.full(len(ks), np.nan)
    return np.array([stats.nbinom.sf(k - 1, phi, phi / (phi + mu)) for k in ks])
