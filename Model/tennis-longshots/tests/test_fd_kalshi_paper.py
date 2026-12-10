"""Offline test for fd_kalshi_paper: fake OddsPapi + fake Kalshi, temp files. Asserts no paid OddsPapi endpoint is called."""
import json, os, sys, tempfile, time
from datetime import datetime, timezone
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import lowtier as T
import fd_kalshi_paper as P

tmp = tempfile.mkdtemp()
P.OUT, P.CHECKED = os.path.join(tmp, "out.csv"), os.path.join(tmp, "chk.txt")
T.ML_HIST_CACHE = os.path.join(tmp, "ml.jsonl")
iso = lambda u: datetime.fromtimestamp(u, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
t0 = int(time.time()) - 86400
mv = t0 - 3 * 3600  # FanDuel move time


def e(u, p):
    return {"createdAt": iso(u), "price": p, "active": True}


# participant 1 = dog. FanDuel dog 5.0 -> 3.4 at the move; favourite 1.18 -> 1.30
HIST = {"bookmakers": {"fanduel": {"markets": {"121": {"outcomes": {
    "121": {"players": {"0": [e(t0 - 14 * 3600, 5.0), e(mv, 3.4)]}},
    "122": {"players": {"0": [e(t0 - 14 * 3600, 1.18), e(mv, 1.30)]}}}}}}}}


class FakeApi:
    calls = []
    def get(self, path, **kw):
        FakeApi.calls.append(path)
        assert path == "historical-odds", f"paid endpoint called: {path}"
        return HIST


def fx(fid, a, b, start):
    return {"fixtureId": fid, "categoryName": "Challenger", "statusId": 2, "participant1Name": a, "participant2Name": b,
            "startTime": iso(start), "trueStartTime": iso(start), "tournamentName": "Test Challenger"}


def km(t, name, res):
    return {"ticker": t, "event_ticker": t.rsplit("-", 1)[0], "yes_sub_title": name, "occurrence_datetime": iso(t0),
            "close_time": iso(t0 + 9000), "result": res}


def tr(u, yp, side, c=50):
    return {"created_time": iso(u), "yes_price_dollars": str(yp), "taker_side": side, "count_fp": str(c)}


KT = {"EV1-DOG": [tr(mv - 3600, 0.18, "yes"), tr(mv - 1800, 0.18, "yes"), tr(mv + 120, 0.20, "yes"),
                  tr(mv + 1200, 0.22, "yes"), tr(mv + 1500, 0.27, "yes")],
      "EV1-FAV": [tr(mv - 2000, 0.82, "yes"), tr(mv + 600, 0.80, "no")]}


def fake_kget(path):
    if path.startswith("/markets?series_ticker=KXATPCHALLENGERMATCH"):
        return {"markets": [km("EV1-DOG", "Dan Dogger", "yes"), km("EV1-FAV", "Fred Favour", "no")], "cursor": ""}
    if path.startswith("/markets?"):
        return {"markets": [], "cursor": ""}
    if path.startswith("/markets/trades"):
        t = path.split("ticker=")[1].split("&")[0]
        return {"trades": KT[t], "cursor": ""}
    raise AssertionError(path)


assert P.ACTIVE == {"ATP"}, P.ACTIVE
P.ACTIVE = set(P.SERIES)  # the Challenger checks below exercise the shared logic
P.kget = fake_kget
fixtures = [fx("f1", "Dogger, Dan", "Favour, Fred", t0)]
n = P.sweep(40, fixtures=fixtures, api=FakeApi())
assert n == 1 and FakeApi.calls == ["historical-odds"], (n, FakeApi.calls)
import csv
rows = list(csv.DictReader(open(P.OUT, encoding="utf-8")))
by = {r["trigger"]: r for r in rows}
assert set(by) == {"2pt_60m_15min", "3pt_60m_1min"}, rows
assert by["3pt_60m_1min"]["fill_price"] == "0.2" and by["2pt_60m_15min"]["fill_price"] == "0.22", rows
assert all(r["result"] == "won" and r["dog"] == "Dan Dogger" and r["plus500"] == "0" for r in rows), rows
c = 0.22 + 0.07 * 0.22 * 0.78
assert abs(float(by["2pt_60m_15min"]["pl"]) - (1 - c) / c) < 1e-3
# already checked: nothing new; a cached fixture needs no history call
assert P.sweep(40, fixtures=fixtures, api=FakeApi()) == 0
T.save_ml_history("f2", {"fanduel": {k: HIST["bookmakers"]["fanduel"]["markets"]["121"]["outcomes"][k]["players"]["0"]
                                     for k in ("121", "122")}})
FakeApi.calls = []
P.sweep(40, fixtures=[fx("f2", "Dogger, Dan", "Favour, Fred", t0)], api=FakeApi())
assert FakeApi.calls == [], FakeApi.calls
assert len(list(csv.DictReader(open(P.OUT, encoding="utf-8")))) == 4
# live setting: Challenger / ITF are off (no Kalshi or OddsPapi calls for them), ATP still runs
P.ACTIVE = {"ATP"}
seen = []
P.kget = lambda path: (seen.append(path), fake_kget(path))[1]
FakeApi.calls = []
assert P.sweep(40, fixtures=[fx("f9", "Dogger, Dan", "Favour, Fred", t0)], api=FakeApi()) == 0
assert seen == [] and FakeApi.calls == [], (seen, FakeApi.calls)
# ATP: rule A only, and nothing from before TIER_FROM
def fake_kget_atp(path):
    if path.startswith("/markets?series_ticker=KXATPMATCH"):
        return {"markets": [km("EV1-DOG", "Dan Dogger", "yes"), km("EV1-FAV", "Fred Favour", "no")], "cursor": ""}
    return fake_kget(path) if not path.startswith("/markets?") else {"markets": [], "cursor": ""}
P.kget = fake_kget_atp
atp = dict(fx("f3", "Dogger, Dan", "Favour, Fred", t0), categoryName="ATP", tournamentName="Test ATP")
P.TIER_FROM["ATP"] = "2999-01-01"
assert P.sweep(40, fixtures=[atp], api=FakeApi()) == 0
P.TIER_FROM["ATP"] = "2000-01-01"
assert P.sweep(40, fixtures=[atp], api=FakeApi()) == 1
rows = [r for r in csv.DictReader(open(P.OUT, encoding="utf-8")) if r["tier"] == "ATP"]
assert [r["trigger"] for r in rows] == ["2pt_60m_15min"], rows
print("ALL OK")
