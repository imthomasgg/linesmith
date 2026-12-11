"""Offline test for fd_vs_kalshi_paper: fake OddsPapi + fake Kalshi, temp files. Asserts no paid OddsPapi endpoint is called."""
import csv, os, sys, tempfile, time
from datetime import datetime, timezone
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import lowtier as T
import fd_kalshi_paper as K
import fd_vs_kalshi_paper as P

tmp = tempfile.mkdtemp()
P.OUT, P.CHECKED = os.path.join(tmp, "out.csv"), os.path.join(tmp, "chk.txt")
T.ML_HIST_CACHE = os.path.join(tmp, "ml.jsonl")
iso = lambda u: datetime.fromtimestamp(u, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
t0 = int(time.time()) - 86400
P.START_FROM = "2000-01-01"


def e(u, p):
    return {"createdAt": iso(u), "price": p, "active": True}


# FanDuel: player 1 at 4.0 (25% implied) when Kalshi says 30% -> edge 20%. Late move after T must be ignored.
HIST = {"bookmakers": {"fanduel": {"markets": {"121": {"outcomes": {
    "121": {"players": {"0": [e(t0 - 10 * 3600, 4.0), e(t0 - 1200, 2.5)]}},
    "122": {"players": {"0": [e(t0 - 10 * 3600, 1.22), e(t0 - 1200, 1.5)]}}}}}}}}


class FakeApi:
    calls = []
    def get(self, path, **kw):
        FakeApi.calls.append(path)
        assert path == "historical-odds", f"paid endpoint called: {path}"
        return HIST


def fx(fid, a, b, start, cat="ITF Men"):
    return {"fixtureId": fid, "categoryName": cat, "statusId": 2, "participant1Name": a, "participant2Name": b,
            "startTime": iso(start), "trueStartTime": iso(start), "tournamentName": "Test ITF"}


def km(t, name, res):
    return {"ticker": t, "event_ticker": t.rsplit("-", 1)[0], "yes_sub_title": name, "occurrence_datetime": iso(t0),
            "close_time": iso(t0 + 9000), "result": res}


def tr(u, yp, side, c=50):
    return {"created_time": iso(u), "yes_price_dollars": str(yp), "taker_side": side, "count_fp": str(c)}


T_ = t0 - 3600
KT = {"EV1-AAA": [tr(T_ - 3000, 0.29, "yes"), tr(T_ - 2000, 0.30, "yes"), tr(T_ - 600, 0.31, "no"), tr(T_ + 600, 0.60, "yes")],
      "EV1-BBB": [tr(T_ - 2500, 0.70, "yes"), tr(T_ - 900, 0.70, "no")]}


def fake_kget(path):
    if path.startswith("/markets?series_ticker=KXITFMATCH"):
        return {"markets": [km("EV1-AAA", "Ann Aaa", "yes"), km("EV1-BBB", "Bob Bbb", "no")], "cursor": ""}
    if path.startswith("/markets?"):
        return {"markets": [], "cursor": ""}
    if path.startswith("/markets/trades"):
        t = path.split("ticker=")[1].split("&")[0]
        return {"trades": KT[t], "cursor": ""}
    raise AssertionError(path)


K.kget = fake_kget
fixtures = [fx("f1", "Aaa, Ann", "Bbb, Bob", t0)]
assert P.sweep(40, fixtures=fixtures, api=FakeApi()) == 1
assert FakeApi.calls == ["historical-odds"], FakeApi.calls
rows = list(csv.DictReader(open(P.OUT, encoding="utf-8")))
assert len(rows) == 1, rows
r = rows[0]
assert r["bet_on"] == "Ann Aaa" and r["fd_decimal"] == "4.0" and r["primary"] == "1", r
assert r["kalshi_fair_pct"] == "30.0" and r["edge_pct"] == "20.0", r
assert r["result"] == "won" and abs(float(r["pl"]) - 3.0) < 1e-9, r
assert K.ACTIVE == {"ATP"}  # the other tracker's setting is left alone
# already checked: nothing new
assert P.sweep(40, fixtures=fixtures, api=FakeApi()) == 0
# no edge (Kalshi agrees with FanDuel): checked, nothing logged
KT["EV1-AAA"] = [tr(T_ - 600, 0.25, "yes")]; KT["EV1-BBB"] = []
assert P.sweep(40, fixtures=[fx("f2", "Aaa, Ann", "Bbb, Bob", t0)], api=FakeApi()) == 1
assert len(list(csv.DictReader(open(P.OUT, encoding="utf-8")))) == 1
# stale Kalshi (last trade 3 h before T): no bet
KT["EV1-AAA"] = [tr(T_ - 3 * 3600, 0.40, "yes")]
assert P.sweep(40, fixtures=[fx("f3", "Aaa, Ann", "Bbb, Bob", t0)], api=FakeApi()) == 1
assert len(list(csv.DictReader(open(P.OUT, encoding="utf-8")))) == 1
# ATP / WTA fixtures are not looked at
FakeApi.calls = []
assert P.sweep(40, fixtures=[fx("f4", "Aaa, Ann", "Bbb, Bob", t0, cat="ATP")], api=FakeApi()) == 0
assert FakeApi.calls == []
P.report()
print("ALL OK")
