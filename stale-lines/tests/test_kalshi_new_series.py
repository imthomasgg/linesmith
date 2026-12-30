"""Offline test for the Kalshi new-series watcher and its paper taker rule (fake Kalshi, fake clock, temp files)."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.LOG = os.path.join(tmp, "l.log")
S.DAILY_FILE = os.path.join(tmp, "no_webhook")
import kalshi_temp as T
import kalshi_new_series as W
T.CAL_FILE, T.EVENTS_FILE, T.OLD_STATE, T.EXTRA_FILE = (os.path.join(tmp, f) for f in ("cal.json", "e.json", "old.json", "x.json"))
W.LOG_CSV, W.TAKES, W.STATE_FILE = (os.path.join(tmp, f) for f in ("n.csv", "t.csv", "ns.json"))
for k in ("KALSHI_NEW_DIGEST", "KALSHI_NEW_WEBHOOK", "STALE_DAILY_WEBHOOK", "DISCORD_WEBHOOK"):
    os.environ.pop(k, None)

# paper only: no POST / DELETE, no request body, no auth headers, no credentials
src = open(W.__file__.replace(".pyc", ".py")).read()
for bad in ("method=", "POST", "DELETE", "data=", "KALSHI-ACCESS", "private_key", "Authorization", "api_key", "urlopen"):
    assert bad not in src, bad
assert (W.TAKE_EDGE, W.TAKE_QTY, W.EVENT_TAKES, W.BAR_EDGE, W.BAR_N, W.FUTILE_N, W.CHECKPOINT) == (0.10, 5, 2, 0.03, 200, 100, "2027-03-13")
assert (W.Z_FINAL, W.Z_EARLY, W.INTERIM, W.CHECK_AT, W.PRICE_EVERY) == (1.96, 3.0, ["2027-01-09", "2027-02-06"], "2027-03-13T17:00:00Z", 600)
for gone in ("kalshi_temp_mm", "kalshi_maker_paper"):   # scrapped 2026-12-21: nothing may need them again
    assert gone not in sys.modules and "import " + gone not in src, gone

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
# the weather model's own cycle is tested in test_kalshi_temp_events.py; here it only has to run first, every cycle
PRICED = []
T.price_events = lambda now: PRICED.append(now)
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
assert "min_updated_ts" not in CALLS[0] and W.STATE["series"] == 5 and PRICED == [NOW[0]]
assert not os.path.exists(T.EXTRA_FILE) or json.load(open(T.EXTRA_FILE)) == []   # EGLL is already in the book's list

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
assert json.load(open(T.EXTRA_FILE)) == ["KXHIGHCYSSY"] and T.series_list()[-1] == "KXHIGHCYSSY"
assert len(W.load_state()["seen"]) == 10 and W.STATE["new"] == 5
v = W.view()
json.dumps(v, allow_nan=False)
assert v["found"] == 7 and v["leads"] == 5 and v["series"][0]["found_at"] == iso(NOW[0]) and v["verdict"]["state"] == "running"
assert v["model"]["settled_days"] == 0 and v["rules"]["price_min"] == 10
# a failed pricing cycle is logged and doesn't stop the watch
def broken(now):
    raise RuntimeError("open-meteo down")
T.price_events = broken
W.run()
assert T.BOOK["error"] == "RuntimeError: open-meteo down" and W.STATE["last_run"] == iso(NOW[0])
T.price_events = lambda now: PRICED.append(now)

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
assert "KXNHLGAME" not in txt and "KXHIGHCEGLL" not in txt and "Temperature taker rule (paper): 0 trades" in txt
assert "market making" not in txt and "fills" not in txt
assert "final check on 2027-03-13; next check 2027-01-09." in txt
NOW[0] += 3600
W.run()
assert len(POSTS) == 1                                      # one a day
NOW[0] += 86400
W.run()
assert len(POSTS) == 1                                      # the next day: nothing new, nothing sent
os.environ["KALSHI_NEW_DIGEST"] = "0"
assert W.hook() is None

# a broken entry in Kalshi's list (2026-12-23): text the log can't hold is cleaned, no link in disguise reaches the digest,
# and an entry that won't read at all doesn't stop the paper rule or the digest
odd = dict(ser("KXODD", "Half \ud83d moon [Claim your credit](https://evil.example)" + "x" * 200_000, "Economics", "daily", "ODD.pdf"),
           settlement_sources=[None, {"name": None}, {"name": "AAA"}], tags=[None, "t"])
c = W.classify(odd, set(), NOW[0])
assert c["title"].startswith("Half  moon [Claim your credit] (https: //") and len(c["title"]) <= 301 and c["lead"] == 1
assert "AAA" in c["sources"] and "https://evil" not in W.digest_text([dict(c, found_at=iso(NOW[0]))], iso(NOW[0] - 60), NOW[0])
assert "](" not in W.digest_text([dict(c, found_at=iso(NOW[0]))], iso(NOW[0] - 60), NOW[0])
keep = W.load()
W.save({**keep, "KXODD": c})                                # it saves, and reads back
assert W.load()["KXODD"]["title"] == c["title"]
W.save(keep)
# entries that won't read are left out, and the new series next to them is still found
bad = [None, "x", dict(odd, ticker=["KXLIST"]), dict(odd, ticker=5), dict(odd, ticker="KXBADCAT", category=["a"]),
       dict(odd, ticker="KXBADTITLE", title=7), dict(odd, ticker="KXFEE", fee_type="\ud83d"), ser("KXREAL", "Real one", "Economics", "daily", "R.pdf")]
SERIES_ALL += bad
NOW[0] += 3600
W.run()
got = set(W.load()) - set(keep)
assert got == {"KXFEE", "KXREAL", "KXBADTITLE"} and W.STATE["error"] is None, (got, W.STATE)
assert "KXBADCAT" not in W.load_state()["seen"]             # looked at again next time
del SERIES_ALL[-len(bad):]
W.save(keep)

# a new series whose own markets won't read (self-audit 2026-12-30): it and the one next to it are still found and saved, and
# its markets are asked for again an hour later. It used to end the watch before the save, every hour.
real_log, said = S.log, []
S.log = said.append
pair = [ser("KXZNULL", "Null markets", "Economics", "daily", "Z1.pdf"), ser("KXAGOOD", "Good one", "Economics", "daily", "Z2.pdf")]
fine = [{"status": "active", "open_time": "2026-12-19T20:30:00Z"}]
MARKETS["KXAGOOD"] = fine
SERIES_ALL += pair
for ms, evs in (([None, "x"] + fine, [None]), (fine, [{"mutually_exclusive": True, "markets": [None, "x"]}])):  # odd entries: skipped
    MARKETS["KXZNULL"], EVENTS["KXZNULL"] = ms, evs
    assert W.check_markets(dict(ticker="KXZNULL", model="ladder check"), NOW[0]) is True, ms
d = dict(ticker="KXZNULL", model="")                        # half an emoji in a time: kept out of the log, which couldn't be saved
MARKETS["KXZNULL"] = [{"status": "active", "open_time": "2026\ud83d"}]
assert W.check_markets(d, NOW[0]) and d["first_open"] == "2026"
MARKETS["KXZNULL"] = [{"status": "active", "open_time": 5}] + fine                                              # won't read
NOW[0] += 3600
W.run()
got = W.load()
assert set(got) - set(keep) == {"KXZNULL", "KXAGOOD"} and W.STATE["error"] is None, (set(got) - set(keep), W.STATE)
assert got["KXAGOOD"]["checked_at"] and not got["KXZNULL"]["checked_at"] and {"KXZNULL", "KXAGOOD"} <= set(W.load_state()["seen"])
assert [x for x in said if "the markets of KXZNULL won't read" in x], said
MARKETS["KXZNULL"] = fine
NOW[0] += 3600
W.run()
assert W.load()["KXZNULL"]["checked_at"] == iso(NOW[0]) and W.load()["KXZNULL"]["markets"] == "1"
S.log = real_log
del SERIES_ALL[-2:]
W.save(keep)


def boom(now):
    raise ValueError("watch down")


ran, real_watch, W.watch = [], W.watch, boom
real_price, W.price = W.price, lambda now: ran.append("price")
real_digest, W.digest = W.digest, lambda now: ran.append("digest")
NOW[0] += 3600
W.run()
assert ran == ["price", "digest"] and W.STATE["error"] == "ValueError: watch down" and W.STATE["last_run"] == iso(NOW[0])
W.watch, W.price, W.digest = real_watch, real_price, real_digest
W.run()
assert W.STATE["error"] is None                             # tried again at the next cycle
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
state = T.load_events()
state["events"][EV] = {"series": "KXHIGHCEGLL", "station": "EGLL", "kind": "high", "unit": "C", "t0": T1 - 86400,
                       "t1": T1, "close": T1 - 60, "bands": [[tks[0], None, 5], [tks[1], 6, 7], [tks[2], 8, 9],
                                                             [tks[3], 10, 11], [tks[4], 12, 13], [tks[5], 14, None]],
                       "fair": {"at": NOW[0] - 60, "skip": None, "mu": 10.3, "sigma": 1.2, "lead_h": 20, "obs": None,
                                "probs": probs, "quotes": {t: [0.01, 0.33] for t in tks}}}
state["events"][EV]["fair"]["quotes"][tks[4]] = [0.45, 0.99]   # someone bids 45c for a 20% band
T.save_events(state)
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
assert a["depth"] == "0.33x3 0.5x40" and b["depth"] == "0.55x50 0.99x9"      # every offer on our side, best first
assert "depth" not in W.view()["takes"][0] and W.view()["by_size"]["entries"] == 2
NOW[0] += 600
state = T.load_events(); state["events"][EV]["fair"]["at"] = NOW[0] - 60; T.save_events(state)
W.run()
assert len(W.load(W.TAKES, "id")) == 2                      # one entry per market and side, two per event
# a stale fair value, a model skip, or a book that no longer shows the price: no entry
os.remove(W.TAKES)
state = T.load_events(); state["events"][EV]["fair"]["at"] = NOW[0] - W.FAIR_MAX_AGE - 1; T.save_events(state)
W.run()
assert W.load(W.TAKES, "id") == {}
state = T.load_events(); state["events"][EV]["fair"].update(at=NOW[0] - 60, skip="airport reading too old"); T.save_events(state)
W.run()
assert W.load(W.TAKES, "id") == {}
state = T.load_events(); state["events"][EV]["fair"].update(skip=None); T.save_events(state)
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

# the same entries at bigger sizes, from the logged order book (Thomas, 2026-12-26)
LV = [(0.48, 5.0), (0.53, 20.0), (0.59, 100.0)]
assert W.depth_text([(0.41, 100), (0.52, 5), (0.47, 20.5), (0.0, 7), (1.0, 7)]) == "0.48x5 0.53x20.5 0.59x100"
assert W.depth_of({"depth": "0.48x5 0.53x20 0.59x100"}) == LV
assert W.depth_text([(0.4, 1234567.25)]) == "0.6x1234567.25"
assert W.depth_of({}) == W.depth_of({"depth": None}) == W.depth_of({"depth": "junk"}) == []
assert W.walk(LV, 0.64, 100, 0.0001)[0] == 125               # all three prices are under 64c after the fee: buys them out
n, cost = W.walk(LV, 0.64, 50, 0.0001)                      # and $50 stops part way through the third
want = (50 - 5 * (0.48 + 0.07 * 0.48 * 0.52) - 20 * (0.53 + 0.07 * 0.53 * 0.47)) / (0.59 + 0.07 * 0.59 * 0.41) + 25
assert abs(n - want) < 0.011 and 49.98 < cost <= 50.01
assert W.walk(LV, 0.60, 100, 0.0001) == (25.0, round(5 * 0.48 + 20 * 0.53 + 0.44, 4))    # 59c + fee is over 60c: stops there
assert W.walk(LV, 0.60, 100, W.TAKE_EDGE) == (5.0, round(5 * 0.48 + 0.09, 4))            # the rule's 10c edge: only the 48c
n, cost = W.walk(LV, 0.60, 10, 0.0001)
assert 5 < n < 25 and 9.97 < cost <= 10.01
assert W.walk([], 0.6, 10, 0.0001) == (0.0, 0.0) and W.walk([(0.6, 9.0)], 0.6, 10, 0.0001) == (0.0, 0.0)


def sized(i, res, **k):
    pay, pnl = {"win": ("5", "2.51"), "loss": ("0", "-2.49"), "": ("", "")}[res]
    return dict({"placed_at": f"2026-12-2{i}T00:00:00Z", "event": f"KXHIGHCEGLL-D{i}", "station": "EGLL", "price": "0.48",
                 "qty": "5", "cost": "2.49", "fair": "0.6", "result": res, "payout": pay, "profit": pnl,
                 "depth": "0.48x5 0.53x20 0.59x100"}, **k)


bs = W.by_size([sized(7, "win"), sized(8, "loss"), sized(9, ""), sized(6, "win", depth=None)])
assert (bs["entries"], bs["settled"], bs["without"], bs["since"]) == (3, 2, 1, "2026-12-27T00:00:00Z")
assert bs["tested"] == {"spent": 2.49, "contracts": 5.0, "profit": 0.02, "roi": 0.4}
got = {(r["mode"], r["size"]): r for r in bs["rows"]}
assert list(got) == [(m, x) for m in ("any", "rule") for x in (10, 25, 50, 100)]
r = got["any", 100]                                         # only $13.44 of the $100 could be spent, on 25 contracts
assert (r["entries"], r["settled"], r["spent"], r["full"], r["contracts"]) == (3, 2, 13.44, 0, 25.0)
assert r["profit"] == round(25 - 26.88, 2) and r["staked"] == 26.88 and r["roi"] == round(100 * (25 - 26.88) / 26.88, 1)
assert r["model_edge"] == round((25 * 0.6 - 13.44) / 25, 4) and r["lo"] < r["roi"] < r["hi"]
assert got["any", 10]["full"] == 3 and got["rule", 100]["spent"] == got["rule", 10]["spent"] == 2.49
none = W.by_size([])
assert none["entries"] == 0 and none["since"] is None and none["rows"][0]["roi"] is None
json.dumps([bs, none], allow_nan=False)

# the verdict: a significance bar, on 200+ trades
def row(i, profit, when="2026-12-25T00:00:00Z"):
    return {"id": str(i), "placed_at": when, "event": f"KXHIGHCS{i % 10}-D{i // 10}", "station": f"S{i % 10}", "qty": 1,
            "profit": profit, "result": "win" if profit > 0 else "loss", "net_edge": 0.1, "side": "yes"}


def rows(n, wins):
    return [row(i, 0.5 if (i * 37) % 100 < wins else -0.5) for i in range(n)]


jan, fin = S.ts("2027-01-09T17:00:00Z") + 1, S.ts(W.CHECK_AT) + 1
assert W.verdict(rows(300, 65), jan - 10)["state"] == "running" and W.verdict(rows(300, 65), jan - 10)["next_check"] == "2027-01-09"
assert W.verdict(rows(300, 65), jan)["state"] == "PASS"              # +15c, z over 3: an early pass
assert W.verdict(rows(300, 58), jan)["state"] == "running"           # +8c, z 2.8: alive, not proven
assert W.verdict(rows(300, 58), fin)["state"] == "PASS" and W.verdict(rows(300, 58), fin)["trades"] == 300
assert W.verdict(rows(200, 53), fin)["state"] == "NOT PROVEN"        # the old bar's pass: +3c over 200 is z 0.8
assert W.verdict(rows(199, 70), fin)["state"] == "NOT PROVEN"        # under 200 trades never passes
assert W.verdict(rows(300, 40), jan)["state"] == "FAIL" and W.verdict(rows(99, 30), jan)["state"] == "running"
json.dumps(W.verdict(rows(300, 58), fin), allow_nan=False)
# the standard error: entries of one city and day (or of one day, if wider) count as one bet
def rec(i, profit, station="EGLL", day="D1", qty=1.0, when="2026-12-25T00:00:00Z", result=None):
    return {"id": str(i), "placed_at": when, "event": f"KXHIGHC{station}-{day}", "station": station, "qty": qty,
            "profit": profit, "result": ("win" if profit > 0 else "loss") if result is None else result, "net_edge": 0.1,
            "side": "yes"}


es = W.edge_stats([rec(1, 1.0, "EGLL", "D1", 5), rec(2, -0.5, "EGLL", "D2", 5)])
assert abs(es["per"] - 0.05) < 1e-9 and abs(es["se"] - 0.15) < 1e-9 and abs(es["z"] - 1 / 3) < 1e-9 and es["clusters"] == 2
assert abs(es["lo"] - (0.05 - 1.96 * 0.15)) < 1e-9 and abs(es["hi"] - (0.05 + 1.96 * 0.15)) < 1e-9
es = W.edge_stats([rec(1, 1.0, "EGLL", "D1", 5), rec(2, -0.5, "EGLL", "D2", 5), rec(3, 0.5, "RJTT", "D1", 5)])
assert abs(es["per"] - 1 / 15) < 1e-9 and es["clusters"] == 3 and es["days"] == 2 and abs(es["se"] - 5 / 3 / 15) < 1e-6
assert W.edge_stats([])["per"] is None and W.edge_stats([rec(1, 1.0)])["se"] is None   # one bet: no error to speak of
res = lambda v: [c["result"] for c in v["checks"]]
feb = S.ts("2027-02-06T17:00:00Z") + 1
# +10c over 300 entries packed into 15 city-days is z under 1, not 3+
packed = [rec(i, 0.5 if (i // 20) % 5 < 3 else -0.5, f"S{(i // 20) % 10}", f"D{i // 20}") for i in range(300)]
v = W.verdict(packed, fin)
assert v["per_contract"] == 0.1 and v["city_days"] == 15 and v["z"] < 1.2 and v["state"] == "NOT PROVEN"
# a check reads only the entries made before it, once they have settled
late = rows(150, 62) + [rec(1000 + i, 0.5, f"S{i % 10}", f"L{i}", when="2027-01-20T00:00:00Z") for i in range(100)]
assert res(W.verdict(late, jan)) == ["alive, not proven"] and W.verdict(late, jan)["checks"][0]["n"] == 150
assert W.verdict(rows(300, 65) + [rec(999, "", result="")], jan)["state"] == "waiting for the last days to settle"
assert W.verdict(rows(300, 65) + [rec(999, "", result="", when="2027-01-20T00:00:00Z")], jan)["state"] == "PASS"
assert W.verdict(rows(300, 40), jan - 10)["today"] == "would fail an interim check today"
print("kalshi_new_series ok")
