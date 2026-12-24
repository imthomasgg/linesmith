"""What every stale-line play and live prop play would have returned at each book, exchange and prediction market
(Thomas, 2026-12-24). Read-only: reads the logs, writes only to the scratch folder it is given, prints totals.

  python -B venues.py <repo root> <scratch folder> <first commence for stale lines, ISO> [stale credits] [live credits]

One unit a play, same side at the exact same line only.
Stale lines: the logged price at the book that was flagged; everywhere else the first Odds API 5-minute snapshot after
the flag (about 1 to 5 minutes later). Kalshi from its own 1-minute candles, at the end of the flag's minute.
Live props: every book in the log's own poll, the same second as the play, quotes 60 s old or newer; Kalshi's bid and ask
from the log; ProphetX, Polymarket (and DraftKings and Novig again, as a check on the delay) from the next snapshot.
Fees: Kalshi 0.07 p(1-p), Novig 0.03 before the game and 0.06 live, Polymarket 0.05, Polymarket US 0.095, ProphetX 2% of
winnings. Prints sums, so runs on different plays can be added up; the range is clustered by game."""
import csv, glob, gzip, json, math, os, random, sys, time, urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

ROOT, TMP, FROM = sys.argv[1], sys.argv[2], sys.argv[3]
CAPS = [int(x) for x in sys.argv[4:6]] or [5400, 8500]
for d in ("stale-lines", "research", "Model/tennis-longshots"):
    sys.path.insert(0, os.path.join(ROOT, d))
sys.dont_write_bytecode = True
import stale_lines as S, kalshi_bot as K, nba_live_fav as F
from odds_budget import Budget, Stop
S.retire = lambda *a, **k: None  # strictly read-only
S.log = lambda s: None
os.makedirs(TMP, exist_ok=True)
SK = {"NBA": "basketball_nba", "NFL": "americanfootball_nfl", "NHL": "icehockey_nhl", "NCAAB": "basketball_ncaab"}
SPORT = {v: k for k, v in SK.items()} | {k: v[0] for k, v in S.MORE.items()}
BOOKS = ["draftkings", "fanduel", "fanatics", "williamhill_us", "betmgm", "espnbet", "betrivers", "hardrockbet"]
EXCH = ["novig", "prophetx", "polymarket", "polymarket_us"]
STAT = {"PTS": "player_points", "REB": "player_rebounds", "AST": "player_assists", "3PM": "player_threes"}
FEE = {"kalshi": .07, "novig": .03, "polymarket": .05, "polymarket_us": .095}
KS = {("NBA", "player_points"): "KXNBAPTS", ("NBA", "player_rebounds"): "KXNBAREB", ("NBA", "player_assists"): "KXNBAAST",
      ("NBA", "player_threes"): "KXNBA3PT", ("NHL", "player_points"): "KXNHLPTS", ("NHL", "player_assists"): "KXNHLAST",
      ("NHL", "player_total_saves"): "KXNHLSAVE", ("NFL", "player_pass_yds"): "KXNFLPASSYDS", ("NFL", "player_rush_yds"): "KXNFLRSHYDS",
      ("NFL", "player_reception_yds"): "KXNFLRECYDS", ("NFL", "player_receptions"): "KXNFLREC", ("NFL", "player_pass_tds"): "KXNFLPASSTDS"}
KT = {"spreads": "SPREAD", "totals": "TOTAL", "team_totals": "TEAMTOTAL"}


RAW = ("n", "w", "there", "log", "better", "ev", "cn", "clv", "clvlog", "games", "nn", "sst", "nst", "ssd", "nsd")


def cost(venue, d, live=False):
    """Cost of a $1 payout at a decimal price, fee included; None for a price that is no real offer."""
    if not d or d <= 1.01:
        return None
    if venue == "prophetx":
        return 1 / (1 + .98 * (d - 1))
    a, f = 1 / d, FEE.get(venue, 0)
    return a + (.06 if live and venue == "novig" else f) * a * (1 - a)


def side(bk, p):
    """Best decimal price of the play's side at its exact line in one bookmaker's answer, or None."""
    pick = {"A": p["away"], "H": p["home"]}.get(p["pick"], p["pick"])
    base, best = S.ALT_MAIN.get(p["market"], p["market"]), None
    for m in bk["markets"]:
        if S.ALT_MAIN.get(m["key"], m["key"]) != base:
            continue
        for o in m["outcomes"]:
            if o["name"] != pick or (p["market"] in S.TEAM_MARKETS and o.get("description") != p["player"]):
                continue
            if p["market"].startswith("player_") and S.norm(o.get("description")) != S.norm(p["player"]):
                continue
            if p["point"] is None or (o.get("point") is not None and abs(o["point"] - p["point"]) < 1e-6):
                best = max(best or 0, o["price"])
    return best


def sums(ps, venue):
    """The figures of the plays this venue had, as sums: plays, wins, games, units there and as logged, and the pieces
    the by-game range needs (n^2, n x sum, sum^2 by game, for there, logged and the difference); EV and CLV."""
    ps = [p for p in ps if p["cost"].get(venue)]
    g, z = defaultdict(lambda: [0, 0, 0]), dict(n=len(ps), w=sum(p["w"] for p in ps), better=0, there=0, log=0, c=0, cost=0, logcost=0, ev=0, cn=0, clv=0, clvlog=0)
    for p in ps:
        c, d = p["cost"][venue], p["d"]
        a, b = (1 / c if p["w"] else 0) - 1, (d if p["w"] else 0) - 1
        x = g[p["game"]]; x[0] += 1; x[1] += a; x[2] += b
        z["there"] += a; z["log"] += b; z["cost"] += c; z["logcost"] += 1 / d; z["ev"] += p["f"] / c - 1
        z["better"] += c < 1 / d - 1e-6
        if p["cf"] is not None:
            z["cn"] += 1; z["clv"] += p["cf"] / c - 1; z["clvlog"] += p["cf"] * d - 1
    v = list(g.values())
    z.update(games=len(v), nn=sum(x[0] ** 2 for x in v))
    for k, f in (("t", lambda x: x[1]), ("l", lambda x: x[2]), ("d", lambda x: x[1] - x[2])):
        z["ss" + k] = sum(f(x) ** 2 for x in v); z["ns" + k] = sum(x[0] * f(x) for x in v)
    return {k: round(v, 4) for k, v in z.items() if k != "c"}


def band(z, t):
    """(per play, 95% half-width by game) from the sums; t: "t" there, "d" there minus logged."""
    n, g = z["n"], z["games"]
    m = (z["there"] if t == "t" else z["there"] - z["log"]) / n
    v = max(0, z["ss" + t] - 2 * m * z["ns" + t] + m * m * z["nn"])
    return m, 1.96 * math.sqrt(v * g / (g - 1)) / n if g > 1 else 0


def row(name, venue, z):
    (m, h), (dm, dh), n, c = band(z, "t"), band(z, "d"), z["n"], z["cn"] or 1
    print(f"{name[:30]:30} {venue[:26]:26} {n:5d} plays {z['games']:3d} games {z['w']:4d}-{n - z['w']:<4d} there {z['there']:+7.1f}u {100 * m:+6.1f}% +-{100 * h:4.1f} | logged {z['log']:+7.1f}u "
          f"{100 * z['log'] / n:+6.1f}% | gap {100 * dm:+6.1f} +-{100 * dh:4.1f} | EV {100 * z['ev'] / n:+6.1f} | CLV {100 * z['clv'] / c:+6.1f} logged {100 * z['clvlog'] / c:+6.1f} | better {z['better']}", flush=True)


def report(name, ps, venues, raw=False):
    for v in venues:
        z = sums(ps, v)
        if z["n"]:
            row(name, v, z)
            if raw:
                print("SUM", json.dumps([v] + [round(z[k], 2) for k in RAW], separators=(",", ":")), flush=True)


def snapshots(todo, cap, tag):
    """{(event, at): answer} for {(sport key, event, at): (markets, bookmakers)}, cached in the scratch folder."""
    fn = os.path.join(TMP, f"{tag}.json")
    have = json.load(open(fn)) if os.path.exists(fn) else {}
    keys = [k for k in todo if f"{k[1]}|{k[2]}" not in have]
    price = lambda k: 10 * len(todo[k][0]) * math.ceil(len(todo[k][1]) / 10)
    print(tag, "snapshots", len(todo), "to pull", len(keys), "credits at most", sum(map(price, keys)), "cap", cap, flush=True)
    random.Random(1).shuffle(keys)  # over the cap: a random part of them
    B = Budget(cap=cap, key=F.odds_key() or "")
    def one(k):
        try:
            return k, B.get(f"/historical/sports/{k[0]}/events/{k[1]}/odds", cost=price(k), date=S.iso(k[2]), bookmakers=",".join(todo[k][1]),
                            markets=",".join(sorted(todo[k][0])), oddsFormat="decimal")
        except Stop:
            return k, "skip"
    with ThreadPoolExecutor(8) as ex:
        for k, d in ex.map(one, keys):
            if d != "skip":
                have[f"{k[1]}|{k[2]}"] = d
    json.dump(have, open(fn, "w"))
    print(tag, "have", len(have), "empty", sum(v is None for v in have.values()), B.note(), flush=True)
    return have


def price_from(have, ps, live=False, rename=None):
    for p in ps:
        d = have.get(f"{p['eid']}|{p['at']}")
        for b in ((d or {}).get("data") or {}).get("bookmakers", []):
            v = (rename or {}).get(b["key"], b["key"])
            if v and v not in p["cost"]:
                c = cost(b["key"], side(b, p), live)
                if c:
                    p["cost"][v] = c


# ---------------------------------------------------------------- Kalshi (public reads)
FAILED = []


def kget(path):
    for i in range(30):
        try:
            time.sleep(.15)
            with urllib.request.urlopen(urllib.request.Request(K.KB + path, headers={"Accept": "application/json"}), timeout=60) as r:
                return json.load(r)
        except Exception:
            time.sleep(min(4, .5 + .3 * i))
    FAILED.append(path)
    return {}


def kmarkets(q):
    out, cur = [], ""
    while True:
        d = kget(f"/markets?{q}&limit=1000" + (f"&cursor={cur}" if cur else ""))
        out += d.get("markets") or []; cur = d.get("cursor")
        if not cur or not d.get("markets"):
            return out


def kalshi(ps):
    """Kalshi's ask on the play's exact line at the end of the minute it was flagged."""
    lo, games, evs = int(min(p["start"] for p in ps)) - 86400, {}, {}
    for sp in {p["sport"] for p in ps}:
        try:
            games[sp] = K.games_index(kmarkets(f"series_ticker={K.game_key(sp)}&min_close_ts={lo}"))
        except KeyError:
            games[sp] = {}
    for p in ps:
        hit = K.match_event({"commence_time": S.iso(p["start"]), "home_team": p["home"], "away_team": p["away"]}, games[p["sport"]], loose=p["sport"] in K.SOCCER)
        base = S.ALT_MAIN.get(p["market"], p["market"])
        ser = KS.get((p["sport"], p["market"])) or (None if p["market"].startswith("player_") or p["sport"] not in K.GAME_SERIES else
                                                   K.game_key(p["sport"]) if base == "h2h" else K.GAME_SERIES[p["sport"]] + KT[base])
        if not hit or not ser:
            continue
        ev, teams = f"{ser}-{hit[0]}", hit[1]
        if ev not in evs:
            evs[ev] = kmarkets(f"event_ticker={ev}")
        pick = {"A": p["away"], "H": p["home"]}.get(p["pick"], p["pick"])
        for m in evs[ev]:
            st = m.get("floor_strike")
            if base in ("h2h", "spreads", "totals"):
                for s, k in K.keys(m, "h2h3" if base == "h2h" and p["sport"] in K.SOCCER else base, teams, {}).items():
                    if k[2] == pick and (p["point"] is None or (k[3] is not None and abs(k[3] - p["point"]) < 1e-6)) and not (p.get("k") and s == "no"):
                        p["k"] = (m["ticker"], s, m.get("result"))
                continue
            if st is None or abs(float(st) - p["point"]) > 1e-6:
                continue
            if base == "team_totals":
                part = m["ticker"].rsplit("-", 1)[1]
                code = next((c for c in sorted(teams, key=len, reverse=True) if part.startswith(c)), None)
                if teams.get(code) != p["player"]:
                    continue
            elif S.norm((m.get("yes_sub_title") or m.get("title") or "").rsplit(":", 1)[0]) != S.norm(p["player"]):
                continue
            p["k"] = (m["ticker"], "yes" if pick == "Over" else "no", m.get("result"))
    bad = 0
    for p in ps:
        if not p.get("k"):
            continue
        tk, s, res = p["k"]; e = (int(p["t"]) // 60 + 1) * 60
        d = kget(f"/markets/candlesticks?market_tickers={tk}&start_ts={e - 120}&end_ts={e}&period_interval=1&include_latest_before_start=true")
        cs = [c for m in d.get("markets") or [] for c in m["candlesticks"] if c["end_period_ts"] <= e]
        if cs:
            a = cs[-1]["yes_ask"].get("close_dollars") if s == "yes" else cs[-1]["yes_bid"].get("close_dollars")
            a = None if a is None else float(a) if s == "yes" else 1 - float(a)
            if a and 0 < a < .99:
                p["cost"]["kalshi"] = cost("kalshi", 1 / a)
        bad += res in ("yes", "no") and (res == s) != p["w"]
    print("kalshi: exact line", sum(bool(p.get("k")) for p in ps), "priced", sum("kalshi" in p["cost"] for p in ps), "of", len(ps), "settled differently", bad, "reads that failed", len(FAILED), flush=True)


# ---------------------------------------------------------------- the plays
def stale_plays():
    out, skip = [], defaultdict(int)
    for r in S.load_log().values():
        if r.get("result") not in ("win", "loss"):
            skip[r.get("result") or "open"] += 1; continue
        away, home = r["game"].split(" @ ", 1); t, st = S.ts(r["first_seen"]), S.ts(r["commence"])
        p = dict(sport=r["sport"], sk=r["sport_key"] or SK.get(r["sport"]), eid=r["event_id"], game=r["event_id"], away=away, home=home, start=st, t=t, market=r["market"],
                 player=r["player"], pick=r["pick"], point=None if r["point"] in ("", None) else float(r["point"]), book=r["book"], d=S.dec(float(r["price"])),
                 f=float(r["fair"]), cf=S._f(r.get("close_fair")), w=r["result"] == "win", cost={})
        p["sport"] = SPORT.get(p["sk"], p["sport"])
        p["at"] = (int(t) + 59 - 40 + 300) // 300 * 300 + 45
        if p["at"] - 5 >= st:
            p["at"] -= 300
        p["cost"][p["book"]] = 1 / p["d"]
        out.append(p)
    print("stale lines graded", len(out), "left out", dict(skip), "units", round(sum((p["d"] if p["w"] else 0) - 1 for p in out), 2))
    old = [p for p in out if S.iso(p["start"]) < FROM]
    print("before", FROM, len(old), "wins", sum(p["w"] for p in old), "units", round(sum((p["d"] if p["w"] else 0) - 1 for p in old), 2))
    return [p for p in out if S.iso(p["start"]) >= FROM]


def live_plays():
    T, out = os.path.join(ROOT, "Model/tennis-longshots/tracking"), []
    for r in csv.DictReader(open(os.path.join(T, "nba_live_props.csv"), encoding="utf-8")):
        if r["result"] in ("won", "lost"):
            k5 = S._f(r["kalshi_fair_5m"]) if r["kalshi_fair_5m"] not in ("", "-") else None
            out.append(dict(sport="NBA", sk=SK["NBA"], game=r["game"], start=S.ts(r["tip"]), t=S.ts(r["logged_at"]), stat=r["stat"], market=STAT[r["stat"]], player=r["player"],
                            pick=r["side"], point=float(r["line"]), book=r["book"], d=F.dec(float(r["american"])), f=float(r["kalshi_fair"]), cf=k5, w=r["result"] == "won",
                            still=r["still_offered"] == "1", cost={}, kb=S._f(r["kalshi_bid"]), ka=S._f(r["kalshi_ask"])))
    by = defaultdict(list)
    for p in out:
        by[(int(p["t"]), p["game"])].append(p)
        a = p["ka"] if p["pick"] == "Over" else None if p["kb"] is None else 1 - p["kb"]
        if a and 0 < a < .99:
            p["cost"]["kalshi"] = cost("kalshi", 1 / a)
    n = 0
    for fn in sorted(glob.glob(os.path.join(T, "nba_live_props_polls", "*.jsonl.gz"))):
        try:
            for l in gzip.open(fn, "rt", encoding="utf-8"):
                d = json.loads(l)
                hit = by.get((d["t"], d["g"]))
                if not hit:
                    continue
                q = {(x[0], x[1], float(x[2])): x[5] for x in d["rows"]}
                for p in hit:
                    n += 1
                    for b, v in q.get((p["stat"], p["player"], p["point"]), {}).items():
                        am = v[0 if p["pick"] == "Over" else 1]
                        if am is not None and v[2] is not None and v[2] <= 60:
                            c = cost(b, F.dec(am), live=True)
                            if c:
                                p["cost"][b] = c
        except (EOFError, OSError) as e:
            print("poll file", os.path.basename(fn), type(e).__name__)
    print("live props settled", len(out), "won", sum(p["w"] for p in out), "units", round(sum((p["d"] if p["w"] else 0) - 1 for p in out), 2), "with their poll", n, flush=True)
    return out


def event_ids(ps):
    """The Odds API's event for each live play's game: the games on at the tip (1 credit a game)."""
    B, ids, todo = Budget(cap=200, key=F.odds_key() or ""), {}, {p["game"]: p["start"] for p in ps}
    for g, tip in todo.items():
        if g in ids:
            continue
        d = B.get(f"/historical/sports/{SK['NBA']}/events", cost=1, date=S.iso(tip - 600))
        for e in (d or {}).get("data") or []:
            a, h = F.CODE.get(F.nick(e["away_team"])), F.CODE.get(F.nick(e["home_team"]))
            for x, t in todo.items():
                if a and h and x[7:] == a + h and abs(S.ts(e["commence_time"]) - t) < 6 * 3600:
                    ids[x] = (e["id"], e["away_team"], e["home_team"])
    print("live games", len(todo), "found", len(ids), B.note(), flush=True)
    for p in ps:
        if p["game"] in ids:
            p["eid"], p["away"], p["home"] = ids[p["game"]]


def main():
    ps = stale_plays()
    todo = {}
    for p in ps:
        ms = {"spreads": ["spreads", "alternate_spreads"], "totals": ["totals", "alternate_totals"]}.get(p["market"], [p["market"]])
        todo.setdefault((p["sk"], p["eid"], p["at"]), (set(), BOOKS + EXCH))[0].update(ms)
    have = snapshots(todo, CAPS[0], "stale")
    price_from(have, ps)
    ex = ThreadPoolExecutor(1)
    kal = ex.submit(kalshi, ps)  # its own site and limit, so it runs while the live prices are pulled
    lv = live()
    kal.result()
    for name, q in (("stale", ps), ("stale NBA props", [p for p in ps if p["sport"] == "NBA" and p["market"].startswith("player_")])):
        report(name, q, BOOKS + ["kalshi"] + EXCH, raw=name == "stale")
    vs = BOOKS + ["kalshi", "novig", "prophetx", "polymarket", "draftkings, next snapshot", "novig, next snapshot"]
    report("live", lv, vs)
    for st in STAT:
        report("live " + st, [p for p in lv if p["stat"] == st], ["draftkings", "fanduel", "fanatics", "kalshi", "novig", "prophetx"])
    report("live, still up a minute later", [p for p in lv if p["still"]], vs)


def live():
    lv = live_plays()
    event_ids(lv)
    todo = {}
    for p in lv:
        p["at"] = math.ceil((p["t"] - 36) / 300) * 300 + 45
        if "eid" in p:
            todo.setdefault((p["sk"], p["eid"], p["at"]), (set(), ["prophetx", "polymarket", "novig", "draftkings"]))[0].add(p["market"])
    have = snapshots(todo, CAPS[1], "live")
    price_from(have, [p for p in lv if "eid" in p], live=True, rename={"draftkings": "draftkings, next snapshot", "novig": "novig, next snapshot"})
    return lv


if __name__ == "__main__":
    main()
