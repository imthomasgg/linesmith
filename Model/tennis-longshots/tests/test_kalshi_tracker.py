"""Offline test for kalshi_tracker (fake API, temp files)."""
import os, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import kalshi_tracker as K

tmp = tempfile.mkdtemp()
import json
K.CSV, K.LOG, K.FX = os.path.join(tmp, "b.csv"), os.path.join(tmp, "l.log"), os.path.join(tmp, "fx.json")
now = time.time()
start = now - 3600
iso = K.iso
json.dump({"fixtures": [{"participant1Name": "Alpha", "participant2Name": "Beta", "startTime": iso(start)}]}, open(K.FX, "w"))


def tr(i, u, side, yp, c):
    return {"trade_id": f"t{i}", "created_time": iso(u), "taker_side": side, "yes_price_dollars": str(yp), "count_fp": str(c)}


STATE = {"open": True, "vol": "1", "A": [], "B": [], "result": None}
# seed: 30 small orders, pre-match price of A = 0.25 (A is the dog)
for i in range(30):
    STATE["A"].append(tr(f"a{i}", start - 3600 + i * 60, "yes", 0.25, 40))
    STATE["B"].append(tr(f"b{i}", start - 3600 + i * 60 + 1, "yes", 0.75, 40))


def market(t, name):
    return {"ticker": t, "event_ticker": "EV1", "yes_sub_title": name, "occurrence_datetime": iso(start),
            "expected_expiration_time": iso(start), "volume_fp": STATE["vol"], "result": STATE["result"] or ""}


def fake_get(path):
    if path.startswith("/markets?series_ticker=KXITFMATCH"):
        if STATE.get("list_fails"):
            return None  # get() gave up after its retries
        return {"markets": [market("EV1-A", "Alpha"), market("EV1-B", "Beta")] if STATE["open"] else [], "cursor": ""}
    if path.startswith("/markets?"):
        return {"markets": [], "cursor": ""}
    if path.startswith("/markets/trades"):
        t = "A" if "EV1-A" in path else "B"
        return {"trades": list(reversed(STATE[t])), "cursor": ""}
    if path.startswith("/markets/EV1-"):
        t = path.split("/")[-1]
        return {"market": {"ticker": t, "result": ("yes" if t == "EV1-A" else "no") if STATE["result"] else ""}}
    raise AssertionError(path)


K.get = fake_get
T = K.Tracker()
T.cycle()
assert T.rows == [], T.rows  # seeding flags nothing
# one cycle where the market list request fails: the markets must not be treated as closed and forgotten
# (they would be seeded again next cycle, and an order placed meanwhile would be seeded, not flagged)
STATE["list_fails"] = True
T.cycle()
STATE["list_fails"] = False
assert set(T.mk) == {"EV1-A", "EV1-B"} and all(m["open"] for m in T.mk.values()), T.mk.keys()
# in-play: a $1,200 order buying "no" on B (= backing Alpha, the dog), then a dog buy 40 s later at 0.33 on A
STATE["B"].append(tr("big", now - 100, "no", 0.70, 4000))  # paid 0.30 * 4000 = $1,200
STATE["A"].append(tr("nxt", now - 60, "yes", 0.33, 10))
STATE["vol"] = "2"
T.cycle()
assert len(T.rows) == 1, T.rows
r = T.rows[0]
assert r["side"] == "dog" and r["player"] == "Alpha" and r["opponent"] == "Beta", r
assert r["in_play_est"] == "1" and r["first_of_match"] == "1" and "$1,000+" in r["rule"] and "10x median" in r["rule"], r
assert abs(float(r["price"]) - 0.30) < 1e-9 and abs(float(r["pre_price"]) - 0.25) < 1e-9, r
assert abs(float(r["next_price"]) - 0.33) < 1e-9, r
# market closes, Alpha wins
STATE["open"], STATE["result"] = False, True
T.cycle()
r = K.Tracker().rows[0]
assert r["result"] == "won", r
c = 0.33 + 0.07 * 0.33 * 0.67
assert abs(float(r["pl_next"]) - (1 - c) / c) < 1e-3, r
print("ALL OK")

# an order under 5 s old waits for the next cycle; it must still be read then, even if no later trade moves the volume
K.CSV = os.path.join(tmp, "b2.csv")
STATE["open"], STATE["result"] = True, None
T = K.Tracker()
T.cycle()  # seed
STATE["A"].append(tr("young", time.time() - 2, "yes", 0.40, 3000))  # $1,200, about 2 s old at the next cycle
STATE["vol"] = "3"
T.cycle()
assert T.rows == [], T.rows  # too fresh this cycle
time.sleep(3.5)
T.cycle()  # same volume as last cycle
assert len(T.rows) == 1 and abs(T.rows[0]["usd"] - 1200) < 1e-6, T.rows
print("ALL OK (fresh order read next cycle)")
