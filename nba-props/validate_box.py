"""Check hoopR box scores against the NBA's official play-by-play (shufinskiy/nba_data nbastatsv3 files in /tmp/pbp)."""
import sys, re; sys.path.insert(0, __import__('os').path.dirname(__file__))
import pandas as pd, numpy as np
from nbaprops.data import load_box
from nbaprops.odds import norm_name
AB = {'GS':'GSW','NY':'NYK','SA':'SAS','NO':'NOP','UTAH':'UTA','WSH':'WAS'}
out = []
for y in range(2016, 2026):
    b = load_box([y + 1]); b = b[b.played]
    d = pd.read_csv(f'/tmp/pbp/nbastatsv3_{y}.csv', usecols=['gameId','teamTricode','personId','playerName','playerNameI','actionType','description','scoreHome','scoreAway','location','shotResult','isFieldGoal'], low_memory=False)
    d = d[d.gameId.astype(str).str.startswith('2')]          # regular season ids start 002
    # final score per game and team tricodes by location
    fin = d.groupby('gameId').agg(sh=('scoreHome','max'), sa=('scoreAway','max'))
    ht = d[d.location=='h'].groupby('gameId').teamTricode.agg(lambda s: s.mode().iat[0]).rename('ht')
    vt = d[d.location=='v'].groupby('gameId').teamTricode.agg(lambda s: s.mode().iat[0]).rename('vt')
    fin = fin.join(ht).join(vt).reset_index()
    g = b[b.home==1].groupby('game_id').agg(team=('team','first'), opp=('opp','first'), tp=('t_pts','first'), op=('o_pts','first')).reset_index()
    g['ht'] = g.team.replace(AB); g['vt'] = g.opp.replace(AB)
    m = g.merge(fin, left_on=['ht','vt','tp','op'], right_on=['ht','vt','sh','sa'])
    # player 3PM from pbp
    made3 = d[(d.actionType=='Made Shot') & d.description.str.contains('3PT', na=False)]
    p3 = made3.groupby(['gameId','teamTricode','playerNameI']).size().rename('fg3m_pbp').reset_index()
    # assists: "(Name N AST)"
    a = d[d.actionType=='Made Shot'].description.str.extract(r'\(([^()]+?) (\d+) AST\)')
    a = pd.concat([d[d.actionType=='Made Shot'][['gameId','teamTricode']], a], axis=1).dropna()
    pa = a.groupby(['gameId','teamTricode',0]).size().rename('ast_pbp').reset_index().rename(columns={0:'lastname'})
    bb = b.merge(m[['game_id','gameId']], on='game_id')
    bb['tri'] = bb.team.replace(AB)
    parts = bb.name.str.split()
    bb['nameI'] = parts.str[0].str[0] + '. ' + parts.str[1:].str.join(' ')
    bb = bb.merge(p3, left_on=['gameId','tri','nameI'], right_on=['gameId','teamTricode','playerNameI'], how='left')
    bb['fg3m_pbp'] = bb.fg3m_pbp.fillna(0)
    bb['last'] = parts.str[1:].str.join(' ')
    bb = bb.merge(pa, left_on=['gameId','tri','last'], right_on=['gameId','teamTricode','lastname'], how='left', suffixes=('','_a'))
    tm = bb.groupby(['gameId','tri']).agg(t_ast=('t_ast','first'), t3=('t_fg3m','first'), s3=('fg3m','sum'), sa=('ast','sum')).reset_index()
    pa_t = pa.groupby(['gameId','teamTricode']).ast_pbp.sum(); p3_t = p3.groupby(['gameId','teamTricode']).fg3m_pbp.sum()
    tm['ast_pbp'] = [pa_t.get((g_, t_), np.nan) for g_, t_ in zip(tm.gameId, tm.tri)]
    tm['fg3m_pbp'] = [p3_t.get((g_, t_), np.nan) for g_, t_ in zip(tm.gameId, tm.tri)]
    has_a = bb.ast_pbp.notna()
    out.append(dict(season=f'{y}-{str(y+1)[2:]}', espn_games=g.game_id.nunique(), matched=m.game_id.nunique(),
        player_games=len(bb), fg3m_exact=(bb.fg3m == bb.fg3m_pbp).mean(),
        team_fg3m_exact=(tm.s3 == tm.fg3m_pbp).mean(), team_ast_exact=(tm.sa == tm.ast_pbp).mean(),
        ast_exact_where_named=(bb.ast[has_a] == bb.ast_pbp[has_a]).mean()))
    print(out[-1], flush=True)
pd.DataFrame(out).to_csv('/mnt/project-files/nba-props/data/validation_hoopr_vs_nbapbp.csv', index=False)
