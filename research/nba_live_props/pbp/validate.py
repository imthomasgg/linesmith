#!/usr/bin/env python3
"""Validate box.parquet / timeline.parquet / games.parquet and state.py.
   python3 -I validate.py <out_dir> [<raw_dir>]"""
import sys, os, random
import numpy as np, pandas as pd
O = sys.argv[1]
os.environ['LP_PBP_DIR'] = O
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import state
pd.set_option('display.width', 220); pd.set_option('display.max_columns', 60); pd.set_option('display.max_rows', 400)
tl = pd.read_parquet(f'{O}/timeline.parquet'); bx = pd.read_parquet(f'{O}/box.parquet'); gm = pd.read_parquet(f'{O}/games.parquet')
STATS = ['PTS', 'REB', 'AST', 'FG3M']

print('== A. coverage')
print('games', len(gm), '| box rows', len(bx), '| timeline rows', len(tl), '| game dates', gm.game_date.nunique(), gm.game_date.min(), '->', gm.game_date.max())
alld = pd.date_range('2026-11-08', '2026-12-16').strftime('%Y-%m-%d')
per = gm.groupby('game_date').size()
print('games per date:', ' '.join(f'{d[5:]}:{per.get(d, 0)}' for d in alld))
print('dates with no games:', [d for d in alld if d not in per.index])
print('games in box not in timeline:', set(bx.game_id) - set(tl.game_id), '| in timeline not in box:', set(tl.game_id) - set(bx.game_id))
if len(sys.argv) > 2:
    sch = pd.read_parquet(f'{sys.argv[2]}/nba_schedule_2027.parquet')
    s = sch[(sch.game_date.astype(str) >= '2026-11-08') & (sch.game_date.astype(str) <= '2026-12-16')]
    print('ESPN schedule in window:', len(s), 'games;', int(s.status_type_completed.sum()), 'final; not final:', s[~s.status_type_completed].id.tolist(),
          '| schedule games missing from timeline:', sorted(set(s.id) - set(tl.game_id)))

print('\n== B. timeline final cumulative vs box (players who played)')
fin = tl[tl.player_id.notna()].groupby(['game_id', 'player_id'])[STATS].last().astype(int)
b = bx[~bx.did_not_play].set_index(['game_id', 'player_id'])
j = b[STATS].astype(int).join(fin, rsuffix='_tl', how='left')
print('players in box (played) with no timeline row:', int(j.PTS_tl.isna().sum()), '| timeline players absent from box:', len(set(fin.index) - set(b.index)))
def report(jj, label):
    any_bad = pd.Series(False, index=jj.index)
    parts = []
    for s_ in STATS:
        bad = jj[s_] != jj[s_ + '_tl']; any_bad |= bad
        parts.append(f'{s_} {int(bad.sum())}')
    ng = jj.index.get_level_values(0).nunique(); gb = jj[any_bad].index.get_level_values(0).nunique()
    print(f'{label}: {len(jj)} player-games in {ng} games | mismatching player-games {int(any_bad.sum())} ({any_bad.mean():.2%}) in {gb} games | by stat: ' + ', '.join(parts)
          + f' | stat cells mismatching {sum((jj[s_] != jj[s_ + "_tl"]).sum() for s_ in STATS)}/{4 * len(jj)}')
    return any_bad
random.seed(20261218)
sample = sorted(random.sample(sorted(gm.game_id.tolist()), 20))
print('sample game_ids:', sample)
ab = report(j[j.index.get_level_values(0).isin(sample)], '20-game sample')
x = j[j.index.get_level_values(0).isin(sample)][ab].join(b[['player']])
print(x.to_string())
report(j, 'all games')
print('team score from timeline == ESPN final score:', int(gm.score_matches_final.sum()), '/', len(gm), '| exceptions:', gm[~gm.score_matches_final][['game_id', 'game_date', 'home_final', 'home_pbp', 'away_final', 'away_pbp']].to_dict('records'))

print('\n== C. wall-clock')
d = tl.groupby('game_id').wallclock_utc.diff().dt.total_seconds()
print('timeline wallclock non-decreasing in seq order for all games:', bool((d.dropna() >= 0).all()), '| null wallclock:', int(tl.wallclock_utc.isna().sum()))
print('raw feed inversions (event stamped earlier than its predecessor in feed order):', int(gm.raw_wallclock_inversions.sum()), 'of', int(gm.n_events.sum()), 'events, in', int((gm.raw_wallclock_inversions > 0).sum()), 'games')
real = tl[tl.espn_play_id.notna()]
span_all = real.groupby('game_id').wallclock_utc.agg(lambda s: (s.max() - s.min()).total_seconds() / 3600)
for lab, sp in [('sample', span_all[span_all.index.isin(sample)]), ('all', span_all)]:
    print(f'{lab}: first->last event hours min {sp.min():.2f} p25 {sp.quantile(.25):.2f} median {sp.median():.2f} p75 {sp.quantile(.75):.2f} max {sp.max():.2f} | within 2.0-2.75h: {int(((sp >= 2) & (sp <= 2.75)).sum())}/{len(sp)}')
out = span_all[(span_all < 2) | (span_all > 2.75)]
print('outside 2-2.75h:', {int(k): (round(v, 2), int(gm.set_index('game_id').periods[k])) for k, v in out.items()}, '(hours, periods)')
lag = (gm.tip_utc - gm.commence_utc).dt.total_seconds() / 60
print(f'tip minus ESPN scheduled time (min): min {lag.min():.1f} median {lag.median():.1f} max {lag.max():.1f}')
pe = tl[tl.event_type == 'period_end'].set_index(['game_id', 'period']).wallclock_utc
ps = tl[tl.event_type == 'period_start'].copy(); ps['period'] -= 1
brk = (ps.set_index(['game_id', 'period']).wallclock_utc - pe).dt.total_seconds().dropna() / 60
print('break length (min) by period just ended:', brk.groupby(level=1).median().round(1).to_dict())
st_ = tl[tl.event_type.isin(['score', 'rebound', 'assist'])]
print('stat rows with estimated wallclock:', int(st_.wallclock_estimated.sum()), f'/ {len(st_)} ({st_.wallclock_estimated.mean():.2%});',
      'by date group:', st_.groupby(st_.game_date < '2026-12-10').wallclock_estimated.mean().round(4).rename({True: 'before 12-10', False: '12-10 onward'}).to_dict())
sh = (st_.wallclock_utc - st_.wallclock_raw_utc).dt.total_seconds()[st_.wallclock_estimated]
print(f'shift applied to estimated stat rows (s): median {sh.median():.0f} p5 {sh.quantile(.05):.0f} p95 {sh.quantile(.95):.0f} max {sh.max():.0f}; none moved earlier: {bool((sh >= 0).all())}')

print('\n== D. state.py')
ok = bad = 0
for gid in gm.game_id:
    st = state.state_at(gid, gm.set_index('game_id').last_event_utc[gid] + pd.Timedelta(seconds=1))
    assert st['status'] == 'final', (gid, st['status'])
    for name, r in st['players'].items():
        t_ = fin.loc[(gid, r['player_id'])]
        if all(r[s_] == t_[s_] for s_ in STATS): ok += 1
        else: bad += 1
print('state_at(after final event) == timeline final for player-games:', ok, 'ok,', bad, 'bad')
# brute-force cross-check at random instants
rng = np.random.default_rng(7); n_chk = n_bad = 0
g_by = {k: v for k, v in tl.groupby('game_id')}
for gid in rng.choice(gm.game_id.values, 60, replace=False):
    g = g_by[gid]; t0, t1 = g.wallclock_utc.min(), g.wallclock_utc.max()
    for u in rng.uniform(0, 1, 15):
        ts = t0 + (t1 - t0) * u
        st = state.state_at(int(gid), ts)
        sub = g[g.wallclock_utc <= ts]
        ref = sub.groupby('player')[['delta_PTS', 'delta_REB', 'delta_AST', 'delta_FG3M']].sum()
        hs = int(sub[sub.team == st['home_team']].delta_PTS.sum()); as_ = int(sub[sub.team == st['away_team']].delta_PTS.sum())
        n_chk += 1
        if (hs, as_) != (st['home_score'], st['away_score']): n_bad += 1; continue
        for name, r in st['players'].items():
            v = ref.loc[name] if name in ref.index else [0, 0, 0, 0]
            if [r['PTS'], r['REB'], r['AST'], r['FG3M']] != [int(a) for a in v]: n_bad += 1; break
print('state_at vs brute-force recomputation at random instants:', n_chk, 'checks,', n_bad, 'bad')
miss = sum(1 for r in gm.itertuples() if state.find_game(r.home_team, r.away_team, r.commence_utc + pd.Timedelta(minutes=13)) != r.game_id)
print('find_game(home, away, commence+13min) returns the right game:', len(gm) - miss, '/', len(gm))

print('\n== E. on-court time (from substitutions) vs box minutes (ESPN box minutes are whole numbers)')
p = bx[~bx.did_not_play & bx.minutes.notna()].copy(); p['d'] = p.seconds_played_pbp / 60 - p.minutes
print(f'player-games {len(p)} | |diff|<=0.5 min: {(p.d.abs() <= 0.5).mean():.2%} | >1 min: {int((p.d.abs() > 1).sum())} in {p[p.d.abs() > 1].game_id.nunique()} games | games flagged oncourt_reliable=False: {sorted(gm[~gm.oncourt_reliable].game_id.tolist())}')
