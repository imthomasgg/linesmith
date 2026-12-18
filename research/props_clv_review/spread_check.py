"""Check stale_lines.PROP_DISP (variance / mean of each prop stat) against real box scores. READ-ONLY, no credits.

PROP_DISP moves a prop's close from the sharp's line to ours (stale_lines.prop_close). All a move uses is how fast an
over's chance changes per step of line near the player's usual number, so that is what is compared, per market:
  real   the share of a player's games that land next to his line (the line = the median of his other games);
  model  the same share from the count model at PROP_DISP's value, for a line priced at 50%.
Also printed: the median variance / mean over player-seasons, PROP_DISP's value beside it.

Data (public, downloaded to /tmp/props_spread_data, about 20 MB):
  NFL  nflverse weekly player stats, 2024 and 2025 regular seasons
  NBA  hoopR / ESPN player box scores, 2025-26 and 2026-27 regular seasons, games of 20+ minutes
  NHL  NHL player box scores, 2025-26 regular season (saves: every start, since a saves bet stands once he starts)

  python spread_check.py

Run of 2026-12-18: every NBA, NFL and NHL skater value within about a fifth of the real share (most within 5%); NHL
saves 1.96 over all starts against 1.4 in the code then, now 1.9."""
import csv, math, os, statistics, sys, urllib.request

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "stale-lines"))
import stale_lines as S

DATA = "/tmp/props_spread_data"
NFLVERSE = "https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_{y}.csv"
SDV = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download/{tag}/player_box_{y}.parquet"


def fetch(url, name):
    os.makedirs(DATA, exist_ok=True)
    path = os.path.join(DATA, name)
    if not os.path.exists(path):
        urllib.request.urlretrieve(url, path + ".tmp")
        os.replace(path + ".tmp", path)
    return path


def report(sport, note, markets, step):
    """markets: {market: [one list of game values per player-season]}; step: {market: line step compared}."""
    print(f"\n{sport} ({note})")
    print(f"{'market':28s} {'in code':>7s} {'median v/m':>10s} {'middle half':>13s} {'seasons':>7s} | games next to the line: real, model")
    for mkt, seasons in markets.items():
        seasons = [xs for xs in seasons if statistics.mean(xs) > 0]
        phi, w = S.PROP_DISP[(sport, mkt)], step.get(mkt, 1)
        ratios = [statistics.variance(xs) / statistics.mean(xs) for xs in seasons]
        q = statistics.quantiles(ratios, n=4)
        hits = n = 0
        model, memo = 0.0, {}
        for xs in seasons:
            for i, x in enumerate(xs):
                line = math.floor(statistics.median(xs[:i] + xs[i + 1:])) + 0.5
                n += 1
                hits += line - w < x < line + w
                if line not in memo:
                    memo[line] = S.shift_fair(0.5, line, line - w, phi) - S.shift_fair(0.5, line, line + w, phi)
                model += memo[line]
        print(f"{mkt:28s} {phi:7.2f} {statistics.median(ratios):10.2f} {q[0]:6.2f}-{q[2]:6.2f} {len(ratios):7d} | "
              f"within {w}: real {100 * hits / n:5.1f}%  model {100 * model / n:5.1f}%  ({n} games)")


def nfl():
    rows = []
    for y in (2024, 2025):
        with open(fetch(NFLVERSE.format(y=y), f"nfl_{y}.csv"), newline="", encoding="utf-8") as f:
            rows += [r for r in csv.DictReader(f) if r["season_type"] == "REG"]
    num = lambda r, c: float(r[c] or 0)
    stats = {  # market: (value, the volume that makes it a game of his, minimum average volume)
        "player_pass_yds": (lambda r: num(r, "passing_yards"), lambda r: num(r, "attempts"), 20),
        "player_pass_attempts": (lambda r: num(r, "attempts"), lambda r: num(r, "attempts"), 20),
        "player_pass_completions": (lambda r: num(r, "completions"), lambda r: num(r, "attempts"), 20),
        "player_pass_tds": (lambda r: num(r, "passing_tds"), lambda r: num(r, "attempts"), 20),
        "player_rush_yds": (lambda r: num(r, "rushing_yards"), lambda r: num(r, "carries"), 8),
        "player_reception_yds": (lambda r: num(r, "receiving_yards"), lambda r: num(r, "targets"), 4),
        "player_receptions": (lambda r: num(r, "receptions"), lambda r: num(r, "targets"), 4),
        "player_rush_reception_yds": (lambda r: num(r, "rushing_yards") + num(r, "receiving_yards"),
                                      lambda r: num(r, "carries") + num(r, "targets"), 8)}
    by = {}
    for r in rows:
        by.setdefault((r["player_id"], r["season"]), []).append(r)
    out = {m: [] for m in stats}
    for g in by.values():
        for m, (val, vol, need) in stats.items():
            mine = [x for x in g if vol(x) >= need / 2]
            if len(mine) >= 8 and statistics.mean(vol(x) for x in mine) >= need:
                out[m].append([val(x) for x in mine])
    report("NFL", "2024 and 2025 regular seasons, player-seasons of 8+ games with a real role", out,
           {m: 5 for m in stats if "yds" in m})


def nba():
    import pandas as pd
    d = pd.concat([pd.read_parquet(fetch(SDV.format(tag="espn_nba_player_boxscores", y=y), f"nba_{y}.parquet"))
                   for y in (2026, 2027)])
    d = d[(d.season_type == 2) & (d.minutes >= 20)]
    cols = {"player_points": ("points", 8), "player_rebounds": ("rebounds", 3), "player_assists": ("assists", 2),
            "player_threes": ("three_point_field_goals_made", 1)}  # (column, the lowest average with a real line)
    out = {m: [] for m in cols}
    for _, g in d.groupby(["athlete_id", "season"]):
        if len(g) >= 15 and g.minutes.mean() >= 24:
            for m, (c, low) in cols.items():
                xs = [float(v) for v in g[c].tolist()]
                if statistics.mean(xs) >= low:
                    out[m].append(xs)
    report("NBA", "2025-26 and 2026-27, games of 20+ minutes, 15+ games averaging 24+ minutes", out, {})


def nhl():
    import pandas as pd
    d = pd.read_parquet(fetch(SDV.format(tag="nhl_player_boxscores", y=2026), "nhl_2026.parquet"))
    d = d[d.game_id.astype(str).str[4:6] == "02"]  # regular season
    t = d.toi.fillna("0:00").astype(str).str.split(":", expand=True)
    d = d.assign(mins=pd.to_numeric(t[0], errors="coerce").fillna(0) + pd.to_numeric(t[1], errors="coerce").fillna(0) / 60)
    cols = {"player_shots_on_goal": ("shots_on_goal", 1.8), "player_points": ("points", 0.5),
            "player_assists": ("assists", 0.35), "player_blocked_shots": ("blocked_shots", 1.0)}
    out = {m: [] for m in cols}
    for _, g in d[d.saves.isna() & (d.mins >= 8)].groupby("player_id"):
        if len(g) >= 30:
            for m, (c, low) in cols.items():
                xs = [float(v) for v in g[c].fillna(0).tolist()]
                if statistics.mean(xs) >= low:
                    out[m].append(xs)
    starts = d[d.saves.notna() & (d.starter == True)]  # noqa: E712 (a pandas column, not a bool)
    out["player_total_saves"] = [[float(v) for v in g.saves.tolist()] for _, g in starts.groupby("player_id") if len(g) >= 15]
    report("NHL", "2025-26; skaters with 30+ games and a usual line; goalies with 15+ starts, every start counted", out, {})


if __name__ == "__main__":
    for part in (nfl, nba, nhl):
        try:
            part()
        except Exception as e:  # one league's file missing or changed must not hide the others
            print(f"\n{part.__name__}: {type(e).__name__}: {e}")
