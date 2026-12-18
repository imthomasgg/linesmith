"""Offline test for the Kalshi new-series watcher and its paper taker rule (fake Kalshi, fake clock, temp files)."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.LOG = os.path.join(tmp, "l.log")
S.DAILY_FILE = os.path.join(tmp, "no_webhook")
import kalshi_temp as T
import kalshi_temp_mm as MM
import kalshi_new_series as W
T.CAL_FILE = os.path.join(tmp, "cal.json")
MM.FILLS, MM.ACTIONS, MM.STATE_FILE, MM.KILL, MM.EXTRA_FILE = (
    os.path.join(tmp, f) for f in ("f.csv", "a.jsonl", "s.json", "KILL", "x.json"))
W.LOG_CSV, W.TAKES, W.STATE_FILE = (os.path.join(tmp, f) for f in ("n.csv", "t.csv", "ns.json"))
for k in ("KALSHI_NEW_DIGEST", "KALSHI_NEW_WEBHOOK", "STALE_DAILY_WEBHOOK", "DISCORD_WEBHOOK"):
    os.environ.pop(k, None)

# paper only: no POST / DELETE, no request body, no auth headers, no credentials
src = open(W.__file__.replace(".pyc", ".py")).read()
for bad in ("method=", "POST", "DELETE", "data=", "KALSHI-ACCESS", "private_key", "Authorization", "api_key", "urlopen"):
    assert bad not in src, bad
assert (W.TAKE_EDGE, W.TAKE_QTY, W.EVENT_TAKES, W.BAR_EDGE, W.BAR_N, W.FUTILE_N, W.CHECKPOINT) == (0.10, 5, 2, 0.03, 200, 100, "2027-03-13")

iso = S.iso
NOW = [S.ts("2026-12-18T20:00:00Z")]
W.clock = lambda: NOW[0]


def ser(tk, title, cat, freq, pdf, src_="Somebody"):
    return {"ticker": tk, "title": title, "category": cat, "frequency": freq, "tags": ["t1"], "fee_type": "quadratic",
            "contract_url": f"https://assets.kalshi.com/regulatory/product-certifications/{pdf}",
            "settlement_sources": [{"name": src_, "url": "https://x"}]}


SERIES = [ser("KXPOL", "Old politics", "Politics", "one_off", "POL.pdf"),
          ser("KXNBAGAME", "NBA game", "Sports", "custom", "BASKET.pdf"),
          ser("KXHIGHCEGLL", "London daily high temperature (\u00b0C)", "Climate and Weather", "daily", "GLOBALTEMP.pdf", "The Weather Company"),
          ser("KXLOWCEGLL", "London daily low temperature (\u00b0C)", "Climate and Weather", "daily", "GLOBALTEMP.pdf", "The Weather Company"),
          ser("KXHIGHNY", "NYC high temperature", "Climate and Weather", "daily", "TEMP.pdf")]
MARKETS, EVENTS, BOOKS, CALLS = {}, {}, {}, []


def fetch(url, lane, timeout=40):
    CALLS.append(url)
    path = url[len(T.KB):]
    if path.startswith("/series"):
        return {"series": SERIES if "min_updated_ts" not in path else SERIES[-3:]}
    if path.startswith("/markets?limit=200&series_ticker="):
        return {"markets": MARKETS.get(path.split("series_ticker=")[1], [])}
    if path.startswith("/events?"):
        return {"events": EVENTS.get(path.split("series_ticker=")[1].split("&")[0], [])}
    if path.startswith("/markets?"):
        return {"markets": [MK[t] for t in path.split("tickers=")[1].split(",") if t in MK]}
    if path.endswith("/orderbook"):
        return {"orderbook_fp": BOOKS.get(path.split("/")[2], {})}
    raise AssertionError(path)


MK = {}
T.fetch = fetch
T.kget = lambda path: fetch(T.KB + path, "kalshi")
POSTS = []
S.post = lambda url, payload, what="": POSTS.append((url, payload)) or True

# first run: the baseline. Nothing is "new", except the temperature series listed on Dec 16, seeded as leads
MARKETS["KXHIGHCEGLL"] = [{"status": "active", "open_time": "2026-12-16T15:00:00Z"}, {"status": "initialized", "open_time": "2026-12-19T15:00:00Z"}]
W.run()
rows = W.load()
assert set(rows) == {"KXHIGHCEGLL", "KXLOWCEGLL"}
r = rows["KXHIGHCEGLL"]
assert r["found_at"] == W.SEEDED_AT and r["seeded"] == "1" and r["lead"] == "1" and r["model"] == "temperature"
assert r["why"] == "recurs daily; new contract (GLOBALTEMP.pdf)" and r["sources"] == "The Weather Company"
assert r["markets"] == "2" and r["open_markets"] == "1" and r["first_open"] == "2026-12-16T15:00:00Z"
st = W.load_state()
assert st["baseline"] == iso(NOW[0]) and len(st["seen"]) == 5 and "GLOBALTEMP.pdf" in st["contracts"]
assert "min_updated_ts" not in CALLS[0] and W.STATE["series"] == 5
assert not os.path.exists(MM.EXTRA_FILE) or json.load(open(MM.EXTRA_FILE)) == []   # EGLL is already in the test's list

# an hour later: four new series. A recurring one, a new product, a sports one, and one more airport
SERIES += [ser("KXGASDAILY", "Daily gas price", "Economics", "daily", "POL.pdf", "AAA"),
           ser("KXMOONBASE", "Moon base by 2030?", "Science and Technology", "one_off", "MOON.pdf", "NASA"),
           ser("KXNHLGAME", "NHL game", "Sports", "daily", "PUCK.pdf"),
           ser("KXHIGHCYSSY", "Sydney daily high temperature (\u00b0C)", "Climate and Weather", "daily", "GLOBALTEMP.pdf", "The Weather Company"),
           ser("KXOLDSTYLE", "One more election", "Elections", "one_off", "POL.pdf")]
EVENTS["KXGASDAILY"] = [{"event_ticker": "G1", "mutually_exclusive": True, "markets": [
    {"status": "active", "yes_ask_dollars": "0.3000", "yes_bid_dollars": "0.1000"},
    {"status": "active", "yes_ask_dollars": "0.3000", "yes_bid_dollars": "0.2000"},
    {"status": "active", "yes_ask_dollars": "0.3000", "yes_bid_dollars": "0.2000"}]}]
MARKETS["KXGASDAILY"] = [{"status": "active", "open_time": "2026-12-18T20:30:00Z"}]
SERIES_ALL, SINCE = list(SERIES), []
orig = fetch


def fetch2(url, lane, timeout=40):
    if "/series?min_updated_ts=" in url:
        CALLS.append(url)
        if not SINCE:
            assert int(url.split("min_updated_ts=")[1]) == int(NOW[0] - 3600 - W.OVERLAP)   # an overlap on the last look
        SINCE.append(url)
        return {"series": SERIES_ALL[-6:]}
    return orig(url, lane, timeout)


T.fetch = fetch2
T.kget = lambda path: fetch2(T.KB + path, "kalshi")
NOW[0] += 600
W.run()
assert len(W.load()) == 2                                   # not due yet: the list is read once an hour
NOW[0] += 3000
W.run()
rows = W.load()
assert set(rows) == {"KXHIGHCEGLL", "KXLOWCEGLL", "KXGASDAILY", "KXMOONBASE", "KXNHLGAME", "KXHIGHCYSSY", "KXOLDSTYLE"}
g, m, n, y, o = (rows[k] for k in ("KXGASDAILY", "KXMOONBASE", "KXNHLGAME", "KXHIGHCYSSY", "KXOLDSTYLE"))
assert g["lead"] == "1" and g["why"] == "recurs daily" and g["model"] == "ladder check" and g["found_at"] == iso(NOW[0])
assert g["ladder"] == "GAP: 1 events, lowest ask sum 0.90, highest bid sum 0.50" and g["open_markets"] == "1"
assert m["lead"] == "1" and m["why"] == "new contract (MOON.pdf)" and m["model"] == "" and m["new_contract"] == "1"
assert n["lead"] == "0" and n["why"] == "" and n["checked_at"] == ""   # sports: listed, not flagged, no calls spent
assert y["lead"] == "1" and y["model"] == "temperature" and y["why"] == "recurs daily" and y["new_contract"] == "0"
assert o["lead"] == "0"
assert json.load(open(MM.EXTRA_FILE)) == ["KXHIGHCYSSY"] and MM.series_list()[-1] == "KXHIGHCYSSY"
assert len(W.load_state()["seen"]) == 10 and W.STATE["new"] == 5
v = W.view()
json.dumps(v, allow_nan=False)
assert v["found"] == 7 and v["leads"] == 5 and v["series"][0]["found_at"] == iso(NOW[0]) and v["verdict"]["state"] == "running"

# the digest: once a day after 9 am ET, only with a webhook and a new lead
assert POSTS == [] and W.hook() is None
os.environ["KALSHI_NEW_WEBHOOK"] = "https://discord.test/hook"
NOW[0] = S.ts("2026-12-19T13:00:00Z")                       # 8 am ET: too early
W.run()
assert POSTS == []
NOW[0] = S.ts("2026-12-19T14:05:00Z")
W.run()
assert len(POSTS) == 1 and POSTS[0][0] == "https://discord.test/hook"
txt = POSTS[0][1]
assert "5 new since the last digest, 3 worth a look" in txt and "`KXGASDAILY`" in txt and "GAP" in txt
assert "KXNHLGAME" not in txt and "KXHIGHCEGLL" not in txt and "0 fills" in txt and "0 trades" in txt
assert "final check on 2027-03-13; next check 2027-01-09." in txt
NOW[0] += 3600
W.run()
assert len(POSTS) == 1                                      # one a day
NOW[0] += 86400
W.run()
assert len(POSTS) == 1                                      # the next day: nothing new, nothing sent
os.environ["KALSHI_NEW_DIGEST"] = "0"
assert W.hook() is None
os.environ.pop("KALSHI_NEW_DIGEST")

# ---- the taker rule
assert W.signal(0.50, 0.01, 0.33) == ("yes", 0.33)          # 17c under fair, 1.5c fee
assert W.signal(0.44, 0.01, 0.33) is None                   # 11c gross, under 10c after the fee
assert W.signal(0.30, 0.60, 0.99) == ("no", 0.4)            # YES bid 30c over fair: buy NO at 40c
assert W.signal(0.30, 0.41, 0.99) is None and W.signal(0.5, 0.0, 1.0) is None
assert W.taker_fee(0.33, 5) == 0.08

T1 = S.ts("2026-12-21T00:00:00Z")
EV = "KXHIGHCEGLL-26DEC20"
tks = [f"{EV}-{s}" for s in ("T6", "B6", "B8", "B10", "B12", "T13")]
probs = dict(zip(tks, (0.0, 0.02, 0.26, 0.50, 0.20, 0.02)))
NOW[0] = T1 - 30 * 3600
state = MM.load_state()
state["events"][EV] = {"series": "KXHIGHCEGLL", "station": "EGLL", "kind": "high", "unit": "C", "t0": T1 - 86400,
                       "t1": T1, "close": T1 - 60, "bands": [[tks[0], None, 5], [tks[1], 6, 7], [tks[2], 8, 9],
                                                             [tks[3], 10, 11], [tks[4], 12, 13], [tks[5], 14, None]],
                       "fair": {"at": NOW[0] - 60, "skip": None, "mu": 10.3, "sigma": 1.2, "lead_h": 20, "obs": None,
                                "probs": probs, "quotes": {t: [0.01, 0.33] for t in tks}}}
state["events"][EV]["fair"]["quotes"][tks[4]] = [0.45, 0.99]   # someone bids 45c for a 20% band
MM.save_state(state)
BOOKS[tks[3]] = {"yes_dollars": [["0.0100", "10.00"]], "no_dollars": [["0.6700", "3.00"], ["0.5000", "40.00"]]}
BOOKS[tks[4]] = {"yes_dollars": [["0.4500", "50.00"], ["0.0100", "9.00"]], "no_dollars": []}
BOOKS[tks[2]] = {"yes_dollars": [], "no_dollars": [["0.6700", "8.00"]]}   # 26% vs 33c ask: no signal anyway
for t in tks:
    MK[t] = {"ticker": t, "status": "active", "result": "", "expiration_value": ""}
W.run()
takes = W.load(W.TAKES, "id")
assert set(takes) == {f"{tks[3]}|yes", f"{tks[4]}|no"}
a, b = takes[f"{tks[3]}|yes"], takes[f"{tks[4]}|no"]
assert float(a["price"]) == 0.33 and float(a["qty"]) == 3 and float(a["shown"]) == 3 and float(a["fee"]) == 0.05
assert abs(float(a["cost"]) - (3 * 0.33 + 0.05)) < 1e-9 and float(a["fair"]) == 0.5 and a["band"] == "10 to 11"
assert float(b["price"]) == 0.55 and float(b["qty"]) == 5 and float(b["fair"]) == 0.8 and float(b["edge"]) == 0.25
NOW[0] += 600
state = MM.load_state(); state["events"][EV]["fair"]["at"] = NOW[0] - 60; MM.save_state(state)
W.run()
assert len(W.load(W.TAKES, "id")) == 2                      # one entry per market and side, two per event
# a stale fair value, a model skip, or a book that no longer shows the price: no entry
os.remove(W.TAKES)
state = MM.load_state(); state["events"][EV]["fair"]["at"] = NOW[0] - W.FAIR_MAX_AGE - 1; MM.save_state(state)
W.run()
assert W.load(W.TAKES, "id") == {}
state = MM.load_state(); state["events"][EV]["fair"].update(at=NOW[0] - 60, skip="airport reading too old"); MM.save_state(state)
W.run()
assert W.load(W.TAKES, "id") == {}
state = MM.load_state(); state["events"][EV]["fair"].update(skip=None); MM.save_state(state)
BOOKS[tks[3]]["no_dollars"] = [["0.5000", "40.00"]]         # the 33c offer is gone: the book's ask is 50c
BOOKS[tks[4]]["yes_dollars"] = []
W.run()
assert W.load(W.TAKES, "id") == {}
BOOKS[tks[3]]["no_dollars"] = [["0.6700", "30.00"]]
W.run()
takes = W.load(W.TAKES, "id")
assert set(takes) == {f"{tks[3]}|yes"} and float(takes[f"{tks[3]}|yes"]["qty"]) == 5

# settlement: graded from Kalshi's result, an hour apart at most
MK[tks[3]].update(status="finalized", result="yes", expiration_value="11.00")
NOW[0] += W.GRADE_EVERY + 1
W.run()
t = W.load(W.TAKES, "id")[f"{tks[3]}|yes"]
assert t["result"] == "win" and abs(float(t["profit"]) - (5 - 5 * 0.33 - 0.08)) < 1e-9 and float(t["official"]) == 11
v = W.view()
json.dumps(v, allow_nan=False)
assert v["taker"]["trades"] == 1 and v["taker"]["contracts"] == 5 and v["taker"]["per_contract"] == round((5 - 1.65 - 0.08) / 5, 4)
assert v["by_side"][0]["side"] == "yes" and v["by_side"][0]["wins"] == 1 and len(v["takes"]) == 1

# the verdict: the market-making test's significance bar, on 200+ trades
def row(i, profit, when="2026-12-25T00:00:00Z"):
    return {"id": str(i), "placed_at": when, "event": f"KXHIGHCS{i % 10}-D{i // 10}", "station": f"S{i % 10}", "qty": 1,
            "profit": profit, "result": "win" if profit > 0 else "loss", "net_edge": 0.1, "side": "yes"}


def rows(n, wins):
    return [row(i, 0.5 if (i * 37) % 100 < wins else -0.5) for i in range(n)]


jan, fin = S.ts("2027-01-09T17:00:00Z") + 1, S.ts(MM.CHECK_AT) + 1
assert W.verdict(rows(300, 65), jan - 10)["state"] == "running" and W.verdict(rows(300, 65), jan - 10)["next_check"] == "2027-01-09"
assert W.verdict(rows(300, 65), jan)["state"] == "PASS"              # +15c, z over 3: an early pass
assert W.verdict(rows(300, 58), jan)["state"] == "running"           # +8c, z 2.8: alive, not proven
assert W.verdict(rows(300, 58), fin)["state"] == "PASS" and W.verdict(rows(300, 58), fin)["trades"] == 300
assert W.verdict(rows(200, 53), fin)["state"] == "NOT PROVEN"        # the old bar's pass: +3c over 200 is z 0.8
assert W.verdict(rows(199, 70), fin)["state"] == "NOT PROVEN"        # under 200 trades never passes
assert W.verdict(rows(300, 40), jan)["state"] == "FAIL" and W.verdict(rows(99, 30), jan)["state"] == "running"
json.dumps(W.verdict(rows(300, 58), fin), allow_nan=False)
print("kalshi_new_series ok")
