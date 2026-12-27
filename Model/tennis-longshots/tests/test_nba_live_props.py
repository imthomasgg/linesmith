"""Offline test for nba_live_props (fake APIs, temp files)."""
import glob, gzip, json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nba_live_props as N

tmp = tempfile.mkdtemp()
N.TRACK = tmp
N.CSV, N.POLLS, N.STATE, N.LOG, N.SKIPS = (os.path.join(tmp, f) for f in ("b.csv", "polls", "st.json", "l.log", "skip.csv"))
os.environ["ODDS_API_KEY"] = "test"
ts, iso = N.ts, N.iso
sent = []   # what goes to the live plays' Discord alerts (nba_live_alerts.py), with the plays already saved by then
N.A.alert = lambda tracker, plays, log: sent.append((tracker, plays, len(N.load_rows())))

# ---- helpers
assert N.norm("Nikola Jokić") == "nikola jokic" and N.norm("Jaren Jackson Jr.") == "jaren jackson"
assert N.norm("De'Aaron Fox") == "deaaron fox" and N.norm("Shai Gilgeous-Alexander") == "shai gilgeous alexander"
assert N.norm("Trey Murphy III") == "trey murphy" and N.norm("P.J. Washington") == "pj washington"
assert N.game_key("UTA", "BOS", ts("2026-12-19T00:40:00Z")) == "26DEC18UTABOS"          # US Eastern date
assert abs(N.fair_over({"bid": 0.50, "ask": 0.54}) - 0.52) < 1e-9                        # 4c spread counts
assert N.fair_over({"bid": 0.50, "ask": 0.55}) is None                                   # 5c does not
assert N.fair_over({"bid": None, "ask": 0.30}) is None and N.fair_over({"bid": 0.97, "ask": 1.0}) is None
assert N.fair_over(None) is None
assert abs(N.devig(-110, -110) - 0.5) < 1e-9 and abs(N.devig(-150, 120) - 0.6 / (0.6 + 1 / 2.2)) < 1e-9
assert N.later_fair({"result": "yes", "status": "finalized", "bid": None, "ask": None}) == 1.0
assert N.later_fair({"result": "", "status": "closed", "bid": 0.5, "ask": 0.52}) is None

# ---- the rule on its own
K = {("PTS", "al pha", 24.5): {"ticker": "T1", "bid": 0.50, "ask": 0.52},
     ("REB", "al pha", 7.5): {"ticker": "T2", "bid": 0.10, "ask": 0.12},
     ("AST", "al pha", 5.5): {"ticker": "T3", "bid": 0.40, "ask": 0.50}}
B = {("PTS", "al pha", 24.5): {"name": "Al Pha", "q": {"fanduel": {"Over": (120, 10), "Under": (-150, 10)},
                                                         "draftkings": {"Over": (125, 20), "Under": (-155, 20)},
                                                         "fanatics": {"Over": (140, 300), "Under": (-180, 300)},
                                                         "betmgm": {"Over": (-110, 5), "Under": (-110, 5)},
                                                         "espnbet": {"Over": (100, 400), "Under": (-130, 400)}}},
     ("PTS", "al pha", 25.5): {"name": "Al Pha", "q": {"fanduel": {"Over": (300, 5)}}},      # no Kalshi market on 25.5
     ("REB", "al pha", 7.5): {"name": "Al Pha", "q": {"fanduel": {"Over": (1000, 5)}}},      # fair 11%: outside 20-80%
     ("AST", "al pha", 5.5): {"name": "Al Pha", "q": {"fanduel": {"Over": (300, 5)}}}}       # Kalshi spread 10c
c = N.candidates(B, K)
# fair 0.51: FD +120 = +12.2%, DK +125 = +14.75% (best), Fanatics +140 is 300 s old; Unders are far below 10%
assert [(x["book"], x["side"]) for x in c] == [("draftkings", "Over"), ("fanduel", "Over")], c
assert abs(c[0]["edge"] - (0.51 * 2.25 - 1)) < 1e-9 and c[0]["ticker"] == "T1" and c[0]["line"] == 24.5
# other books: fresh two-way quotes only (FanDuel 0.5319, BetMGM 0.5; Fanatics and ESPN BET are stale)
fd = N.devig(120, -150)
assert c[0]["others_n"] == 2 and abs(c[0]["others_fair"] - (fd + 0.5) / 2) < 1e-9, c[0]
# Under side: fair 0.49 x 2.3 = +12.7%
B2 = {("PTS", "al pha", 24.5): {"name": "Al Pha", "q": {"fanduel": {"Over": (-170, 10), "Under": (130, 10)}}}}
c = N.candidates(B2, K)
assert len(c) == 1 and c[0]["side"] == "Under" and abs(c[0]["fair"] - 0.49) < 1e-9 and abs(c[0]["edge"] - (0.49 * 2.3 - 1)) < 1e-9
# tie on edge: FanDuel first
B3 = {("PTS", "al pha", 24.5): {"name": "Al Pha", "q": {"draftkings": {"Over": (120, 5)}, "fanduel": {"Over": (120, 30)}}}}
assert N.candidates(B3, K)[0]["book"] == "fanduel"

# ---- end to end with fake APIs: UTA @ BOS, tip 00:40Z (Dec 18 US Eastern)
tip = ts("2026-12-19T00:40:00Z")
G = "26DEC18UTABOS"
PT, RB = f"KXNBAPTS-{G}-BOSJTATUM0-25", f"KXNBAREB-{G}-UTAWKESSLER24-10"
state = {"now": tip + 1200, "remaining": "2800000", "open": True,
         "kal": {PT: (0.50, 0.52), RB: (0.60, 0.64)}, "res": {}, "live": {},
         "fd": {"pts": (120, -150, 10), "reb": (-190, 150, 20)}, "dk": {"pts": (110, -140, 5), "reb": (-200, 175, 15)}}
calls = []


def kal_market(t, with_result=True):
    b, a = state["kal"][t]
    res = state["res"].get(t, "")
    fin = t in state["res"]
    name = "Jayson Tatum: 25+" if t == PT else "Walker Kessler: 10+"
    return {"ticker": t, "event_ticker": t.rsplit("-", 2)[0], "yes_sub_title": name, "floor_strike": 24.5 if t == PT else 9.5,
            "strike_type": "greater", "yes_bid_dollars": "0.0000" if fin else str(b), "yes_ask_dollars": "1.0000" if fin else str(a),
            "status": "finalized" if fin else "active", "result": res}


def odds_body():
    def mk(key, name, line, q):
        o, u, age = q
        lu = iso(state["now"] - age)
        return {"key": key, "last_update": lu, "outcomes": [
            {"name": "Over", "description": name, "price": o, "point": line, "link": "https://slip/" + key},
            {"name": "Under", "description": name, "price": u, "point": line}]}
    return {"id": "ev1", "commence_time": iso(tip), "home_team": "Boston Celtics", "away_team": "Utah Jazz", "bookmakers": [
        {"key": b, "link": "https://page/" + b, "markets": [mk("player_points", "Jayson Tatum", 24.5, state[k]["pts"]),
                               mk("player_rebounds", "Walker Kessler", 9.5, state[k]["reb"])]}
        for b, k in (("fanduel", "fd"), ("draftkings", "dk"))] + [
        {"key": "betmgm", "markets": [mk("player_points", "Jayson Tatum", 24.5, (-105, -125, 30))]},
        {"key": "somebook", "markets": [mk("player_points", "Jayson Tatum", 24.5, (900, -5000, 1))]}]}


def fake_http(url, want_headers=False):
    calls.append(url)
    if url.startswith(N.EVENTS + "?"):
        return ([{"id": "ev1", "commence_time": iso(tip), "home_team": "Boston Celtics", "away_team": "Utah Jazz"},
                 {"id": "ev2", "commence_time": iso(tip + 3 * 3600), "home_team": "Denver Nuggets", "away_team": "Miami Heat"}],
                {"X-Requests-Remaining": state["remaining"], "X-Requests-Last": "0"})
    if url.startswith(N.EVENTS + "/ev1/odds"):
        assert "markets=player_points%2Cplayer_rebounds%2Cplayer_assists%2Cplayer_threes" in url and "regions=us" in url
        assert "includeLinks=true" in url
        assert "bookmakers=fanduel%2Cdraftkings%2Cfanatics%2Cbetmgm" in url and url.count("%2C", url.index("bookmakers=")) == 8
        return (odds_body(), {"x-requests-remaining": state["remaining"], "x-requests-last": "4"})
    if "/markets?series_ticker=" in url:
        assert "status=open" in url
        s = url.split("series_ticker=")[1].split("&")[0]
        ms = [kal_market(t) for t in state["kal"] if t.startswith(s + "-") and t not in state["res"]] if state["open"] else []
        return {"markets": ms, "cursor": ""}
    if "/markets?event_ticker=" in url:
        ev = url.split("event_ticker=")[1].split("&")[0]
        return {"markets": [kal_market(t) for t in state["kal"] if t.startswith(ev + "-")]}
    if url.endswith("/orderbook"):  # Kalshi right now; state["live"] is where it differs from the listing, None = no answer
        t = url.split("/")[-2]
        q = state["live"].get(t, state["kal"][t])
        return q and {"orderbook_fp": {"yes_dollars": [["0.0100", "900.00"], [str(q[0]), "10.00"]],
                                       "no_dollars": [["0.0100", "900.00"], [f"{1 - q[1]:.4f}", "10.00"]]}}
    if "/markets/" in url:
        return {"market": kal_market(url.rsplit("/", 1)[1])}
    raise AssertionError(url)


N.http = fake_http
w = N.poll(now=state["now"])
assert w == 16, w                                                # FanDuel's last update was 10 s ago: next scan at 26 s
rows = N.load_rows()
# Tatum Over 24.5: fair 0.51; FD +120 = +12.2%, DK +110 = +7.1% -> FanDuel. Tatum Under: 0.49 x 1.667 = -18%.
# Kessler Under 9.5: fair 1 - 0.62 = 0.38; FD +150 = -5%, DK +175 = +4.5% -> nothing. Over: 0.62 x 1.526 = -5%.
assert len(rows) == 1, rows
r = rows[0]
assert (r["player"], r["stat"], r["side"], r["line"], r["book"], r["american"]) == ("Jayson Tatum", "PTS", "Over", "24.5", "fanduel", "120"), r
assert r["edge"] == "0.122" and r["kalshi_fair"] == "0.51" and r["market"] == PT and r["game"] == G and r["min_in"] == "20", r
assert r["others_n"] == "2", r                                   # DraftKings and BetMGM; "somebook" is not read
# the new play goes to the live alerts, saved first, with its bet slip link
assert len(sent) == 1 and sent[0][0] == "NBA live props" and sent[0][2] == 1, sent
p = sent[0][1][0]
assert (p["pick"], p["matchup"], p["market_name"], p["link"], p["bar"], p["up_pct"]) == (
    "Jayson Tatum Over 24.5 points", "UTA @ BOS", "In-game points", "https://slip/player_points", 0.10, None), p
assert p["american"] == 120 and p["min_in"] == 20 and p["edge"] == 0.122, p
st = N.load_state()
assert st["used_month"] == 4 and st["month"] == "2026-12" and st["credits"] == 2800000.0, st
assert sum("/odds?" in u for u in calls) == 1                    # only the live game is paid for
assert sum("series_ticker=" in u for u in calls) == 4            # four Kalshi listings a poll
assert [u.split("/")[-2] for u in calls if u.endswith("/orderbook")] == [PT]  # and one live check, for the play found
# the day's archive has the poll, with every line our books quote
f = glob.glob(os.path.join(N.POLLS, "2026-12-18.jsonl.gz"))
a = [json.loads(x) for x in gzip.open(f[0], "rt")]
assert len(a) == 1 and a[0]["g"] == G and len(a[0]["rows"]) == 2 and a[0]["rows"][0][:5] == ["PTS", "Jayson Tatum", 24.5, 0.5, 0.52], a

# next poll 60 s later: FanDuel cut Tatum to +105 -> not still offered; Kessler Under now qualifies at DraftKings
state["now"] += 60; state["fd"]["pts"] = (105, -135, 5); state["dk"]["reb"] = (-240, 195, 10)
N.poll(now=state["now"])
rows = N.load_rows()
assert len(rows) == 2, rows
assert rows[0]["still_offered"] == "0" and rows[0]["next_american"] == "105", rows[0]
k = rows[1]
assert (k["player"], k["side"], k["book"], k["american"], k["market"]) == ("Walker Kessler", "Under", "draftkings", "195", RB), k
assert k["edge"] == str(round(0.38 * 2.95 - 1, 4)) and k["kalshi_fair"] == "0.38", k
# one bet per game, player, stat and side: a better Tatum price later logs nothing new
state["now"] += 60; state["fd"]["pts"] = (150, -190, 5)
N.poll(now=state["now"])
rows = N.load_rows()
assert len(rows) == 2 and rows[1]["still_offered"] == "1" and rows[1]["next_american"] == "195", rows
# each play is alerted once; without a slip link the book's page for the game stands in
assert [q["pick"] for _, ps, _ in sent for q in ps] == ["Jayson Tatum Over 24.5 points", "Walker Kessler Under 9.5 rebounds"], sent
assert sent[1][1][0]["link"] == "https://page/draftkings" and sent[1][2] == 2, sent[1]

# 5 min after the Tatum bet: he has 25, Kalshi closed the market as yes -> fair 1.0; Kessler's market moved to 70c
state["now"] = tip + 1200 + 310; state["res"][PT] = "yes"; state["kal"][RB] = (0.69, 0.71)
N.poll(now=state["now"])
rows = N.load_rows()
assert rows[0]["kalshi_fair_5m"] == "1.0" and rows[0]["edge_5m"] == "1.2", rows[0]
assert rows[1]["kalshi_fair_5m"] == "", rows[1]                    # logged 60 s later: not 5 min yet
state["now"] += 60
N.poll(now=state["now"])
rows = N.load_rows()
assert rows[1]["kalshi_fair_5m"] == "0.3" and rows[1]["edge_5m"] == str(round(0.3 * 2.95 - 1, 4)), rows[1]
assert rows[0]["result"] == "" and rows[1]["result"] == ""        # nothing settles before tip + 2 h

# game over: Kalshi lists no open markets, so no more paid calls; Kessler had 12 rebounds -> the Under lost
state["now"] = tip + 3 * 3600; state["res"][RB] = "yes"; state["open"] = False
n = sum("/odds?" in u for u in calls)
w = N.poll(now=state["now"])
assert sum("/odds?" in u for u in calls) == n and w == N.SLOW, w   # ev2 is live in 10 min
rows = N.load_rows()
assert rows[0]["result"] == "won" and rows[0]["pl"] == "1.2" and rows[1]["result"] == "lost" and rows[1]["pl"] == "-1.0", rows
v = N.view()
assert v["bets"] == 2 and v["settled"] == 2 and v["w"] == 1 and v["units"] == 0.2 and v["roi"] == 10.0 and v["open"] == 0, v
assert v["still_offered_pct"] == 50 and v["avg_edge_5m"] == round(100 * (1.2 + round(0.3 * 2.95 - 1, 4)) / 2, 1), v
assert v["by_book"]["fanduel"]["bets"] == 1 and v["by_stat"]["REB"]["roi"] == -100.0 and v["by_side"]["Over"]["w"] == 1, v
assert v["checkpoint"] == "2027-01-08" and v["passing"] == {"settled": False, "roi": True, "edge_5m": True, "still_offered": True}, v
assert v["used_month"] == 20 and len(v["rows"]) == 2 and v["rows"][0]["player"] == "Walker Kessler", v
json.dumps(v)
# the second record (Thomas, 2026-12-21): only the bet still up at the next poll (Kessler, lost); the first counts both
s = v["still"]
assert s["bets"] == 1 and s["settled"] == 1 and s["w"] == 0 and s["units"] == -1.0 and s["roi"] == -100.0 and s["curve"] == [-1.0], s
assert [r["player"] for r in s["rows"]] == ["Walker Kessler"] and s["by_stat"]["REB"]["bets"] == 1 and s["by_stat"]["PTS"]["bets"] == 0, s
assert s["open"] == s["void"] == 0 and "label" in s["today"] and v["next_check"] == {"up": 1, "worse": 1, "gone": 0, "old": 0}, v["next_check"]
# 95% band of the ROI, one game counted once: +50 and -10 in one game, -100 in another, so mean -20 and game sums 80, -80
mk = lambda g, pl, res="won": {"game": g, "pl": pl, "result": res}
h = 1.96 * (2 * 80 ** 2 * 2) ** 0.5 / 3
assert N.roi_band([mk("a", "0.5"), mk("a", "-0.1"), mk("b", "-1.0", "lost"), mk("c", "0.0", "void"), mk("d", "", "")]) == (round(-20 - h, 1), round(-20 + h, 1))
assert N.roi_band([mk("a", "0.5"), mk("a", "-1.0", "lost")]) == (None, None) and N.roi_band([]) == (None, None)
assert v["roi_lo"] is None                                      # both bets are on one game

# a market Kalshi voids is a void, 0 units
rows = N.load_rows()
rows.append(dict(rows[0], logged_at=iso(tip + 1500), player="Jaylen Brown", market=f"KXNBAPTS-{G}-BOSJBROWN7-20", result="", pl=""))
N.save_rows(rows)
state["kal"][rows[2]["market"]] = (0.0, 1.0); state["res"][rows[2]["market"]] = "scalar"
state["now"] += 700
N.poll(now=state["now"])
r = N.load_rows()[2]
assert r["result"] == "void" and r["pl"] == "0.0", r
assert N.view()["void"] == 1 and N.view()["settled"] == 2
# Today box (Thomas, 2026-12-19): the day of the game's start, to 3 AM Eastern; a void counts as void, not settled
v = N.view()
t = N.F.today(N.load_rows(), now=tip + 3 * 3600)
assert t["bets"] == 3 and t["settled"] == 2 and t["void"] == 1 and t["open"] == 0 and t["units"] == v["units"], t
assert N.F.today(N.load_rows(), now=tip + 2 * 86400)["bets"] == 0
assert "label" in v["today"] and all(r["day"] == t["day"] for r in v["rows"]), v["rows"]
# Cumulative units chart: P/L of every settled bet, oldest first, voids left out
assert v["curve"] == [1.2, -1.0] and round(sum(v["curve"]), 2) == v["units"], v["curve"]
# past the page's 300 rows the chart still covers every bet, so it ends at Units (Thomas, 2026-12-21)
keep = N.load_rows()
N.save_rows([dict(keep[0], logged_at=iso(tip + 600 + i), result="won" if i % 3 else "lost",
                  pl="0.5" if i % 3 else "-1.0") for i in range(350)])
v = N.view()
assert len(v["rows"]) == 300 and len(v["curve"]) == 350 and round(sum(v["curve"]), 2) == v["units"] == -0.5, v["units"]
assert v["curve"][0] == -1.0 and v["curve"][1] == 0.5
assert v["still"]["bets"] == 0 and v["still"]["roi"] is None and v["still"]["rows"] == []   # none was still up
# an unmoved -110 is still up: the logged decimal is rounded to 1.9091, above the real 1.90909 (fixed 2026-12-21)
r = dict(keep[0], american="-110", decimal="1.9091", next_american="-110", next_age_s="9", still_offered="0")
N.save_rows([r]); loop, N.loop = N.loop, lambda: None; N.start(); N.loop = loop
assert N.load_rows()[0]["still_offered"] == "1" and N.view()["still"]["bets"] == 1
N.save_rows(keep)

# ---- the live check (Thomas, 2026-12-26): Kalshi's listing can be 15 s old, so its order book has the last word
assert v["med_edge"] == 12.2, v["med_edge"]                      # the 350 bets above are all +12.2%
N.save_rows([]); state["open"], state["res"] = True, {}; N.save_state(dict(N.load_state(), used_month=0)); N.MEM.clear()
state["kal"] = {PT: (0.50, 0.52), RB: (0.60, 0.64)}; state["now"] = tip + 1200
state["fd"] = {"pts": (120, -150, 10), "reb": (-190, 150, 20)}; state["dk"] = {"pts": (110, -140, 5), "reb": (-240, 195, 10)}
n = len(sent)
# Tatum has just been ruled out: 51c in the listing, 2c on the book. Kessler's book can't be read. Neither is logged
state["live"] = {PT: (0.01, 0.03), RB: None}
N.poll(now=state["now"])
assert N.load_rows() == [] and len(sent) == n, N.load_rows()
k = N.load_skips()
assert len(k) == 1 and (k[0]["player"], k[0]["listed_fair"], k[0]["live_bid"], k[0]["live_ask"]) == ("Jayson Tatum", "0.51", "0.01", "0.03"), k
# a play already won is no play either (98c), and a dropped one is written down once
state["now"] += 60; state["live"] = {PT: (0.97, 0.99), RB: (0.60, 0.70)}  # Kessler: too wide to price
N.poll(now=state["now"])
assert N.load_rows() == [] and [x["player"] for x in N.load_skips()] == ["Jayson Tatum", "Walker Kessler"], N.load_skips()
assert N.view()["skipped"] == 2 and N.view()["med_edge"] is None
# still a play on the live price: logged at that price, not the listing's. A dropped play can come back
state["now"] += 60; state["live"] = {PT: (0.52, 0.54), RB: (0.70, 0.72)}
N.poll(now=state["now"])
r = N.load_rows()
assert len(r) == 1 and (r[0]["player"], r[0]["kalshi_fair"], r[0]["kalshi_bid"], r[0]["kalshi_ask"], r[0]["edge"]) == (
    "Jayson Tatum", "0.53", "0.52", "0.54", str(round(0.53 * 2.2 - 1, 4))), r
assert len(sent) == n + 1 and sent[-1][1][0]["kalshi_fair"] == 0.53 and len(N.load_skips()) == 2
# the check only takes away: a price that moved into a play on the other side, or at another book, waits for the listing
K2 = N.candidates({("PTS", "al pha", 24.5): {"name": "Al Pha", "q": {"fanduel": {"Over": (120, 10), "Under": (120, 10)}}}},
                  {("PTS", "al pha", 24.5): {"ticker": PT, "bid": 0.50, "ask": 0.52}})
assert [c["side"] for c in K2] == ["Over"]
state["live"] = {PT: (0.40, 0.42)}
kept, gone = N.live_check(K2, {("PTS", "al pha", 24.5): {"name": "Al Pha", "q": {"fanduel": {"Over": (120, 10), "Under": (120, 10)}}}})
assert kept == [] and len(gone) == 1 and gone[0]["live"]["bid"] == 0.40, (kept, gone)
# reading the order book: best bid on each side, an empty side, and answers that can't be read
def answer(d):
    N.http = lambda url: d
    try:
        return N.live_quote("T")
    finally:
        N.http = fake_http


Q = lambda y, no: answer({"orderbook_fp": {"yes_dollars": y, "no_dollars": no}})
assert Q([["0.10", "5"], ["0.45", "5"], ["0.60", "0.00"]], [["0.20", "1"], ["0.52", "1"]]) == {"bid": 0.45, "ask": 0.48}
assert Q([], [["0.52", "1"]]) == {"bid": None, "ask": 0.48} and Q(None, None) == {"bid": None, "ask": None}
assert Q([["x", "1"]], []) is None and Q([["nan", "1"]], []) is None and Q([["0.5"]], []) is None and Q(5, []) is None
assert all(answer(d) is None for d in (None, [], {}, {"orderbook_fp": 3}))
# a price longer than +900 is a line the book has already decided, not a 13,746% edge (Caleb Martin Under, 2026-12-23)
for am, n_ in ((30000, 0), (901, 0), (900, 1), (400, 1)):
    c = N.candidates({("PTS", "al pha", 24.5): {"name": "Al Pha", "q": {"fanatics": {"Over": (-100000, 6), "Under": (am, 6)}}}}, K)
    assert [x["side"] for x in c] == ["Under"] * n_, (am, c)
state["live"] = {}; N.save_rows(keep)

# no monthly cap any more (Thomas, 2026-12-27): 160,000 credits used in the month no longer pause the log
st = N.load_state(); st["used_month"] = 500000; N.save_state(st)
state["open"] = True; state["res"] = {}; state["now"] = tip + 1800
n = sum("/odds?" in u for u in calls)
N.MEM.clear()
N.poll(now=state["now"])
assert sum("/odds?" in u for u in calls) == n + 1 and N.load_state()["used_month"] == 500004
assert N.view()["stopped"] == "" and N.view()["used_month"] == 500004 and "month_cap" not in N.view()
st = N.load_state(); st["month"] = "2026-11"; N.save_state(st)   # the count still starts over with the month
state["now"] += 60; N.poll(now=state["now"])
assert N.load_state()["used_month"] == 4

# credit guard: under 100,000 left on the key stops every Odds API call
state["remaining"] = "99999"; state["now"] += 60
N.poll(now=state["now"])
assert N.load_state()["stopped"].startswith("credit guard")
n = len(calls)
assert N.poll(now=state["now"] + 60) == N.SLOW and [u for u in calls[n:] if "the-odds-api" in u and not u.startswith(N.EVENTS + "?")] == []
assert N.load_state()["stopped"].startswith("credit guard") and not N.view()["running"]
# it starts again by itself, but only with 200,000 credits or more (Thomas, 2026-12-25)
state["remaining"], n = "199999", len(calls)
assert N.poll(now=state["now"] + 60) == N.SLOW and N.load_state()["stopped"] and not any("/odds?" in u for u in calls[n:])
state["remaining"], n = "200000", len(calls)
assert N.poll(now=state["now"] + 60) <= 27 and N.load_state()["stopped"] == "" and sum("/odds?" in u for u in calls[n:]) == 1
assert "credits are back, 200000 left" in open(N.LOG, encoding="utf-8").read()
print("ok")
