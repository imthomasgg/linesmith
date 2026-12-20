"""Offline test for the matches only Polymarket US lists (UTR): fake league list, match pages and live books, fake
clock, temp files. A retirement there is a match that leaves the list with a score that stops short."""
import gzip, json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tennis_retire_log as L

tmp = tempfile.mkdtemp()
L.TRACK = tmp
L.CSV, L.WINDOWS, L.STATE_FILE, L.LOG, L.KILL = (os.path.join(tmp, f) for f in ("r.csv", "win", "st.json", "l.log", "OFF"))
os.environ.pop("TENNIS_RETIRE_OFF", None)
L.LIST_GAP, L.ASYNC = 0, False
near = lambda a, b, tol=0.011: abs(float(a) - b) <= tol

# ---- names and scores as Polymarket US writes them
assert L.flip("Kos, Dorian") == "Dorian Kos" and L.flip("Dorian Kos") == "Dorian Kos" and L.flip(None) == ""
assert L.flip("De La Cruz, Ana Maria") == "Ana Maria De La Cruz"
for score, short in (("7-6(7-5), 3-4:40-15", True), ("1-4", True), ("6-4, 5-3", True), ("6-4", True), ("", True), ("0-0", True),
                     ("6-4, 3-6, 4-6", False), ("7-5, 5-7, 10-3", False), ("6-4, 6-2", False), ("6-4, 3-6, 1-0(10-8)", False),
                     ("7-6(7-5), 6-7(3-7), 7-6(10-8)", False)):
    assert L.unfinished(score) is short, score

BASE = L.ts("2026-12-20T10:00:00Z")
NOW = [BASE]
L.clock = lambda: NOW[0]
T = lambda: NOW[0] - BASE
RET, FIN, SNAP, SUS = "utr-kos-park-2026-12-20", "utr-lee-diaz-2026-12-20", "utr-roe-poe-2026-12-20", "utr-old-sus-2026-12-19"


def ev(slug, long, short, bid, ask, period="S2", live=True, ended=False, score="6-4, 2-1:15-0", upd=None):
    fl = lambda n: " ".join(reversed(n.split(", ")))
    return {"slug": slug, "title": f"{fl(long)} vs. {fl(short)}", "startTime": "2026-12-20T09:00:00Z", "live": live,
            "ended": ended, "score": score, "period": period,
            "eventState": {"updatedAt": L.iso(upd if upd is not None else NOW[0]),
                           "tennisState": {"tournamentName": "UTR Pro Tennis Series Test", "round": "Pool A"}},
            "markets": [{"slug": "aec-" + slug, "sportsMarketType": "tennis_match_winner", "feeCoefficient": 0.11,
                         "status": "MARKET_STATUS_OPEN",
                         "bestBidQuote": {"value": f"{bid:.4f}"} if bid is not None else None,
                         "bestAskQuote": {"value": f"{ask:.4f}"} if ask is not None else None,
                         "marketSides": [{"description": long, "long": True}, {"description": short, "long": False}]}]}


def utr():
    """The league list as Polymarket US sends it: matches in play first, then the ones still to start."""
    t, out = T(), []
    if t < 302:    # Dorian Kos, the favourite, retires at about 300: the match is off the list on the read at 302
        out.append(ev(RET, "Kos, Dorian", "Park, Jungwon", 0.70, 0.72, score="7-6(7-5), 3-4:40-15"))
    if t < 230:    # an ordinary finish: priced at 200, shown as full time from 210, off the list at 230
        b, a = (0.90, 0.92) if t < 200 else (0.97, 0.99)
        out.append(ev(FIN, "Lee, Sam", "Diaz, Ana", b, a, period="FT" if t >= 210 else "S2", live=t < 210, ended=t >= 210,
                      score="6-4, 6-2" if t >= 210 else "6-4, 5-2:30-0"))
    if t < 152:    # Bo Poe retires at about 150; no live book for this one, only the cached snapshots
        out.append(ev(SNAP, "Roe, Al", "Poe, Bo", 0.30, 0.32, score="6-4, 2-1:0-15"))
    out.sort(key=lambda e: not e["live"])
    out.append(ev(SUS, "Old, Ed", "Sus, Flo", 0.50, 0.52, period="SUS", upd=BASE - 7200))   # left suspended since yesterday
    out += [ev(f"utr-next-{i}-2026-12-20", f"Next, A{i}", f"Later, B{i}", 0.48, 0.52, period="NS", live=False, score="")
            for i in range(3)]
    return out


def page(slug):
    """A match's own page (a 30-second cache: it can still say "in play" for a while after the match is over)."""
    t = T()
    if slug == RET and t >= 310:
        e = ev(RET, "Kos, Dorian", "Park, Jungwon", None, None, period="FT", live=False, ended=True, score="7-6(7-5), 3-4")
        prices, fin = '["0","1"]', BASE + 300.5
    elif slug == FIN and t >= 210:
        e = ev(FIN, "Lee, Sam", "Diaz, Ana", None, None, period="FT", live=False, ended=True, score="6-4, 6-2")
        prices, fin = '["1","0"]', BASE + 208
    elif slug == SNAP and t >= 150:
        e = ev(SNAP, "Roe, Al", "Poe, Bo", None, None, period="FT", live=False, ended=True, score="6-4, 2-1")
        prices, fin = '["1","0"]', BASE + 149
    elif slug == RET:
        return {"event": ev(RET, "Kos, Dorian", "Park, Jungwon", 0.70, 0.72)}
    else:
        return {"error": "not found"}     # (the real site answers 404; either way there is no event to read)
    mk = e["markets"][0]
    mk.update(status="MARKET_STATUS_RESOLVED", outcomePrices=prices,
              outcomes=json.dumps([s["description"] for s in mk["marketSides"]]))
    e["eventState"]["finishedTimestamp"] = L.iso(int(fin)).replace("Z", f".{int(fin % 1 * 10)}00Z")
    return {"event": e}


def snap_book():
    """The cached book of the match without a live stream: a new copy every half minute."""
    td = BASE + T() // 30 * 30
    new = td - BASE >= 180
    md = {"transactTime": L.iso(td), "offers": [{"px": {"value": "0.97" if new else "0.32"}, "qty": "10" if new else "100"}],
          "bids": [{"px": {"value": "0.95" if new else "0.30"}, "qty": "5" if new else "50"}],
          "stats": {"sharesTraded": "900" if new else "800", "notionalTraded": {"value": "330" if new else "300"}}}
    return {"marketData": md}, {"age": str(int(NOW[0] - td))}


def book(bids, offers, shares, usd):
    lv = lambda x: [{"px": {"value": f"{p:.4f}", "currency": "USD"}, "qty": f"{q:.4f}"} for p, q in x]
    return {"marketSlug": "aec-" + RET, "bids": lv(bids), "offers": lv(offers),
            "stats": {"sharesTraded": str(shares), "notionalTraded": {"value": str(usd)}}}


# the live stream's books for the retirement, by the second after which they arrive (bids on Kos = offers of Park)
STREAM = {5: (5.0, book([(0.70, 500), (0.65, 300)], [(0.72, 400)], 1000, 500)),
          301: (301.2, book([(0.70, 500)], [(0.72, 400)], 1000, 500)),          # the 35c offers of Park are pulled
          303: (303.4, book([(0.70, 200)], [(0.72, 400)], 1300, 590)),          # 300 of the 30c offers are bought
          304: (304.6, book([(0.03, 50)], [(0.05, 1000)], 1500, 650)),          # the rest go: Park is now 97c
          320: (320.0, book([(0.02, 50)], [(0.04, 900)], 1500, 650))}
CALLS = []


def http(url, timeout=8):
    CALLS.append(url)
    assert url.startswith(L.PMUS + "/"), url             # nothing here is on Kalshi: its API is never asked
    if "/v2/leagues/utr/events?limit=" in url:
        return {"events": utr()[:int(url.split("limit=")[1])]}, {}, 0.0
    if "/v2/leagues/big/events?limit=" in url:
        return {"events": BIG[:int(url.split("limit=")[1])]}, {}, 0.0
    if url.startswith(L.PMUS + "/v2/leagues/"):
        return {"events": []}, {}, 0.0
    if url.startswith(L.PMUS + "/v1/events/slug/"):
        return page(url.rsplit("/", 1)[1]), {}, 0.0
    if url == f"{L.PMUS}/v1/markets/aec-{SNAP}/book":
        b, h = snap_book()
        return b, h, 0.0
    if url.endswith("/book"):
        return None, {}, 0.0
    raise AssertionError(url)


L.http = http
board = None
for t in range(0, 440):
    NOW[0] = BASE + t
    L.pm_cycle(NOW[0])
    L.k_cycle(NOW[0])
    if t in STREAM:
        L.on_stream("aec-" + RET, BASE + STREAM[t][0], STREAM[t][1])
    if t == 0:
        assert set(L.M) == {"PM:" + RET, "PM:" + FIN, "PM:" + SNAP}, set(L.M)    # the old suspension is not "in play"
        m = L.M["PM:" + RET]
        assert m["names"] == ["Dorian Kos", "Jungwon Park"] and m["tour"] == "UTR" and m["tk"] == []
        assert m["pm"] == {"slug": "aec-" + RET, "league": "utr", "long": 0, "fee": 0.11, "event": RET}
        assert L.SLUGS["aec-" + RET] == "PM:" + RET and L.HEAD["utr"] == 8       # 4 marked live + 4 to spare
    if t == 100:
        board = L.view(NOW[0])
    if t == 215:
        assert L.M["PM:" + FIN]["end"] == BASE + 210 and L.M["PM:" + FIN]["final"]["ended"]   # full time while still listed
    if t == 305:
        m = L.M["PM:" + RET]
        assert m["sig"]["gone"] == BASE + 302 and m["end"] == BASE + 302 and m["final"]["ended"] is False   # page not caught up
    if t == 315:
        assert L.M["PM:" + RET]["final"]["ended"] and L.M["PM:" + RET]["sig"]["pm_fin"] == BASE + 300.5
    if t == 421:
        assert "PM:" + RET in L.M               # written up 2 minutes after the end, not before
assert not L.M and set(L.DONE_KEYS) == {"PM:" + RET, "PM:" + FIN, "PM:" + SNAP} and not L.SLUGS

# the board mid-match: Polymarket's prices to buy each player, no Kalshi side, counted apart from Kalshi's matches
st = board["state"]
assert (st["tracked"], st["pm_matched"], st["pm_only"], st["live"]) == (0, 0, 3, 3), st
lv = {x["match"]: x for x in board["live"]}
x = lv["Dorian Kos vs Jungwon Park"]
assert (x["venue"], x["k_ask"], x["p_ask"], x["status"], x["score"], x["tour"]) == \
    ("polymarket", None, [0.72, 0.30], "live", "7-6(7-5), 3-4:40-15", "UTR"), x
assert x["p_age"] <= 2 and x["tournament"] == "UTR Pro Tennis Series Test"

# the list is read from the top every 2 s while a match is in play (never the whole league), the finished match's
# page a few times, and nothing is asked in a way that side-steps Polymarket's caches
lists = [u for u in CALLS if "/leagues/utr/" in u]
assert 200 <= len(lists) <= 225 and all(u.endswith(("limit=6", "limit=7", "limit=8")) for u in lists), len(lists)
pages = [u.rsplit("/", 1)[1] for u in CALLS if "/v1/events/slug/" in u]
assert pages == [SNAP, FIN, RET, RET], pages                # Kos's page was asked again: its first answer was stale
assert all("?_=" not in u and "&_=" not in u and "offset" not in u for u in lists)
assert not any("kalshi" in u for u in CALLS)

rows = {r["key"]: r for r in L.load_rows()}
assert set(rows) == {"PM:" + RET, "PM:" + FIN, "PM:" + SNAP}, set(rows)
r = rows["PM:" + RET]
assert (r["venue"], r["how"], r["surprise"], r["winner"], r["loser"], r["score"]) == \
    ("polymarket", "retired", "1", "Jungwon Park", "Dorian Kos", "7-6(7-5), 3-4"), r
assert (r["tour"], r["tournament"], r["round"], r["pm_slug"]) == ("UTR", "UTR Pro Tennis Series Test", "Pool A", "aec-" + RET)
# the clocks: the match left Polymarket's scoreboard at 302 (it finished at 300.5 by Polymarket's own clock) and the
# 30c offers of the winner were still there for 2.6 more seconds
assert (r["pre"], r["p_pre"], r["first"], float(r["t0"])) == ("0.3", "0.3", "polymarket score", BASE + 302), r
assert [r[c] for c in ("feed", "pm_feed", "pm_fin", "p_move", "p_clear", "p_feed_left")] == ["0.0", "0.0", "-1.5", "2.6", "2.6", "2.6"], r
assert [r[c] for c in ("k_move", "k_clear", "k_done", "k_pool_sh", "k_gain_0", "k_taken_sh", "p_kmove_left", "p_gain_k0")] == [""] * 8
# what was on offer: 200 shares at 30c in the last book before the price went; after the scoreboard, 500 at 30c
# for 1.4 s, then 200, then nothing
g = lambda n: n * (0.70 - 0.11 * 0.30 * 0.70)
assert (r["p_src"], r["p_pool_sh"], r["p_pool_usd"], r["p_pool_age"]) == ("stream", "200.0", "60.0", "0.0") and near(r["p_pool_gain"], g(200))
assert near(r["p_gain_0"], g(500)) and near(r["p_gain_1"], g(500)) and near(r["p_gain_2"], g(200)) and r["p_gain_5"] == "0.0", r
assert (r["p_traded_sh"], r["p_traded_usd"], r["note"]) == ("200.0", "60.0", ""), r
with gzip.open(os.path.join(L.WINDOWS, r["window"]), "rt", encoding="utf-8") as f:
    w = json.load(f)
assert r["window"].endswith("/PM_" + RET + ".json.gz") and w["winner"] == 1 and w["names"] == ["Dorian Kos", "Jungwon Park"]
assert w["kalshi"] == [] and w["trades"] == [] and w["final"]["prices"] == [0.0, 1.0] and w["final"]["period"] == "FT"
assert [round(x[0] - BASE, 1) for x in w["pm_books"]] == [301.2, 303.4, 304.6, 320.0] and all(x[6] == 1 for x in w["pm_books"])
assert [x[1:] for x in w["pm_top"] if x[0] == BASE + 300] == [[0.7, 0.72]] and w["sig"]["gone"] == BASE + 302

# the ordinary finish: one row, no snapshots; its clocks are Polymarket's price at 99c and its scoreboard
r2 = rows["PM:" + FIN]
assert (r2["venue"], r2["how"], r2["surprise"], r2["winner"], r2["score"], r2["pre"], r2["first"], r2["feed"], r2["pm_fin"]) == \
    ("polymarket", "finished", "0", "Sam Lee", "6-4, 6-2", "0.92", "polymarket price", "10.0", "8.0"), r2
assert r2["window"] == "" and r2["p_pool_sh"] == "" and float(r2["t0"]) == BASE + 200

# no live book (no key, or the stream is down): the cached snapshots still show roughly when the price went
r3 = rows["PM:" + SNAP]
assert (r3["how"], r3["surprise"], r3["winner"], r3["loser"], r3["score"], r3["first"]) == \
    ("retired", "1", "Al Roe", "Bo Poe", "6-4, 2-1", "polymarket score"), r3
assert [r3[c] for c in ("pre", "feed", "pm_fin", "p_move", "p_clear", "p_feed_left")] == ["0.32", "0.0", "-3.0", "28.0", "28.0", "28.0"], r3
assert (r3["p_src"], r3["p_pool_sh"], r3["p_pool_usd"], r3["p_pool_age"]) == ("snapshot", "100.0", "32.0", "30.0"), r3
assert near(r3["p_pool_gain"], 100 * (0.68 - 0.11 * 0.32 * 0.68)) and r3["p_gain_0"] == "" and r3["p_gain_5"] == ""

# ---- the tab's numbers: these endings are kept apart from the ones clocked against Kalshi
v = L.view(NOW[0])
assert v["counts"] == {"matches": 3, "retired": 2, "surprise": 2, "retired_surprise": 2} and v["live"] == []
assert v["retired"]["n"] == 0 and v["other"]["n"] == 0
a = v["pm_only"]
assert (a["n"], a["retired"], a["with_feed"], a["feed_lag"], a["p_feed_left"], a["p_left"], a["p_stream"]) == (2, 2, 2, -15.3, 15.3, 1, 1), a
assert near(a["p_gain_0"], g(500)) and near(a["p_gain_2"], g(200)) and a["p_gain_5"] == 0.0 and a["p_pool_gain"] > 190
assert [x["key"] for x in v["rows"]] == ["PM:" + RET, "PM:" + SNAP]
json.dumps(v, allow_nan=False)

# ---- a finished match is not picked up again, and state survives a restart
L.save_state()
L.DONE_KEYS.clear()
L.load_state()
assert set(L.DONE_KEYS) == {"PM:" + RET, "PM:" + FIN, "PM:" + SNAP}

# ---- more matches in play than one read holds: the read grows, and a match missing from a part-read is not "over"
BIG = [ev(f"big-{i}", f"Home, H{i}", f"Away, A{i}", 0.50, 0.52) for i in range(7)] + \
      [ev("big-ns", "Next, N", "Later, L", 0.5, 0.52, period="NS", live=False, score="")]
NOW[0] = BASE + 1000
L.pm_only_cycle("big", NOW[0])
assert L.HEAD["big"] == 12 and len(L.M) == 6               # six in play and nothing after them: there may be more
NOW[0] += 2
L.pm_only_cycle("big", NOW[0])
assert L.HEAD["big"] == 11 and len(L.M) == 7               # the whole list this time
L.HEAD["big"] = 3
NOW[0] += 2
L.pm_only_cycle("big", NOW[0])
assert L.HEAD["big"] == 6 and not any("gone" in m["sig"] for m in L.M.values())
del BIG[2]                                                 # one ends: it is gone once a read holds the whole list
NOW[0] += 2
L.pm_only_cycle("big", NOW[0])
assert L.HEAD["big"] == 12 and not any("gone" in m["sig"] for m in L.M.values())
NOW[0] += 2
L.pm_only_cycle("big", NOW[0])
assert [k for k, m in L.M.items() if "gone" in m["sig"]] == ["PM:big-2"] and L.M["PM:big-2"]["sig"]["gone"] == NOW[0]
L.k_cycle(NOW[0])
assert L.M["PM:big-2"]["end"] == NOW[0]
BIG.insert(0, ev("big-2", "Home, H2", "Away, A2", 0.50, 0.52))   # back on the list (a blip): not over after all
NOW[0] += 2
L.pm_only_cycle("big", NOW[0])
L.k_cycle(NOW[0])
assert not any("gone" in m["sig"] or m["end"] is not None for m in L.M.values()) and len(L.M) == 7

# ---- a match that goes into a long suspension is let go, and picked up again when play resumes
BIG[0] = ev("big-2", "Home, H2", "Away, A2", 0.50, 0.52, period="SUS", upd=NOW[0] - 60)
NOW[0] += 2
L.pm_only_cycle("big", NOW[0])
assert L.M["PM:big-2"]["feed"]["stop"] == "suspended" and L.M["PM:big-2"]["sig"]["stop"] == NOW[0]
BIG[0] = ev("big-2", "Home, H2", "Away, A2", 0.50, 0.52, period="SUS", upd=NOW[0] - 3600)
NOW[0] += 2
L.pm_only_cycle("big", NOW[0])
assert "PM:big-2" not in L.M and "PM:big-2" not in L.DONE_KEYS and "aec-big-2" not in L.SLUGS
BIG[0] = ev("big-2", "Home, H2", "Away, A2", 0.50, 0.52)
NOW[0] += 2
L.pm_only_cycle("big", NOW[0])
assert "PM:big-2" in L.M

# ---- a cancelled match (walkover) and one with no settled result are rows with a note, not a crash
m = L.pm_only_new(L.pm_parse(BIG[1]), "big", NOW[0])
m.update(end=NOW[0], feed={"status": "ended", "ms": "CAN", "stop": "", "winner": "", "score": "0-0"}, sig={"feed": NOW[0]},
         final={"ended": True, "period": "CAN", "score": "0-0", "fin": "", "status": "", "outcomes": [], "prices": [0.5, 0.5]})
m["p"].append((NOW[0] - 5, 0.50, 0.52))
row, win = L.analyse_pm(m)
assert (row["how"], row["note"], row["venue"], win) == ("cancelled", "no winner seen", "polymarket", None), row
m.update(final=None, feed=dict(m["feed"], ms="S2", status="live", score="6-4, 1-0"), sig={"gone": NOW[0]})
row, win = L.analyse_pm(m)
assert (row["how"], row["note"], win) == ("unknown", "no winner seen", None), row
print("ok")
