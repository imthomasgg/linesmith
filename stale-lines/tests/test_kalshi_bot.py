"""Offline test for the Kalshi paper bot (fake Kalshi API and fake scanner quotes, temp files). Paper only."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.LOG = os.path.join(tmp, "l.log")
import kalshi_bot as K
K.ORDERS, K.ACTIONS, K.KILL = (os.path.join(tmp, f) for f in ("o.csv", "a.jsonl", "KILL"))
K.BANKROLL = 10000.0

# the bot never writes to Kalshi: no POST / DELETE, no auth headers, no credentials
src = open(K.__file__.replace(".pyc", ".py")).read()
for bad in ("method=", "POST", "DELETE", "KALSHI-ACCESS", "private_key", "Authorization"):
    assert bad not in src, bad

# fees and pricing
assert K.fee(0.50, 1) == 0.02 and K.fee(0.50, 100) == 1.75 and K.fee(0.50, 100, K.MAKER) == 0.44
assert K.fee(0.5, 0) == 0
lim = K.limit_price(0.60)
assert lim == 0.56 and K.ev(0.60, lim) >= 0.03 > K.ev(0.60, lim + 0.01), lim
assert K.limit_price(0.01) is None
assert abs(K.kelly(0.6, 0.5) - 0.2) < 1e-9 and K.kelly(0.4, 0.5) == 0

# team names: Kalshi city names vs Odds API full names
assert K.team_match("Los Angeles L", "Los Angeles Lakers") and not K.team_match("Los Angeles C", "Los Angeles Lakers")
assert K.team_match("Portland", "Portland Trail Blazers") and K.team_match("UC Irvine", "UC Irvine Anteaters")
assert K.team_match("St. John's", "St. John's Red Storm") and not K.team_match("Michigan State", "Michigan Wolverines")
assert K.et_day("2026-12-16T03:00:00Z") == "26DEC15"  # 10 PM ET game keeps its ET date

NOW = S.ts("2026-12-15T18:00:00Z")
UP = "2026-12-15T17:58:00Z"
TIP = "2026-12-16T03:00:00Z"
ev = {"id": "o1", "commence_time": TIP, "home_team": "Portland Trail Blazers", "away_team": "Denver Nuggets"}


def pin(h2h, spread, total):
    q = {("h2h", "", "Denver Nuggets", None): (h2h[0], NOW - 60), ("h2h", "", "Portland Trail Blazers", None): (h2h[1], NOW - 60),
         ("spreads", "", "Denver Nuggets", -spread[0]): (spread[1], NOW - 60),
         ("spreads", "", "Portland Trail Blazers", spread[0]): (spread[2], NOW - 60),
         ("totals", "", "Over", total[0]): (total[1], NOW - 60), ("totals", "", "Under", total[0]): (total[2], NOW - 60)}
    return {"pinnacle": q, "_links": {}, "_pages": {}}


def mk(series, suf, code, sub, ya, na, strike=None, size=500, bsize=500):
    m = {"ticker": f"{series}-{suf}-{code}", "event_ticker": f"{series}-{suf}", "yes_sub_title": sub,
         "yes_ask_dollars": f"{ya:.4f}", "no_ask_dollars": f"{na:.4f}", "yes_ask_size_fp": f"{size}",
         "yes_bid_size_fp": f"{bsize}"}
    if strike is not None:
        m["floor_strike"] = strike
    return m


SUF = "26DEC15DENPOR"
# Pinnacle: Denver -200 / Portland +180 (fair Denver ~65.5%); Denver -6.5 -105/-105 (50%); total 230.5 -110/-110
q = pin((-200, 180), (6.5, -105, -105), (230.5, -110, -110))
kalshi = {
    "KXNBAGAME": [mk("KXNBAGAME", SUF, "DEN", "Denver", 0.60, 0.41), mk("KXNBAGAME", SUF, "POR", "Portland", 0.40, 0.61),
                  mk("KXNBAGAME", "26DEC15SASCLE", "SAS", "San Antonio", 0.5, 0.5),
                  mk("KXNBAGAME", "26DEC15SASCLE", "CLE", "Cleveland", 0.5, 0.5)],
    # Denver wins by over 6.5 at 45c: fair 50% -> +7.4% after fee -> order. Under 230.5 (NO) at 48c -> +0.4%: nothing
    "KXNBASPREAD": [mk("KXNBASPREAD", SUF, "DEN7", "Denver wins by over 6.5 points", 0.45, 0.56, 6.5, size=30),
                    mk("KXNBASPREAD", SUF, "DEN5", "Denver wins by over 4.5 points", 0.30, 0.71, 4.5)],  # no sharp line
    "KXNBATOTAL": [mk("KXNBATOTAL", SUF, "231", "Over 230.5 points", 0.53, 0.48, 230.5)],
}
calls = []
BOOK = {"KXNBASPREAD-26DEC15DENPOR-DEN7": {"orderbook_fp": {"no_dollars": [["0.5000", "100"], ["0.5500", "30"]],
                                                            "yes_dollars": [["0.4000", "100"]]}},
        "KXNBAGAME-26DEC15DENPOR-DEN": {"orderbook_fp": {"no_dollars": [["0.4000", "1000"]], "yes_dollars": []}}}
TRADES = {"KXNBASPREAD-26DEC15DENPOR-DEN7": []}
MARKET = {}


def fake_kget(path):
    calls.append(path)
    if path.endswith("/orderbook"):
        return BOOK.get(path.split("/")[2])
    if path.startswith("/markets/trades"):
        t = path.split("ticker=")[1].split("&")[0]
        return {"trades": TRADES.get(t, []), "cursor": ""}
    if path.startswith("/markets/"):
        return {"market": MARKET.get(path.split("/")[2], {})}
    raise AssertionError(path)


K.kget = fake_kget
batch = [(ev, "NBA", "game", q)]
c = K.candidates(batch, kalshi, NOW)
got = {(x["m"]["ticker"], x["side"]): x for x in c}
assert ("KXNBASPREAD-26DEC15DENPOR-DEN7", "yes") in got, got.keys()
assert all(t[0] != "KXNBATOTAL-26DEC15DENPOR-231" for t in got), got.keys()
x = got[("KXNBASPREAD-26DEC15DENPOR-DEN7", "yes")]
assert x["key"] == ("spreads", "", "Denver Nuggets", -6.5) and abs(x["fair"] - 0.5) < 1e-9, x
# the NO side of the spread maps to Portland +6.5 (fair 50%, NO ask 56c: no edge)
assert K.keys(kalshi["KXNBASPREAD"][0], "spreads", {"DEN": "Denver Nuggets", "POR": "Portland Trail Blazers"}, {})["no"] \
    == ("spreads", "", "Portland Trail Blazers", 6.5)
# Denver ML at 60c vs fair ~65.5%: +7%; Portland NO at 61c is the same play (Denver ML) at a worse price
assert ("KXNBAGAME-26DEC15DENPOR-DEN", "yes") in got

placed = K.run(batch, NOW, kalshi)
rows = K.load()
assert len([r for r in placed if r["status"] != "blocked"]) == 2, placed
sp = rows["KXNBASPREAD-26DEC15DENPOR-DEN7|yes"]
lim = K.limit_price(0.5)
assert float(sp["limit"]) == lim == 0.46, sp["limit"]
# quarter Kelly at the limit cost of a 10,000 bankroll, then capped by the 5% per-game cap shared with the ML order
k = 0.25 * K.kelly(0.5, K.cost1(lim))
assert abs(float(sp["kelly"]) - round(k, 4)) < 1e-9
# book: 30 at 45c (taken, taker fee), next 50c is above the 46c limit: the rest rests at 46c
assert int(sp["taker_qty"]) == int(sp["filled"]) == 30 < int(sp["qty"]), sp
assert sp["status"] == "resting" and float(sp["cost"]) == round(30 * 0.45 + K.fee(0.45, 30), 2), sp
ml = rows["KXNBAGAME-26DEC15DENPOR-DEN|yes"]
assert ml["status"] == "filled" and int(ml["taker_qty"]) == int(ml["qty"]) > 0, ml
assert float(ml["cost"]) == round(0.60 * int(ml["qty"]) + K.fee(0.60, int(ml["qty"])), 2)
expo = float(ml["cost"]) + int(sp["qty"]) * K.cost1(0.46)
assert expo <= 0.05 * K.BANKROLL + 1e-6, expo
assert "Portland" not in json.dumps([r["pick"] for r in rows.values()])  # Portland NO = Denver ML: one order a play

# second poll, 5 min later: a taker sells 10 YES at 45c into our 46c bid -> resting fill at the limit, maker fee
TRADES["KXNBASPREAD-26DEC15DENPOR-DEN7"] = [
    {"created_time": "2026-12-15T18:02:00Z", "count_fp": "10.00", "yes_price_dollars": "0.4500", "no_price_dollars": "0.5500", "taker_side": "no"},
    {"created_time": "2026-12-15T18:03:00Z", "count_fp": "50.00", "yes_price_dollars": "0.4600", "no_price_dollars": "0.5400", "taker_side": "yes"},
    {"created_time": "2026-12-15T18:04:00Z", "count_fp": "50.00", "yes_price_dollars": "0.4800", "no_price_dollars": "0.5200", "taker_side": "no"}]
K.run(batch, NOW + 300, kalshi)
sp = K.load()["KXNBASPREAD-26DEC15DENPOR-DEN7|yes"]
assert int(sp["maker_qty"]) == min(10, int(sp["qty"]) - 30) and int(sp["filled"]) == 30 + int(sp["maker_qty"]), sp
n = int(sp["maker_qty"])
assert abs(float(sp["cost"]) - round(round(30 * 0.45 + K.fee(0.45, 30), 2) + n * 0.46 + K.fee(0.46, n, K.MAKER), 2)) < 1e-9

# third poll: Pinnacle moves to Denver -6.5 +105 / -115 (fair ~47.5%): the limit drops
TRADES["KXNBASPREAD-26DEC15DENPOR-DEN7"] = []
q2 = pin((-200, 180), (6.5, 105, -125), (230.5, -110, -110))
K.run([(ev, "NBA", "game", q2)], NOW + 600, kalshi)
sp = K.load()["KXNBASPREAD-26DEC15DENPOR-DEN7|yes"]
f2 = S.fair(q2["pinnacle"], ("spreads", "", "Denver Nuggets", -6.5))
assert float(sp["limit"]) == K.limit_price(f2) < 0.46 and abs(float(sp["close_fair"]) - round(f2, 4)) < 1e-9, sp

# at the start: the rest is cancelled; CLV uses the last fair before the start
K.run([], S.ts(TIP) + 60, kalshi)
sp = K.load()["KXNBASPREAD-26DEC15DENPOR-DEN7|yes"]
assert sp["status"] == "cancelled at start" and float(sp["clv"]) == round(100 * (float(sp["close_fair"]) / float(sp["avg_cost"]) - 1), 2)

# graded from Kalshi's settlement 2 h+ after the start: Denver won by 3, so the ML wins and the -6.5 spread loses
MARKET["KXNBASPREAD-26DEC15DENPOR-DEN7"] = {"status": "finalized", "result": "no"}
MARKET["KXNBAGAME-26DEC15DENPOR-DEN"] = {"status": "finalized", "result": "yes"}
K.run([], S.ts(TIP) + 3 * 3600, kalshi)
rows = K.load()
sp, ml = rows["KXNBASPREAD-26DEC15DENPOR-DEN7|yes"], rows["KXNBAGAME-26DEC15DENPOR-DEN|yes"]
assert sp["result"] == "loss" and float(sp["profit"]) == -float(sp["cost"]), sp
assert ml["result"] == "win" and abs(float(ml["profit"]) - (int(ml["filled"]) - float(ml["cost"]))) < 1e-9, ml

# kill switch: no new orders (blocked and logged), resting orders cancelled
ev2 = dict(ev, id="o2", commence_time="2026-12-16T00:30:00Z", home_team="Cleveland Cavaliers", away_team="San Antonio Spurs")
k2 = {"KXNBAGAME": [mk("KXNBAGAME", "26DEC15SASCLE", "SAS", "San Antonio", 0.30, 0.71),
                    mk("KXNBAGAME", "26DEC15SASCLE", "CLE", "Cleveland", 0.71, 0.30)]}
q3 = {"pinnacle": {("h2h", "", "San Antonio Spurs", None): (170, NOW), ("h2h", "", "Cleveland Cavaliers", None): (-190, NOW)}}
# paused (kill switch on): nothing placed or logged as blocked, no Kalshi calls for new plays, resting order cancelled
rows = K.load()
rows["rest"] = dict(rows["KXNBAGAME-26DEC15DENPOR-DEN|yes"], id="rest", event_id="o2", commence="2026-12-16T00:30:00Z",
                    status="resting", qty=20, filled=0, taker_qty=0, maker_qty=0, cost=0.0, avg_cost="", result="",
                    profit="", graded_at="", limit=0.30, last_check=S.iso(NOW - 60))
K.save(rows)
assert K.set_kill(True)
calls.clear()
n0 = len(K.load())
p = K.run([(ev2, "NBA", "game", q3)], NOW, k2)
rows = K.load()
assert p == [] and len(rows) == n0 and not [r for r in rows.values() if r["note"] == "kill switch" and r["status"] == "blocked"], p
assert rows["rest"]["status"] == "cancelled" and rows["rest"]["note"] == "kill switch", rows["rest"]
assert not [c for c in calls if "orderbook" in c], calls
assert not K.set_kill(False)
# live again: the same play is now placed
p = K.run([(ev2, "NBA", "game", q3)], NOW, k2)
assert [r for r in p if r["status"] != "blocked"], p
acts = [json.loads(x) for x in open(K.ACTIONS)]
assert {a["action"] for a in acts} >= {"place", "fill", "reprice", "cancel", "grade"}, {a["action"] for a in acts}

# daily loss limit: a 1,200 loss settled in the last 24 h (over 10% of 10,000) blocks new orders
rows = K.load()
rows["x"] = dict(rows["KXNBAGAME-26DEC15DENPOR-DEN|yes"], id="x", result="loss", profit=-1200.0, graded_at=S.iso(NOW + 3600))
K.save(rows)
rk = K.risk(K.load(), NOW + 7200)
assert rk["daily_stop"] and not K.risk(K.load(), NOW + 3600 + 90000)["daily_stop"]
c0 = K.candidates([(ev2, "NBA", "game", q3)], k2, NOW)[0]
b = K.place(K.load(), dict(c0, m=dict(c0["m"], ticker="KXNBAGAME-TEST-BLOCK")), rk, NOW + 7200, book=[])
assert b["status"] == "blocked" and b["note"] == "daily loss limit", b
assert json.loads(open(K.ACTIONS).readlines()[-1])["action"] == "block"

# ---- more markets (Thomas, 2026-12-16)
# soccer: loose one-word names, the draw market is no team, 3-way devig, NO = the other two outcomes
assert K.team_match("Bilbao", "Athletic Bilbao", loose=True) and not K.team_match("Bilbao", "Athletic Bilbao")
assert not K.team_match("City", "Manchester City", loose=True) and K.team_match("Inter", "Inter Milan", loose=True)
SEV = {"id": "s1", "commence_time": "2026-12-16T20:00:00Z", "home_team": "Athletic Bilbao", "away_team": "Real Madrid"}
sq = {"pinnacle": {("h2h", "", "Athletic Bilbao", None): (250, NOW), ("h2h", "", "Real Madrid", None): (110, NOW),
                   ("h2h", "", "Draw", None): (260, NOW),
                   ("totals", "", "Over", 2.5): (-120, NOW), ("totals", "", "Under", 2.5): (100, NOW)},
      "_links": {}, "_pages": {}}
f3 = {k[2]: K.fair(sq["pinnacle"], k, NOW) for k in sq["pinnacle"] if k[0] == "h2h"}
assert abs(sum(f3.values()) - 1) < 1e-6 and f3["Real Madrid"] > f3["Athletic Bilbao"] > f3["Draw"], f3
assert abs(K.fair(sq["pinnacle"], ("h2h", "", "Not Real Madrid", None), NOW) - (1 - f3["Real Madrid"])) < 1e-9
SS = "26DEC16RMABIL"
ks = {"KXLALIGAGAME": [mk("KXLALIGAGAME", SS, "RMA", "Real Madrid", 0.40, 0.62), mk("KXLALIGAGAME", SS, "BIL", "Bilbao", 0.20, 0.82),
                       mk("KXLALIGAGAME", SS, "TIE", "Tie", 0.10, 0.92)],
      "KXLALIGATOTAL": [mk("KXLALIGATOTAL", SS, "3", "Over 2.5 goals scored", 0.47, 0.55, 2.5),
                        mk("KXLALIGATOTAL", SS, "4", "Over 3.5 goals scored", 0.24, 0.78, 3.5)]}
assert K.games_index(ks["KXLALIGAGAME"])[SS] == {"RMA": "Real Madrid", "BIL": "Bilbao"}
cs = {(x["m"]["ticker"], x["side"]): x for x in K.candidates([(SEV, "La Liga", "game", sq)], ks, NOW)}
# Real Madrid at 40c (fair ~46%) and Over 2.5 at 47c (fair ~52%) clear 3%; a 10c draw at ~26% fair is past MAX_EV
assert set(cs) == {("KXLALIGAGAME-26DEC16RMABIL-RMA", "yes"), ("KXLALIGATOTAL-26DEC16RMABIL-3", "yes")}, set(cs)
assert K.keys(ks["KXLALIGAGAME"][2], "h2h3", {}, {})["no"] == ("h2h", "", "Not Draw", None)
# Over 3.5 has no Pinnacle main line: Pinnacle's alternate totals price it once cached
K.ALT_CACHE["s1"] = (NOW, {("totals", "", "Over", 3.5): (240, NOW), ("totals", "", "Under", 3.5): (-300, NOW),
                           ("totals", "", "Over", 2.5): (900, NOW), ("totals", "", "Under", 2.5): (-2000, NOW)})
cs = {(x["m"]["ticker"], x["side"]): x for x in K.candidates([(SEV, "La Liga", "game", sq)], ks, NOW)}
assert ("KXLALIGATOTAL-26DEC16RMABIL-4", "yes") in cs, set(cs)
assert abs(cs[("KXLALIGATOTAL-26DEC16RMABIL-3", "yes")]["fair"] - S.fair(sq["pinnacle"], ("totals", "", "Over", 2.5))) < 1e-9  # main wins
K.ALT_CACHE.clear()

# UFC / tennis: one series of head-to-head markets named by the fighter, matched a day either side
UEV = {"id": "u1", "commence_time": "2026-12-20T04:30:00Z", "home_team": "Israel Adesanya", "away_team": "Roman Kopylov"}
uk = {"KXUFCFIGHT": [mk("KXUFCFIGHT", "26DEC19ADEKOP", "ADE", "Israel Adesanya", 0.45, 0.57),
                     mk("KXUFCFIGHT", "26DEC19ADEKOP", "KOP", "Roman Kopylov", 0.57, 0.45)]}
uq = {"pinnacle": {("h2h", "", "Israel Adesanya", None): (-130, NOW), ("h2h", "", "Roman Kopylov", None): (110, NOW)}}
cu = {(x["m"]["ticker"], x["side"]) for x in K.candidates([(UEV, "UFC", "game", uq)], uk, NOW)}
assert cu == {("KXUFCFIGHT-26DEC19ADEKOP-ADE", "yes"), ("KXUFCFIGHT-26DEC19ADEKOP-KOP", "no")}, cu
assert K.game_series("UFC") == {"KXUFCFIGHT": "h2h"} and K.game_series("EPL")["KXEPLGAME"] == "h2h3"

v = K.view(NOW)
assert v["paper"] and v["summary"]["graded"] == 3 and v["orders"], v["summary"]
# breakdown by market, side, fill and price: every filled order lands once in each, totals match the summary
for k in ("by_market", "by_side", "by_fill", "by_price"):
    assert sum(x["n"] for x in v[k]) == v["summary"]["filled"], (k, v[k])
    assert sum(x["graded"] for x in v[k]) == v["summary"]["graded"], (k, v[k])
    assert abs(sum(x["pl"] for x in v[k]) - v["summary"]["pl"]) < 0.02, (k, v[k])
assert all(x["sport"] and x["market"] for x in v["by_market"]), v["by_market"]
assert {x["group"] for x in v["by_side"]} <= {"YES", "NO"}
assert K.fill_type({"taker_qty": "3", "filled": "3"}) == "Taker only"
assert K.fill_type({"taker_qty": "0", "filled": "4"}) == "Resting only"
assert K.fill_type({"taker_qty": "2", "filled": "5"}) == "Taker + resting"
assert K.price_band({"avg_cost": "0.55", "limit": "0.5"}) == "40–60¢" and K.price_band({"avg_cost": "", "limit": "0.12"}) == "Under 20¢"
json.dumps(v)

# reset: only while paused; moves both logs into the archive (nothing deleted), bankroll back to the start
assert os.path.exists(K.ORDERS) and os.path.exists(K.ACTIONS)
try:
    K.reset(NOW)
    raise AssertionError("reset ran with the kill switch off")
except RuntimeError:
    pass
K.set_kill(True)
n_before = len(K.load())
dest = K.reset(NOW)
assert dest.startswith(K.ARCHIVE) and sorted(os.listdir(dest)) == sorted(os.path.basename(x) for x in (K.ORDERS, K.ACTIONS))
assert not os.path.exists(K.ORDERS) and not os.path.exists(K.ACTIONS) and K.load() == {}
rk = K.risk(K.load(), NOW)
assert rk["bankroll"] == K.BANKROLL and rk["pl"] == 0 and rk["open_exposure"] == 0 and rk["killed"], rk
assert len(list(K.csv.DictReader(open(os.path.join(dest, os.path.basename(K.ORDERS)), encoding="utf-8")))) == n_before
# a paused run after the reset writes nothing
assert K.run([(ev2, "NBA", "game", q3)], NOW, k2) == [] and not os.path.exists(K.ORDERS)
v = K.view(NOW)
assert v["summary"]["orders"] == 0 and v["risk"]["bankroll"] == K.BANKROLL and v["risk"]["killed"], v["summary"]
K.set_kill(False)

# resting fills count each trade once: only trades after the last check and up to now. Kalshi's min_ts / max_ts are
# whole seconds, so a trade can come back in two windows (the fake here ignores them: it returns every trade)
TRADES["KXT-1"] = [{"created_time": S.iso(NOW - 30), "count_fp": "10.00", "yes_price_dollars": "0.4500", "taker_side": "no"},
                   {"created_time": S.iso(NOW + 100), "count_fp": "10.00", "yes_price_dollars": "0.4500", "taker_side": "no"}]
rt = {"id": "t", "ticker": "KXT-1", "side": "yes", "limit": 0.46, "qty": 50, "filled": 0, "maker_qty": 0, "cost": 0.0,
      "fees": 0.0, "last_check": S.iso(NOW)}
assert K.fill_resting(rt, NOW + 300.7, NOW + 300.7) and rt["filled"] == 10 and rt["last_check"] == S.iso(NOW + 300), rt
assert f"max_ts={int(NOW) + 301}" in calls[-1], calls[-1]  # asks Kalshi for everything through the window's last second
assert K.fill_resting(rt, NOW + 600, NOW + 600) and rt["filled"] == 10, rt  # the same trade is not counted again

# a void pays each side its own settlement value: Kalshi's settlement_value is the YES side's, NO gets 1 - it
MARKET["KXV-1"] = {"status": "finalized", "result": "void", "settlement_value_dollars": "0.3000"}
vr = {s: {"id": s, "ticker": "KXV-1", "side": s, "status": "filled", "filled": 10, "cost": 5.0, "avg_cost": 0.5,
          "commence": S.iso(NOW - 3 * 3600), "result": "", "graded_at": ""} for s in ("yes", "no")}
assert K.grade(vr, NOW) == 2
assert (vr["yes"]["result"], vr["yes"]["payout"], vr["yes"]["profit"]) == ("void", 3.0, -2.0), vr["yes"]
assert (vr["no"]["result"], vr["no"]["payout"], vr["no"]["profit"]) == ("void", 7.0, 2.0), vr["no"]
print("ok")
