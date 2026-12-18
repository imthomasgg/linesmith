"""Offline test of lowtier.py with real OddsPapi fixture rows (Hersonissos 5 Challenger, Dec 2026)."""
import json, os, sys, tempfile
from datetime import datetime, timezone
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import lowtier as T
K = ['fixtureId','participant1Id','participant2Id','tournamentId','statusId','hasOdds','startTime','trueStartTime','trueEndTime','participant1Name','participant2Name','categoryName','tournamentName']
R = [
 ["pn1",992778125192,991066834469,903476,2,False,"2026-11-29T07:30:00.000Z",None,None,"Pierluigi Basile","Conor Gannon","ITF Men","Heraklion"],
 ["h4a",301896,299818,47624,2,False,"2026-11-29T08:00:00.000Z","2026-11-29T08:09:02.000Z","2026-11-29T10:44:35.000Z","Ovcharenko, Oleksandr","Henning, Philip","Challenger","ATP Challenger Hersonissos 4, Greece Men Singles"],
 ["a1",256393,91240,47722,2,False,"2026-12-01T14:40:00.000Z","2026-12-01T14:53:39.000Z","2026-12-01T17:21:46.000Z","Kravchenko, Georgii","Peniston, Ryan","Challenger","ATP Challenger Hersonissos 5, Greece Men Singles"],
 ["a2",299818,197678,47722,2,False,"2026-12-01T14:30:00.000Z","2026-12-01T14:34:19.000Z","2026-12-01T16:56:58.000Z","Henning, Philip","Tsitsipas, Petros","Challenger","ATP Challenger Hersonissos 5, Greece Men Singles"],
 ["a3",908687,930125,47722,2,False,"2026-12-01T10:00:00.000Z","2026-12-01T10:09:35.000Z","2026-12-01T11:14:34.000Z","Martin Manzano, Juan Cruz","Rottgering, Mees","Challenger","ATP Challenger Hersonissos 5, Greece Men Singles"],
 ["a4",652072,416387,47722,2,False,"2026-12-01T10:00:00.000Z","2026-11-30T14:08:00.000Z","2026-12-01T11:26:30.000Z","Castagnola, Luca","Kountourakis, Ioannis","Challenger","ATP Challenger Hersonissos 5, Greece Men Singles"],
 ["lm",242512,951223,47722,2,False,"2026-12-04T09:00:00.000Z","2026-12-04T09:17:37.000Z","2026-12-04T11:49:59.000Z","Lopez Morillo, Imanol","Sanchez Quilez, Alejo","Challenger","ATP Challenger Hersonissos 5, Greece Men Singles"],
 ["b1",91240,855775,47722,2,False,"2026-12-04T11:05:00.000Z","2026-12-04T11:20:28.000Z","2026-12-04T12:54:44.000Z","Peniston, Ryan","Tsitsipas, Pavlos","Challenger","ATP Challenger Hersonissos 5, Greece Men Singles"],
 ["b2",299818,196546,47722,2,False,"2026-12-04T12:45:00.000Z","2026-12-04T12:59:47.000Z","2026-12-04T14:43:55.000Z","Henning, Philip","Pietri, Benjamin","Challenger","ATP Challenger Hersonissos 5, Greece Men Singles"],
 ["b3",1147079,951223,47722,2,False,"2026-12-04T13:55:00.000Z","2026-12-04T14:00:29.000Z","2026-12-04T15:27:40.000Z","Basile, Pierluigi","Sanchez Quilez, Alejo","Challenger","ATP Challenger Hersonissos 5, Greece Men Singles"],
 ["b4",908699,930125,47722,2,False,"2026-12-04T14:45:00.000Z","2026-12-04T14:57:31.000Z","2026-12-04T17:28:00.000Z","Bilardo, Jacopo","Rottgering, Mees","Challenger","ATP Challenger Hersonissos 5, Greece Men Singles"],
 ["d1",1413994,426313,47724,2,False,"2026-12-05T11:40:00.000Z","2026-12-05T11:47:14.000Z","2026-12-05T12:49:33.000Z","Ion N / Kountourakis I","Peniston R / Rottgering M","Challenger","ATP Challenger Hersonissos 5, Greece Men Doubles"],
 ["c1",91240,286367,47722,2,False,"2026-12-05T09:30:00.000Z","2026-12-05T09:46:43.000Z","2026-12-05T11:32:39.000Z","Peniston, Ryan","Krutykh, Oleksii","Challenger","ATP Challenger Hersonissos 5, Greece Men Singles"],
 ["c2",583711,930125,47722,2,False,"2026-12-05T09:30:00.000Z","2026-12-05T09:46:25.000Z","2026-12-05T11:52:09.000Z","Xilas, Ioannis","Rottgering, Mees","Challenger","ATP Challenger Hersonissos 5, Greece Men Singles"],
 ["c3",299818,951223,47722,2,False,"2026-12-05T09:30:00.000Z","2026-12-05T09:46:27.000Z","2026-12-05T12:47:18.000Z","Henning, Philip","Sanchez Quilez, Alejo","Challenger","ATP Challenger Hersonissos 5, Greece Men Singles"],
 ["c4",930125,208165,47722,2,False,"2026-12-05T13:30:00.000Z","2026-12-05T13:52:17.000Z","2026-12-05T15:09:39.000Z","Rottgering, Mees","Fomin, Sergey","Challenger","ATP Challenger Hersonissos 5, Greece Men Singles"],
 ["c5",299818,91240,47722,2,False,"2026-12-05T14:45:00.000Z","2026-12-05T14:57:42.000Z","2026-12-05T16:26:48.000Z","Henning, Philip","Peniston, Ryan","Challenger","ATP Challenger Hersonissos 5, Greece Men Singles"],
 ["x3",1,930125,99,3,False,"2026-11-30T10:00:00.000Z",None,None,"Someone, Else","Rottgering, Mees","Challenger","ATP Challenger Nonthaburi 3, Thailand Men Singles"],
 ["fin",91240,930125,47722,0,True,"2026-12-06T09:00:00.000Z",None,None,"Peniston, Ryan","Rottgering, Mees","Challenger","ATP Challenger Hersonissos 5, Greece Men Singles"],
]
FX = [dict(zip(K, r)) for r in R]
idx = T.build_index(FX)
fin = FX[-1]
ff, df, info = T.match_flags(fin, idx, 1)  # Rottgering favourite, Peniston dog
print("Rottgering (fav):", {k for k, v in ff.items() if v}, info)
print("Peniston (dog):", {k for k, v in df.items() if v})
assert ff["played_yesterday"] and ff["long_match_3d"] and ff["doubles_3d"] and ff["cancelled_8d"] and ff["heavy_week"]
assert df["played_yesterday"] and not df["long_match_3d"] and df["doubles_3d"]
c5 = [f for f in FX if f["fixtureId"] == "c5"][0]
hf, _, hi = T.match_flags(c5, idx, 0)  # Henning
print("Henning before c5:", {k for k, v in hf.items() if v}, hi)
assert hf["long_match_3d"] and hf["played_yesterday"]
# Castagnola's suspended match must not count as a 21-hour long match
assert T.duration_min([f for f in FX if f["fixtureId"] == "a4"][0]) is None
# names
assert T.pname("Singh, Karan (IND)") == "Karan Singh"
assert T.same_player("Imanol Lopez Morillo", T.dbl_name("Lopez Morillo I"))
assert T.same_player(T.pname("Lopez Morillo, Imanol"), "Imanol Lopez Morillo")
assert not T.same_player("Alex Jones", "Miles Jones")

# grading: Lopez Morillo +430 dog lost; FanDuel final in-play prices 101 / 1
def e(t, p, a=True): return {"createdAt": t, "price": p, "active": a}
H = {"bookmakers": {
  "fanduel": {"markets": {"121": {"outcomes": {
     "121": {"players": {"0": [e("2026-12-01T18:55:22Z", 5.3), e("2026-12-04T08:00:00Z", 6.5), e("2026-12-04T11:49:43Z", 101, False)]}},
     "122": {"players": {"0": [e("2026-12-01T18:55:22Z", 1.13), e("2026-12-04T08:00:00Z", 1.1), e("2026-12-04T11:49:43Z", 1, False)]}}}}}},
  "pinnacle": {"markets": {"121": {"outcomes": {
     "121": {"players": {"0": [e("2026-12-04T08:30:00Z", 7.0)]}},
     "122": {"players": {"0": [e("2026-12-04T08:30:00Z", 1.12)]}}}}}}}}
class FakeApi:
    def get(self, path, **kw):
        assert path in ("historical-odds",), path
        return H
lm = [f for f in FX if f["fixtureId"] == "lm"][0]
g = T.grade_fixture(FakeApi(), lm, 0, FX)
print("grade:", g)
assert g["result"] == "fav_won" and g["open_dog_price"] == 430 and g["close_dog_price"] == 550 and g["steam_pts"] < 0
r = {"dog_price": 500, "fav_flags": "played_yesterday"}
T.finish_row(r, g, 500)
print("row:", r)
assert r["profit"] == -1 and r["beat_close"] is False and "fd_dog_above_fair" not in r["fav_flags"]
# next-round fallback when there is no settled price history
assert T.winner_next_round(lm, FX) == 1
# report on a temp file
tmp = tempfile.mkdtemp()
rows = [dict(match_id=str(i), tier="Challenger", fav_flags="played_yesterday" if i % 2 else "", fav_hist_n=3,
             dog_implied_pct=15, close_dog_price=600, result="dog_won" if i % 5 == 0 else "fav_won",
             profit=6 if i % 5 == 0 else -1, clv_pts=0.5) for i in range(20)]
T.write_csv(os.path.join(tmp, "r.csv"), rows, T.COLS)
T.report(os.path.join(tmp, "r.csv"))
# fav_sets paper row: favourite (participant 2) -1.5 sets at Pinnacle, FanDuel "dog to win a set: No", fav won 2-0
H2 = json.loads(json.dumps(H))
H2["bookmakers"]["pinnacle"]["markets"]["12241"] = {"outcomes": {
    "12241": {"players": {"0": [e("2026-12-04T07:00:00Z", 2.9), e("2026-12-04T08:55:00Z", 3.1)]}},
    "12242": {"players": {"0": [e("2026-12-04T07:00:00Z", 1.42), e("2026-12-04T08:55:00Z", 1.38)]}}}}
H2["bookmakers"]["fanduel"]["markets"]["12245"] = {"outcomes": {
    "12245": {"players": {"0": [e("2026-12-04T07:00:00Z", 3.4), e("2026-12-04T11:40:00Z", 51, False)]}},
    "12246": {"players": {"0": [e("2026-12-04T07:00:00Z", 1.3), e("2026-12-04T11:40:00Z", 1.0, False)]}}}}
fr = T.fav_sets_row({"logged_at": "2026-12-04 06:30 UTC", "fav_price": -1000}, lm, 0, H2, 1)
print("fav_sets:", fr)
assert fr["favorite"] == "Alejo Sanchez Quilez" and fr["pin_fav_m15_entry"] == -238 and fr["pin_fav_m15_close"] == -263
assert fr["fav_2_0"] == "yes" and fr["result_source"] == "set markets" and fr["pl_pin_entry"] == 0.42
assert fr["fd_dog_no_set_entry"] == -333 and fr["winner"] == "favourite" and fr["duration_min"] == 152
assert T.fav_sets_row({"logged_at": "x"}, lm, 0, H2, 0)["fav_2_0"] == "no"  # dog won the match
fr3 = T.fav_sets_row({}, lm, 0, H, 1)
assert fr3["fav_2_0"] == "" and fr3["pl_pin_entry"] == ""  # no set markets: unknown, no P/L
keep = {}
T.grade_fixture(FakeApi(), lm, 0, FX, keep=keep)
assert keep["winner"] == 1 and "bookmakers" in keep["raw"]
# background sweep (temp files; fake free history)
tmp2 = tempfile.mkdtemp()
T.FAV_SETS, T.FAV_SETS_CHECKED, T.LOG, T.ML_HIST_CACHE = (os.path.join(tmp2, n) for n in ("fs.csv", "chk.txt", "lt.csv", "ml.jsonl"))
class FakeApi2:
    calls = []
    def get(self, path, **kw):
        assert path == "historical-odds", path  # never a paid endpoint
        FakeApi2.calls.append(kw["fixtureId"]); return H2
_Api = T.Api; T.Api = FakeApi2
n1 = T.fav_sets_sweep(fixtures=[lm])
rows_fs = T.read_csv(T.FAV_SETS)
print("sweep:", rows_fs)
assert n1 == 1 and len(rows_fs) == 1 and rows_fs[0]["source"] == "background" and rows_fs[0]["fav_2_0"] == "yes"
assert rows_fs[0]["entry_at"] == "2026-12-03 21:17 UTC" and rows_fs[0]["pin_fav_m15_entry"] == "-238"
assert T.fav_sets_sweep(fixtures=[lm]) == 0 and FakeApi2.calls == ["lm"]  # not fetched twice
# a background row with no winner yet gets its result later from the next round, without a call
T.write_csv(T.FAV_SETS, [dict(rows_fs[0], winner="", fav_2_0="", result_source="", pl_pin_entry="")], T.FAV_SETS_COLS)
T.fav_sets_sweep(fixtures=FX)
x = [r for r in T.read_csv(T.FAV_SETS) if r["match_id"] == "lm"][0]
print("refreshed:", x["winner"], x["fav_2_0"], x["fav_2_0_est_pct"], x["result_source"])
assert x["winner"] == "favourite" and x["fav_2_0"] == "" and x["fav_2_0_est_pct"] == "4"  # 152-minute match
assert T.p20_estimate(None) == 44 and T.p20_estimate(70) == 98
# grade(): a cancelled fixture (status 3) is voided with no history call (OddsPapi's free plan answers 403
# RESTRICTED_ACCESS for it), and one fixture whose history call fails doesn't stop the others being graded and saved
boom = dict(lm, fixtureId="boom")
x3 = [f for f in FX if f["fixtureId"] == "x3"][0]
T.FX_CACHE = os.path.join(tmp2, "fx.json")
json.dump({"fixtures": [lm, x3, boom]}, open(T.FX_CACHE, "w"))
base = dict(logged_at="2026-12-01 00:00 UTC", tier="Challenger", favorite="Alejo Sanchez Quilez", fav_price=-700, dog_price=430)
T.write_csv(T.LOG, [dict(base, match_id="boom", commence="2026-12-04T09:00:00Z", dog="Imanol Lopez Morillo", dog_id="242512"),
                    dict(base, match_id="x3", commence="2026-11-30T10:00:00Z", dog="Someone Else", dog_id="1"),
                    dict(base, match_id="lm", commence="2026-12-04T09:00:00Z", dog="Imanol Lopez Morillo", dog_id="242512")], T.COLS)
class FakeApi3:
    calls = []
    def get(self, path, **kw):
        assert path == "historical-odds", path
        FakeApi3.calls.append(kw["fixtureId"])
        if kw["fixtureId"] == "boom":
            raise RuntimeError("HTTP Error 403: Forbidden")
        return H
T.Api = FakeApi3
T.grade()
res = {r["match_id"]: r["result"] for r in T.read_csv(T.LOG)}
print("grade():", res, FakeApi3.calls)
assert res == {"boom": "", "x3": "void", "lm": "fav_won"} and "x3" not in FakeApi3.calls
T.Api = _Api
# the fixtures cache is replaced in one step: a write that stops half-way (crash, kill, disk full) must leave the old
# cache readable, or every tennis job that reads it fails until someone deletes the file
json.dump({"at": "2026-01-01T00:00:00Z", "fixtures": [lm]}, open(T.FX_CACHE, "w"))
class BadFx:
    def fixtures(self, a, b): return [dict(lm, oops=object())]  # not JSON: json.dump stops part-way
class GoodFx:
    def fixtures(self, a, b): return [x3]
failed = False
try:
    T.load_fixtures(BadFx())
except TypeError:
    failed = True
assert failed and [f["fixtureId"] for f in T.load_fixtures(GoodFx())] == ["x3"]
print("ALL OK")
