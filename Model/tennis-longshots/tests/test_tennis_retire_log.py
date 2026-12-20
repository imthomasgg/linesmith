"""Offline test for the tennis retirement logger (fake Kalshi and Polymarket US, fake clock, temp files)."""
import gzip, json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tennis_retire_log as L

tmp = tempfile.mkdtemp()
L.TRACK = tmp
L.CSV, L.WINDOWS, L.STATE_FILE, L.LOG, L.KILL = (os.path.join(tmp, f) for f in ("r.csv", "win", "st.json", "l.log", "OFF"))
os.environ.pop("TENNIS_RETIRE_OFF", None)
L.LIST_GAP, L.ASYNC = 0, False

# read-only: no write requests, no request body, no auth headers, no credentials of either exchange
src = open(L.__file__.replace(".pyc", ".py"), encoding="utf-8").read()
for bad in ("method=", "POST", "DELETE", "PUT", "data=", "KALSHI-ACCESS", "X-PM-Access", "private_key", "Authorization",
            "api_key", "/orders", "/portfolio", "wss://"):
    assert bad not in src, bad
assert (L.OLD, L.DONE, L.PRE, L.MOVE, L.KFEE, L.LAT) == (0.93, 0.95, 0.90, 0.10, 0.07, (0, 1, 2, 5))
near = lambda a, b, tol=0.011: abs(float(a) - b) <= tol

# ---- names: Kalshi and Polymarket US spell players differently
assert L.norm("Hiroki Moriya") == "hiroki moriya" and L.norm("José  Peña-Ruiz") == "jose pena ruiz"
assert L.same_player("Oriol Roca Batalla", "Roca Batalla") and L.same_player("Zhang Shuai", "Shuai Zhang")
assert L.same_player("Ann-Marie Alpha", "A. Alpha") and not L.same_player("Ann Alpha", "Bea Alpha")
assert not L.same_player("", "Ann Alpha")
assert L.pair(["Ann Alpha", "Bea Beta"], ["Bea Beta", "Ann Alpha"]) == [1, 0]
assert L.pair(["Ann Alpha", "Bea Beta"], ["Ann Alpha", "Bea Beta"]) == [0, 1]
assert L.pair(["Ann Alpha", "Bea Beta"], ["Ann Alpha", "Cy Gamma"]) is None

# ---- books as offers to buy a player
la, lb = L.kalshi_ladders({"yes_dollars": [["0.7400", "1000"]], "no_dollars": [["0.2400", "500"]]},
                          {"yes_dollars": [["0.2400", "300"]], "no_dollars": [["0.7300", "2000"], ["0.6000", "100"]]})
assert list(la) == [0.76, 800.0], list(la)                              # NO bid on A at 24c + YES bid on B at 24c
assert list(lb) == [0.26, 1000.0, 0.27, 2000.0, 0.40, 100.0], list(lb)  # YES bid on A at 74c, NO bids on B
assert L.best(la) == 0.76 and L.best(L.ladder({})) == 1.0
assert L.kalshi_ladders(None, {}) == (L.ladder({}), L.ladder({}))
sh, usd, gain = L.old(lb, 0.07)
assert (sh, usd) == (3100.0, 840.0) and near(gain, 1000 * (0.74 - 0.07 * 0.26 * 0.74) + 2000 * (0.73 - 0.07 * 0.27 * 0.73)
                                                + 100 * (0.6 - 0.07 * 0.4 * 0.6))
assert L.old(L.ladder({93: 10, 97: 5}), 0.07) == (0.0, 0.0, 0.0)        # 93c is not an old price
lo, sh_ = L.pm_ladders({"offers": [{"px": {"value": "0.27"}, "qty": "400"}], "bids": [{"px": {"value": "0.25"}, "qty": "100"}]})
assert list(lo) == [0.27, 400.0] and list(sh_) == [0.75, 100.0]         # a bid on the long player = an offer of the short one

# ---- the clocks
s = [(t, 0.26) for t in range(0, 400)] + [(400, 0.30), (401, 0.50), (402, 0.30), (403, 0.60), (404, 0.96), (405, 0.99)]
assert L.clear_time(s) == 404 and L.clear_time(s, 0.99) == 405 and L.clear_time(s[:-2]) is None
assert L.pre_price(s, 404) == 0.26 and L.pre_price(s[380:], 404) == 0.26 and L.pre_price(s[395:], 404) is None
assert L.move_time(s, 0.26, 404) == 403            # the dip back to 30c at 402 was not yet the run
assert L.move_time(s, 0.90, 404) == 404            # a favourite: the run is the moment it reached 95c
assert L.at(s, 401.5) == (402, 0.30) and L.before(s, 401.5) == (401, 0.50) and L.at(s, 999) is None and L.before(s, 0) is None

# ---- the score feed
fs = L.feed_state({"status": "live", "match_status": "2nd_set", "stoppage_status": None, "winner": "", "competitor1_id": "cb",
                   "competitor1_round_scores": [{"score": 3}, {"score": 2}], "competitor2_round_scores": [{"score": 6}, {"score": 1}]},
                  ["ca", "cb"])
assert fs == {"status": "live", "ms": "2nd_set", "stop": "", "winner": "", "score": "6-3 1-2"}, fs
assert not L.feed_over(fs) and L.how_ended(fs) == "unknown"
for st, ms, win, how in (("ended", "retired", "cb", "retired"), ("closed", "", "ca", "finished"), ("closed", "ended", "ca", "finished"),
                         ("cancelled", "", "", "walkover"), ("ended", "defaulted", "ca", "default")):
    f = {"status": st, "ms": ms, "stop": "", "winner": win, "score": ""}
    assert L.feed_over(f) and L.how_ended(f) == how, (st, ms)

# ---- Polymarket US event -> market
PEV = {"slug": "itfwo-beabet-annalp-2026-12-20", "startTime": "2026-12-20T09:00:00Z", "live": False, "ended": False, "score": "",
       "period": "", "eventState": {"updatedAt": "2026-12-20T09:59:00Z"},
       "markets": [{"slug": "aec-itfwo-beabet-annalp-2026-12-20", "sportsMarketType": "tennis_match_winner", "feeCoefficient": 0.11,
                    "status": "MARKET_STATUS_OPEN", "bestBidQuote": {"value": "0.2500"}, "bestAskQuote": {"value": "0.2700"},
                    "marketSides": [{"description": "Bea Beta", "long": True}, {"description": "Ann Alpha", "long": False}]}]}
p = L.pm_parse(PEV)
assert p["slug"] == "aec-itfwo-beabet-annalp-2026-12-20" and p["names"] == ["Bea Beta", "Ann Alpha"] and p["fee"] == 0.11
assert (p["bid"], p["ask"], p["ended"]) == (0.25, 0.27, False) and L.pm_parse({"markets": []}) is None
assert L.pm_parse(dict(PEV, markets=[dict(PEV["markets"][0], bestAskQuote=None, feeCoefficient=None)]))["ask"] is None

# ---------------------------------------------------------------- one day, replayed second by second
BASE = L.ts("2026-12-20T10:00:00Z")
NOW = [BASE]
L.clock = lambda: NOW[0]
T = lambda: NOW[0] - BASE
RET, FIN, OVER = "KXITFWMATCH-26DEC20ALPBET", "KXATPCHALLENGERMATCH-26DEC20GAMDEL", "KXITFMATCH-26DEC20OLDONE"


def event(key, names, comps):
    return {"event_ticker": key, "title": " vs ".join(n.split()[-1] for n in names),
            "markets": [{"ticker": f"{key}-{i}", "yes_sub_title": names[i], "custom_strike": {"tennis_competitor": comps[i]},
                         "status": "active", "result": "", "volume_fp": "1000.00"} for i in (0, 1)]}


EVENTS = {"KXITFWMATCH": [event(RET, ["Ann Alpha", "Bea Beta"], ["ca", "cb"])],
          "KXATPCHALLENGERMATCH": [event(FIN, ["Cy Gamma", "Di Delta"], ["cc", "cd"])],
          "KXITFMATCH": [event(OVER, ["Ed Old", "Flo One"], ["ce", "cf"])]}
MILES = [{"id": i, "start_date": L.iso(BASE - 3600), "details": {"main_game_event_ticker": k, "round": "Final",
                                                                   "tournament_name": tn}}
         for i, k, tn in (("m-ret", RET, "W15 Antalya"), ("m-fin", FIN, "Challenger Test"), ("m-over", OVER, "M15 Old"))]


def feed(mid):
    t = T()
    if mid == "m-ret":   # Ann Alpha leads, takes a medical timeout at 380 and retires; the feed says so at 406
        d = {"competitor1_id": "cb", "competitor1_round_scores": [{"score": 3}, {"score": 2}],
             "competitor2_round_scores": [{"score": 6}, {"score": 1}], "stoppage_status": "medical_timeout" if 380 <= t < 406 else None}
        return dict(d, status="live", match_status="2nd_set", winner="") if t < 406 else dict(d, status="ended", match_status="retired", winner="cb")
    if mid == "m-fin":   # an ordinary finish at 300
        return {"status": "live", "match_status": "2nd_set", "winner": ""} if t < 300 else {"status": "closed", "match_status": "ended", "winner": "cc"}
    return {"status": "closed", "match_status": "", "winner": "ce"}


def kbook(tk):
    t, side = T(), tk[-1]
    if tk.startswith(RET):
        if t >= 420:
            return {}
        if side == "0":   # Ann Alpha's market
            return {"yes_dollars": [["0.7400", "1000"]] if t < 403 else [], "no_dollars": [["0.2400", "500"]]}
        no = [["0.7300", "2000"], ["0.6000", "100"]] if t < 403 else [["0.7300", "1500"], ["0.6000", "100"]] if t < 404 \
            else [["0.6000", "100"]] if t < 406 else [["0.1000", "50"]] if t < 408 else [["0.0300", "10"]]
        return {"yes_dollars": [["0.2400", "300"]] if t < 403 else [], "no_dollars": no}
    if tk.startswith(FIN):
        if side == "0":   # Cy Gamma, the favourite, who wins
            return {"yes_dollars": [["0.9500", "200"]] if t < 299 else [["0.9800", "10"]],
                    "no_dollars": [["0.0400", "100"]] if t < 299 else [["0.0100", "5"]]}
        return {}
    return {"yes_dollars": [["0.5000", "1"]], "no_dollars": [["0.4900", "1"]]}


def trade(t, yes_price, qty, side):
    return {"created_time": L.iso(BASE + int(t)).replace("Z", f".{int(round(t % 1 * 10))}00000Z"), "yes_price_dollars": f"{yes_price:.4f}",
            "count_fp": f"{qty:.2f}", "taker_side": side}


TRADES = {RET + "-1": [trade(406.5, 0.90, 50, "yes"), trade(405.5, 0.40, 100, "yes"), trade(403.2, 0.27, 500, "yes"),
                       trade(399.0, 0.26, 70, "no")],                 # the last one sold the winner, before the run
          RET + "-0": [trade(403.1, 0.74, 1000, "no"),                # NO on Ann Alpha at 26c = buying Bea Beta
                       trade(404.0, 0.74, 20, "yes")]}                # someone still buying the player who retired


def pm_events():
    t = T()
    bid, ask = (0.25, 0.27) if t < 406 else (0.30, 0.45) if t < 408 else (0.50, 0.60) if t < 410 else (0.96, 0.98)
    mk = dict(PEV["markets"][0], bestBidQuote={"value": f"{bid:.4f}"}, bestAskQuote={"value": f"{ask:.4f}"})
    return [dict(PEV, ended=t >= 450, markets=[mk])]


def pm_book():
    t = T()
    td = BASE + t // 30 * 30   # the 30-second cache: a new copy on every half minute
    new = td - BASE >= 410
    md = {"transactTime": L.iso(td), "offers": [{"px": {"value": "0.98"}, "qty": "50"}] if new else
          [{"px": {"value": "0.27"}, "qty": "400"}, {"px": {"value": "0.30"}, "qty": "600"}],
          "bids": [{"px": {"value": "0.25"}, "qty": "100"}],
          "stats": {"sharesTraded": "5000" if new else "4000", "notionalTraded": {"value": "2000" if new else "1500"}}}
    return {"marketData": md}, {"age": str(int(NOW[0] - td))}


CALLS = []


def http(url, timeout=8):
    CALLS.append(url)
    assert url.startswith((L.KALSHI + "/", L.PMUS + "/")), url
    q = url.split("?", 1)[1] if "?" in url else ""
    if url.startswith(L.KALSHI + "/events?"):
        return {"events": EVENTS.get(q.split("series_ticker=")[1].split("&")[0], [])}, {}, 0.0
    if url.startswith(L.KALSHI + "/milestones?"):
        return {"milestones": MILES}, {}, 0.0
    if url.startswith(L.KALSHI + "/live_data/batch?"):
        return {"live_datas": [{"milestone_id": x.split("=")[1], "details": feed(x.split("=")[1])} for x in q.split("&")]}, {}, 0.0
    if url.startswith(L.KALSHI + "/markets/orderbooks?"):
        return {"orderbooks": [{"ticker": x.split("=")[1], "orderbook_fp": kbook(x.split("=")[1])} for x in q.split("&")]}, {}, 0.0
    if url.startswith(L.KALSHI + "/markets/trades?"):
        return {"trades": TRADES.get(q.split("ticker=")[1].split("&")[0], [])}, {}, 0.0
    if url.startswith(L.PMUS + "/v2/leagues/"):
        return {"events": pm_events() if "/leagues/itfwo/" in url else []}, {}, 0.0
    if url.startswith(L.PMUS + "/v1/markets/aec-itfwo-beabet-annalp-2026-12-20/book"):
        b, h = pm_book()
        return b, h, 0.0
    raise AssertionError(url)


L.http = http
board = None
for t in range(0, 531):
    NOW[0] = BASE + t
    if t % 60 == 0:
        assert L.discover(NOW[0])
    L.k_cycle(NOW[0])
    L.pm_cycle(NOW[0])
    if t == 0:
        assert OVER in L.DONE_KEYS and OVER not in L.M     # over before the logger saw it in play: nothing to measure
        assert L.M[RET]["pm"] == {"slug": "aec-itfwo-beabet-annalp-2026-12-20", "league": "itfwo", "long": 1, "fee": 0.11}
        assert L.M[FIN]["pm"] is None
    if t == 100:
        board = L.view(NOW[0])
    if t == 395:
        assert L.M[RET]["feed"]["stop"] == "medical_timeout" and L.M[RET]["sig"]["stop"] == BASE + 380
    if t == 419:
        assert FIN in L.M and L.M[FIN]["end"] == BASE + 300   # written up 2 minutes after its end, not before
    if t == 525:
        assert RET in L.M and L.M[RET]["end"] == BASE + 406 and L.M[RET]["sig"]["pm_feed"] == BASE + 450
assert not L.M and set(L.DONE_KEYS) == {RET, FIN, OVER}

# the live board mid-match: both exchanges' prices to buy each player, in Kalshi's order of the two players
assert board["read_only"] is True and board["running"] and board["pm_running"]
assert board["state"]["tracked"] == 2 and board["state"]["live"] == 2 and board["state"]["pm_matched"] == 1
lv = {x["match"]: x for x in board["live"]}
assert lv["Ann Alpha vs Bea Beta"]["k_ask"] == [0.76, 0.26] and lv["Ann Alpha vs Bea Beta"]["p_ask"] == [0.75, 0.27]
assert lv["Ann Alpha vs Bea Beta"]["score"] == "6-3 1-2" and lv["Cy Gamma vs Di Delta"]["p_ask"] is None

# every-second polling while in play; the Polymarket US league list every 2 s and its book every 15 s
books = [u for u in CALLS if "/markets/orderbooks?" in u]
assert 525 <= len(books) <= 531, len(books)
assert all("?_=" not in u and "&_=" not in u for u in CALLS)       # the 30-second cache is never side-stepped
itf = [u for u in CALLS if "/leagues/itfwo/" in u]
assert 255 <= len(itf) <= 270, len(itf)
assert 30 <= len([u for u in CALLS if u.endswith("/book")]) <= 36
assert len([u for u in CALLS if "/leagues/atp/" in u]) <= 6        # no match of ours there: every 2 minutes

rows = {r["key"]: r for r in L.load_rows()}
assert set(rows) == {RET, FIN}, set(rows)
r = rows[RET]
assert (r["how"], r["surprise"], r["winner"], r["loser"], r["score"]) == ("retired", "1", "Bea Beta", "Ann Alpha", "6-3 1-2"), r
assert (r["tour"], r["tournament"], r["round"], r["pm_slug"]) == ("ITF Women", "W15 Antalya", "Final", "aec-itfwo-beabet-annalp-2026-12-20")
# the clocks: Kalshi's price ran first (404), the score feed spoke 2 s later, Polymarket US moved with the feed
assert (r["pre"], r["first"], float(r["t0"])) == ("0.26", "kalshi price", BASE + 404), r
assert [r[c] for c in ("k_move", "k_clear", "k_done", "feed", "stop_lead", "p_move", "p_clear", "pm_feed")] == \
    ["0.0", "4.0", "16.0", "2.0", "24.0", "2.0", "6.0", "46.0"], r
# Kalshi: 1,500 at 27c and 100 at 40c were on offer the second before the run
assert (r["k_pool_sh"], r["k_pool_usd"]) == ("1600.0", "445.0") and near(r["k_pool_gain"], 1500 * (0.73 - 0.07 * 0.27 * 0.73) + 58.32)
# when the feed spoke, 50 shares at 90c were left for 2 more seconds
assert (r["k_feed_left"], r["k_usd_0"]) == ("2.0", "45.0") and near(r["k_gain_0"], 4.685) and near(r["k_gain_1"], 4.685)
assert (r["k_gain_2"], r["k_gain_5"]) == ("0.0", "0.0")
# the tape: four taker buys of the winner under 93c in the run (the sale and the buy of the loser are left out)
assert (r["k_taken_sh"], r["k_taken_usd"]) == ("1650.0", "480.0"), r
assert near(r["k_taken_gain"], 500 * 0.716203 + 1000 * 0.726532 + 58.32 + 4.685, 0.02) and near(r["k_taken_after_feed"], 4.685)
# Polymarket US: its old price outlived Kalshi's move by 6 s and the feed by 4 s; the book is the cached one from 390
assert [r[c] for c in ("p_pre", "p_res", "p_feed_left", "p_kmove_left")] == ["0.27", "2.0", "4.0", "6.0"], r
assert (r["p_pool_sh"], r["p_pool_usd"], r["p_pool_age"]) == ("1000.0", "288.0", "16.0"), r
assert near(r["p_pool_gain"], 400 * (0.73 - 0.11 * 0.27 * 0.73) + 600 * (0.70 - 0.11 * 0.30 * 0.70))
assert (r["p_traded_sh"], r["p_traded_usd"]) == ("1000.0", "500.0") and r["note"] == ""
# the snapshots around it are kept
with gzip.open(os.path.join(L.WINDOWS, r["window"]), "rt", encoding="utf-8") as f:
    w = json.load(f)
assert w["winner"] == 1 and w["names"] == ["Ann Alpha", "Bea Beta"] and w["row"]["key"] == RET and len(w["trades"]) == 6
ks = w["kalshi"]
assert ks[0][0] == BASE + 404 - 180 and ks[-1][0] == BASE + 526 and len(ks[0]) == 3 and len(ks[1]) == 1   # unchanged = time only
assert [x for x in ks if x[0] == BASE + 406][0][2] == [0.9, 50.0]
assert [x[1:] for x in w["pm_top"] if x[0] == BASE + 406] == [[0.3, 0.45]] and len(w["pm_books"]) >= 3
assert any(x[1:3] == ["ended", "retired"] for x in w["feed_log"])

# the ordinary finish: one row, no snapshots, clocks are the feed and Kalshi's book at 99c
r2 = rows[FIN]
assert (r2["how"], r2["surprise"], r2["winner"], r2["pre"], r2["first"], r2["k_done"], r2["feed"]) == \
    ("finished", "0", "Cy Gamma", "0.96", "kalshi price", "0.0", "1.0"), r2
assert r2["window"] == "" and r2["k_pool_sh"] == "" and r2["pm_slug"] == "" and not os.path.exists(os.path.join(L.WINDOWS, "x"))

# ---- the tab's numbers
v = L.view(NOW[0])
assert v["counts"] == {"matches": 2, "retired": 1, "surprise": 1, "retired_surprise": 1} and v["live"] == []
assert [x["key"] for x in v["rows"]] == [RET] and v["since"] == r2["ended_at"]
a = v["retired"]
assert (a["n"], a["with_feed"], a["feed_lag"], a["feed_first"], a["k_secs"], a["k_left"], a["k_left_2"]) == (1, 1, 2.0, 0, 4.0, 1, 0), a
assert (a["pm"], a["p_feed_left"], a["p_left"], a["p_kmove_left"], a["p_after_k"]) == (1, 4.0, 1, 6.0, 1), a
assert near(a["k_gain_0"], 4.685) and a["k_gain_2"] == 0.0 and near(a["k_taken_after_feed"], 4.685) and a["k_pool_gain"] > 1100
assert v["other"]["n"] == 0 and v["other"]["feed_lag"] is None
json.dumps(v, allow_nan=False)

# ---- state survives a restart: finished matches are not picked up again
L.save_state()
L.DONE_KEYS.clear()
L.load_state()
assert set(L.DONE_KEYS) == {RET, FIN, OVER}
NOW[0] = BASE + 540
assert L.discover(NOW[0]) and not L.M

# ---- a write-up without a winner or without a record is a row with a note, not a crash
m = {"key": "K", "names": ["A A", "B B"], "comp": ["x", "y"], "tk": ["K-0", "K-1"], "tour": "ITF Men", "tournament": "", "round": "",
     "feed": {"status": "closed", "ms": "", "stop": "", "winner": "", "score": ""}, "sig": {"feed": BASE}, "end": BASE, "result": ["", ""],
     "k": [], "p": [], "pb": [], "pm": None, "vol": 0, "feed_log": []}
row, win = L.analyse(m, trades=lambda *a: [])
assert row["note"] == "no winner seen" and win is None
m["feed"]["winner"] = "y"
m["k"] = [(BASE - 5 + i, L.ladder({50: 10}), L.ladder({99: 1})) for i in range(5)]
row, win = L.analyse(m, trades=lambda *a: [])
assert row["winner"] == "B B" and row["note"] == "the record starts after the price had moved" and win is None

# ---- kill switch
open(L.KILL, "w").close()
n = len(CALLS)
assert L.k_cycle(NOW[0]) is False and L.pm_cycle(NOW[0]) is False and L.discover(NOW[0]) is False
assert len(CALLS) == n and L.STATE["off"] is True and L.view(NOW[0])["running"] is False
os.remove(L.KILL)
print("ok")
