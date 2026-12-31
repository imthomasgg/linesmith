"""Offline test for the paper test of Kalshi's liquidity rewards (fake Kalshi, fake clock, temp files)."""
import json, os, re, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK, S.LOG = tmp, os.path.join(tmp, "l.log")
import kalshi_temp as T
import kalshi_rewards as R
for a, f in (("FILLS", "f.csv"), ("DAYS", "d.csv"), ("ACTIONS", "a.jsonl"), ("STATE_FILE", "s.json"), ("MARKETS_FILE", "m.json"), ("KILL", "KILL")):
    setattr(R, a, os.path.join(tmp, f))

# paper only: nothing but public GETs through kalshi_temp.fetch
src = open(R.__file__, encoding="utf-8").read()
for bad in ("method=", "POST", "DELETE", "data=", "private_key", "Authorization", "api_key", "urlopen", "Request(", "S.post"):
    assert bad not in src, bad
# the rule and the pass bar are locked
assert (R.HORIZON, R.LAST, R.QTY, R.MIN_RATE, R.MIN_EARN, R.BANKROLL, R.EVENT_CAP, R.STOP_LOSS) == (48 * 3600, 3600, 500, 0.005, 0.25, 10000, 500, 2000)
assert (R.EVERY, R.SELECT_EVERY, R.JUMP, R.JUMP_EDGE, R.JUMP_WINDOW, R.FILL_STOP, R.COOLDOWN) == (30, 300, 0.03, 0.02, 600, 100, 1800)
assert (R.BAR_RATE, R.BAR_N, R.FUTILE_N, R.Z_FINAL, R.Z_EARLY, R.INTERIM, R.CHECKPOINT) == (3.0, 40, 20, 1.96, 3.0, ["2027-01-14"], "2027-01-28")
for s, out in (("KXAAAGASW", 1), ("KXAAAGASD", 1), ("KXAAAGASM", 0), ("KXNGASW", 1), ("KXTXERCOTPEAK", 1), ("KX30YMORTW", 0), ("KXAPRPOTUS", 0), ("KXGASTATEHOME", 0)):
    assert bool(R.SKIP.search(s)) == bool(out), s

# ---------------------------------------------------------------- Kalshi's scoring
near = lambda a, b, e=1e-6: abs(a - b) < e
assert R.reference([(.40, 50), (.39, 149), (.38, 1)], 1000) == .38 and R.reference([(.4, 199)], 1000) is None
assert R.lip_side([(.40, 500)], 1000, .5) == (False, 0.0)                              # short of the target: nobody is paid
ok, sh = R.lip_side([(.40, 500)], 1000, .5, (.40, 500))
assert ok and near(sh, .5)                                                             # our bid gets it there, half the score
ok, sh = R.lip_side([(.40, 100), (.39, 400), (.38, 5000)], 1000, .5, (.39, 500))
assert ok and near(sh, 500 / (100 + 400 + 500))                                        # the reference is 39c, 38c isn't reached
ok, sh = R.lip_side([(.40, 600), (.38, 600)], 1000, .5, (.39, 100))
assert ok and near(sh, 50 / (600 + 50 + 150))                                          # one cent below: half, two: a quarter
P = {"rate": 100 / 86400, "target": 1000, "discount": .5}
assert R.shares({"yes": [(.4, 1000)], "no": [(.5, 400)]}, P, {"yes": (.4, 500)}) is None
sh = R.shares({"yes": [(.4, 1500)], "no": [(.5, 1000)]}, P, {"yes": (.4, 500)})
assert near(sh["yes"], .25) and sh["no"] == 0 and near(R.per_day(P, sh["yes"]), 12.5)

# ---------------------------------------------------------------- risk
assert R.market_worst(None, {"yes": (500, .4), "no": (500, .5)}) == 250                # only one of them can lose
assert near(R.market_worst({"yes": 500, "no": 0, "cost": 200}, {"no": (500, .5)}), 200)   # it fills and NO wins: 200 + 250 - 500
assert near(R.market_worst({"yes": 500, "no": 500, "cost": 450}, {}), 0)               # a pair pays a dollar
assert R.room(None, "yes") == 500 and R.room({"yes": 500, "no": 0}, "yes") == 0 and R.room({"yes": 500, "no": 0}, "no") == 500

# ---------------------------------------------------------------- fills
T0 = S.ts("2027-01-04T15:00:00Z")


def quote(side="yes", price=.40, ahead=300):
    return {"side": side, "price": price, "qty": 500, "filled": 0.0, "ahead": ahead, "last_check": T0, "how": ""}


def trade(t, yes, n, taker, **kw):
    return {"created_time": S.iso(T0 + t), "yes_price_dollars": f"{yes:.4f}", "no_price_dollars": f"{1 - yes:.4f}", "count_fp": f"{n:.2f}", "taker_side": taker, **kw}


q = quote()
assert R.fill(q, [trade(-5, .40, 900, "no"), trade(5, .41, 900, "no"), trade(6, .40, 200, "no")], None, T0 + 30) == 0 and q["ahead"] == 100
assert R.fill(q, [trade(6, .40, 200, "no")], None, T0 + 60) == 0 and q["ahead"] == 100      # the same trade read again
assert R.fill(q, [trade(40, .40, 150, "no")], None, T0 + 60) == 50 and q["how"] == "queue"  # 100 ahead of us, then ours
assert R.fill(q, [trade(50, .40, 90, "no"), trade(51, .38, 5000, "no", is_block_trade=True)], None, T0 + 60) == 90
assert R.fill(q, [trade(55, .39, 70, "no")], None, T0 + 60) == 70                           # through our price: the queue is gone
assert R.fill(q, [trade(99, .30, 70, "no")], None, T0 + 60) == 0                            # after the close
q = quote("no", .55, 1000)
assert R.fill(q, [trade(5, .45, 100, "yes")], None, T0 + 30) == 0 and q["ahead"] == 900
assert R.fill(q, [trade(6, .45, 40, "no")], None, T0 + 30) == 40 and q["how"] == "through"  # someone paid 55c for NO: we bid that
q = quote(ahead=300)
assert R.fill(q, None, {"yes": [(.40, 120)], "no": [(.55, 10)]}, T0 + 30) == 0 and q["ahead"] == 120   # cancellations ahead of us
assert R.fill(q, None, {"yes": [], "no": [(.62, 80), (.60, 30), (.59, 500)]}, T0 + 30) == 110 and q["how"] == "crossed"
assert R.fill(quote(), [None, {}, trade(5, .4, 0, "no"), {"created_time": 7}][1:], None, T0 + 30) == 0  # a trade that won't read

# the trades are asked for when the bids at our price or better have shrunk, not when they have grown
q = quote(); q["sig"] = R.signature({"yes": [(.41, 50), (.40, 300), (.39, 900)]}, q)
assert q["sig"] == [[.41, 50], [.40, 300]] and not R.shrunk(q, {"yes": [(.42, 5), (.41, 50), (.40, 400)]})
assert R.shrunk(q, {"yes": [(.41, 50), (.40, 299)]}) and R.shrunk(q, {"yes": [(.40, 900)]}) and R.shrunk(q, None)

# ---------------------------------------------------------------- jumps and clocks
h = []
assert not R.jumped(h, .50, T0) and not R.jumped(h, .52, T0 + 60) and R.jumped(h, .53, T0 + 120)
assert not R.jumped(h, .55, T0 + 730)                                                  # the older prices are out of the window
h = []
assert not R.jumped(h, .05, T0) and R.jumped(h, .07, T0 + 60)
et = lambda s: S.ts(f"2027-01-04T{s}:00-05:00")
assert R.in_window(et("08:20"), R.RELEASES[0]) and not R.in_window(et("08:45"), R.RELEASES[0]) and R.in_window(et("03:15"), R.GAS_WINDOW)

# ---------------------------------------------------------------- whole looks against a fake Kalshi
NOW = [et("16:00")]
R.clock = lambda: NOW[0]
iso, H = S.iso, 3600
SER = {"KXPOL": "Politics", "KX30YMORTW": "Economics", "KXNBA": "Sports", "KXAAAGASW": "Economics", "KXFAR": "Politics"}
MK, PROG, BOOK, TR, SEEN = {}, [], {}, {}, []


def market(tk, close_h, reward=100.0, days=1, yes=((.40, 1500),), no=((.55, 1500),)):
    ser, ev = tk.split("-")[0], tk.rsplit("-", 1)[0]
    MK[tk] = {"ticker": tk, "event_ticker": ev, "close_time": iso(NOW[0] + close_h * H), "status": "active", "volume_fp": "0", "title": "Will " + tk, "result": ""}
    PROG.append({"market_ticker": tk, "event_ticker": ev, "series_ticker": ser, "incentive_type": "liquidity", "start_date": iso(NOW[0] - H),
                 "end_date": iso(NOW[0] - H + days * 86400), "period_reward": int(reward * 10000), "target_size_fp": "1000.00", "discount_factor_bps": 5000})
    BOOK[tk] = {"yes": [list(x) for x in yes], "no": [list(x) for x in no]}


def fetch(url, lane, timeout=40, back=3):
    assert lane == "kalshi"
    p = url[len(T.KB):]
    SEEN.append(p.split("?")[0])
    if p.startswith("/incentive_programs"):
        return {"incentive_programs": PROG + [None, {"market_ticker": 5}], "next_cursor": ""}
    if p.startswith("/series/"):
        s = p.split("/")[2]
        return {"series": {"ticker": s, "category": SER[s], "fee_type": "quadratic_with_maker_fees" if s == "KX30YMORTW" else "quadratic", "fee_multiplier": 1, "title": s}}
    if p.startswith("/series"):
        return {"series": [{"ticker": s, "category": c, "fee_type": "quadratic", "fee_multiplier": 1} for s, c in SER.items()]}
    if p.startswith("/markets/orderbooks"):
        lv = lambda x: [[f"{a:.4f}", f"{n:.2f}"] for a, n in sorted(x)]                 # Kalshi lists them worst first
        return {"orderbooks": [None, {"ticker": "X"}] + [{"ticker": t, "orderbook_fp": {"yes_dollars": lv(BOOK[t]["yes"]), "no_dollars": lv(BOOK[t]["no"])}}
                                                          for t in re.findall(r"tickers=([^&]+)", p) if t in BOOK]}
    if p.startswith("/markets/trades"):
        return {"trades": TR.get(re.search(r"ticker=([^&]+)", p).group(1), []), "cursor": ""}
    if p.startswith("/markets?"):
        return {"markets": [MK[t] for t in p.split("tickers=")[1].split(",") if t in MK]}
    raise AssertionError(p)


T.fetch = fetch
market("KXPOL-A-1", 30)                                    # taken, both sides
market("KXPOL-A-2", 30, yes=((.30, 1500),), no=((.68, 1500),))   # same event: over the $500 cap with the first
market("KXPOL-B-1", 30, reward=1.0)                        # pays too little for the risk
market("KXPOL-C-1", 30, yes=((.02, 4000),), no=((.97, 95000),))   # only the cheap side is worth it
market("KXPOL-D-1", .5)                                    # last hour
market("KXFAR-A-1", 72)                                    # too far out
market("KXNBA-A-1", 20); market("KXAAAGASW-A-1", 20)       # not these
market("KXPOL-E-1", 30, no=((.55, 150),))                  # one side too thin to have a price
R.run()                                                    # the first look only reads when the markets close
NOW[0] += 300
R.run()
st = R.load_state()
got = {x: (q["price"], q["qty"]) for x, q in st["quotes"].items()}
assert got == {"KXPOL-A-1|yes": (.40, 500), "KXPOL-A-1|no": (.55, 500), "KXPOL-C-1|yes": (.02, 500), "KXPOL-A-2|yes": (.30, 500)}, got
assert sum(R.exposure(st["quotes"], {}).values()) == 275 + 150 + 10 and st["quotes"]["KXPOL-A-1|yes"]["ahead"] == 1500
assert not R.load() and R.view()["verdict"]["state"] == "running"

# the reward: 30 seconds of a quarter of each side of $100 a day
NOW[0] += 30
R.run()
d = R.load_state()["today"]
assert near(d["KXPOL-A-1"]["earned"], 100 / 86400 * 30 * .25, 1e-5) and d["KXPOL-A-1"]["paid_seconds"] == 30, d
assert d["KXPOL-A-1"]["cap_seconds"] == 30 * 475
NOW[0] += 4000                                             # the bot was down: 90 seconds count, no more
TR["KXPOL-C-1"] = [{"created_time": iso(NOW[0] - 100), "yes_price_dollars": "0.0100", "no_price_dollars": "0.9900", "count_fp": "60.00", "taker_side": "no"}]
R.run()
d, rows = R.load_state()["today"], list(R.load().values())
assert d["KXPOL-A-1"]["seconds"] == 120 and len(rows) == 1 and (rows[0]["filled"], rows[0]["price"], rows[0]["how"]) == ("60.0", "0.02", "through"), rows
assert R.load_state()["quotes"]["KXPOL-C-1|yes"]["filled"] == 60  # a small fill leaves the rest up

# a big fill pulls the whole event for half an hour; the other side alone comes back afterwards
NOW[0] += 30
TR["KXPOL-A-1"] = [{"created_time": iso(NOW[0] - 5), "yes_price_dollars": "0.3900", "no_price_dollars": "0.6100", "count_fp": "800.00", "taker_side": "no"}]
R.run()
assert len(R.load()) == 1 and SEEN[-1] != "/markets/trades"  # the bids above ours haven't changed: no need to ask yet
BOOK["KXPOL-A-1"]["yes"] = [[.40, 1400]]
R.run()
st, rows = R.load_state(), R.load()
assert not any(q["event"] == "KXPOL-A" for q in st["quotes"].values()) and st["cool"]["KXPOL-A"] == NOW[0] + 1800
a = next(r for r in rows.values() if r["ticker"] == "KXPOL-A-1")
assert (a["filled"], a["cost"], a["side"]) == ("500.0", "200.0", "yes")
NOW[0] += 1801
R.run()
q = R.load_state()["quotes"]
assert "KXPOL-A-1|no" in q and "KXPOL-A-1|yes" not in q, q                          # 500 net is the most it may hold

# a price jump: pulled; the kill switch: nothing rests, grading goes on
NOW[0] += 30
BOOK["KXPOL-A-1"] = {"yes": [[.34, 1500]], "no": [[.63, 1500]]}
R.run()
assert not any(x.startswith("KXPOL-A-1") for x in R.load_state()["quotes"])
assert '"price jump"' in open(R.ACTIONS).read()
open(R.KILL, "w").close()
MK["KXPOL-A-1"].update(status="finalized", result="no")
NOW[0] += 3700
R.run()
os.remove(R.KILL)
rows = R.load()
a = next(r for r in rows.values() if r["ticker"] == "KXPOL-A-1")
assert (a["result"], a["profit"]) == ("loss", "-200.0") and not R.load_state()["quotes"]
assert R.view()["totals"]["pnl"] == -200 and R.view()["status"] == "running"

# a new Eastern day: yesterday's rewards go to the file, rounded down to the cent when counted
was = R.load_state()["today"]
NOW[0] = et("16:00") + 9 * H
R.run()
days = {r["ticker"]: r for r in R.read_csv(R.DAYS)}
assert set(days) == set(was) and days["KXPOL-A-1"]["day"] == "2027-01-04" and R.load_state()["day"] == "2027-01-05"
assert R.paid("0.0199") == .01 and R.paid(.009) == 0 and R.paid(.29) == .29
v = R.view()
json.dumps(v)
assert v["totals"]["rewards"] == round(sum(R.paid(r["earned"]) for r in days.values()), 2), v["totals"]

# economic releases and gas: no bids then; Kalshi's maker fee where the series has one
k = R.known()
k["programs"]["KX30YMORTW-A-1"] = {**k["programs"]["KXPOL-A-1"], "series": "KX30YMORTW", "event": "KX30YMORTW-A", "start": 0, "end": 9e12}
k["series"]["KX30YMORTW"] = {"category": "Economics", "fee": "quadratic_with_maker_fees", "mult": 1.0, "title": ""}
k["info"]["KX30YMORTW-A-1"] = {"close": et("20:00"), "status": "active", "at": 0, "event": "", "title": ""}
assert R.standing(k, {"cool": {}}, "KX30YMORTW-A-1", et("08:30")) == "economic release" and R.standing(k, {"cool": {}}, "KX30YMORTW-A-1", et("09:00")) is None
assert R.fee_rate(k, "KX30YMORTW") == .0175 and R.fee_rate(k, "KXPOL") == 0

# a failed read never crashes a look, and a market that can't be seen keeps no bids
T.fetch = lambda *a, **kw: None
NOW[0] += 30
R.run()
assert not R.load_state()["quotes"]

# ---------------------------------------------------------------- the pass bar
CK = S.ts(R.CHECKPOINT + R.CHECK_HOUR)


def evs(nets, cap=1.0, end=CK - 86400, **kw):
    return [{"event": f"E{i}", "net": x, "rewards": max(x, 0), "pnl": min(x, 0), "cap_days": cap * 1000 / 10, "close": end - (i % 20) * 86400, "day": str(i % 20),
             "over": True, "done": True, **kw} for i, x in enumerate(nets)]


good = [20 + (i % 7) for i in range(60)]
assert R.judge(evs(good), CK + 60)["state"] == "PASS"
assert R.judge(evs([x / 60 * 20 for x in good[:60]]), CK + 60)["state"] == "NOT PROVEN"      # real, but one $500 loss wipes it out
assert R.judge(evs(good[:30]), CK + 60)["state"] == "NOT PROVEN"                            # too few events
assert R.judge(evs(good + [-900, -700]), CK + 60)["state"] == "NOT PROVEN"                   # two bad events undo sixty good ones
assert R.judge(evs([(-1) ** i * 150 + 3 for i in range(60)]), CK + 60)["state"] == "NOT PROVEN"
assert R.judge(evs([-1.0] * 60), CK - 86400 * 13)["checks"][0]["result"] == "FAIL"           # dead at the interim check
j = R.judge(evs(good[:10]), CK - 86400 * 20)
assert j["state"] == "running" and j["next_check"] == "2027-01-14" and j["days_left"] == 6
w = evs(good) + evs([5], done=False, end=CK - 86400)
assert R.judge(w, CK + 60)["state"].startswith("waiting") and R.judge(w, CK + 8 * 86400)["state"] == "PASS"
assert R.judge(evs(good), CK + 60, True)["state"].startswith("FAIL (stopped")
print("kalshi rewards ok")
