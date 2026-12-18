import os, sys, json, types
from datetime import datetime, timezone
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import longshots as L
L.TRACK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tmp_tracking"); L.LOG = L.TRACK + "/longshots.csv"; L.PRICES = L.TRACK + "/prices.csv"
os.environ["ODDS_API_KEY"] = "x"
def comp(cid, date, venue, slug, rnd, sides, status="STATUS_FINAL", note=""):
    cs = []
    for names, win, games in sides:
        c = {"winner": win, "linescores": [{"value": g} for g in games]}
        if len(names) == 1: c["athlete"] = {"displayName": names[0]}
        else: c["roster"] = {"athletes": [{"displayName": n} for n in names]}
        cs.append(c)
    return {"id": cid, "date": date, "status": {"type": {"name": status, "completed": True}}, "venue": {"fullName": venue},
            "notes": [{"text": note}], "type": {"slug": slug}, "round": {"displayName": rnd},
            "format": {"regulation": {"periods": 5}}, "competitors": cs}
S = "mens-singles"
basel = {"name": "Swiss Indoors Basel", "date": "2026-10-24T04:00Z", "major": False, "venue": {"displayName": "Basel, Switzerland"},
  "groupings": [{"competitions": [
    comp("1", "2026-10-30T15:35Z", "Basel, Switzerland", S, "Quarterfinal", [(["Arthur Fils"], False, [2, 0]), (["Taylor Fritz"], True, [6, 2])], "STATUS_RETIRED", "Fritz bt Fils 6-2 2-0 ret"),
    comp("2", "2026-11-01T14:00Z", "Basel, Switzerland", S, "Final", [(["Valentin Vacherot"], True, [6, 6]), (["Jerome Kym"], False, [3, 4])]),
  ]}]}
shanghai = {"name": "Rolex Shanghai Masters", "date": "2026-10-05T04:00Z", "major": False, "venue": {"displayName": "Shanghai, China"},
  "groupings": [{"competitions": [comp("9", "2026-11-03T08:00Z", "Shanghai, China", S, "Final", [(["Luca Van Assche"], True, [6, 6]), (["Someone Else"], False, [1, 1])])]}]}
paris = {"name": "Rolex Paris Masters", "date": "2026-10-31T04:00Z", "major": False, "venue": {"displayName": "Paris, France"},
  "groupings": [{"competitions": [
    comp("10", "2026-11-03T18:05Z", "Paris, France", S, "Round 2", [(["Cameron Norrie"], False, [3, 4]), (["Ben Shelton"], True, [6, 6])]),
    comp("11", "2026-11-05T12:05Z", "Paris, France", S, "Round 3", [(["Arthur Rinderknech"], False, [6, 4, 6]), (["Ben Shelton"], True, [3, 6, 7])]),
    comp("12", "2026-11-06T13:10Z", "Paris, France", S, "Quarterfinal", [(["Tommy Paul"], False, [4, 6, 3]), (["Ben Shelton"], True, [6, 4, 6])]),
    comp("13", "2026-11-06T10:00Z", "Paris, France", "mens-doubles", "Round 2", [(["Ben Shelton", "X Partner"], True, [6, 6]), (["A B", "C D"], False, [2, 3])]),
    comp("14", "2026-11-07T13:40Z", "Paris, France", S, "Semifinal", [(["Ben Shelton"], True, [5, 6, 6]), (["Luca Van Assche"], False, [7, 3, 4])], note="Shelton bt Van Assche 5-7 6-3 6-4"),
    comp("15", "2026-11-07T16:00Z", "Paris, France", S, "Semifinal", [(["Carlos Alcaraz"], False, [6, 1]), (["Arthur Fils"], True, [3, 0])], "STATUS_RETIRED", "Fils bt Alcaraz 3-6 1-0 ret"),
  ]}]}
finals = {"name": "Nitto ATP Finals", "date": "2026-11-09T04:00Z", "major": False, "venue": {"displayName": "Turin, Italy"}, "groupings": []}
ESPN = {"events": [basel, shanghai, paris, finals]}
def odds_ev(i, t, a, pa, b, pb, pin=None):
    bks = [{"key": "fanduel", "markets": [{"key": "h2h", "outcomes": [{"name": a, "price": pa}, {"name": b, "price": pb}]}]}]
    if pin: bks.append({"key": "pinnacle", "markets": [{"key": "h2h", "outcomes": [{"name": a, "price": pin[0]}, {"name": b, "price": pin[1]}]}]})
    return {"id": i, "commence_time": t, "home_team": a, "away_team": b, "bookmakers": bks}
state = {"dog": 600}
def fake_fetch(url, tries=4):
    if "espn" in url:
        return (ESPN if "/atp/" in url else {"events": []}), None
    if url.split("?")[0].endswith("/sports"):
        return [{"key": "tennis_atp_paris_masters", "group": "Tennis", "title": "ATP Paris Masters", "active": True, "has_outrights": False}], None
    return [odds_ev("m1", "2026-11-07T13:40:00Z", "Ben Shelton", -1000, "Luca Van Assche", state["dog"], pin=(-700, 550)),
            odds_ev("m2", "2026-11-07T16:00:00Z", "Carlos Alcaraz", -2000, "Arthur Fils", 900),
            odds_ev("m3", "2026-11-07T18:00:00Z", "Jannik Sinner", -300, "Lorenzo Musetti", 240)], "4990"
L.fetch = fake_fetch
L.now = lambda: datetime(2026, 11, 7, 8, 0, tzinfo=timezone.utc)
L.scan(); state["dog"] = 450
L.now = lambda: datetime(2026, 11, 7, 12, 0, tzinfo=timezone.utc)
L.scan()
L.now = lambda: datetime(2026, 11, 8, 12, 0, tzinfo=timezone.utc)
L.grade(); L.report()
import csv
for r in csv.DictReader(open(L.LOG)): print({k: r[k] for k in ["favorite","dog","fav_flags","dog_flags","fav_last_match","result","profit","clv_pts","beat_close","score"]})

# retirements (RETIRE_RULE "one_set"): a set counts as completed only once won (6-4, 7-5, 7-6), not at 6-5 or 6-6
import tempfile
L.LOG = os.path.join(tempfile.mkdtemp(), "longshots.csv")
ret = {"name": "Test Open", "date": "2026-11-09T04:00Z", "major": False, "venue": {"displayName": "Paris, France"},
  "groupings": [{"competitions": [
    comp("31", "2026-11-09T10:00Z", "Paris, France", S, "Round 1", [(["Ann Dog"], True, [6]), (["Amy Fav"], False, [5])], "STATUS_RETIRED", "Dog bt Fav 6-5 ret"),
    comp("32", "2026-11-09T12:00Z", "Paris, France", S, "Round 1", [(["Bob Dog"], True, [6]), (["Ben Fav"], False, [6])], "STATUS_RETIRED", "Dog bt Fav 6-6 ret"),
    comp("33", "2026-11-09T14:00Z", "Paris, France", S, "Round 1", [(["Cal Dog"], True, [7, 2]), (["Cid Fav"], False, [6, 1])], "STATUS_RETIRED", "Dog bt Fav 7-6 2-1 ret"),
  ]}]}
L.fetch = lambda url, tries=4: (({"events": [ret]} if "/atp/" in url else {"events": []}), None)
L.write_csv(L.LOG, [{"match_id": k, "commence": f"2026-11-09T{h}:00:00Z", "favorite": fav, "dog": dog, "dog_price": 600,
                     "fav_flags": "", "n_fav_flags": 0, "fav_espn_matches": 1}
                    for k, h, dog, fav in (("r1", "10", "Ann Dog", "Amy Fav"), ("r2", "12", "Bob Dog", "Ben Fav"),
                                           ("r3", "14", "Cal Dog", "Cid Fav"))], L.COLS)
L.now = lambda: datetime(2026, 11, 10, 12, 0, tzinfo=timezone.utc)
L.grade()
res = {r["match_id"]: (r["result"], r["profit"]) for r in L.read_csv(L.LOG)}
assert res == {"r1": ("void", "0"), "r2": ("void", "0"), "r3": ("dog_won", "6.0")}, res
print("ALL OK")

# prices.csv (every FanDuel price seen, ~100 rows a scan) is appended to, not read back and rewritten every scan
d = tempfile.mkdtemp()
L.LOG, L.PRICES = os.path.join(d, "longshots.csv"), os.path.join(d, "prices.csv")
_read = L.read_csv
def no_prices_read(path):
    assert path != L.PRICES, "prices.csv read back"
    return _read(path)
L.read_csv, L.fetch = no_prices_read, fake_fetch
L.now = lambda: datetime(2026, 11, 7, 8, 0, tzinfo=timezone.utc)
L.scan(); L.scan()
L.read_csv = _read
pr = L.read_csv(L.PRICES)
assert [r["match_id"] for r in pr] == ["m1", "m2", "m3"] * 2 and pr[0]["seen_at"] == "2026-11-07 08:00 UTC", pr
print("ALL OK (prices appended)")
