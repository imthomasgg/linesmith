"""Point-in-time NBA game / player state from the play-by-play timeline.

    from state import state_at, find_game, norm_name, player_at

    gid = find_game('Cleveland Cavaliers', 'San Antonio Spurs', '2026-12-16T01:13:00Z')
    st  = state_at(gid, '2026-12-16T01:25:37Z')
    st['period'], st['clock_est'], st['home_score'], st['away_score'], st['status']
    st['players']['Donovan Mitchell']   # {'PTS':..,'REB':..,'AST':..,'FG3M':..,'on_court':..,'seconds_played':..}
    player_at(gid, '2026-12-16T01:25:37Z', 'Jaren Jackson Jr')   # name matched after normalisation

Data files are read from $LP_PBP_DIR (default /home/user/work/lp/pbp): games.parquet, timeline.parquet.
All stats are "as of the wall-clock stamp carried by the ESPN play-by-play feed": an event counts
once its wallclock_utc <= ts.  See the notes on wallclock_estimated in the builder / report.
"""
import os
import re
import unicodedata
from datetime import datetime, timezone

import numpy as np
import pandas as pd

DATA_DIR = os.environ.get('LP_PBP_DIR', '/home/user/work/lp/pbp')
_TEAM_ALIASES = {'la clippers': 'los angeles clippers', 'la lakers': 'los angeles lakers'}
_cache = {}


# ----------------------------------------------------------------------------- helpers
def norm_name(name):
    """'Jaren Jackson Jr.' -> 'jaren jackson'; 'Luka Dončić' -> 'luka doncic'; "De'Aaron Fox" -> 'deaaron fox';
    'P.J. Washington' -> 'pj washington'; 'Shai Gilgeous-Alexander' -> 'shai gilgeous alexander'."""
    if name is None:
        return None
    s = unicodedata.normalize('NFKD', str(name)).encode('ascii', 'ignore').decode().lower()
    s = re.sub(r"[.'`]", '', s)
    s = re.sub(r'[^a-z0-9]+', ' ', s).strip()
    toks = s.split()
    while len(toks) > 1 and toks[-1] in ('jr', 'sr', 'ii', 'iii', 'iv', 'v'):
        toks.pop()
    return ' '.join(toks)


def _norm_team(t):
    s = re.sub(r'\s+', ' ', str(t).strip().lower())
    return _TEAM_ALIASES.get(s, s)


def _to_ms(ts):
    """ISO string / datetime / pandas Timestamp / epoch seconds -> epoch milliseconds (UTC). Naive = UTC."""
    if isinstance(ts, (int, float, np.integer, np.floating)):
        return int(round(float(ts) * 1000))
    if isinstance(ts, str):
        ts = pd.Timestamp(ts)
    if isinstance(ts, datetime) and not isinstance(ts, pd.Timestamp):
        ts = pd.Timestamp(ts)
    if ts.tzinfo is None:
        ts = ts.tz_localize('UTC')
    return int(ts.tz_convert('UTC').value // 10**6)


def _iso(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _period_len(p):
    return 720.0 if p <= 4 else 300.0


def _period_start_elapsed(p):
    return 720.0 * min(p - 1, 4) + 300.0 * max(p - 5, 0)


def _fmt_clock(sec):
    sec = max(0.0, float(sec))
    m, s = divmod(sec, 60)
    return f'{int(m)}:{s:04.1f}' if sec < 60 else f'{int(m)}:{int(s):02d}'


def _ms(series):
    return (series.astype('datetime64[ms, UTC]').astype('int64')).to_numpy()


# ----------------------------------------------------------------------------- loading
def _games():
    if 'games' not in _cache:
        g = pd.read_parquet(os.path.join(DATA_DIR, 'games.parquet'))
        g['_home'] = g.home_team.map(_norm_team)
        g['_away'] = g.away_team.map(_norm_team)
        g['_commence_ms'] = _ms(g.commence_utc)
        g['_tip_ms'] = _ms(g.tip_utc)
        _cache['games'] = g
    return _cache['games']


def _timeline():
    if 'tl' not in _cache:
        tl = pd.read_parquet(os.path.join(DATA_DIR, 'timeline.parquet'))
        _cache['tl'] = {int(k): v for k, v in tl.groupby('game_id', sort=False)}
    return _cache['tl']


def _game(game_id):
    key = ('g', int(game_id))
    if key in _cache:
        return _cache[key]
    tls = _timeline()
    if int(game_id) not in tls:
        raise KeyError(f'game_id {game_id} not in timeline')
    d = tls[int(game_id)].sort_values('seq').reset_index(drop=True)
    info = _games().set_index('game_id').loc[int(game_id)]
    G = {
        'info': info,
        'wall': _ms(d.wallclock_utc),
        'etype': d.event_type.to_numpy(),
        'period': d.period.to_numpy().astype(int),
        'elapsed_mono': np.maximum.accumulate(d.game_seconds_elapsed.to_numpy(float)),
        'home': d.home_score.to_numpy(), 'away': d.away_score.to_numpy(),
        'clock': d.clock.to_numpy(), 'clock_seconds': d.clock_seconds.to_numpy(float),
    }
    G['marker_idx'] = np.where(np.isin(G['etype'], ['period_start', 'period_end', 'game_end']))[0]
    raw = d.wallclock_raw_utc
    players = {}
    for pid, r in d[d.player_id.notna()].groupby('player_id', sort=False):
        has_delta = (r[['delta_PTS', 'delta_REB', 'delta_AST', 'delta_FG3M']].sum(axis=1) > 0) & r.wallclock_estimated & r.wallclock_raw_utc.notna()
        e = r[has_delta]
        players[int(pid)] = {
            'name': r.player.iloc[0], 'key': r.player_key.iloc[0], 'team': r.team.iloc[0],
            'idx': r.index.to_numpy(),
            'PTS': r.PTS.to_numpy(int), 'REB': r.REB.to_numpy(int), 'AST': r.AST.to_numpy(int), 'FG3M': r.FG3M.to_numpy(int),
            'on': r.on_court.fillna(False).to_numpy(bool), 'sp': r.seconds_played.to_numpy(float),
            'el': r.game_seconds_elapsed.to_numpy(float),
            'stat_idx': r.index.to_numpy()[(r[['delta_PTS', 'delta_REB', 'delta_AST', 'delta_FG3M']].sum(axis=1) > 0).to_numpy()],
            'est_lo': _ms(e.wallclock_raw_utc) if len(e) else np.array([], dtype='int64'),
            'est_hi': _ms(e.wallclock_utc) if len(e) else np.array([], dtype='int64'),
        }
    G['players'] = players
    _cache[key] = G
    return G


# ----------------------------------------------------------------------------- public API
def find_game(home_team, away_team, commence_utc, tolerance_hours=12.0, allow_swap=True):
    """Map sportsbook team names + scheduled tip (UTC) to game_id.  Returns None if nothing matches.

    Team names are full names ('Cleveland Cavaliers'); 'LA Clippers' and 'Los Angeles Clippers' both work.
    The closest game (scheduled or observed tip) within tolerance_hours wins.  If no game has that
    home/away orientation and allow_swap is True, the swapped orientation is tried (neutral-site games).
    """
    g = _games()
    h, a, t = _norm_team(home_team), _norm_team(away_team), _to_ms(commence_utc)
    for hh, aa in ([(h, a), (a, h)] if allow_swap else [(h, a)]):
        c = g[(g._home == hh) & (g._away == aa)]
        if len(c):
            diff = np.minimum((c._commence_ms - t).abs(), (c._tip_ms - t).abs())
            if diff.min() <= tolerance_hours * 3600 * 1000:
                return int(c.loc[diff.idxmin(), 'game_id'])
    return None


def state_at(game_id, ts_utc, feed_delay_s=0.0):
    """Game state and every player's cumulative stats at wall-clock ts_utc.

    ts_utc: ISO-8601 string ('2026-12-16T01:25:37Z'), datetime, pandas Timestamp or epoch seconds.
    feed_delay_s: evaluate the feed as of ts_utc - feed_delay_s (use > 0 to be conservative about
                  how fast the scorer's feed reached the book).

    Returns a dict:
      status   'pre' | 'live' | 'break' | 'final'   (break_type: 'quarter' | 'halftime' | 'overtime' | None)
      period, clock_last_event / clock_seconds_last_event  (exact reading on the latest feed event)
      clock_est / clock_seconds_est, game_seconds_elapsed_est (clock interpolated to ts; equals the
              last event's reading when the clock is stopped or cannot have moved)
      home_team, away_team, home_score, away_score, last_event_utc, next_event_utc, seconds_since_last_event
      players  {player name: {team, player_id, player_key, PTS, REB, AST, FG3M, on_court,
                              seconds_played, minutes_played, stat_uncertain}}
               stat_uncertain is True when ts falls inside the window of one of that player's
               events whose wall-clock had to be estimated (true stat may be 1 event ahead).
      oncourt_reliable  False for the few games where substitution data in the feed is garbled.
    """
    G = _game(game_id)
    info = G['info']
    ts = _to_ms(ts_utc) - int(round(feed_delay_s * 1000))
    wall = G['wall']
    i = int(np.searchsorted(wall, ts, side='right')) - 1
    out = {'game_id': int(game_id), 'ts_utc': _iso(ts), 'home_team': info.home_team, 'away_team': info.away_team,
           'oncourt_reliable': bool(info.oncourt_reliable), 'break_type': None}
    if i < 0:
        out.update(status='pre', period=0, clock_last_event=None, clock_seconds_last_event=None, clock_est=None,
                   clock_seconds_est=None, game_seconds_elapsed_est=0.0, home_score=0, away_score=0,
                   last_event_utc=None, next_event_utc=_iso(int(wall[0])), seconds_since_last_event=None)
        el_now = 0.0
    else:
        mk = G['marker_idx']
        m = mk[np.searchsorted(mk, i, side='right') - 1]
        mtype, mper = G['etype'][m], int(G['period'][m])
        last_per = int(G['period'].max())
        if mtype == 'game_end' or (mtype == 'period_end' and mper == last_per and mper >= 4):
            status = 'final'
        elif mtype == 'period_end':
            status = 'break'
            out['break_type'] = 'halftime' if mper == 2 else ('overtime' if mper >= 4 else 'quarter')
        else:
            status = 'live'
        p_start, p_len = _period_start_elapsed(mper), _period_len(mper)
        if status == 'live':
            e_i = min(max(G['elapsed_mono'][i], p_start), p_start + p_len)
            el_now = e_i
            if i + 1 < len(wall):
                e_j = min(max(G['elapsed_mono'][i + 1], e_i), p_start + p_len)
                el_now = min(max(e_j - (wall[i + 1] - ts) / 1000.0, e_i), e_j)
            clk_last = p_start + p_len - e_i
            clk_est = p_start + p_len - el_now
        else:
            el_now = p_start + p_len
            clk_last = clk_est = 0.0
        out.update(status=status, period=mper,
                   clock_last_event=_fmt_clock(clk_last), clock_seconds_last_event=round(float(clk_last), 1),
                   clock_est=_fmt_clock(clk_est), clock_seconds_est=round(float(clk_est), 1),
                   game_seconds_elapsed_est=round(float(el_now), 1),
                   home_score=int(G['home'][i]), away_score=int(G['away'][i]),
                   last_event_utc=_iso(int(wall[i])), next_event_utc=_iso(int(wall[i + 1])) if i + 1 < len(wall) else None,
                   seconds_since_last_event=round(float(ts - wall[i]) / 1000.0, 1))
    players = {}
    for pid, P in G['players'].items():
        j = int(np.searchsorted(P['idx'], i, side='right')) - 1
        if j < 0:
            rec = dict(PTS=0, REB=0, AST=0, FG3M=0, on_court=False, seconds_played=0.0)
        else:
            sp = P['sp'][j] + (max(0.0, el_now - P['el'][j]) if P['on'][j] else 0.0)
            rec = dict(PTS=int(P['PTS'][j]), REB=int(P['REB'][j]), AST=int(P['AST'][j]), FG3M=int(P['FG3M'][j]),
                       on_court=bool(P['on'][j]) and out['status'] != 'final', seconds_played=round(float(sp), 1))
        rec['minutes_played'] = round(rec['seconds_played'] / 60.0, 2)
        rec['stat_uncertain'] = bool(((P['est_lo'] <= ts) & (ts < P['est_hi'] + 10000)).any()) if len(P['est_lo']) else False
        rec.update(team=P['team'], player_id=pid, player_key=P['key'])
        players[P['name']] = rec
    out['players'] = players
    return out


def player_at(game_id, ts_utc, player_name, feed_delay_s=0.0):
    """One player's record from state_at(), matched on norm_name (suffix / punctuation / accent insensitive).
    Returns None if the player has no row in that game (did not play)."""
    st = state_at(game_id, ts_utc, feed_delay_s)
    k = norm_name(player_name)
    for name, rec in st['players'].items():
        if rec['player_key'] == k:
            return dict(rec, player=name, status=st['status'], period=st['period'], clock_est=st['clock_est'],
                        home_score=st['home_score'], away_score=st['away_score'])
    return None


if __name__ == '__main__':
    import json, sys
    if len(sys.argv) >= 5:
        gid = find_game(sys.argv[1], sys.argv[2], sys.argv[3])
        print(json.dumps(state_at(gid, sys.argv[4]), indent=1))
    else:
        print('usage: python3 state.py "<home team>" "<away team>" <commence_utc> <ts_utc>')
