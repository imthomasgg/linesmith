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
