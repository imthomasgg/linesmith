"""Local dashboard for tracked FanDuel plays.

  python dashboard.py                 scans every 15 min, grades hourly, serves http://localhost:8050
  python dashboard.py --view-only     just show tracking/plays.csv (no scanning, no credits)
  python dashboard.py --every 30 --hours 72 --port 8050

Tab 1 "Active plays": open plays (not graded yet), with the logged price, latest FanDuel price and EV.
Tab 2 "Graded plays": results, units, ROI, by prop.
"""
import argparse, json, os, sys, threading, time, traceback, webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tracker as T

# Money view of results: flat $50 a play; quarter Kelly on a fixed $5,000 bankroll, capped at $100 a play
FLAT_STAKE, KELLY_BANK, KELLY_FRAC, KELLY_CAP = 50.0, 5000.0, 0.25, 100.0

STATE = {"last_scan": None, "last_error": None, "next_scan": None, "scanning": False}

def worker(every, hours):
    from scan_live import Scanner
    sc, built_on, last_grade = None, None, 0
    while True:
        STATE["scanning"] = True
        try:
            today = datetime.now().date()
            if sc is None or built_on != today:  # refit models once a day with fresh data
                # only re-download this season's data if it wasn't already fetched today
                g = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "games.csv")
                fresh = os.path.exists(g) and datetime.fromtimestamp(os.path.getmtime(g)).date() == today
                sc, built_on = Scanner(refresh=not fresh), today
            T.scan(hours, sc)
            STATE["last_scan"], STATE["last_error"] = datetime.now().strftime("%I:%M %p"), None
        except BaseException as e:  # also catch sys.exit() (e.g. missing ODDS_API_KEY) so the status shows it
            STATE["last_error"] = f"{type(e).__name__}: {e}"
            traceback.print_exc()
        STATE["scanning"] = False
        STATE["next_scan"] = datetime.fromtimestamp(time.time() + every * 60).strftime("%I:%M %p")
        time.sleep(every * 60)

def grader(every_min=5):
    """Check for finished games every few minutes and grade them from ESPN (nflverse as backup)."""
    while True:
        try:
            T.grade(quiet=True)
        except Exception:
            traceback.print_exc()
        time.sleep(every_min * 60)

def data():
    log = T.load()
    if log.empty:
        return {"active": [], "graded": [], "summary": {}, "by_market": [], "by_tier": [], "weekly": None, "state": STATE}
    log["kickoff"] = pd.to_datetime(log.commence, utc=True).dt.tz_convert(None)
    # full-Kelly fraction of bankroll = edge / net odds = EV per unit staked / profit per unit won
    from scan_live import payout
    log["kelly"] = ((log.ev_pct / 100) / payout(log.price)).clip(lower=0).round(5)
    settled = log.result.isin(["win", "loss", "push"])
    log["flat_stake"] = FLAT_STAKE
    log["kelly_stake"] = (KELLY_BANK * KELLY_FRAC * log.kelly).clip(upper=KELLY_CAP).round(2)
    log["flat_pl"] = (log.flat_stake * log.profit).where(settled).round(2)
    log["kelly_pl"] = (log.kelly_stake * log.profit).where(settled).round(2)
    log["kickoff_local"] = pd.to_datetime(log.commence, utc=True).dt.tz_convert(datetime.now().astimezone().tzinfo).dt.strftime("%a %I:%M %p")
    act = log[log.result.isna()].sort_values(["kickoff", "ev_pct"], ascending=[True, False])
    gr = log[log.result.notna()].sort_values(["kickoff", "ev_pct"], ascending=[True, False])  # soonest start first
    done = gr[gr.result.isin(["win", "loss", "push"])]
    def summ(x):
        w, l, p = (x.result == "win").sum(), (x.result == "loss").sum(), (x.result == "push").sum()
        bc = x.beat_close.dropna().astype(bool)
        mc = x.mkt_clv_pts.dropna()
        return {"plays": int(len(x)), "record": f"{w}-{l}" + (f"-{p}" if p else ""), "units": round(float(x.profit.sum()), 2),
                "roi": round(100 * float(x.profit.mean()), 1) if len(x) else 0.0,
                "avg_ev": round(float(x.ev_pct.mean()), 1) if len(x) else 0.0,
                "beat_close": round(100 * float(bc.mean()), 1) if len(bc) else None,
                "mkt_clv": round(float(mc.mean()), 2) if len(mc) else None,
                "beat_mkt_close": round(100 * float((mc > 0).mean()), 1) if len(mc) else None,
                "flat_pl": round(float(x.flat_pl.sum()), 2), "kelly_pl": round(float(x.kelly_pl.sum()), 2),
                "kelly_staked": round(float(x.kelly_stake.sum()), 2)}
    bym = [dict(market=m, **summ(g)) for m, g in done.groupby("market")]
    bytier = [dict(market="Plays (passed testing)" if t == "play" else "Paper (+EV, not yet proven)", **summ(g))
              for t, g in done.groupby("tier")]
    clean = lambda df: json.loads(df.drop(columns=["kickoff"]).to_json(orient="records"))
    return {"active": clean(act), "graded": clean(gr), "summary": summ(done), "by_market": bym, "by_tier": bytier,
            "weekly": weekly(log), "state": STATE}

def implied(price):
    p = pd.to_numeric(price, errors="coerce")
    return (-p / (-p + 100)).where(p < 0, 100 / (p + 100))

def weekly(log):
    """Weekly summary: record/units/ROI from graded plays, closing-line value from every play whose game has started.
    CLV = the market's no-vig closing probability for our side at our line minus the break-even % of the price we took,
    in percentage points (tracker.close_check, all US+EU books). Where that is missing (no closing quote at our line),
    a play beats the close if the consensus line moved our way. Plays without a market close yet fall back to
    FanDuel's last pregame implied % minus the implied % we logged at (same line), or FanDuel's line move."""
    x = log.copy()
    local = pd.to_datetime(x.commence, utc=True).dt.tz_convert(datetime.now().astimezone().tzinfo).dt.tz_localize(None)
    x["week_start"] = (local.dt.normalize() - pd.to_timedelta((local.dt.weekday - 1) % 7, unit="D"))  # NFL week: Tue-Mon
    started = pd.to_datetime(x.commence, utc=True) <= pd.Timestamp.now(tz="UTC")
    same = x.last_line == x.line
    x["clv_pts"] = (100 * (implied(x.last_price) - implied(x.price))).where(same & started)
    moved = (x.last_line - x.line) * x.side.map({"over": 1, "under": -1})
    x["beat"] = ((same & (x.clv_pts > 0)) | (~same & (moved > 0))).where(started).astype(float).where(started)
    chk = x.close_checked_at.notna()  # market close recorded: use it, and only it, for these plays
    mkt = pd.to_numeric(x.mkt_clv_pts, errors="coerce")
    cl = pd.to_numeric(x.close_line, errors="coerce")
    mmoved = ((cl - x.line) * x.side.map({"over": 1, "under": -1})).where(mkt.isna() & cl.notna() & (cl != x.line))
    x["clv_pts"] = mkt.where(chk, x.clv_pts)
    x["beat"] = (mkt > 0).astype(float).where(mkt.notna(), (mmoved > 0).astype(float).where(mmoved.notna())).where(chk, x.beat)
    x["graded"] = x.result.isin(["win", "loss", "push"])
    def agg(g):
        d = g[g.graded]; w, l, p = (d.result == "win").sum(), (d.result == "loss").sum(), (d.result == "push").sum()
        num = lambda v, k=1: None if pd.isna(v) else round(float(v), k)
        return {"plays": int(len(g)), "graded": int(len(d)), "open": int(g.result.isna().sum()),
                "record": f"{w}-{l}" + (f"-{p}" if p else ""), "units": round(float(d.profit.sum()), 2),
                "roi": num(100 * d.profit.mean()) if len(d) else None, "avg_ev": num(g.ev_pct.mean()),
                "avg_clv": num(g.clv_pts.mean(), 2), "beat_close": num(100 * g.beat.mean()) if g.beat.notna().any() else None,
                "flat_pl": round(float(d.flat_pl.sum()), 2), "kelly_pl": round(float(d.kelly_pl.sum()), 2),
                "kelly_staked": round(float(d.kelly_stake.sum()), 2)}
    weeks, run_f, run_k = [], 0.0, 0.0
    for k, g in sorted(x.groupby("week_start")):  # oldest first, so the running totals add up over time
        r = dict(week=f"Week of {k:%b %d}", **agg(g))
        run_f += r["flat_pl"]; run_k += r["kelly_pl"]
        r["flat_to_date"], r["kelly_to_date"] = round(run_f, 2), round(run_k, 2)
        weeks.append(r)
    weeks.reverse()  # newest week on top
    props = [dict(market=m, **agg(g)) for m, g in x.groupby("market")]
    return {"total": agg(x), "weeks": weeks, "props": sorted(props, key=lambda r: -r["plays"])}

PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><title>Linesmith Betting Model</title>
<style>
:root{--bg:#f3f5fa;--card:#fff;--ink:#141b2d;--mute:#66708a;--line:#e3e7f0;--pos:#119a5b;--neg:#d93a3a;--acc:#2563eb;--acc2:#7c3aed;--chip:#eef1f7;--warn:#b7791f;--shadow:0 1px 2px rgba(20,27,45,.06),0 4px 14px rgba(20,27,45,.06)}
@media (prefers-color-scheme:dark){:root{--bg:#0b1120;--card:#151c2e;--ink:#e8ecf5;--mute:#8b95ad;--line:#232c42;--pos:#34d399;--neg:#f87171;--acc:#60a5fa;--acc2:#a78bfa;--chip:#1e2740;--warn:#fbbf24;--shadow:0 6px 18px rgba(0,0,0,.35)}}
body{margin:0;font:14px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;background:var(--bg);color:var(--ink)}
body::before{content:"";position:fixed;inset:0 0 auto 0;height:260px;z-index:-1;pointer-events:none;background:radial-gradient(60% 100% at 0% 0%,color-mix(in srgb,var(--acc) 24%,transparent),transparent 70%),radial-gradient(50% 90% at 100% 0%,color-mix(in srgb,var(--acc2) 18%,transparent),transparent 70%)}
header{padding:20px 24px 0;display:flex;align-items:baseline;gap:16px;flex-wrap:wrap}
h1{font-size:20px;margin:0;font-weight:800;letter-spacing:-.01em;display:flex;align-items:center;gap:9px}h1::before{content:"";width:8px;height:20px;border-radius:4px;background:linear-gradient(180deg,var(--acc),var(--acc2));align-self:center}
.status{color:var(--mute);font-size:13px}.err{color:var(--neg)}
nav{display:flex;gap:6px;padding:14px 24px 0}
nav button{background:var(--card);box-shadow:var(--shadow);border:0;border-radius:10px;padding:8px 16px;font:inherit;color:var(--mute);cursor:pointer}
nav button:hover{color:var(--ink)}
.seg{display:flex;gap:6px;margin:0 0 14px}.seg button{background:var(--card);box-shadow:var(--shadow);border:0;border-radius:999px;padding:6px 14px;font:inherit;font-size:13px;color:var(--mute);cursor:pointer}.seg button.on{background:color-mix(in srgb,var(--acc) 14%,var(--card));color:var(--acc);font-weight:600}
h3.sec{font-size:15px;margin:22px 0 8px}
nav button.on{background:linear-gradient(135deg,var(--acc),var(--acc2));color:#fff;font-weight:600}
main{padding:18px 24px 28px}.tiles{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:16px}
.tile{background:var(--card);border-radius:14px;padding:12px 16px;min-width:120px;box-shadow:var(--shadow)}
.tiles>.tile:first-child{background:linear-gradient(135deg,var(--acc),var(--acc2));color:#fff}
.tiles>.tile:first-child>span,.tiles>.tile:first-child .pos,.tiles>.tile:first-child .neg{color:rgba(255,255,255,.85)}
.tile b{display:block;font-size:22px;font-weight:750;font-variant-numeric:tabular-nums}.tile>span{color:var(--mute);font-size:12px}
table{width:100%;border-collapse:separate;border-spacing:0;background:var(--card);border-radius:14px;overflow:hidden;box-shadow:var(--shadow)}
th,td{padding:9px 12px;text-align:left;border-bottom:1px solid var(--line);white-space:nowrap}
tr:last-child td{border-bottom:0}tr:hover td{background:color-mix(in srgb,var(--acc) 5%,transparent)}
th{font-size:11px;color:var(--acc);font-weight:700;text-transform:uppercase;letter-spacing:.05em;background:color-mix(in srgb,var(--acc) 7%,transparent)}th.n,td.n{text-align:center;font-variant-numeric:tabular-nums}
th+th,td+td{border-left:1px solid color-mix(in srgb,var(--line) 70%,transparent)}
.pos{color:var(--pos)}.neg{color:var(--neg)}.warn{color:var(--warn)}.tag{font-size:11px;color:var(--mute)}
input.utr{width:58px;font:inherit;font-size:13px;padding:3px 5px;border-radius:6px;border:1px solid var(--line);background:var(--bg);color:var(--ink);text-align:center}
.empty{color:var(--mute);padding:36px;text-align:center;background:var(--card);border-radius:14px;box-shadow:var(--shadow)}
</style></head><body>
<header><h1>Linesmith Betting Model</h1><div class="status" id="status"></div></header>
<nav><button id="t2" class="on" onclick="show(2)">NBA</button><button id="t9" onclick="show(9)">Stale lines</button></nav>
<main><div id="p8"></div><div id="p9" hidden></div></main>
<script>
const odds=o=>o==null||o===""?"–":(o>0?"+":"")+Math.round(o);
const sgn=(v,d=1)=>`<span class="${v>0?'pos':v<0?'neg':''}">${v>0?'+':''}${Number(v).toFixed(d)}</span>`;
function show(n){const P={2:'p8',9:'p9'};if(n===2)nba();if(n===9)stale();Object.entries(P).forEach(([i,id])=>{document.getElementById(id).hidden=+i!==n;document.getElementById('t'+i).classList.toggle('on',+i===n)})}
let NBA_LAST=null;
async function nba(){const [n,k]=await Promise.all([fetch('/api/nba').then(r=>r.json()).catch(()=>null),fetch('/api/kalshi').then(r=>r.json()).catch(()=>null)]);NBA_LAST=[n,k];nbaDraw()}
function nbaDraw(){const el=document.getElementById('p8');if(!NBA_LAST)return;const [n,k]=NBA_LAST;if(!n){el.innerHTML='<div class="empty">Could not load the NBA tracker.</div>';return}el.innerHTML=props3(n.props3)+nbaLive(n)+(k&&k.nba?'<h3 style="font-size:15px;margin:4px 0 8px">Kalshi spread fade (paper test)</h3>'+nbaFade(k.nba):'')}
function tile(v,l){return `<div class="tile"><b>${v}</b><span>${l}</span></div>`}
function nbaFade(n){
 if(!n)return '';if(n.error)return `<div class="err">NBA spread fade: ${n.error}</div>`;
 const c=v=>v===''||v==null?'–':Math.round(v*100)+'¢', am=v=>v===''||v==null?'–':(v>0?'+':'')+Math.round(v), ln=v=>v===''||v==null?'–':(v>0?'+':'')+v, K=n.kalshi, F=n.fanduel;
 return `<div class="status">Fade pre-game $25,000+ Kalshi NBA spread orders that put Kalshi 2+ pts above FanDuel's no-vig at the same line. Paper only. Tracker ${n.running?'<span class="pos">running</span>':'<span class="neg">not running</span>'} · ${n.games_checked} games checked · ${n.bets} bets · ${n.open} open. Backtest Oct 20 to Dec 9: 15-11, +12% at +1c (26 bets, found after looking, well within luck, so this log is the real test).</div>
 <table style="margin:8px 0 14px"><tr><th>Fade at</th><th class="n">Settled</th><th class="n">Record</th><th class="n">Units</th><th class="n">ROI</th></tr>
 <tr><td>Kalshi (next opposite trade 30 s+ later, +1¢ + fee)</td><td class="n">${K.n}</td><td class="n">${K.n?K.w+'-'+(K.n-K.w)+' vs '+K.implied+'% implied':'–'}</td><td class="n">${K.n?sgn(K.units,2):'–'}</td><td class="n">${K.roi!=null?sgn(K.roi)+'%':'–'}</td></tr>
 <tr><td>FanDuel (other side, first snapshot 60 s+ later)</td><td class="n">${F.n}</td><td class="n">${F.n?F.w+'-'+(F.n-F.w-F.p)+(F.p?'-'+F.p:''):'–'}</td><td class="n">${F.n?sgn(F.units,2):'–'}</td><td class="n">${F.roi!=null?sgn(F.roi)+'%':'–'}</td></tr></table>
 ${n.rows.length?`<table style="margin-bottom:18px"><tr><th>Order</th><th>Game</th><th>Big order backed</th><th class="n">Size</th><th class="n">Kalshi</th><th class="n">FD no-vig</th><th>Fade</th><th class="n">Kalshi fade</th><th class="n">FD fade</th><th>Final</th><th class="n">P/L Kalshi</th><th class="n">P/L FD</th></tr>${n.rows.map(r=>`<tr><td>${new Date(r.order_time).toLocaleString([],{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'})} <span class="tag">(${r.min_to_tip}m)</span></td><td>${r.game.slice(19,22)} @ ${r.game.slice(22,25)}</td><td>${r.backed} ${ln(r.order_side==='yes'?-r.strike:+r.strike)}</td><td class="n">$${(+r.usd).toLocaleString()}</td><td class="n">${c(r.k_after)}</td><td class="n">${c(r.fd_novig)}</td><td>${r.faded} ${ln(r.order_side==='yes'?+r.strike:-r.strike)}</td><td class="n">${c(r.fade_price)}</td><td class="n">${r.fd_fade_line!==''?ln(+r.fd_fade_line)+' '+am(+r.fd_fade_price):'–'}</td><td>${r.final||'open'}</td><td class="n">${r.pl_kalshi!==''?sgn(+r.pl_kalshi,2):'–'}</td><td class="n">${r.pl_fd!==''?sgn(+r.pl_fd,2):'–'}</td></tr>`).join('')}</table>`:'<div class="empty" style="margin-bottom:18px">No NBA fade bets yet. Games are checked 45+ minutes after tip.</div>'}`;
}
let P3V=localStorage.p3v||'blend25';
function p3v(k){P3V=k;localStorage.p3v=k;NBA_LAST?nbaDraw():nba()}
function props3(p){
 if(!p)return '';if(p.error)return `<div class="err">NBA 3s paper test: ${p.error}</div>`;
 const st=p.status||{}, pc=v=>v==null?'–':sgn(v*100)+'%', pr=v=>v==null?'–':Math.round(v*100)+'%', dec=v=>v==null?'–':(v>=2?'+'+Math.round((v-1)*100):'-'+Math.round(100/(v-1)));
 const fails=Object.entries(st.steps||{}).filter(([k,x])=>!x.ok).map(([k,x])=>k+': '+x.error).join(' · ');
 const V=p.variants||[], cur=V.find(v=>v.key===P3V)||V[0]||{rows:[]};
 const srow=v=>{const s=v.summary||{};return `<tr><td>${v.label}<div class="tag">${v.rule}</div></td><td class="n">${s.bets||0}</td><td class="n">${s.bets?Math.round(s.win_rate*s.bets)+'-'+(s.bets-Math.round(s.win_rate*s.bets)):'–'}</td><td class="n">${s.flat_units!=null?sgn(s.flat_units,2):'–'}</td><td class="n">${pc(s.roi_best)}</td><td class="n">${pc(s.roi_med)}</td><td class="n">${s.kelly_bet_units!=null?sgn(s.kelly_bet_units,2):'–'}</td><td class="n">${pc(s.avg_clv)}</td><td class="n">${pr(s.beat_close)}</td><td class="n">${s.z!=null?s.z.toFixed(2):'–'}</td></tr>`};
 const seg=`<div class="seg" style="margin:6px 0">${V.map(v=>`<button class="${v.key===cur.key?'on':''}" onclick="p3v('${v.key}')">${v.label}</button>`).join('')}</div>`;
 return `<h3 style="font-size:15px;margin:4px 0 8px">3-pointers main lines: two model + market versions (paper test)</h3><div class="status">Paper only, 1u flat, quarter Kelly shown for comparison. Both frozen Dec 12, same games and prices, scored each morning at 9:30 ET. ${p.running?'<span class="pos">Running now</span>':(st.finished?'Last run '+new Date(st.finished).toLocaleString():'Not run yet')}${fails?` · <span class="neg">${fails}</span>`:''} · ${p.credits_used.toLocaleString()} of ${p.credits_cap.toLocaleString()} credits used. Verdict at season end: ROI &gt; 0 at best and median price, CLV &gt; 0 with 52%+ beating the close, z ≥ 2.54 (blend) / 2.67 (calibration).</div>
 <table style="margin:8px 0 14px"><tr><th>Version</th><th class="n">Bets</th><th class="n">Record</th><th class="n">Units (1u)</th><th class="n">ROI best</th><th class="n">ROI median book</th><th class="n">Kelly units</th><th class="n">Avg CLV</th><th class="n">Beat close</th><th class="n">z</th></tr>${V.map(srow).join('')}</table>
 ${seg}${cur.rows.length?`<table style="margin-bottom:18px"><tr><th>Date</th><th>Player</th><th>Game</th><th>Bet</th><th>Book</th><th class="n">Price</th><th class="n">Model+mkt</th><th class="n">Market</th><th class="n">3PM</th><th>Result</th><th class="n">P/L</th><th class="n">CLV</th></tr>${cur.rows.map(r=>`<tr><td>${r.date}</td><td>${r.name||''}</td><td class="tag">${r.team||''} v ${r.opp||''}</td><td>${r.side} ${r.point}</td><td>${r.best_book}</td><td class="n">${dec(r.best_dec)}</td><td class="n">${pr(r.p_model)}</td><td class="n">${pr(r.p_fair)}</td><td class="n">${r.y!=null?r.y:'–'}</td><td>${r.win===1?'won':r.win===0?'lost':'open'}</td><td class="n">${r.pnl_best!=null?sgn(r.pnl_best,2):'–'}</td><td class="n">${pc(r.clv)}</td></tr>`).join('')}</table>`:'<div class="empty" style="margin-bottom:18px">No bets for this version yet. The first run scores games from Dec 11.</div>'}`;
}
function nbaLive(n){
 if(!n)return '';if(n.error)return `<div class="err">NBA live favourites: ${n.error}</div>`;
 const c=v=>v===''||v==null?'–':Math.round(v*100)+'¢', am=v=>v===''||v==null?'–':(v>0?'+':'')+Math.round(v), pc=v=>v===''||v==null?'–':sgn(v*100)+'%', bk={fanduel:'FanDuel',draftkings:'DraftKings',fanatics:'Fanatics'};
 return `<h3 style="font-size:15px;margin:4px 0 8px">Live favourites vs Kalshi (FanDuel / DraftKings / Fanatics)</h3><div class="status">Paper only. Live NBA favourite where the best of FanDuel, DraftKings and Fanatics (quote 60 s old or newer) beats Kalshi's fair price by 10%+; first time per game and team, 1 unit. Tracker ${n.running?'<span class="pos">running</span>':'<span class="neg">'+(n.stopped||'not running')+'</span>'} · ${n.polls} polls · ${n.credits!=null?Math.round(n.credits).toLocaleString()+' Odds API credits left':''}. Checkpoint ${n.checkpoint}: pass needs 40+ settled, ROI &gt; 0, edge 5 min later still +5%, 60%+ still offered at the next poll.</div>
 <table style="margin:8px 0 14px"><tr><th class="n">Bets</th><th class="n">Settled</th><th class="n">Record</th><th class="n">Units</th><th class="n">ROI</th><th class="n">Avg edge</th><th class="n">Edge 5 min later</th><th class="n">Still offered</th><th>By book</th></tr>
 <tr><td class="n">${n.bets}</td><td class="n">${n.settled}</td><td class="n">${n.settled?n.w+'-'+(n.settled-n.w):'–'}</td><td class="n">${n.settled?sgn(n.units,2):'–'}</td><td class="n">${n.roi!=null?sgn(n.roi)+'%':'–'}</td><td class="n">${n.avg_edge!=null?sgn(n.avg_edge)+'%':'–'}</td><td class="n">${n.avg_edge_5m!=null?sgn(n.avg_edge_5m)+'%':'–'}</td><td class="n">${n.still_offered_pct!=null?n.still_offered_pct+'%':'–'}</td><td>FD ${n.by_book.fanduel} · DK ${n.by_book.draftkings} · Fanatics ${n.by_book.fanatics}</td></tr></table>
 ${n.rows.length?`<table style="margin-bottom:18px"><tr><th>Logged</th><th>Game</th><th>Bet</th><th>Book</th><th class="n">Price</th><th class="n">Kalshi</th><th class="n">Edge</th><th class="n">Next poll</th><th class="n">Edge 5m</th><th>Result</th><th class="n">P/L</th></tr>${n.rows.map(r=>`<tr><td>${new Date(r.logged_at).toLocaleString([],{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'})} <span class="tag">(${r.min_in}m in)</span></td><td>${r.event.slice(17,20)} @ ${r.event.slice(20,23)}</td><td>${r.team}</td><td>${bk[r.book]||r.book}</td><td class="n">${am(r.american)}</td><td class="n">${c(r.kalshi_fair)}</td><td class="n">${pc(r.edge)}</td><td class="n">${r.next_american!==''?am(r.next_american)+(r.still_offered==='1'?' ✓':' ✗'):'–'}</td><td class="n">${pc(r.edge_5m)}</td><td>${r.result||'open'}</td><td class="n">${r.pl!==''?sgn(+r.pl,2):'–'}</td></tr>`).join('')}</table>`:'<div class="empty" style="margin-bottom:18px">No live favourite bets yet.</div>'}`;
}
setInterval(()=>{if(!document.getElementById('p8').hidden)nba()},60000);
nba();
const SLM={h2h:"Moneyline",spreads:"Spread",totals:"Total",player_threes:"3s made",player_assists:"Assists",player_points:"Points",player_rebounds:"Rebounds"};
const slPick=r=>{const pt=r.point===''||r.point==null?null:+r.point;if(r.player)return `${r.player} ${r.pick} ${pt}`;if(r.market==='spreads')return `${r.pick} ${pt>0?'+':''}${pt}`;if(r.market==='totals')return `${r.pick} ${pt}`;return r.pick};
const slA=r=>r.link?`<a href="${r.link}" target="_blank" rel="noopener" style="color:inherit">${slPick(r)} ↗</a>`:slPick(r);
const slT=s=>s?new Date(s).toLocaleString([],{weekday:'short',hour:'numeric',minute:'2-digit'}):'–';
const slAgree=(c,N)=>{const k=Object.keys(c||{});return k.length?k.map(b=>`${N[b]||b} ${c[b]>0?'<span class="pos">✓</span>':'<span class="neg">✗</span>'} <span class="tag">${c[b]>0?'+':''}${c[b]}%</span>`).join(' · '):'<span class="tag">–</span>'};
let SLSUB='live';
const SLV={waiting:['Waiting for graded flags',''],not_yet:['Not yet: the band still includes 0',''],positive_early:['Lower bound above 0, but too few flags to trust yet','warn'],positive:['Real edge: lower bound above 0','pos'],negative:['Losing: upper bound below 0','neg']};
function slSignal(g){
 if(!g)return '';
 const f=(x,d=2)=>x==null?'–':(x>0?'+':'')+x.toFixed(d)+'%';
 const row=(label,x,vd,unit,note)=>{const [t,c]=SLV[vd]||['',''], n=x?x.n:0, pct=Math.min(100,100*n/g.target);
  return `<tr><td><b>${label}</b><div class="tag">${note}</div></td><td class="n">${n}${unit?'':' / '+g.target}<div style="height:6px;border-radius:3px;background:var(--line);margin-top:4px;width:110px"><div style="height:6px;border-radius:3px;width:${pct}%;background:${n>=g.target?'var(--pos)':'var(--acc)'}"></div></div></td><td class="n"><b>${x?f(x.mean):'–'}</b></td><td class="n">${x?f(x.lo)+' to '+f(x.hi):'–'}</td><td><span class="${c}" style="font-weight:600">${x&&x.lo>0?'✓ ':x&&x.hi<0?'✗ ':'… '}${t}</span></td></tr>`};
 return `<h3 class="sec">Is it a real edge yet?</h3><table style="margin-bottom:6px"><tr><th>Measure</th><th class="n">Flags</th><th class="n">Mean</th><th class="n">95% band</th><th>Verdict</th></tr>
 ${row('CLV vs sharp close',g.clv,g.clv_verdict,0,'The main test. Needs about '+g.target+' flags with a close.')}
 ${row('P/L per flag (ROI)',g.pl,g.pl_verdict,1,'Much noisier than CLV: expect 1,000+ graded flags before this band clears 0.')}</table>
 <div class="tag">The band is the mean plus or minus 1.96 standard errors. The scanner is a reliable signal once the CLV band's lower bound is above 0 with ${g.target}+ flags.</div>`;
}
function slsub(x){SLSUB=x;stale()}
async function stale(){
 const el=document.getElementById('p9');let v;
 try{v=await (await fetch('/api/stale')).json()}catch(e){el.innerHTML='<div class="empty">Could not load the stale-line scanner.</div>';return}
 if(v.error&&!v.status){el.innerHTML=`<div class="err">${v.error}</div>`;return}
 const N=v.names||{},st=v.status||{},s=v.summary||{},b=v.board||[];
 const pc=x=>x==null?'–':(x>0?'+':'')+x.toFixed(1)+'%';
 const grp=(first,rows,f)=>rows.length?`<table style="margin-bottom:12px"><tr><th>${first}</th><th class="n">Flags</th><th class="n">Avg EV at flag</th><th class="n">Avg CLV</th><th class="n">Beat close</th><th>Record</th><th class="n">Units</th><th class="n">ROI</th><th class="n">Median life (min)</th></tr>${rows.map(r=>`<tr><td>${f(r)}</td><td class="n">${r.n}</td><td class="n">${pc(r.avg_ev)}</td><td class="n">${r.avg_clv!=null?sgn(r.avg_clv,2)+'%':'–'}</td><td class="n">${r.beat_close!=null?r.beat_close+'%':'–'}</td><td>${r.graded?r.record:'–'}</td><td class="n">${r.graded?sgn(r.units,2):'–'}</td><td class="n">${r.roi!=null?sgn(r.roi)+'%':'–'}</td><td class="n">${r.median_life??'–'}</td></tr>`).join('')}</table>`:'';
 const seg=`<div class="seg"><button class="${SLSUB==='live'?'on':''}" onclick="slsub('live')">Live and results</button><button class="${SLSUB==='log'?'on':''}" onclick="slsub('log')">Logged stale lines (${v.logged||0})</button><button class="${SLSUB==='kalshi'?'on':''}" onclick="slsub('kalshi')">Kalshi paper bot</button></div>`;
 if(SLSUB==='kalshi'){kbot(el,seg);return}
 const logT=(v.recent||[]).length?`<div style="overflow-x:auto;border-radius:14px"><table><tr><th>Flagged</th><th>Start</th><th>Game</th><th>Market</th><th>Pick</th><th>Book</th><th class="n">Price</th><th class="n">Playable to</th><th class="n">Fair at flag</th><th class="n">EV at flag</th><th class="n">Best EV</th><th class="n">Polls seen</th><th>Second source</th><th class="n">Close fair</th><th class="n">CLV</th><th>Result</th><th class="n">Units</th></tr>${v.recent.map(r=>`<tr><td class="tag">${slT(r.first_seen)}</td><td>${slT(r.commence)}</td><td><span class="tag">${r.sport}</span> ${r.game}</td><td>${SLM[r.market]||r.market}</td><td>${slA(r)}</td><td>${N[r.book]||r.book}</td><td class="n">${odds(+r.price)}</td><td class="n">${odds(r.playable_to)}</td><td class="n">${r.fair?(100*r.fair).toFixed(1)+'%':'–'}</td><td class="n">${sgn(+r.ev)}</td><td class="n">${sgn(+r.best_ev)}</td><td class="n">${r.polls}</td><td>${slAgree(r.confirm,N)}</td><td class="n">${r.close_fair?(100*r.close_fair).toFixed(1)+'%':'–'}</td><td class="n">${r.clv!==''&&r.clv!=null?sgn(+r.clv,2)+'%':'–'}</td><td>${r.result?r.result+(r.actual!==''&&r.actual!=null?' <span class="tag">('+(+r.actual)+')</span>':''):'<span class="tag">open</span>'}</td><td class="n">${r.profit!==''&&r.profit!=null?sgn(+r.profit,2):'–'}</td></tr>`).join('')}</table></div>`:'<div class="empty">Nothing flagged yet.</div>';
 const L=v.logged_summary||{};
 const logTiles=`<div class="tiles">${tile(L.graded?L.record:'–','record (graded '+(L.graded||0)+' of '+(v.logged||0)+')')}${tile(L.graded?(L.units>0?'+':'')+L.units.toFixed(2)+'u':'–','P/L (1u a play)')}${tile(L.roi!=null?(L.roi>0?'+':'')+L.roi+'%':'–','ROI')}${tile(L.avg_clv!=null?(L.avg_clv>0?'+':'')+L.avg_clv.toFixed(2)+'%':'–','avg CLV ('+(L.with_close||0)+' with a close)')}${tile(L.beat_close!=null?L.beat_close+'%':'–','beat the close')}</div>`;
 if(SLSUB==='log'){el.innerHTML=seg+logTiles+`<div class="status" style="margin-bottom:10px">Every stale line the scanner has logged, once per play (the first time it hit; later hits at other books or numbers are not logged), newest first. Price = the price when first flagged; CLV against the sharp close; units at 1u a flag.</div>`+logT;return}
 el.innerHTML=seg+`<div class="status">Pinnacle (game lines: NBA, NFL, NHL, NCAAB) and FanDuel (NBA 3s, assists, points, rebounds) with the vig taken out, against FanDuel, DraftKings and Fanatics at the same line. Flags a price at least ${v.min_ev.game}% (game lines) or ${v.min_ev.prop}% (props) better than fair. Playable to = the worst price that still clears that bar. Paper only.
 Scanner ${v.running?'<span class="pos">running</span>':'<span class="neg">not running</span>'} · last poll ${slT(st.last_poll)} (every 5 min; props from 8 h before tip)${st.credits_used_poll!=null?` · ${st.credits_used_poll} credits that poll`:''}${st.credits_left!=null?` · ${st.credits_left.toLocaleString()} credits left`:''}${st.error?` · <span class="err">failed: ${st.error}</span>`:''}</div>
 ${slSignal(v.signal)}
 <h3 class="sec">Live now (${b.length})</h3>
 ${b.length?`<table><tr><th>Start</th><th>Game</th><th>Market</th><th>Pick</th><th>Book</th><th class="n">Price</th><th class="n" title="Worst price that still clears the flag bar">Playable to</th><th class="n">Fair</th><th class="n">EV %</th><th>Second sharp source</th><th class="n">Book / sharp updated</th><th>Flagged since</th></tr>${b.map(r=>`<tr><td>${slT(r.commence)}</td><td><span class="tag">${r.sport}</span> ${r.game}</td><td>${SLM[r.market]||r.market}</td><td><b>${slA(r)}</b></td><td>${N[r.book]||r.book}${r.repeat?' <span class="tag">already logged</span>':''}</td><td class="n"><b>${odds(r.price)}</b></td><td class="n">${odds(r.playable_to)}</td><td class="n">${odds(r.fair_odds)} <span class="tag">${r.fair}%</span></td><td class="n">${sgn(r.ev)}</td><td>${slAgree(r.confirm,N)}</td><td class="n tag">${r.book_age} / ${r.sharp_age} min ago</td><td class="tag">${slT(r.first_seen)}</td></tr>`).join('')}</table>`:'<div class="empty">No stale lines right now.</div>'}
 <h3 class="sec">CLV and P/L</h3>
 <div class="tiles">${tile(s.n||0,'flags on started games')}${tile(pc(s.avg_ev),'avg EV when flagged')}${tile(s.avg_clv!=null?(s.avg_clv>0?'+':'')+s.avg_clv.toFixed(2)+'%':'–','avg CLV vs sharp close')}${tile(s.beat_close!=null?s.beat_close+'%':'–','beat the close')}${tile(s.graded?s.record:'–','record (graded '+(s.graded||0)+')')}${tile(s.graded?(s.units>0?'+':'')+s.units.toFixed(2):'–','units (1u a flag)')}${tile(s.roi!=null?(s.roi>0?'+':'')+s.roi+'%':'–','ROI')}${tile(s.median_life??'–','median minutes a flag lasted')}${tile(v.open||0,'flags on games not started')}</div>
 ${grp('Second sharp source',v.by_agree||[],r=>r.group)}${grp('Market',v.by_market||[],r=>r.sport+' '+r.market)}${grp('Book',v.by_book||[],r=>r.book)}
 <div class="tag" style="margin-bottom:8px">CLV = the sharp book's last fair price before the start, times the price first flagged, minus 1. Positive means the flag was a real edge, whatever the result. P/L = 1 unit a flag at the price first flagged, graded on the final score (game lines) or ESPN box score (props; a player who sits is void).</div>
 <div class="tag">The full list is under Logged stale lines.</div>`;
}
const kusd=x=>x===''||x==null?'–':`<span class="${+x>0?'pos':+x<0?'neg':''}">${+x<0?'-':+x>0?'+':''}$${Math.abs(+x).toFixed(2)}</span>`;
const kc=x=>x===''||x==null?'–':Math.round(100*x)+'¢';
const kSide=r=>`${slPick(r)}${r.market==='h2h'?' ML':''} <span class="tag">${r.side.toUpperCase()} on "${r.kalshi_title}"</span>`;
async function kkill(on){try{await fetch('/api/stale_kalshi/kill',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({on})})}catch(e){}stale()}
async function kbot(el,seg){
 let v;try{v=await (await fetch('/api/stale_kalshi')).json()}catch(e){el.innerHTML=seg+'<div class="empty">Could not load the Kalshi paper bot.</div>';return}
 if(v.error){el.innerHTML=seg+`<div class="err">${v.error}</div>`;return}
 const k=v.risk||{},s=v.summary||{},R=v.rules||{},st=v.state||{},o=v.orders||[];
 const stat=r=>r.status==='blocked'?`<span class="tag">blocked: ${r.note}</span>`:r.status==='cancelled'?`cancelled <span class="tag">(${r.note})</span>`:r.status;
 el.innerHTML=seg+`<div class="status"><b>Paper only: no real orders are placed and the bot holds no Kalshi credentials.</b> When a Kalshi game or NBA prop contract is ${R.min_ev}%+ better than the scanner's fair price after Kalshi's fee, it records a limit order at the playable-to price (taking what the book offers up to there, the rest resting), sized at quarter Kelly of a $${(+k.start).toLocaleString()} paper bankroll, and cancels the rest at the start. Graded on Kalshi's settlement.
 Bot last ran ${slT(st.last_run)} · matched ${st.matched_events??'–'} scanner games to Kalshi${st.error?` · <span class="err">${st.error}</span>`:''}</div>
 <div class="tiles">${tile('$'+(+k.bankroll).toFixed(2),'paper bankroll (start $'+(+k.start).toLocaleString()+')')}${tile(kusd(s.pl),'P/L, '+s.record+' ('+s.graded+' graded)')}${tile(s.roi!=null?sgn(s.roi)+'%':'–','ROI on cost')}${tile(s.avg_clv!=null?sgn(s.avg_clv,2)+'%':'–','avg CLV ('+s.with_close+' filled, started)')}${tile(s.orders+(s.blocked?' <span class="tag">+'+s.blocked+' blocked</span>':''),'orders')}${tile(s.fill_rate!=null?s.fill_rate+'%':'–','orders that filled (taker '+s.taker_contracts+' / resting '+s.maker_contracts+' contracts)')}${tile(kusd(k.pl_24h),'settled P/L, last 24 h (stop at -$'+k.daily_limit+')')}${tile('$'+(+k.open_exposure).toFixed(2),'open exposure (cap $'+k.game_cap+' a game)')}</div>
 <div style="margin:0 0 14px">${k.killed?`<span class="neg"><b>Kill switch ON</b>: no new orders, resting orders cancelled.</span> <button onclick="kkill(false)">Turn kill switch off</button>`:`<span class="pos">Kill switch off.</span> <button onclick="kkill(true)">Kill switch: stop all orders</button>`}${k.daily_stop?' <span class="neg">Daily loss limit hit: no new orders.</span>':''}</div>
 ${o.length?`<div style="overflow-x:auto;border-radius:14px"><table><tr><th>Placed</th><th>Start</th><th>Game</th><th>Pick (Kalshi side)</th><th class="n">Fair</th><th class="n">Ask</th><th class="n">EV at ask</th><th class="n">Limit</th><th class="n">Qty</th><th class="n">Filled</th><th class="n">Avg cost</th><th class="n">Cost</th><th>Status</th><th class="n">CLV</th><th>Result</th><th class="n">P/L</th></tr>${o.map(r=>`<tr><td class="tag">${slT(r.placed_at)}</td><td>${slT(r.commence)}</td><td><span class="tag">${r.sport}</span> ${r.game}</td><td>${kSide(r)}</td><td class="n">${(100*r.fair).toFixed(1)}%</td><td class="n">${kc(r.ask)}</td><td class="n">${sgn(+r.ask_ev)}%</td><td class="n">${kc(r.limit)}</td><td class="n">${r.qty}</td><td class="n">${r.filled}${+r.maker_qty?' <span class="tag">('+r.maker_qty+' resting)</span>':''}</td><td class="n">${kc(r.avg_cost)}</td><td class="n">${r.cost!==''?'$'+(+r.cost).toFixed(2):'–'}</td><td>${stat(r)}</td><td class="n">${r.clv!==''&&r.clv!=null?sgn(+r.clv,2)+'%':'–'}</td><td>${r.result||'<span class="tag">open</span>'}</td><td class="n">${kusd(r.profit)}</td></tr>`).join('')}</table></div>`:'<div class="empty">No paper orders yet.</div>'}
 <h3 class="sec">Order log</h3>
 ${(v.actions||[]).length?`<table><tr><th>Time</th><th>Action</th><th>Order</th><th>Details</th></tr>${v.actions.slice(0,150).map(a=>`<tr><td class="tag">${slT(a.t)}</td><td>${a.action}</td><td class="tag">${a.id}</td><td class="tag">${Object.entries(a).filter(([x])=>!['t','id','action'].includes(x)).map(([x,y])=>x+' '+y).join(' · ')}</td></tr>`).join('')}</table>`:'<div class="empty">Nothing yet.</div>'}
 <div class="tag" style="margin-top:8px">Fee: taker ${R.taker_fee} × P × (1−P), resting ${R.maker_fee} × P × (1−P), rounded up to the cent. Resting fills come from Kalshi trades that sold at or through the limit (queue position ignored, so a little optimistic). A resting order's limit drops when the fair price falls and is cancelled when nothing clears ${R.min_ev}%. Per-game cap ${R.game_cap_pct}% of bankroll; no new orders while settled P/L over 24 h is below −${R.daily_loss_pct}% of the starting bankroll.</div>`;
}
setInterval(()=>{if(!document.getElementById('p9').hidden)stale()},60000);
</script></body></html>"""

NBA_PROPS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "nba-props")
STALE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "stale-lines")

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/api/tennis_results"):
            import tennis
            try:
                body = json.dumps(tennis.results()).encode()
            except Exception as e:
                body = json.dumps({"available": True, "error": f"{type(e).__name__}: {e}", "live": {}, "graded": []}).encode()
            ctype = "application/json"
        elif self.path.startswith("/api/nba"):
            try:
                import tennis
                if tennis.DIR not in sys.path:
                    sys.path.insert(0, tennis.DIR)
                import nba_live_fav
                v = nba_live_fav.view()
            except Exception as e:
                v = {"error": f"{type(e).__name__}: {e}", "rows": []}
            try:  # NBA 3s main-line paper test (experiment row 9)
                if NBA_PROPS not in sys.path:
                    sys.path.insert(0, NBA_PROPS)
                import paper_view
                v["props3"] = paper_view.view()
            except Exception as e:
                v["props3"] = {"error": f"{type(e).__name__}: {e}", "rows": []}
            body, ctype = json.dumps(v).encode(), "application/json"
        elif self.path.startswith("/api/stale_kalshi"):
            try:  # Kalshi stale-line paper bot (paper only)
                if STALE not in sys.path:
                    sys.path.insert(0, STALE)
                import kalshi_bot
                v = kalshi_bot.view()
            except Exception as e:
                v = {"error": f"{type(e).__name__}: {e}"}
            body, ctype = json.dumps(v).encode(), "application/json"
        elif self.path.startswith("/api/stale"):
            try:
                if STALE not in sys.path:
                    sys.path.insert(0, STALE)
                import stale_lines
                v = stale_lines.view()
            except Exception as e:
                v = {"error": f"{type(e).__name__}: {e}"}
            body, ctype = json.dumps(v).encode(), "application/json"
        elif self.path.startswith("/api/kalshi"):
            try:
                import tennis
                if tennis.DIR not in sys.path:
                    sys.path.insert(0, tennis.DIR)
                import kalshi_tracker
                v = kalshi_tracker.view()
                try:
                    import nba_spread_fade
                    v["nba"] = nba_spread_fade.view()
                except Exception as e:
                    v["nba"] = {"error": f"{type(e).__name__}: {e}", "rows": []}
                body = json.dumps(v).encode()
            except Exception as e:
                body = json.dumps({"error": f"{type(e).__name__}: {e}", "summary": [], "recent": []}).encode()
            ctype = "application/json"
        elif self.path.startswith("/api/tennis"):
            import tennis
            body, ctype = json.dumps(tennis.data()).encode(), "application/json"
        elif self.path.startswith("/api"):
            body, ctype = json.dumps(data()).encode(), "application/json"
        else:
            # phones get the app-style page (mobile.html); /desktop forces the desktop page, /m the mobile one
            ua = (self.headers.get("User-Agent") or "").lower()
            p = self.path.split("?")[0]
            mobile = p == "/m" or (p != "/desktop" and any(k in ua for k in ("iphone", "android", "mobile")))
            if mobile:
                with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "mobile.html"), encoding="utf-8") as f:
                    body = f.read().encode()
            else:
                body = PAGE.encode()
            ctype = "text/html; charset=utf-8"
        self.send_response(200); self.send_header("Content-Type", ctype); self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        # endpoints that write: hand-entered UTR ratings for a tennis match; the Kalshi paper bot's kill switch
        if self.path.startswith("/api/stale_kalshi/kill"):
            try:
                if STALE not in sys.path:
                    sys.path.insert(0, STALE)
                import kalshi_bot
                n = int(self.headers.get("Content-Length") or 0)
                b = json.loads(self.rfile.read(min(n, 1000)) or b"{}")
                code, body = 200, json.dumps({"ok": True, "killed": kalshi_bot.set_kill(bool(b.get("on")))}).encode()
            except Exception as e:
                code, body = 400, json.dumps({"ok": False, "error": str(e)}).encode()
        elif self.path.startswith("/api/utr"):
            import tennis
            try:
                n = int(self.headers.get("Content-Length") or 0)
                b = json.loads(self.rfile.read(min(n, 10000)) or b"{}")
                tennis.save_utr(b.get("source"), b.get("match_id"), b.get("fav_utr"), b.get("dog_utr"))
                code, body = 200, b'{"ok":true}'
            except Exception as e:
                code, body = 400, json.dumps({"ok": False, "error": str(e)}).encode()
        else:
            code, body = 404, b"{}"
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a):
        pass

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--every", type=float, default=15, help="minutes between scans")
    ap.add_argument("--hours", type=float, default=72, help="scan games starting within this many hours")
    ap.add_argument("--port", type=int, default=8050)
    ap.add_argument("--view-only", action="store_true")
    a = ap.parse_args()
    if not a.view_only:
        threading.Thread(target=worker, args=(a.every, a.hours), daemon=True).start()
        threading.Thread(target=grader, daemon=True).start()
        import tennis; tennis.start()
        try:  # NBA spread-fade paper log (Thomas, 2026-12-10): FanDuel snapshots every 5 min + Kalshi sweep
            if tennis.DIR not in sys.path:
                sys.path.insert(0, tennis.DIR)
            import nba_spread_fade; nba_spread_fade.start()
        except Exception as e:
            print(f"nba_spread_fade not started: {e}")
        try:  # NBA live favourites vs Kalshi paper log (Thomas, 2026-12-11): Odds API every 60 s during games
            import nba_live_fav; nba_live_fav.start()
        except Exception as e:
            print(f"nba_live_fav not started: {e}")
        try:  # NBA 3s main-line paper test (Thomas, 2026-12-12): nightly run at 09:30 ET in its own process
            if NBA_PROPS not in sys.path:
                sys.path.insert(0, NBA_PROPS)
            import paper_view; paper_view.start()
        except Exception as e:
            print(f"nba 3s paper test not started: {e}")
        try:  # stale-line scanner (Thomas, 2026-12-13): Pinnacle / FanDuel devigged vs US books every 5 min
            if STALE not in sys.path:
                sys.path.insert(0, STALE)
            import stale_lines; stale_lines.start()
        except Exception as e:
            print(f"stale_lines not started: {e}")
    url = f"http://localhost:{a.port}"
    print(f"Dashboard at {url}  (Ctrl+C to stop)")
    ThreadingHTTPServer(("127.0.0.1", a.port), H).serve_forever()
