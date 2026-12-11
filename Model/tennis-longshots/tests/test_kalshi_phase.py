"""Offline test: pre-match vs in-play uses OddsPapi's start, not Kalshi's (usually hours late) time."""
import json, os, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import kalshi_tracker as K

tmp = tempfile.mkdtemp()
K.CSV, K.LOG, K.FX = (os.path.join(tmp, n) for n in ("b.csv", "l.log", "fx.json"))
now = time.time(); iso = K.iso
kal = now + 5 * 3600  # Kalshi says the match starts in 5 h ...
FIX = [{"participant1Name": "Storck, Alpha", "participant2Name": "Beta Peliwo", "startTime": iso(now - 3 * 3600)}]


def write_fx():
    json.dump({"at": iso(now), "fixtures": FIX}, open(K.FX, "w"))
    os.utime(K.FX, (time.time() + len(FIX[0]), time.time() + len(FIX[0])))  # force a new mtime


write_fx()
# ... but OddsPapi scheduled it 3 h ago: an order 1 h ago is in play
s, src = K.match_start("Alpha Storck", "Beta Peliwo", kal)
assert src == "oddspapi_sched" and abs(s - (now - 3 * 3600)) < 1, (s, src)
assert K.phase(now - 3600, s, src) == "1"
# names in the other order also match
assert K.match_start("Beta Peliwo", "Alpha Storck", kal)[1] == "oddspapi_sched"
# no fixture for the pair: unknown, not pre-match
s2, src2 = K.match_start("Gamma Xu", "Delta Yi", kal)
assert src2 == "kalshi" and K.phase(now - 3600, s2, src2) == "?"
# order before OddsPapi's scheduled start is pre-match ...
FIX[0]["startTime"] = iso(now + 3600); FIX[0]["participant1Name"] = "Storck, Alpha "; write_fx()
s, src = K.match_start("Alpha Storck", "Beta Peliwo", kal)
assert K.phase(now - 600, s, src) == "0"
# ... until OddsPapi reports the real start was earlier: reclassify moves the row to in-play
T = K.Tracker()
T.rows = [{"trade_time": iso(now - 600), "player": "Alpha Storck", "opponent": "Beta Peliwo", "in_play_est": "0",
           "start_used": iso(s), "start_src": src, "first_of_match": "1", "event": "E", "side": "dog"},
          {"trade_time": iso(now - 600), "player": "Old Row", "opponent": "No Fixture", "in_play_est": "0",
           "first_of_match": "1", "event": "E2", "side": "dog"}]
T.reclassify()
assert T.rows[0]["in_play_est"] == "0" and T.rows[1]["in_play_est"] == "?", T.rows
FIX[0]["trueStartTime"] = iso(now - 1800); FIX[0]["participant1Name"] = "Storck,  Alpha"; write_fx()
T.reclassify()
assert T.rows[0]["in_play_est"] == "1" and T.rows[0]["start_src"] == "oddspapi_real", T.rows[0]
# an old row (no start_used) with a fixture gets classified from the fixture
T.rows.append({"trade_time": iso(now - 7200), "player": "Beta Peliwo", "opponent": "Alpha Storck", "in_play_est": "0",
               "first_of_match": "1", "event": "E3", "side": "dog"})
T.reclassify()
assert T.rows[2]["in_play_est"] == "0" and T.rows[2]["start_src"] == "oddspapi_real", T.rows[2]
print("ALL OK")

# market closed within an hour of the order -> in-play, even when both listed starts are later
def fake_get(path):
    t = path.split("/")[-1]
    close = {"M1": now - 3600 + 1800, "M2": now - 3600 + 3 * 3600}[t]
    return {"market": {"ticker": t, "result": "yes", "close_time": iso(close)}}
K.get = fake_get
T2 = K.Tracker()
base = {"order_side": "yes", "next_price": "0.5", "price": "0.5", "player": "P Q", "opponent": "R S", "event": "E",
        "side": "dog", "first_of_match": "1", "start_src": "kalshi_earliest", "start_used": iso(now)}
T2.rows = [dict(base, market="M1", trade_time=iso(now - 3600), in_play_est="0", result=""),   # open, closes 30 min later
           dict(base, market="M2", trade_time=iso(now - 3600), in_play_est="0", result=""),   # open, closes 3 h later
           dict(base, market="M1", trade_time=iso(now - 3600), in_play_est="0", result="won")]  # settled before this check
T2.settle()
assert [r["in_play_est"] for r in T2.rows] == ["1", "0", "1"], T2.rows
assert T2.rows[0]["start_src"] == "closed_within_1h" and T2.rows[1]["market_close"] and T2.rows[1]["result"] == "won"
print("ALL OK (close check)")

# side is re-read from the price just before the (earlier) real start, via the trades API
calls = []
def fake_get2(path):
    calls.append(path)
    assert "/markets/trades?ticker=M9&max_ts=" in path, path
    return {"trades": [{"yes_price_dollars": "0.7200"}]}  # backed player was the favourite before the start
K.get = fake_get2
T3 = K.Tracker()
real = now - 7200
T3.rows = [dict(base, market="M9", order_side="no", trade_time=iso(now - 3600), in_play_est="1", side="dog",
                pre_price="0.2", pre_at=iso(now - 3601), start_used=iso(real), start_src="oddspapi_real", result=""),
           dict(base, market="M8", trade_time=iso(now - 3600), in_play_est="1", side="dog", pre_price="0.3",
                start_used="", start_src="none", result="")]
T3.fix_pre()
r0, r1 = T3.rows
assert r0["side"] == "dog" and abs(r0["pre_price"] - 0.28) < 1e-9 and r0["pre_at"] == iso(real - 1), r0  # bought "no" at 0.72 yes = 0.28
assert str(int(real - 1)) in calls[0] and len(calls) == 1
assert r1["side"] == "" and r1["pre_at"] == "no_start", r1  # no OddsPapi start: no trustworthy pre-match price
T3.fix_pre(); assert len(calls) == 1  # nothing asked twice
print("ALL OK (pre price)")
T3.rows = [dict(base, market="M7", trade_time=iso(now - 3600), in_play_est="1", side="dog", pre_price="0.3",
                start_used=iso(now), start_src="closed_within_1h", result="")]
T3.fix_pre(); assert T3.rows[0]["side"] == "" and len(calls) == 1, T3.rows  # in play, but no start before the order
print("ALL OK (no start)")

# pre-match orders are no longer tracked: once settled and close-checked, they move to the archive file
K.PRE_ARCHIVE = os.path.join(tmp, "pre_archive.csv")
T4 = K.Tracker()
T4.rows = [dict(base, event="P1", in_play_est="0", result="won", market_close=iso(now)),   # final pre-match: archived
           dict(base, event="P2", in_play_est="0", result="", market_close=""),           # still open: kept (may go in-play)
           dict(base, event="P3", in_play_est="0", result="lost", market_close=""),       # close not checked yet: kept
           dict(base, event="I1", in_play_est="1", result="won", market_close=iso(now))]  # in-play: kept
T4.archive_pre()
assert [r["event"] for r in T4.rows] == ["P2", "P3", "I1"], T4.rows
import csv as _csv
arch = list(_csv.DictReader(open(K.PRE_ARCHIVE, encoding="utf-8")))
assert [r["event"] for r in arch] == ["P1"], arch
T4.archive_pre(); assert len(list(_csv.DictReader(open(K.PRE_ARCHIVE, encoding="utf-8")))) == 1
# the dashboard view shows in-play only
T4.save()
v = K.view()
assert {s["phase"] for s in v["summary"]} == {"in-play"} and all(r["in_play_est"] == "1" for r in v["recent"]), v
print("ALL OK (pre-match archived, view in-play only)")
