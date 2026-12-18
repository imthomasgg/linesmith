#!/usr/bin/env python3
"""Build box.parquet, timeline.parquet, games.parquet from the sportsdataverse (ESPN) 2026-27 NBA files.

Usage (run with -I, from a directory other than the raw-data directory):
    python3 -I build.py <raw_dir> <out_dir> [start_date] [end_date]

raw_dir must hold play_by_play_2027.parquet, player_box_2027.parquet, nba_schedule_2027.parquet
(downloaded from github.com/sportsdataverse/sportsdataverse-data releases espn_nba_pbp /
espn_nba_player_boxscores / espn_nba_schedules).
"""
import sys, re, unicodedata
import numpy as np, pandas as pd

RAW, OUT = sys.argv[1], sys.argv[2]
START = sys.argv[3] if len(sys.argv) > 3 else '2026-11-08'
END = sys.argv[4] if len(sys.argv) > 4 else '2026-12-16'

TEAM_FIX = {'LA Clippers': 'Los Angeles Clippers'}
FT_GAP_AFTER_FOUL = 15.0   # a first free throw stamped < 15 s after the stoppage began is not a real FT time
FT_GAP_AFTER_FT = 8.0      # a later free throw stamped < 8 s after the previous FT is not a real FT time
FT_SPACING = 17.0          # assumed spacing between consecutive FTs when back-filling
RESTART_LEAD = 2.0
NOT_ONCOURT = re.compile(r'Technical|Ejection|Timeout|Challenge|Review|End Period|End Game|Delay of Game|Substitution|Too Many Players')         # a made last FT happens ~2 s before the clock restarts
REB_EARLY_TOL = 5.0


def player_key(name):
    """Normalised name for matching against sportsbook names."""
    if name is None or (isinstance(name, float) and np.isnan(name)):
        return None
    s = unicodedata.normalize('NFKD', str(name)).encode('ascii', 'ignore').decode().lower()
    s = re.sub(r"[.'`]", '', s)
    s = re.sub(r'[^a-z0-9]+', ' ', s).strip()
    toks = s.split()
    while len(toks) > 1 and toks[-1] in ('jr', 'sr', 'ii', 'iii', 'iv', 'v'):
        toks.pop()
    return ' '.join(toks)


def clock_to_seconds(s):
    m, sec = s.split(':')
    return int(m) * 60 + float(sec)


def period_len(p):
    return 720.0 if p <= 4 else 300.0


def period_start_elapsed(p):
    return 720.0 * min(p - 1, 4) + 300.0 * max(p - 5, 0)


def in_window(df):
    d = df.game_date.astype(str)
    return df[(d >= START) & (d <= END)].copy()


pbp = in_window(pd.read_parquet(f'{RAW}/play_by_play_2027.parquet'))
box = in_window(pd.read_parquet(f'{RAW}/player_box_2027.parquet'))
sch = in_window(pd.read_parquet(f'{RAW}/nba_schedule_2027.parquet'))
sch = sch[sch.status_type_completed].copy()

# ---------------------------------------------------------------- games
games = pd.DataFrame({
    'game_id': sch.id.astype('int64'),
    'game_date': sch.game_date.astype(str),
    'commence_utc': pd.to_datetime(sch.date, utc=True),
    'home_team': sch.home_display_name.replace(TEAM_FIX),
    'away_team': sch.away_display_name.replace(TEAM_FIX),
    'home_team_id': sch.home_id.astype('int64'),
    'away_team_id': sch.away_id.astype('int64'),
    'home_final': sch.home_score.astype('int64'),
    'away_final': sch.away_score.astype('int64'),
    'note': sch.notes_headline.fillna('').astype(str),
    'neutral_site': sch.neutral_site.astype(bool),
}).sort_values(['commence_utc', 'game_id']).reset_index(drop=True)
G = games.set_index('game_id')

# ---------------------------------------------------------------- per-game timeline
pbp['wc_raw'] = pd.to_datetime(pbp.wallclock, utc=True)
pbp['t'] = (pbp.wc_raw - pd.Timestamp('1970-01-01', tz='UTC')).dt.total_seconds()
pbp['clk'] = pbp.clock_display_value.map(clock_to_seconds)
pbp['plen'] = pbp.period_number.map(period_len)
pbp['elapsed'] = pbp.period_number.map(period_start_elapsed) + pbp.plen - pbp.clk
pbp['is_ft'] = pbp.type_text.str.startswith('Free Throw')
pbp['is_reb'] = pbp.type_text.isin(['Offensive Rebound', 'Defensive Rebound']) & pbp.athlete_id_1.notna()
pbp['is_sub'] = pbp.type_text.eq('Substitution')
pbp['is_assist'] = pbp.scoring_play & pbp.assist_player_id.notna() & pbp.text.str.contains(r'assists\)', na=False)
pbp['is_3'] = pbp.scoring_play & (pbp.score_value == 3) & ~pbp.is_ft

box['team_full'] = box.team_display_name.replace(TEAM_FIX)
name_by_id = box.drop_duplicates('athlete_id').set_index('athlete_id').athlete_display_name.to_dict()

rows = []       # timeline rows (dicts)
diag = []       # per-game diagnostics
onct = {}       # (game_id, athlete_id) -> on-court seconds at end of game

for gid, g in pbp.groupby('game_id', sort=False):
    gid = int(gid)
    g = g.sort_values('order_index').reset_index(drop=True)
    n = len(g)
    t = g.t.values.copy(); clk = g.clk.values; per = g.period_number.values
    tt = g.type_text.values; is_ft = g.is_ft.values; made = g.scoring_play.values
    est = np.zeros(n, bool)

    # ---- back-projected restart time U[i]: wall-clock at which the game clock left event i's reading
    U = np.full(n, np.nan)
    for i in range(n):
        j = i + 1
        while j < n and per[j] == per[i] and clk[j] >= clk[i]:
            j += 1
        if j < n and per[j] == per[i]:
            U[i] = t[j] - (clk[i] - clk[j])

    # ---- repair free-throw timestamps that were collapsed onto the foul / previous FT
    i = 0
    while i < n:
        j = i
        while j + 1 < n and per[j + 1] == per[i] and clk[j + 1] == clk[i]:
            j += 1
        ft_idx = [k for k in range(i, j + 1) if is_ft[k]]
        if ft_idx:
            collapsed = []
            for a, k in enumerate(ft_idx):
                if a == 0:
                    ref = t[i:k].min() if k > i else np.nan
                    c = (not np.isnan(ref)) and (t[k] - ref < FT_GAP_AFTER_FOUL)
                else:
                    ref = t[ft_idx[a - 1]]
                    c = (t[k] - ref < FT_GAP_AFTER_FT)
                collapsed.append(bool(c))
            raw_ft = {k: t[k] for k in ft_idx}
            later = None
            for a in range(len(ft_idx) - 1, -1, -1):
                k = ft_idx[a]
                if collapsed[a]:
                    if later is not None:
                        e = later - FT_SPACING
                    elif not np.isnan(U[k]):
                        e = U[k] - RESTART_LEAD
                    else:   # no later clock reading in the period: bound by next event in the game
                        nx = t[j + 1] if j + 1 < n else raw_ft[k] + 25.0
                        e = min(raw_ft[k] + 25.0, nx)
                    e = max(e, raw_ft[k])
                    if e != t[k]:
                        t[k] = e; est[k] = True
                later = t[k]
            # rebound of a missed last FT happens as the clock restarts
            last = ft_idx[-1]
            if not made[last]:
                for k in range(last + 1, j + 1):
                    if g.is_reb.values[k]:
                        if not np.isnan(U[k]) and t[k] < U[k] - REB_EARLY_TOL:
                            t[k] = max(U[k] - 1.0, t[last]); est[k] = True
                        elif t[k] < t[last]:
                            t[k] = t[last]; est[k] = True
                        break
        i = j + 1
    # rebound whose clock is 0-3 s below a missed last FT (not in the same clock cluster)
    for k in range(1, n):
        if g.is_reb.values[k] and is_ft[k - 1] and not made[k - 1] and per[k] == per[k - 1] and 0 < clk[k - 1] - clk[k] <= 3:
            if t[k] < t[k - 1]:
                t[k] = t[k - 1]; est[k] = True

    g['t_fix'] = t; g['est'] = est

    # ---- on-court stints: per-period lineup inference from starters, substitutions and on-court evidence
    b = box[(box.game_id == gid) & (~box.did_not_play)]
    info = G.loc[gid]
    team_of = dict(zip(b.athlete_id.astype(int), b.team_full))
    starters = set(b[b.starter].athlete_id.astype(int))
    el = g.elapsed.values
    is_sub = g.is_sub.values
    sub_in = g.sub_in_player_id.values; sub_out = g.sub_out_player_id.values
    a1 = g.athlete_id_1.values; a2 = g.athlete_id_2.values; a3 = g.athlete_id_3.values
    no_evid = np.array([bool(NOT_ONCOURT.search(x)) for x in tt])
    periods = sorted(set(per))
    stints = {}                 # player -> list of (start_elapsed, end_elapsed)
    synth = []                  # inferred lineup changes: (kind, player, elapsed, period, anchor_event_idx or None)
    lineup_anom = 0
    prev_on = set(starters)
    for p in periods:
        idx = np.where(per == p)[0]
        ps, pe = period_start_elapsed(p), period_start_elapsed(p) + period_len(p)
        # first appearance of each player in the period
        first = {}              # player -> 'in' | 'on'
        subin_clk = {}
        for k in idx:
            if is_sub[k]:
                subin_clk.setdefault(int(sub_in[k]), set()).add(clk[k])
        for k in idx:
            if is_sub[k]:
                first.setdefault(int(sub_in[k]), 'in'); first.setdefault(int(sub_out[k]), 'on')
            elif not no_evid[k]:
                for x in (a1[k], a2[k], a3[k]):
                    if x == x:
                        x = int(x)
                        if x not in first:
                            first[x] = 'in' if clk[k] in subin_clk.get(x, ()) else 'on'
        if p == periods[0]:
            start = set(starters)
        else:
            start = {x for x, v in first.items() if v == 'on' and x in team_of}
            for team in set(team_of.values()):
                have = [x for x in start if team_of[x] == team]
                cand = [x for x in prev_on if team_of.get(x) == team and x not in first]
                need = 5 - len(have)
                if need > 0:
                    if len(cand) > need:
                        lineup_anom += 1
                    start.update(cand[:need])
                    if len(cand) < need:
                        lineup_anom += 1
                elif need < 0:
                    lineup_anom += 1
            for x in start - prev_on:
                synth.append(('sub_in', x, ps, p, None))
            for x in prev_on - start:
                synth.append(('sub_out', x, ps, p, None))
        on = {x: ps for x in start}
        last_out = {}
        for k in idx:
            if is_sub[k]:
                pin, pout = int(sub_in[k]), int(sub_out[k])
                last_out[pout] = el[k]
                if pout in on:
                    stints.setdefault(pout, []).append((on.pop(pout), el[k]))
                else:
                    lineup_anom += 1
                if pin in on:
                    lineup_anom += 1
                else:
                    on[pin] = el[k]
            elif not no_evid[k]:
                for x in (a1[k], a2[k], a3[k]):
                    if x == x and int(x) in team_of and int(x) not in on and clk[k] not in subin_clk.get(int(x), ()) \
                            and el[k] - last_out.get(int(x), -1e9) > 10.0:
                        # on-court evidence for a player tracked as off: missing / garbled substitution in the feed
                        x = int(x); lineup_anom += 1
                        at_start = last_out.get(x, ps) <= ps
                        e_in = ps if at_start else el[k]
                        on[x] = e_in
                        synth.append(('sub_in', x, e_in, p, None if at_start else k))
                        # keep five on the floor: drop the teammate whose next appearance says he was not on
                        mates = [y for y in on if y != x and team_of.get(y) == team_of[x]]
                        if len(mates) >= 5:
                            def next_app(y):
                                for kk in idx[idx > k]:
                                    if is_sub[kk]:
                                        if int(sub_in[kk]) == y: return 'in'
                                        if int(sub_out[kk]) == y: return 'on'
                                    elif not no_evid[kk] and y in (a1[kk], a2[kk], a3[kk]):
                                        return 'on'
                                return None
                            apps = {y: next_app(y) for y in mates}
                            strong = [y for y in mates if apps[y] == 'in']
                            weak = [y for y in mates if apps[y] is None]
                            drop = strong[0] if strong else (weak[0] if len(weak) == 1 else None)
                            if drop is not None:
                                s0 = on.pop(drop)
                                if e_in > s0:
                                    stints.setdefault(drop, []).append((s0, e_in))
                                synth.append(('sub_out', drop, e_in, p, None if at_start else k))
        for x, s0 in on.items():
            stints.setdefault(x, []).append((s0, pe))
        prev_on = set(on)
    sub_anom = lineup_anom
    for pid_ in b.athlete_id.astype(int):
        onct[(gid, pid_)] = sum(z - a for a, z in stints.get(pid_, ()))

    def sec_played(p, e):
        s = 0.0
        for a, z in stints.get(p, ()):
            if e > a:
                s += min(e, z) - a
        return s

    # ---- assemble rows
    def base(k, etype, order, wc, estimated, player=None):
        r = dict(game_id=gid, game_date=info.game_date, event_type=etype, _order=order, _t=wc,
                 wallclock_estimated=bool(estimated), period=int(per[k]) if k is not None else None,
                 espn_play_id=int(g.id.values[k]) if k is not None else None,
                 wallclock_raw_utc=g.wc_raw.values[k] if k is not None else pd.NaT,
                 clock=g.clock_display_value.values[k] if k is not None else None,
                 clock_seconds=float(clk[k]) if k is not None else None,
                 game_seconds_elapsed=float(el[k]) if k is not None else None,
                 description=g.text.values[k] if k is not None else None,
                 player_id=player, d_pts=0, d_reb=0, d_ast=0, d_fg3=0, d_home=0, d_away=0)
        return r

    first_t = t[0]
    ps_time = {}
    prev_end_t = None
    for p in periods:
        idx = np.where(per == p)[0]
        k0 = idx[0]
        plen_p = period_len(p)
        # period start: wall-clock of the opening jump ball if stamped at full clock, else back-projection
        live = [k for k in idx if clk[k] < plen_p and not g.is_sub.values[k]]
        full = [k for k in idx if clk[k] == plen_p and not g.is_sub.values[k] and tt[k] not in ('End Period', 'End Game')]
        if full and p == 1:
            ps_t, ps_est = t[full[0]], False
        elif live:
            ps_t, ps_est = t[live[0]] - (plen_p - clk[live[0]]), True
            if full:
                ps_t = min(max(ps_t, min(t[k] for k in full)), t[live[0]])
        else:
            ps_t, ps_est = t[k0], True
        if prev_end_t is not None:
            ps_t = max(ps_t, prev_end_t)
        ps_time[p] = (ps_t, ps_est, k0)
        r = base(None, 'period_start', k0 - 0.5, ps_t, ps_est)
        r.update(period=int(p), clock=('12:00' if p <= 4 else '5:00'), clock_seconds=plen_p,
                 game_seconds_elapsed=period_start_elapsed(p), description=f'Start of period {p}')
        rows.append(r)
        ends = [k for k in idx if tt[k] == 'End Period']
        prev_end_t = t[ends[0]] if ends else t[idx[-1]]

    # lineup rows (every player who appeared), stamped at period-1 start
    p1 = [r for r in rows[-len(periods):] if r['period'] == periods[0]][0]
    for a, pid in enumerate(b.athlete_id):
        r = base(None, 'lineup', -1 + a * 1e-4, p1['_t'], p1['wallclock_estimated'], int(pid))
        r.update(period=int(periods[0]), clock='12:00', clock_seconds=720.0, game_seconds_elapsed=0.0,
                 description='starter' if pid in starters else 'bench', on_court=pid in starters, seconds_played=0.0)
        rows.append(r)

    # inferred lineup changes that have no substitution event in the feed
    for a, (kind, x, e, p, k) in enumerate(synth):
        if k is None:
            wc, order = ps_time[p][0], ps_time[p][2] - 0.4 + a * 1e-4
        else:
            wc, order = t[k], k - 0.3 + a * 1e-4
        r = base(None, kind, order, wc, True, x)
        r.update(period=int(p), clock_seconds=float(period_start_elapsed(p) + period_len(p) - e), game_seconds_elapsed=float(e),
                 description='inferred lineup change (no substitution event in feed)',
                 on_court=(kind == 'sub_in'), seconds_played=sec_played(x, e))
        m_, s_ = divmod(r['clock_seconds'], 60)
        r['clock'] = f"{int(m_)}:{s_:04.1f}" if r['clock_seconds'] < 60 else f"{int(m_)}:{int(s_):02d}"
        rows.append(r)

    home_id = int(info.home_team_id)
    for k in range(n):
        ty = tt[k]
        if ty == 'End Period':
            rows.append(base(k, 'period_end', k, t[k], est[k]))
        elif ty == 'End Game':
            rows.append(base(k, 'game_end', k, t[k], est[k]))
        elif 'Timeout' in ty:
            rows.append(base(k, 'timeout', k, t[k], est[k]))
        elif g.is_sub.values[k]:
            pin, pout = int(g.sub_in_player_id.values[k]), int(g.sub_out_player_id.values[k])
            r = base(k, 'sub_out', k, t[k], est[k], pout); r.update(on_court=False, seconds_played=sec_played(pout, el[k])); rows.append(r)
            r = base(k, 'sub_in', k + 1e-4, t[k], est[k], pin); r.update(on_court=True, seconds_played=sec_played(pin, el[k])); rows.append(r)
        elif made[k]:
            pid = int(g.athlete_id_1.values[k]); sv = int(g.score_value.values[k])
            r = base(k, 'score', k, t[k], est[k], pid)
            r.update(d_pts=sv, d_fg3=int(g.is_3.values[k]))
            if int(g.team_id.values[k]) == home_id: r['d_home'] = sv
            else: r['d_away'] = sv
            rows.append(r)
            if g.is_assist.values[k]:
                r = base(k, 'assist', k + 1e-4, t[k], est[k], int(g.assist_player_id.values[k])); r['d_ast'] = 1; rows.append(r)
        elif g.is_reb.values[k]:
            r = base(k, 'rebound', k, t[k], est[k], int(g.athlete_id_1.values[k])); r['d_reb'] = 1; rows.append(r)
        else:
            rows.append(base(k, 'other', k, t[k], est[k]))   # miss, foul, turnover, violation, review, team rebound ...

    # fill on-court state for stat rows of this game
    for r in rows[::-1]:
        if r['game_id'] != gid:
            break
        if r['player_id'] is not None and 'on_court' not in r:
            e = r['game_seconds_elapsed']
            r['on_court'] = None
            r['seconds_played'] = sec_played(r['player_id'], e)
        r['_team'] = team_of.get(r['player_id']) if r['player_id'] is not None else None

    raw_neg = int((np.diff(g.t.values) < 0).sum())
    diag.append(dict(game_id=gid, n_events=n, raw_wallclock_inversions=raw_neg, n_wallclock_estimated=int(est.sum()),
                     n_ft_made_estimated=int((est & is_ft & made).sum()), n_ft_made=int((is_ft & made).sum()),
                     n_points_events=int(made.sum()), sub_anomalies=sub_anom,
                     order_source=g.order_source.values[0]))

tl = pd.DataFrame(rows)
tl = tl.sort_values(['game_id', '_t', '_order'], kind='mergesort').reset_index(drop=True)
tl['seq'] = tl.groupby('game_id').cumcount().astype('int32')
tl['home_score'] = tl.groupby('game_id').d_home.cumsum().astype('int16')
tl['away_score'] = tl.groupby('game_id').d_away.cumsum().astype('int16')
has_p = tl.player_id.notna()
for src, dst in [('d_pts', 'PTS'), ('d_reb', 'REB'), ('d_ast', 'AST'), ('d_fg3', 'FG3M')]:
    c = tl[has_p].groupby(['game_id', 'player_id'])[src].cumsum()
    tl[dst] = c.reindex(tl.index).astype('Int16')
tl['wallclock_utc'] = pd.to_datetime((tl._t * 1000).round().astype('int64'), unit='ms', utc=True)
tl['wallclock_raw_utc'] = pd.to_datetime(tl.wallclock_raw_utc, utc=True).astype('datetime64[ms, UTC]')
tl['player'] = tl.player_id.map(name_by_id)
tl['player_key'] = tl.player.map(player_key)
tl['player_id'] = tl.player_id.astype('Int64')
tl['espn_play_id'] = tl.espn_play_id.astype('Int64')
tl['team'] = tl._team
tl['period'] = tl.period.astype('int8')
tl['on_court'] = tl.on_court.astype('boolean')
tl['on_court'] = tl.groupby(['game_id', 'player_id']).on_court.ffill()   # sub state as known in wall-clock order
tl['seconds_played'] = tl.seconds_played.astype('float64').round(1)
tl = tl.rename(columns={'d_pts': 'delta_PTS', 'd_reb': 'delta_REB', 'd_ast': 'delta_AST', 'd_fg3': 'delta_FG3M'})
for c in ['delta_PTS', 'delta_REB', 'delta_AST', 'delta_FG3M']:
    tl[c] = tl[c].astype('int8')
tl = tl[['game_id', 'game_date', 'seq', 'event_type', 'wallclock_utc', 'wallclock_raw_utc', 'wallclock_estimated',
         'period', 'clock', 'clock_seconds', 'game_seconds_elapsed', 'home_score', 'away_score',
         'player', 'player_key', 'player_id', 'team', 'PTS', 'REB', 'AST', 'FG3M',
         'delta_PTS', 'delta_REB', 'delta_AST', 'delta_FG3M', 'on_court', 'seconds_played', 'description', 'espn_play_id']]

# ---------------------------------------------------------------- box
fin = tl[tl.player_id.notna()].groupby(['game_id', 'player_id'])[['PTS', 'REB', 'AST', 'FG3M']].last()
fin.columns = ['PTS_pbp', 'REB_pbp', 'AST_pbp', 'FG3M_pbp']
bx = pd.DataFrame({
    'game_date': box.game_date.astype(str),
    'game_id': box.game_id.astype('int64'),
    'commence_utc': box.game_id.map(G.commence_utc),
    'home_team': box.game_id.map(G.home_team),
    'away_team': box.game_id.map(G.away_team),
    'player': box.athlete_display_name,
    'player_key': box.athlete_display_name.map(player_key),
    'player_id': box.athlete_id.astype('int64'),
    'team': box.team_full,
    'is_home': box.home_away.eq('home'),
    'starter': box.starter.astype(bool),
    'minutes': box.minutes,
    'PTS': box.points.astype('Int16'), 'REB': box.rebounds.astype('Int16'),
    'AST': box.assists.astype('Int16'), 'FG3M': box.three_point_field_goals_made.astype('Int16'),
    'did_not_play': box.did_not_play.astype(bool),
    'dnp_reason': box.reason.where(box.did_not_play),
})
bx = bx.join(fin, on=['game_id', 'player_id'])
bx['seconds_played_pbp'] = [onct.get((g_, p_), np.nan) for g_, p_ in zip(bx.game_id, bx.player_id)]
bx['seconds_played_pbp'] = bx.seconds_played_pbp.round(1)
played_mask = ~bx.did_not_play
for c in ['PTS', 'REB', 'AST', 'FG3M']:
    bx[c + '_pbp'] = bx[c + '_pbp'].astype('Int16')
bx['pbp_matches_box'] = ((bx.PTS == bx.PTS_pbp) & (bx.REB == bx.REB_pbp) & (bx.AST == bx.AST_pbp) & (bx.FG3M == bx.FG3M_pbp)).astype('boolean')
bx.loc[~played_mask, 'pbp_matches_box'] = pd.NA
bx = bx.sort_values(['commence_utc', 'game_id', 'is_home', 'starter', 'minutes'], ascending=[True, True, True, False, False]).reset_index(drop=True)

# ---------------------------------------------------------------- games (add observed tip/end)
agg = tl.groupby('game_id').agg(first_event_utc=('wallclock_utc', 'min'), last_event_utc=('wallclock_utc', 'max'),
                                periods=('period', 'max'), home_pbp=('home_score', 'last'), away_pbp=('away_score', 'last'))
tip = tl[(tl.event_type == 'period_start') & (tl.period == 1)].set_index('game_id').wallclock_utc
games = games.join(agg, on='game_id').join(tip.rename('tip_utc'), on='game_id')
dg = pd.DataFrame(diag).set_index('game_id')
games = games.join(dg, on='game_id')
games = games.rename(columns={'sub_anomalies': 'lineup_anomalies'})
_p = bx[~bx.did_not_play & bx.minutes.notna()].copy()
_p['_d'] = (_p.seconds_played_pbp / 60 - _p.minutes).abs()
games['oncourt_max_abs_diff_min'] = games.game_id.map(_p.groupby('game_id')._d.max()).round(2)
games['oncourt_reliable'] = games.oncourt_max_abs_diff_min <= 1.0
games['ft_wallclock_estimated_share'] = (games.n_ft_made_estimated / games.n_ft_made.clip(lower=1)).round(3)
games['duration_hours'] = ((games.last_event_utc - games.tip_utc).dt.total_seconds() / 3600).round(3)
games['score_matches_final'] = (games.home_pbp == games.home_final) & (games.away_pbp == games.away_final)
games['commence_utc'] = games.commence_utc.astype('datetime64[ms, UTC]')
bx['commence_utc'] = bx.commence_utc.astype('datetime64[ms, UTC]')

tl.to_parquet(f'{OUT}/timeline.parquet', index=False)
bx.to_parquet(f'{OUT}/box.parquet', index=False)
games.to_parquet(f'{OUT}/games.parquet', index=False)
print('games', len(games), 'box rows', len(bx), 'timeline rows', len(tl))
print('dates', games.game_date.min(), games.game_date.max(), games.game_date.nunique())
print(tl.event_type.value_counts().to_string())
print('est wallclock rows', int(tl.wallclock_estimated.sum()))
