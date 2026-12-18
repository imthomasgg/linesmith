"""Offline test for the weekly Discord report (temp files, fake webhook, fake clock)."""
import io, json, os, sys, tempfile, urllib.error, urllib.request
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.LOG_CSV, S.BOARD, S.LOG, S.KELLY, S.OTHER_CSV, S.DISAGREE_CSV = (os.path.join(tmp, f) for f in ("f.csv", "b.json", "l.log", "k.json", "o.csv", "d.csv"))
S.DAILY_FILE = os.path.join(tmp, "daily_hook")
import late_scratch as L
L.TRACK, L.CSV = tmp, os.path.join(tmp, "scratch.csv")
import kalshi_maker_paper as M
M.ORDERS, M.ACTIONS, M.KILL, M.ON_FILE, M.NDX_ORDERS = (os.path.join(tmp, f) for f in ("o.csv", "a.jsonl", "KILL", "ON", "n.csv"))
import weekly_report as W
W.STATE, W.WEEKLY_FILE = os.path.join(tmp, "weekly.json"), os.path.join(tmp, "weekly_hook")
for k in ("WEEKLY_WEBHOOK", "STALE_DAILY_WEBHOOK", "DISCORD_WEBHOOK", "KALSHI_MAKER_ON", "KALSHI_MAKER_OFF"):
    os.environ.pop(k, None)
posted, down = [], [False]


def urlopen(req, timeout=None):  # no network: keep what would be posted, or fail like an unreachable Discord
    if down[0]:
        raise urllib.error.URLError("network is unreachable")
    posted.append((req.full_url, json.loads(req.data)))
    return io.BytesIO()


urllib.request.urlopen = urlopen

SEND = S.ts("2026-12-21T14:30:00Z")  # Monday Dec 21, 9:30 AM ET
MON = date(2026, 12, 14)

# ---- schedule: Monday 9:30 AM ET for the week Mon Dec 14 - Sun Dec 20; catch up on Tuesday, not later
assert W.last_week(SEND) == MON and W.last_week(S.ts("2026-12-17T20:00:00Z")) == date(2026, 12, 7)
assert W.due(S.ts("2026-12-21T14:29:00Z")) is None             # 9:29 AM Monday: too early
assert W.due(SEND) == MON
assert W.due(S.ts("2026-12-22T22:00:00Z")) == MON              # Tuesday evening: still sends a missed report
assert W.due(S.ts("2026-12-23T15:00:00Z")) is None             # Wednesday: waits for next week
assert W.due(S.ts("2026-12-17T20:00:00Z")) is None             # deployed on a Thursday: nothing goes out
assert W.due(S.ts("2026-12-21T04:30:00Z")) is None             # Sunday 11:30 PM ET (Monday in UTC): not yet
assert W.span(MON) == "Dec 14 – 20" and W.span(date(2026, 12, 28)) == "Dec 28 – Jan 3"

# ---- webhook: weekly env, weekly file, daily env, daily file, then the server's webhook
assert W.url() is None
os.environ["DISCORD_WEBHOOK"] = "https://hook.example/main"
assert W.url() == "https://hook.example/main"
open(S.DAILY_FILE, "w").write("https://hook.example/daily\n")
assert W.url() == "https://hook.example/daily"
open(W.WEEKLY_FILE, "w").write("https://hook.example/weekly\n")
assert W.url() == "https://hook.example/weekly"
os.environ["WEEKLY_WEBHOOK"] = "https://hook.example/env"
assert W.url() == "https://hook.example/env"
os.environ.pop("WEEKLY_WEBHOOK"); os.environ.pop("DISCORD_WEBHOOK")


# ---- stale-line log: this week (Dec 14-20), last week, and a game that hasn't started
def flag(i, sport, market, commence, clv, result, price=-110, kind="game", player="", pick=None):
    win = S.dec(price) - 1
    return {"id": f"r{i}", "sport": sport, "sport_key": "", "kind": kind, "event_id": f"e{i}", "game": "Away @ Home",
            "commence": commence, "market": market, "player": player, "pick": pick or ("Over" if kind == "prop" else "Home"),
            "point": "" if market == "h2h" else "1.5", "book": "draftkings", "price": price, "fair": 0.55, "ev": 3.0,
            "confirm": json.dumps({"novig": 1.2}), "first_seen": "2026-12-01T00:00:00Z",
            "last_seen": "2026-12-01T00:05:00Z", "polls": 1, "best_price": price, "best_ev": 3.0,
            "close_fair": 0.56, "close_at": commence, "clv": "" if clv is None else clv,
            "result": result, "actual": "", "profit": {"win": round(win, 4), "loss": -1.0, "push": 0.0, "void": 0.0}.get(result, ""),
            "graded_at": "", "link": ""}


rows, i = {}, 0
spec = ([("NBA", "player_points", "2026-12-15T00:30:00Z", c, r, -110, "prop") for c, r in ((3, "win"), (2, "win"), (1, "loss"), (2, "win"))]
        + [("NHL", "h2h", "2026-12-16T00:00:00Z", c, r, 120, "game") for c, r in ((-1, "loss"), (-2, "loss"), (0, "win"))]
        + [("NFL", "spreads", "2026-12-20T18:00:00Z", c, r, -105, "game") for c, r in ((0.5, "win"), (1, "loss"), (0, "push"))]
        + [("NCAAB", "totals", "2026-12-19T23:00:00Z", 5, "win", -110, "game")] * 2               # 2 plays: not ranked
        + [("NBA", "player_rebounds", "2026-12-18T00:00:00Z", None, "void", -110, "prop"),        # sat: void
           ("NBA", "player_assists", "2026-12-21T04:30:00Z", 1.5, "", -110, "prop")]              # Sun 11:30 PM ET: open
        + [("NBA", "player_points", "2026-12-08T00:30:00Z", c, r, -110, "prop") for c, r in ((4, "win"), (-1, "loss"))]  # last week
        + [("NBA", "player_points", "2026-12-21T19:00:00Z", 2, "", -110, "prop")])                # Monday night: not started
for sport, mkt, com, clv, res, price, kind in spec:
    i += 1
    rows[f"r{i}"] = flag(i, sport, mkt, com, clv, res, price, kind, player=f"P{i}" if kind == "prop" else "")
S.save_log(rows)
before = open(S.LOG_CSV).read()

wk = [r for r in rows.values() if r["commence"].startswith("2026-12-1") or r["commence"].startswith("2026-12-20")
      or r["commence"] == "2026-12-21T04:30:00Z"]
units = round(sum(r["profit"] for r in wk if r["result"] in ("win", "loss", "push")), 2)
assert len(wk) == 14

e, s = W.stale_card(list(S.load_log().values()), MON, SEND)
assert s["n"] == 14 and s["graded"] == 12 and s["units"] == units and s["open"] == 1 and s["void"] == 1, s
fd = {f["name"]: f["value"] for f in e["fields"]}
assert [f["name"] for f in e["fields"]][:3] == ["Avg CLV", "Beat the close", "Plays"]  # CLV first
assert fd["Units"] == f"`{units:+.2f}u`" and fd["Record"] == "`7-4-1`", fd
assert fd["Not graded"] == "`1` void · `1` open" and e["color"] == S.GREEN and "Dec 14 – 20" in e["title"]
assert fd["Units, last 4 weeks"].split(" · ")[:3] == ["Nov 23 –", "Nov 30 –", "Dec 7 `-0.09u`"] and fd["Units, last 4 weeks"].endswith(f"`{units:+.2f}u`")
assert fd["Late scratch"] == "No alerts this week." and any(n.startswith("Is it a real edge yet?") for n in fd)

# ---- markets: ranked by CLV among markets with 3+ plays with a close; best and worst never overlap
m = W.markets_card(list(S.load_log().values()), MON, SEND)
md = {f["name"]: f["value"] for f in m["fields"]}
best, worst = md["Best this week (by CLV)"].split("\n"), md["Worst this week (by CLV)"].split("\n")
assert len(best) == 2 and "**NBA Points**" in best[0] and "`+2.00%`" in best[0] and "3-1" in best[0], best
assert "**NFL Spread**" in best[1] and len(worst) == 1 and "**NHL Moneyline**" in worst[0] and "`-1.00%`" in worst[0], worst
assert "NCAAB" not in md["Best this week (by CLV)"] + md["Worst this week (by CLV)"]
assert "Closest: **NBA Points**, 6 plays" in md["Losing to the close (all time, 100+ plays)"], md
W.DROP_N = 3
md = {f["name"]: f["value"] for f in W.markets_card(list(S.load_log().values()), MON, SEND)["fields"]}
assert md["Losing to the close (all time, 3+ plays)"].startswith("`-1.00%` **NHL Moneyline**"), md
W.DROP_N = 100
empty = {f["name"]: f["value"] for f in W.markets_card([], MON, SEND)["fields"]}
assert "Worst this week (by CLV)" not in empty and empty["Losing to the close (all time, 100+ plays)"] == "No plays yet."

# ---- late scratch: its own line in the stale card
L.save_rows({"s1": {"id": "s1", "commence": "2026-12-17T00:30:00Z", "first_seen": "2026-12-16T23:00:00Z", "market": "player_points",
                    "edge": "2.5", "line_clv": "1.5", "clv": "4.0", "result": "win", "profit": "0.9091", "price": "-110"},
             "s2": {"id": "s2", "commence": "2026-12-17T00:30:00Z", "first_seen": "2026-12-16T23:01:00Z", "market": "player_assists",
                    "edge": "1.0", "line_clv": "-0.5", "clv": "", "result": "loss", "profit": "-1.0", "price": "-110"},
             "s3": {"id": "s3", "commence": "2026-12-10T00:30:00Z", "first_seen": "2026-12-09T23:00:00Z", "market": "player_points",
                    "edge": "2.0", "line_clv": "1.0", "clv": "", "result": "win", "profit": "1.0", "price": "100"}})
sf = W.scratch_field(MON, SEND)
assert sf["value"] == "2 alerts · `1-1` · `-0.09u` · line CLV `+0.50` · CLV `+4.00%`", sf

# ---- Kalshi paper test: settled results count in the week they settled; P/L since the start; stop check
open(M.ON_FILE, "w").write("x")
base = dict(category="Economics", series="X", event="E", title="t", yes_bid="", yes_ask="", mid="", spread="", volume="",
            close_time="", fee_type="quadratic", fee_mult="1", opt="", opt_filled="0", opt_cost="0", last_check="",
            last_vol="", last_mid="", closed_at="", note="", payout="", opt_profit="", fees="0")
M.save({"a": dict(base, id="a", strategy="fav_maker_no", placed_at="2026-12-17T19:00:00Z", ticker="A", side="no", price="0.92",
                  qty="3", status="filled", filled="3", cost="2.76", result="win", profit="0.24", graded_at="2026-12-18T15:00:00Z"),
        "b": dict(base, id="b", strategy="fav_maker_no", placed_at="2026-12-17T19:00:00Z", ticker="B", side="no", price="0.95",
                  qty="3", status="filled", filled="3", cost="2.85", result="loss", profit="-2.85", graded_at="2026-12-21T15:00:00Z"),
        "c": dict(base, id="c", strategy="fav_maker_no", placed_at="2026-12-17T19:30:00Z", ticker="C", side="no", price="0.93",
                  qty="3", status="resting", filled="0", cost="0", result="", profit="", graded_at=""),
        "g": dict(base, id="g", strategy="gas_weekly", placed_at="2026-12-18T14:00:00Z", ticker="G", side="yes", price="0.85",
                  qty="3", status="filled", filled="3", cost="2.55", result="win", profit="0.45", graded_at="2026-12-19T05:00:00Z")})
M.save({"n1": {"id": "n1", "strategy": "ndx_hourly", "placed_at": "2026-12-18T16:00:00Z", "side": "yes", "qty": "3", "edge": "0.07",
               "shown": "10", "net_edge": "0.06", "cost": "1.2", "fees": "0.05", "result": "win", "profit": "1.75",
               "graded_at": "2026-12-18T17:00:00Z"}}, M.NDX_ORDERS, M.NDX_COLS)
k, pl, have = W.kalshi_card(MON, SEND)
kd = {f["name"]: f["value"] for f in k["fields"]}
assert have and round(pl, 2) == 2.44 and k["color"] == S.GREEN, (pl, k)
assert kd["Test"] == "Day 4 of 28 · ends Wed Jan 13 · running", kd["Test"]
assert kd["This week"] == "`+$2.44` on 3 settled" and kd["Since the start"] == "`-$0.41` on 4 settled", kd
assert kd["Paper bankroll"] == "`$999.59` of `$1,000`", kd
lines = kd["By strategy (since the start)"].split("\n")
assert lines[0].startswith("**Weekly gas** · 1 order, 1 filled, 1 settled (1-0) · `+$0.45`") and lines[0].endswith("week `+$0.45`")
assert lines[1].startswith("**Longshot NO** · 3 orders, 2 filled, 2 settled (1-1) · `-$2.61`") and "week `+$0.24`" in lines[1], lines
assert lines[2].startswith("**Nasdaq-100 hourly** · 1 entry, 1 settled (1-0) · `+$1.75`"), lines
assert kd["Longshot NO stop check"] == "2/300 settled fills · 1 lost (50.0%) · stops above 5%", kd
# a bid filled only at our price (optimistic fill, no conservative fill) settles at $0: not a settled result
mk = M.load()
M.save(dict(mk, o=dict(base, id="o", strategy="fav_maker_no", placed_at="2026-12-17T20:00:00Z", ticker="O", side="no",
                       price="0.93", qty="3", status="cancelled", filled="0", cost="0", opt="1", opt_filled="3",
                       opt_cost="2.79", result="loss", profit="0.0", opt_profit="-2.79", graded_at="2026-12-18T16:00:00Z")))
kd = {f["name"]: f["value"] for f in W.kalshi_card(MON, SEND)[0]["fields"]}
assert kd["This week"] == "`+$2.44` on 3 settled" and kd["Since the start"] == "`-$0.41` on 4 settled", kd
M.save(mk)
M.set_kill(True)
assert W.kalshi_card(MON, SEND)[0]["fields"][0]["value"].endswith("kill switch on")
M.set_kill(False); os.remove(M.ON_FILE)
assert W.kalshi_card(MON, SEND)[0]["fields"][0]["value"].endswith("· off")
assert W.kalshi_card(date(2027, 1, 18), S.ts("2027-01-25T14:30:00Z"))[0]["fields"][0]["value"].startswith("Done: 28 days, Dec 17 – Jan 13")
assert W.kalshi_card(date(2026, 12, 7), S.ts("2026-12-14T14:30:00Z"))[0]["fields"][0]["value"].startswith("Starts Thu Dec 17")

# ---- the whole message: three cards, within Discord's limits, and it changes no file
p = W.payload(MON, SEND)
assert [x["title"] for x in p["embeds"]] == ["Stale lines · week of Dec 14 – 20", "Markets", "Kalshi paper test"]
clv = [r["clv"] for r in wk if r["clv"] != ""]
assert units == 2.7 and round(sum(clv) / len(clv), 2) == 1.38
assert p["content"] == "Weekly report, Dec 14 – 20: stale lines 7-4-1 +2.70u, CLV +1.38% · Kalshi paper +$2.44", p["content"]
assert len(p["content"]) <= 2000 and len(p["embeds"]) <= 10
assert sum(len(x.get("title", "")) + sum(len(f["name"]) + len(f["value"]) for f in x["fields"]) + len(x["footer"]["text"])
           for x in p["embeds"]) <= 6000
assert all(len(x["fields"]) <= 25 and all(0 < len(f["value"]) <= 1024 and len(f["name"]) <= 256 for f in x["fields"]) for x in p["embeds"])
json.dumps(p)
assert open(S.LOG_CSV).read() == before

# a section that fails is left out; the rest still goes
real = W.kalshi_card
W.kalshi_card = lambda mon, now: 1 / 0
p2 = W.payload(MON, SEND)
assert len(p2["embeds"]) == 2 and "Kalshi" not in p2["content"]
W.kalshi_card = real

# ---- send: once a week, to the weekly webhook, then waits for the next Monday
assert not W.send(S.ts("2026-12-21T14:00:00Z"))   # 9 AM: not yet
down[0] = True                                     # Discord unreachable at 9:30: not marked sent, tried again
assert not W.send(SEND) and not os.path.exists(W.STATE) and not posted
down[0] = False
assert W.send(SEND) and not W.send(SEND + 600) and not W.send(S.ts("2026-12-22T15:00:00Z"))
assert len(posted) == 1 and posted[0][0] == "https://hook.example/weekly" and posted[0][1]["embeds"][0]["title"].endswith("Dec 14 – 20")
assert json.load(open(W.STATE))["sent"] == "2026-12-14"
assert W.due(S.ts("2026-12-28T14:30:00Z")) == date(2026, 12, 21)
os.remove(W.WEEKLY_FILE); os.remove(S.DAILY_FILE)
assert not W.send(S.ts("2026-12-28T14:30:00Z")) and len(posted) == 1  # no webhook anywhere: nothing, not marked sent
assert W.due(S.ts("2026-12-28T14:30:00Z")) == date(2026, 12, 21)

print("weekly report tests passed")
