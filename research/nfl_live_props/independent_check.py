"""Independent check of the LOCKED live NFL props rule. Written only from BRIEF.md (nothing from eng/ was opened).
Run:  /home/user/work/nfl/venv/bin/python -I /home/user/work/nfl/ind/run.py            (re-run any time, uses every game that has both files)
      add  --variants   to also print how the result moves with the other reading of each ambiguous point."""
import sys; sys.dont_write_bytecode = True
import json, gzip, os, re, hashlib, unicodedata, collections
from bisect import bisect_right
from datetime import datetime
from zoneinfo import ZoneInfo
import numpy as np, pandas as pd
sys.path.insert(0, "/home/user/work/nfl/kal")
from common import CODE, norm            # team codes; norm is only used to compare with my own matching
W = "/home/user/work/nfl/"; OUT = W + "ind/"
SEED = 20261225; EPS = 1e-9
BOOKS = {"fanduel": 0, "draftkings": 1, "fanatics": 2}     # value = tie order
SERIES = {"player_reception_yds": "KXNFLRECYDS", "player_receptions": "KXNFLREC", "player_rush_yds": "KXNFLRSHYDS", "player_pass_yds": "KXNFLPASSYDS"}
ts = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()

# ---------- names: my own matching ----------
SUFFIX = {"jr", "sr", "ii", "iii", "iv", "v"}
SAME = {}
ALIAS = {"zonovanknight": "bamknight"}                      # real nicknames, checked by eye; feed name -> Kalshi name
NICK = [{"matt", "matthew"}, {"josh", "joshua"}, {"mike", "michael"}, {"chris", "christopher"}, {"cam", "cameron", "camryn"}, {"gabe", "gabriel"}, {"zach", "zachary", "zack"},
        {"nick", "nicholas"}, {"ken", "kenny", "kenneth"}, {"joe", "joseph"}, {"rob", "robert", "bobby", "bob"}, {"will", "william", "bill", "billy"}, {"dan", "daniel", "danny"},
        {"ben", "benjamin"}, {"sam", "samuel"}, {"tony", "anthony"}, {"alex", "alexander"}, {"jon", "jonathan", "jonathon"}, {"pat", "patrick"}, {"tom", "thomas", "tommy"},
        {"drew", "andrew", "andy"}, {"ty", "tyler"}, {"mo", "mohamed", "maurice"}, {"jake", "jacob"}, {"tim", "timothy"}, {"scott", "scotty"}, {"greg", "gregory"}, {"chig", "chigoziem"}]
def toks(s):
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).casefold()
    t = re.findall(r"[a-z]+", re.sub(r"[.'’‘`]", "", s))
    while len(t) > 2 and t[-1] in SUFFIX: t.pop()
    return t
def matcher(kalshi_names):
    """feed name -> Kalshi display name within ONE game, or None. exact key, then alias, then nickname of the same first name + same last name if only one fits"""
    key = {}
    for n in kalshi_names:
        k = "".join(toks(n))
        if k in key: raise SystemExit(f"two Kalshi players share a key: {n} / {key[k]}")
        key[k] = n
    cache = {}
    def f(n):
        if n in cache: return cache[n]
        t = toks(n); k = "".join(t); r = key.get(k) or key.get(ALIAS.get(k, ""))
        if r is None and len(t) > 1:
            c = [m for m in kalshi_names if toks(m)[1:] == t[1:] and any({toks(m)[0], t[0]} <= g for g in NICK)]
            r = c[0] if len(c) == 1 else None
        cache[n] = r; return r
    return f

def suffix(e):
    d = datetime.fromisoformat(e["commence_time"].replace("Z", "+00:00")).astimezone(ZoneInfo("America/New_York"))
    return d.strftime("%y%b%d").upper() + CODE[e["away_team"]] + CODE[e["home_team"]]

# ---------- every quote that passes all conditions except the edge ----------
def quotes(e, sfx, ladder, names, M, info):
    C = {}
    for l in gzip.open(W + f"kal/candles/{sfx}.jsonl.gz", "rt"):
        d = json.loads(l); c = sorted(d["c"], key=lambda x: x[0]); C[d["t"]] = ([x[0] for x in c], c)
        if any(v is not None and not 0 <= v <= 1 for x in c for v in x[1:3]): raise SystemExit(f"candles not in dollars: {sfx} {d['t']}")
        info["null_minutes"] += sum(x[1] is None or x[2] is None for x in c); info["src"][M[d["t"]]["src"]] += 1
    find = matcher(names); rows = []; sched = ts(e["commence_time"])
    for l in gzip.open(W + f"snaps/{e['id']}.jsonl.gz", "rt"):
        r = json.loads(l); S = ts(r["snap"]); mins = (S - ts(r["commence"])) / 60
        if mins < 10 and (S - sched) / 60 < 10: continue
        for b in r["books"]:
            if b["key"] not in BOOKS: continue
            for m in b["markets"]:
                alt = m["key"].endswith("_alternate"); stat = m["key"].replace("_alternate", ""); age = S - ts(m["last_update"])
                if stat not in SERIES or age > 60: continue
                for o in m["outcomes"]:
                    if o.get("point") is None or o["name"] not in ("Over", "Under"): continue
                    who = find(o["description"])
                    if who is None:
                        info["no_kalshi_player"][(sfx, o["description"])] += 1
                        same = [n for n in names if toks(n)[-1] == toks(o["description"])[-1]]
                        if same: info["same_last_name"][(sfx, o["description"], *sorted(same))] += 1
                        continue
                    if norm(who) != norm(o["description"]): info["norm_differs"][(sfx, o["description"], who)] += 1
                    t = ladder.get((SERIES[stat], who, float(o["point"])))
                    if t is None: continue
                    if t not in C or not C[t][0]:
                        info["no_candles"][(sfx, who)] += 1; info["no_candles_tickers"].add(t); info["no_candles_long"] += o["price"] > 12.5; continue
                    et, c = C[t]; i = bisect_right(et, S) - 1            # last one-minute candle that had ended by the snapshot
                    if i < 0: info["before_first_candle"] += 1; continue
                    _, bid, ask, _, _ = c[i]
                    if bid is None or ask is None or ask - bid > .04 + EPS: continue
                    mid = (bid + ask) / 2
                    if mid < .20 - EPS or mid > .80 + EPS: continue
                    fair = mid if o["name"] == "Over" else 1 - mid
                    rows.append((e["id"], sfx, r["snap"], S, mins, (S - sched) / 60, who, stat, o["name"], float(o["point"]), b["key"], "alternate" if alt else "main", float(o["price"]),
                                 bid, ask, fair, fair * o["price"] - 1, M[t]["result"], t, m["last_update"], age, et[i], S - et[i], S >= ts(M[t]["close_time"]), norm(who) != norm(o["description"])))
    return rows
COL = ["event_id", "suffix", "snap", "snap_ts", "mins", "mins_sched", "player", "stat", "side", "line", "book", "kind", "price", "bid", "ask", "fair", "edge", "result",
       "ticker", "last_update", "quote_age", "candle_ts", "candle_age", "closed", "norm_miss"]
KEY = ["event_id", "player", "stat", "side"]

def build():
    ev = json.load(open(W + "snaps/events.json")); M = json.load(open(W + "kal/markets_all.json"))
    lad = collections.defaultdict(dict); nm = collections.defaultdict(set)
    for t, m in M.items():
        s, g = m["event_ticker"].split("-"); who = m["yes_sub_title"].rsplit(":", 1)[0].strip(); who = SAME.setdefault((g, m["ticker"].split("-")[2]), who)   # one player code = one player, even if Kalshi writes the name two ways
        lad[g][(s, who, float(m["floor_strike"]))] = t; nm[g].add(who)
    info = dict(no_kalshi_player=collections.Counter(), norm_differs=collections.Counter(), same_last_name=collections.Counter(), no_candles=collections.Counter(), no_candles_tickers=set(), no_candles_long=0, null_minutes=0, src=collections.Counter(), before_first_candle=0)
    parts = []; games = []; nosuf = []
    for e in sorted(ev.values(), key=lambda e: (e["commence_time"], e["id"])):
        g = suffix(e)
        if g not in lad: nosuf.append(g); continue
        if not (os.path.exists(W + f"snaps/{e['id']}.jsonl.gz") and os.path.exists(W + f"kal/candles/{g}.jsonl.gz")): continue
        parts.append(pd.DataFrame(quotes(e, g, lad[g], nm[g], M, info), columns=COL)); games.append(g)
    Q = pd.concat(parts, ignore_index=True); Q["void"] = ~Q.result.isin(["yes", "no"])
    win = ((Q.result == "yes") & (Q.side == "Over")) | ((Q.result == "no") & (Q.side == "Under"))
    Q["pl"] = np.where(Q.void, np.nan, np.where(win, Q.price - 1, -1.0)); Q["bo"] = Q.book.map(BOOKS); Q["ko"] = (Q.kind == "alternate").astype(int); Q["er"] = Q.edge.round(9)
    return Q, games, info, nosuf

def base(Q): return Q[(Q.mins >= 10 - EPS) & ~Q.closed]
def bets(Q, th):
    d = Q[Q.edge >= th - EPS].sort_values(["event_id", "snap_ts", "er", "bo", "ko", "line"], ascending=[True, True, False, True, True, True], kind="stable")
    return d.drop_duplicates(KEY, keep="first")
def control(Q):
    # same quote shown as both main and alternate counts once; the pick depends only on the seed and the quote, so it stays the same when more games arrive
    d = Q.sort_values("ko", kind="stable").drop_duplicates(KEY + ["snap", "book", "line", "price"]).copy()
    d["h"] = [hashlib.sha256(f"{SEED}|{a}|{b}|{c}|{s}|{n}|{k}|{l}|{p}".encode()).hexdigest() for a, b, c, s, n, k, l, p in
              zip(d.event_id, d.player, d.stat, d.side, d.snap, d.book, d.line, d.price)]
    return d.sort_values("h").drop_duplicates(KEY, keep="first")
def boot(d, n=10000):
    a = d.groupby("event_id").pl.agg(["sum", "size"]).values
    if len(a) < 2: return np.nan, np.nan
    w = np.random.default_rng(SEED).multinomial(len(a), np.ones(len(a)) / len(a), size=n)      # how often each whole game is drawn
    s = w @ a; return tuple(np.percentile(100 * s[:, 0] / s[:, 1], [2.5, 97.5]))
def line(name, d):
    v = d[~d.void]; lo, hi = boot(v)
    return f"{name:<58} bets {len(v):>6}  games {v.event_id.nunique():>3}  won {100*(v.pl>0).mean():5.1f}%  avg edge {100*v.edge.mean():6.1f}%  ROI {100*v.pl.mean():+6.2f}%  95% {lo:+6.1f} to {hi:+6.1f}  units {v.pl.sum():+8.2f}  void {int(d.void.sum())}"

if __name__ == "__main__":
    Q, games, info, nosuf = build(); B = base(Q)
    print(f"games with snapshots and candles: {len(games)} of 225; qualifying quotes at any edge: {len(B)}; events without a Kalshi game: {nosuf}")
    out = {}
    for th in (.10, .05): out[th] = bets(B, th); print(line(f"LOCKED rule, edge {th:.0%}+", out[th]))
    print(line("Control, one random quote", control(B)))
    F = pd.concat([d.assign(threshold=th) for th, d in out.items()]).sort_values(["threshold", "snap_ts", "event_id", "player", "stat", "side"], ascending=[False] + [True] * 5)
    F["mins"] = F.mins.round(2); F["fair"] = F.fair.round(6); F["edge"] = F.edge.round(6); F["pl"] = F.pl.round(4)
    F[["threshold", "event_id", "suffix", "snap", "mins", "player", "stat", "side", "line", "book", "kind", "price", "bid", "ask", "fair", "edge", "result", "pl", "ticker", "last_update", "candle_ts"]].rename(
        columns={"snap": "snapshot_time", "mins": "min_since_kickoff", "kind": "main_alt", "price": "decimal_price", "bid": "kalshi_bid", "ask": "kalshi_ask"}).to_csv(OUT + "bets.csv", index=False)
    print("wrote", OUT + "bets.csv", len(F), "rows")
    print("players my matching joins and common.norm does not (book quotes):", dict(info["norm_differs"]))
    print("  of those, quotes with a usable Kalshi price:", int(B.norm_miss.sum()))
    print("matched line but no candles downloaded (quotes):", sum(info["no_candles"].values()), "tickers", len(info["no_candles_tickers"]), "at prices over 12.5:", info["no_candles_long"], info["no_candles"].most_common(8)); print("quotes before a line's first candle:", info["before_first_candle"], "| candle minutes with a missing bid or ask:", info["null_minutes"], "| lines by Kalshi source:", dict(info["src"]))
    c = collections.Counter()
    for (g, p), n in info["no_kalshi_player"].items(): c[p] += n
    print("players on no Kalshi list in that game:", len(c), c.most_common(25))
    print("unmatched feed names that share a last name with a listed player (check by eye):", dict(info["same_last_name"]))
    if "--variants" in sys.argv:
        sch = Q[(Q.mins_sched >= 10 - EPS) & ~Q.closed]
        V = {"kickoff = scheduled time, not the one in the snapshot": sch, "allow quotes after Kalshi's close time": Q[Q.mins >= 10 - EPS], "Kalshi candle at most 120 s old": B[B.candle_age <= 120],
             "book quote stamped after the snapshot not allowed": B[B.quote_age >= 0], "only players common.norm also matches": B[~B.norm_miss], "plain computer comparison, no rounding guard": B[(B.ask - B.bid <= .04) & (B.fair.where(B.side == "Over", (B.bid + B.ask) / 2).between(.2, .8))],
             "drop Kalshi mids of exactly 0.20 / 0.80 and spreads of exactly 4c": B[(B.ask - B.bid < .04 - EPS) & (B.fair > .2 + EPS) & (B.fair < .8 - EPS)]}
        for th in (.10, .05):
            print(f"-- {th:.0%}+ as run"); print(line("", out[th]))
            for n, q in V.items(): print(line(n, bets(q, th)))
            d = B[B.edge >= th - EPS]; print(line("ties to the last book instead of the first", d.sort_values(["snap_ts", "er", "bo", "ko", "line"], ascending=[True, False, False, True, False], kind="stable").drop_duplicates(KEY)))
            print(line("one bet per player and stat (not one per side)", out[th].sort_values(["snap_ts", "er"], ascending=[True, False]).drop_duplicates(["event_id", "player", "stat"])))
            print(line("a void frees the slot for a later line", bets(B[~B.void], th)))
        q = B.sort_values("ko", kind="stable"); q["h"] = [hashlib.sha256(f"{SEED}|{i}".encode()).hexdigest() for i in q.index]
        print(line("control without removing main/alternate duplicates", q.sort_values("h").drop_duplicates(KEY)))
