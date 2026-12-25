"""Offline test for late_scratch (fake ESPN, fake Odds API, fake injury report, temp files)."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S
import late_scratch as L

tmp = tempfile.mkdtemp()
L.TRACK = S.TRACK = tmp
L.CSV, L.STATE, L.BOXDIR, L.LOG, L.DAILY_STATE = (os.path.join(tmp, f) for f in ("a.csv", "s.json", "box", "l.log", "d.json"))
S.LOG = os.path.join(tmp, "sl.log")
L.time.sleep = lambda s: None
NOW = S.ts("2026-12-16T22:30:00Z")          # 5:30 PM ET
TIP = "2026-12-17T00:30:00Z"                # 7:30 PM ET, 2 h later

assert L.pkey("Guard, Star Jr.") == L.pkey("Star Guard") == "starguard"
assert L.nick("Portland Trail Blazers") == "blazers" and L.nick("LA Clippers") == L.nick("Los Angeles Clippers")
assert L.season_of(NOW) == 2027
assert L.report_urls(NOW)[0].endswith("Injury-Report_2026-12-16_05_30PM.pdf"), L.report_urls(NOW)
assert L.report_urls(S.ts("2026-12-16T16:07:00Z"))[1].endswith("2026-12-16_10_45AM.pdf")


# ---- ESPN: Celtics (id 1) host the Knicks (id 2). 20 finished games this season; Star Guard missed 5 of the
# early ones. Backup Guard scores 10 with him and 16 without; Big Man barely changes; Bench Guy plays 8 minutes.
def pl(name, pos, st, mins, pts, reb, ast, threes):
    return {"athlete": {"displayName": name, "position": {"abbreviation": pos}}, "starter": st,
            "stats": [str(mins), f"{threes}-{threes + 3}", str(reb), str(ast), str(pts)]}


def summary(i):
    out = i in (2, 4, 6, 8, 10)
    ath = ([pl("Star Guard", "G", True, 35, 26, 4, 7, 3)] if not out else
           [{"athlete": {"displayName": "Star Guard", "position": {"abbreviation": "G"}}, "didNotPlay": True, "stats": []}])
    ath += [pl("Backup Guard", "G", out, 32 if out else 22, 16 if out else 10, 3, 6 if out else 3, 3 if out else 1),
            pl("Big Man", "C", True, 30, 14, 11 if not out else 12, 2, 0),
            pl("Bench Guy", "F", False, 8, 2, 1, 0, 0)]
    ath += [pl(f"Role {c}", "F", c < "C", 20, 8, 4, 2, 1) for c in "ABCD"]
    return {"boxscore": {"players": [{"team": {"id": "1"}, "statistics": [
        {"labels": ["MIN", "3PT", "REB", "AST", "PTS"], "athletes": ath}]}]}}


SB = {"events": [{"id": "900", "date": TIP, "status": {"type": {"state": "pre"}},
                  "competitions": [{"competitors": [
                      {"homeAway": "home", "team": {"id": "1", "displayName": "Boston Celtics"}},
                      {"homeAway": "away", "team": {"id": "2", "displayName": "New York Knicks"}}]}]}]}
INJ = {"injuries": [{"displayName": "Boston Celtics", "injuries": [
    {"status": "Day-To-Day", "athlete": {"displayName": "Star Guard", "team": {"displayName": "Boston Celtics"}}},
    {"status": "Out", "athlete": {"displayName": "Long Term", "team": {"displayName": "Boston Celtics"}}}]}]}
espn_calls = []


def fake_espn(path, league="basketball/nba"):
    espn_calls.append(path)
    if path.startswith("/scoreboard"):
        return SB if path.endswith("20261216") else {"events": []}
    if path == "/injuries":
        return INJ
    if path.startswith("/teams/1/schedule?season=2027"):
        return {"events": [{"id": str(i), "date": f"2026-11-{i + 5:02d}T00:30:00Z",
                            "competitions": [{"status": {"type": {"completed": True}}}]} for i in range(1, 21)]}
    if path.startswith("/teams/"):
        return {"events": []}
    if path.startswith("/summary?event="):
        return summary(int(path.split("=")[1]))
    raise AssertionError(path)


S.espn = fake_espn
L.fetch_pdf_text = lambda url: None  # no official report published yet

# an ESPN answer that won't read in full is no answer (self-audit 2026-12-25): the check goes on, with the NBA's own
# report, and a player who was Out all along is no news when the feed reads again
st0 = L.load_state()
assert L.check_news(st0, NOW, []) == [] and L.ST["espn"]["ok"] is True
known = json.loads(json.dumps(st0["espn"]))
assert sorted(v[0] for v in known.values()) == ["Day-To-Day", "Out"]
good_teams = INJ["injuries"]
for bad in (None, 5, [None] + good_teams, [{"displayName": "Boston Celtics", "injuries": None}], good_teams + ["x"],
            [{"displayName": "Boston Celtics", "injuries": [None]}],
            [{"displayName": "Boston Celtics", "injuries": [{"status": ["Out"], "athlete": {"displayName": "Long Term"}}]}],
            [{"displayName": "Boston Celtics", "injuries": [{"status": "Out", "athlete": "Long Term"}]}]):
    INJ["injuries"] = bad
    assert L.check_news(st0, NOW, []) == [] and L.ST["espn"]["ok"] is False and st0["espn"] == known, bad
    INJ["injuries"] = good_teams
    assert L.check_news(st0, NOW, []) == [] and L.ST["espn"]["ok"] is True and st0["espn"] == known, bad


# ---- Odds API: the stale scanner's 5:28 PM snapshot (before the news) and the live props after it
def ev(dk_pts, fd_pts, dk_ast=3.5):
    def bk(key, pts, ast):
        return {"key": key, "last_update": "2026-12-16T22:29:00Z", "markets": [
            {"key": "player_points", "outcomes": [
                {"name": "Over", "description": "Backup Guard", "point": pts, "price": -110, "link": f"https://sportsbook.{key}.com/slip"},
                {"name": "Under", "description": "Backup Guard", "point": pts, "price": -110}]},
            {"key": "player_assists", "outcomes": [
                {"name": "Over", "description": "Backup Guard", "point": ast, "price": -115},
                {"name": "Under", "description": "Backup Guard", "point": ast, "price": -105}]},
            {"key": "player_rebounds", "outcomes": [
                {"name": "Over", "description": "Big Man", "point": 11.5, "price": -110},
                {"name": "Under", "description": "Big Man", "point": 11.5, "price": -110}]}]}
    return {"id": "odds1", "home_team": "Boston Celtics", "away_team": "New York Knicks", "commence_time": TIP,
            "bookmakers": [bk("draftkings", dk_pts, dk_ast), bk("fanduel", fd_pts, 5.5), bk("fanatics", fd_pts, 5.5)]}


pre = ev(10.5, 10.5)
S.PROP_SNAP["odds1"] = (NOW - 120, {"home": "Boston Celtics", "away": "New York Knicks", "commence": TIP},
                        S.quotes(pre, "prop"))
LIVE = {"ev": ev(10.5, 13.5)}   # after the news: FanDuel and Fanatics moved points to 13.5, DraftKings hasn't
odds_calls = []


def fake_get(path, **p):
    odds_calls.append(path)
    if path == "basketball_nba/events":
        return [{"id": "odds1", "home_team": "Boston Celtics", "away_team": "New York Knicks", "commence_time": TIP}]
    if path == "basketball_nba/events/odds1/odds":
        return LIVE["ev"]
    raise AssertionError(path)


S.get = fake_get
sent = []
L.alert = lambda new: sent.append(new)
state, rows, ctx = L.load_state(), L.load_rows(), {}

# tick 1: baseline (Star Guard day-to-day, Long Term out): nothing fires
new, busy = L.tick(state, rows, ctx, now=NOW)
assert busy and new == [] and state["init"]["espn"] and not state["triggers"], state
assert ctx["games"][0]["home"] == "Boston Celtics"

# tick 2: Star Guard ruled out
INJ["injuries"][0]["injuries"][0]["status"] = "Out"
new, _ = L.tick(state, rows, ctx, now=NOW + 60)
assert len(state["triggers"]) == 1, state["triggers"]
t = state["triggers"][0]
assert t["starter"] and t["event_id"] == "odds1" and t["source"] == "ESPN injury feed" and t["before"] == "Day-To-Day", t
bg = next(x for x in t["teammates"] if x["player"] == "Backup Guard")
assert bg["n_without"] == 5 and bg["n_with"] == 15, bg
assert 3 < bg["stats"]["PTS"]["bump"] < 6 and abs(bg["stats"]["PTS"]["base"] - 10) < 1e-9, bg["stats"]["PTS"]
assert all(x["player"] != "Bench Guy" for x in t["teammates"])  # under 12 minutes: not a rotation player
got = {(r["player"], r["market"], r["book"], r["point"]) for r in new}
# points: DK still 10.5 (FD/Fanatics moved to 13.5, projection ~14.5 only clears 13.5 by ~1): DK flagged.
# assists: DK 3.5 unchanged, projection ~4.6: flagged. Big Man rebounds: bump too small.
assert ("Backup Guard", "player_points", "draftkings", 10.5) in got, got
assert all(b == "draftkings" for _, _, b, _ in got) and not any(p == "Big Man" for p, *_ in got), got
r = next(r for r in new if r["market"] == "player_points")
assert r["moved"] == 0 and r["pre_point"] == 10.5 and r["link"] == "https://sportsbook.draftkings.com/slip", r
assert sent == [new]
txt, emb = L.alert_text(r), L.alert_embed(r)
assert txt.startswith("Star Guard OUT: Backup Guard Over 10.5 Points -110 at DraftKings"), txt
assert emb["color"] == S.AMBER and "OUT: Star Guard" in emb["description"] and emb["url"] == r["link"], emb
assert {f["name"] for f in emb["fields"]} >= {"Projection", "Edge", "Line since news", "Games without him"}, emb
assert "Late scratch" in emb["author"]["name"] and "7:30 PM ET" in emb["author"]["name"], emb

# tick 3 a minute later: DraftKings moves too. Same plays are never alerted twice; the close follows DK.
sent.clear()
LIVE["ev"] = ev(13.5, 13.5, 4.5)
new, _ = L.tick(state, rows, ctx, now=NOW + 120)
assert new == [] and sent == [], new
saved = L.load_rows()
pts = next(x for x in saved.values() if x["market"] == "player_points")
assert pts["close_point"] == "13.5" and pts["close_book"] == "draftkings" and float(pts["line_clv"]) == 3.0, pts
# FanDuel no longer has 10.5: its 13.5 (devigged 50%) is moved down to our 10.5 with the points spread (NB_DISP)
assert pts["clv_how"] == "FanDuel 13.5, shifted" and pts["close_price"] == "-110", pts
assert float(pts["fd_close_point"]) == 13.5 and abs(float(pts["fd_close_fair"]) - 0.5) < 1e-3, pts
assert 0.6 < float(pts["close_fair"]) < 0.75 and float(pts["clv"]) > 15, pts
ast = next(x for x in saved.values() if x["market"] == "player_assists")
assert ast["clv_how"] == "FanDuel 5.5, shifted" and float(ast["line_clv"]) == 1.0, ast  # DK went 3.5 -> 4.5

# moving a fair chance between lines: same line unchanged, lower line more likely, points spread wider than assists
assert L.shift_fair(0.5, 13.5, 13.5, "PTS") == 0.5 and L.shift_fair(0.999, 3.5, 2.5, "AST") is None
up_pts, up_ast = L.shift_fair(0.5, 20.5, 19.5, "PTS"), L.shift_fair(0.5, 4.5, 3.5, "AST")
assert 0.5 < up_pts < up_ast < 0.8, (up_pts, up_ast)
assert abs(L.shift_fair(L.shift_fair(0.42, 5.5, 4.5, "AST"), 4.5, 5.5, "AST") - 0.42) < 1e-6
assert abs(L.p_over(4.0, 4.0, 1.0) - (1 - sum(2.718281828 ** -4 * 4 ** j / [1, 1, 2, 6, 24][j] for j in range(5)))
           / (1 - 2.718281828 ** -4 * 4 ** 4 / 24)) < 1e-6  # whole line: P(over | no push)

# a bet-slip link that doesn't lead to a book is left off for the book's page of the game (2026-12-23)
over = ("player_points", "Backup Guard", "Over", 10.5)
q = {b: {over: (-110, NOW)} for b in ("draftkings", "fanduel", "novig")}
q["_links"] = {(b, over): "https://evil.example/slip" for b in q}
q["_pages"] = {"draftkings": "https://sportsbook.draftkings.com/event/1", "fanduel": "https://evil.example/", "novig": "https://novig.example/"}
assert [L.lines_of(q)[(b, L.pkey("Backup Guard"), "player_points")][2] for b in ("draftkings", "fanduel", "novig")] == [
    "https://sportsbook.draftkings.com/event/1", "", ""]
# a save that fails (a full disk) doesn't cost the alert


def full(rows):
    raise OSError(28, "No space left on device")


keep, L.follow, L.save_rows = (L.follow, L.save_rows), (lambda state, rows, now, new: new.append(r)), full
sent.clear()
try:
    L.tick(state, rows, ctx, now=NOW + 125)
    raise SystemExit("the failed save went unseen")
except OSError:
    assert sent == [[r]], sent
L.follow, L.save_rows = keep
sent.clear()

# the follow window ends after FOLLOW_MIN minutes: no more fetches
n_calls = len(odds_calls)
L.tick(state, rows, ctx, now=NOW + 60 + L.FOLLOW_MIN * 60 + 5)
assert all(c != "basketball_nba/events/odds1/odds" for c in odds_calls[n_calls:]) or len(odds_calls) - n_calls <= 1

# a bench player ruled out never triggers alerts; a long-known injury never fires
INJ["injuries"][0]["injuries"].append({"status": "Out", "athlete": {"displayName": "Bench Guy", "team": {"displayName": "Boston Celtics"}}})
L.tick(state, rows, ctx, now=NOW + 1200)
b = next(x for x in state["triggers"] if x["player"] == "Bench Guy")
assert not b["starter"] and not b["teammates"], b
assert not any(x["player"] == "Long Term" for x in state["triggers"])

# a starter who was already Doubtful is logged as a scratch but skipped: no teammates, no props fetch, no alerts
n_calls = len(odds_calls)
got = L.process_news(state, rows, [{"team": "Boston Celtics", "k": "bigman", "name": "Big Man", "source": "NBA injury report",
                                    "before": "Doubtful"}], ctx["games"], NOW + 1250, ctx.setdefault("teams", {}))
assert len(got) == 1 and got[0]["starter"] and got[0]["skipped"].startswith("was Doubtful") and not got[0]["teammates"], got
assert got[0]["event_id"] is None and len(odds_calls) == n_calls
L.follow(state, rows, NOW + 1260, [])
assert len(odds_calls) == n_calls

# ESPN says Day-To-Day where the official report says Doubtful: the report's status for that game counts too. Doubtful
# there: skipped. Already Out there (the report had it before the 3-hour window, ESPN only caught up): not news at all.
added = [{"status": "Out", "athlete": {"displayName": nm, "team": {"displayName": "Boston Celtics"}}} for nm in ("Role A", "Role B")]
INJ["injuries"][0]["injuries"] += added
st3 = {"espn": {"celtics|rolea": ["Day-To-Day", "Role A", "Boston Celtics"], "celtics|roleb": ["Day-To-Day", "Role B", "Boston Celtics"]},
       "report": {"2026-12-16|celtics|rolea": "Doubtful", "2026-12-16|celtics|roleb": "Out", "2026-12-15|celtics|rolea": "Out"},
       "report_teams": {}, "report_urls": L.report_urls(NOW + 1270), "triggers": [], "init": {"espn": True}}
news = [n for n in L.check_news(st3, NOW + 1270, ctx["games"]) if n["k"] in ("rolea", "roleb")]
assert {n["k"]: n["before"] for n in news} == {"rolea": "Day-To-Day", "roleb": "Day-To-Day"}, news
got = L.process_news(st3, rows, news, ctx["games"], NOW + 1270, ctx["teams"])
assert [x["player"] for x in got] == ["Role A"] and got[0]["starter"], got
assert got[0]["skipped"] == "was Doubtful on the NBA report: already priced in" and not got[0]["teammates"], got
assert len(odds_calls) == n_calls
for a in added:
    INJ["injuries"][0]["injuries"].remove(a)

# two starters ruled out in the same game at once (a rest day): one props fetch a minute between them, not one each
st4 = {"espn": {}, "report": {}, "report_teams": {}, "report_urls": [], "triggers": [], "init": {}}
two = [{"team": "Boston Celtics", "k": k, "name": nm, "source": "ESPN injury feed", "before": "Questionable"}
       for k, nm in (("rolea", "Role A"), ("roleb", "Role B"))]
got = L.process_news(st4, rows, two, ctx["games"], NOW + 1280, ctx["teams"])
assert len(got) == 2 and all(x["event_id"] == "odds1" and x["teammates"] for x in got), got
n_calls = len(odds_calls)
L.follow(st4, {}, NOW + 1280, [])
assert odds_calls[n_calls:] == ["basketball_nba/events/odds1/odds"], odds_calls[n_calls:]

# no props snapshot from before the news (e.g. just restarted): nothing can be judged, so no props fetches either
L.HIST.clear()
st5 = {"espn": {}, "report": {}, "report_teams": {}, "report_urls": [], "triggers": [], "init": {}}
sg = [{"team": "Boston Celtics", "k": "starguard", "name": "Star Guard", "source": "NBA injury report", "before": "Questionable"}]
L.process_news(st5, {}, sg, ctx["games"], NOW + 1400, ctx["teams"])
n_calls = len(odds_calls)
L.follow(st5, {}, NOW + 1400, [])
assert len(odds_calls) == n_calls and st5["triggers"][0]["note"] == "no props snapshot from before the news", st5

# a restart mid-window (a deploy): the line from before the news is kept with the scratch, so the minutes left still alert
L.HIST.clear()
L.add_snap("odds1", NOW + 1500, S.quotes(ev(10.5, 10.5), "prop"))
st6 = {"espn": {}, "report": {}, "report_teams": {}, "report_urls": [], "triggers": [], "init": {}}
L.process_news(st6, {}, sg, ctx["games"], NOW + 1560, ctx["teams"])
rows6, new6 = {}, []
LIVE["ev"] = ev(10.5, 13.5, 4.5)  # FanDuel moved points; DraftKings has assists up a point
L.follow(st6, rows6, NOW + 1560, new6)
assert [r["market"] for r in new6] == ["player_points"], new6
st6 = json.loads(json.dumps(st6))  # restart: the state from disk, no snapshots in memory
L.HIST.clear()
LIVE["ev"] = ev(10.5, 13.5)  # DraftKings assists back at 3.5
new6 = []
L.follow(st6, rows6, NOW + 1620, new6)
assert [(r["market"], r["pre_point"], r["pre_at"]) for r in new6] == [("player_assists", 3.5, S.iso(NOW + 1500))], new6
L.follow(st6, rows6, NOW + 1560 + L.FOLLOW_MIN * 60 + 5, [])
assert "pre" not in st6["triggers"][0]  # dropped once the window is over

# official report: a player turning Out fires only if his team was already listed earlier that day
REP1 = ["Injury Report: 12/16/26 05:30 PM\nGame Date Game Time Matchup Team Player Name Current Status Reason\n"
        "12/16/2026 07:30 (ET) NYK@BOS Boston Celtics Man, Big Questionable Injury/Illness - Left Ankle; Sprain\n"
        "New York Knicks Guy, Other Out Injury/Illness - Back; Soreness"]
REP2 = [REP1[0].replace("Man, Big Questionable", "Man, Big Out").replace("Guy, Other Out", "Guy, Other Out\nGuy, Fresh Out Rest")]
assert {(r["k"], r["status"]) for r in L.parse_report(REP1)} == {("bigman", "Questionable"), ("otherguy", "Out")}
L.fetch_pdf_text = lambda url: REP1 if url.endswith("05_30PM.pdf") else None
st2 = L.load_state()
st2["init"]["espn"] = False
assert L.check_news(st2, NOW, []) == [] or all(n["source"] != "NBA injury report" for n in L.check_news(st2, NOW, []))
L.fetch_pdf_text = lambda url: REP2 if url.endswith("05_45PM.pdf") else REP1
news = [n for n in L.check_news(st2, S.ts("2026-12-16T22:46:00Z"), []) if n["source"] == "NBA injury report"]
assert {(n["k"], n["before"]) for n in news} == {("bigman", "Questionable"), ("freshguy", "not listed")}, news

# grading from the ESPN box score
S.box = lambda away, home, commence, league="basketball/nba": {"backup guard": {"PTS": 17.0, "AST": 3.0}}
n = L.grade(rows, now=S.ts(TIP) + 3 * 3600)
assert n == len(rows), n
res = {r["market"]: (r["result"], r["profit"]) for r in rows.values()}
assert res["player_points"][0] == "win" and abs(res["player_points"][1] - 0.9091) < 1e-3, res
assert res["player_assists"] == ("loss", -1.0), res
L.save_rows(rows)

v = L.view(now=NOW + 1300)
s = v["summary"]
assert s["n"] == 2 and s["record"] == "1-1" and s["with_close"] == 2 and s["avg_line_clv"] > 0, s
assert s["with_clv"] == 2 and s["shifted"] == 2 and s["beat_clv"] == 100 and s["clv_ci"]["n"] == 2, s
assert s["median_lag"] == 0.0, s  # alerted on the same tick the news came in
assert v["signal"]["clv"] is None and v["signal"]["clv_verdict"] == "waiting", v["signal"]  # not started: close not final
g = L.view(now=S.ts(TIP) + 4 * 3600)["signal"]
assert g["target"] == L.SIGNAL_N and g["clv"]["n"] == 2 and g["pl"]["n"] == 2, g
neg = [{"clv": c, "commence": TIP, "result": ""} for c in (-6, -5, -4, -5)]
assert L.signal(neg)["clv_verdict"] == "negative_early" and L.signal(neg * 30)["clv_verdict"] == "negative"

# box scores already on disk: no pause per game (0.1 s each, about 10 s a team on the news path); ESPN asks still pause
naps = []
L.time.sleep = naps.append
assert len(L.team_games("1", NOW)) == 20 and naps == [], len(naps)
os.remove(os.path.join(L.BOXDIR, "5.json"))
assert len(L.team_games("1", NOW)) == 20 and naps == [0.1], naps
L.time.sleep = lambda s: None

# prewarm caches every team in today's games (it used to crash on the first team: KeyError 'warm_at')
warm_ctx = {"games": [{"home_id": "1", "away_id": "2"}]}
L.prewarm(warm_ctx, NOW)
assert set(warm_ctx["teams"]) == {"1", "2"} and set(warm_ctx["warm_at"]) == {"1", "2"}, warm_ctx.keys()
assert [b["before"] for b in v["by_before"]] == ["Day-To-Day"] and v["by_before"][0]["n"] == 2, v["by_before"]
bt = v["backtest"]  # the committed backtest summary (research/late_scratch)
assert bt and bt["groups"][0]["key"] == "A" and bt["groups"][0]["n"] > 100 and "clv_ci" in bt["groups"][0], bt
assert v["triggers"][0]["player"] in ("Bench Guy", "Star Guard") and "espn_game" not in v["triggers"][0]
assert {m["market"] for m in v["by_market"]} == {"Points", "Assists"}, v["by_market"]

# daily 9 AM message: posts yesterday's alerts to the daily webhook, once
posted = []
S.post = lambda url, payload, what="": posted.append(payload)
os.environ["STALE_DAILY_WEBHOOK"] = "https://discord.example/daily"
nine = S.ts("2026-12-17T14:05:00Z")
assert L.daily(rows, now=nine) and not L.daily(rows, now=nine + 60)
assert len(posted) == 1 and posted[0]["content"].startswith("Late scratch, Wed Dec 16: 1-1"), posted
assert "CLV +" in posted[0]["embeds"][0]["description"], posted
assert any(f["name"] == "Avg CLV, all time" and "beat 100%" in f["value"] for f in posted[0]["embeds"][0]["fields"]), posted

# a game over 6 h ago drops out of the in-memory snapshots (about 20 MB a game; they used to stay until a restart),
# and a tick that changed no close doesn't rewrite the alerts file (it did every 45-60 s once any alert had a close)
assert "odds1" in L.HIST
saves, save_rows = [], L.save_rows
L.save_rows = saves.append
L.tick(L.load_state(), rows, ctx, now=S.ts(TIP) + 7 * 3600)
assert "odds1" not in L.HIST and saves == [], (list(L.HIST), len(saves))
L.save_rows = save_rows

# memory (self-audit 2026-12-19): a snapshot more than an hour before the start keeps only its lines once a newer one
# (also over an hour out) exists; the last hour keeps every full quote set, so the close is read as before even when the
# alert row's start (ESPN's) is earlier than the Odds API's or a tick missed a snapshot.
L.HIST.clear()
meta = {"home": "Boston Celtics", "away": "New York Knicks", "commence": TIP}
for i in range(5):  # NOW is 2 h before TIP: these five are all over an hour out
    L.add_snap("m1", NOW + 60 * i, S.quotes(ev(10.5 + i, 10.5), "prop"), meta)
h = L.HIST["m1"]
assert [x[2] is not None for x in h] == [False] * 4 + [True], [x[2] is not None for x in h]
assert all(x[1] for x in h)  # every snapshot keeps its lines for pre_lines
assert L.pre_lines("m1", NOW + 90) == (NOW + 60, h[1][1])
T0 = S.ts(TIP)
for k, t in enumerate((T0 - 1800, T0 - 600, T0 - 60, T0 + 120)):  # the last hour and one after the start: all kept
    L.add_snap("m1", t, S.quotes(ev(15.5 + k, 15.5), "prop"), meta)
assert [x[2] is not None for x in L.HIST["m1"]] == [False] * 4 + [True] * 5, [x[2] is not None for x in L.HIST["m1"]]
r1 = {"event_id": "m1", "commence": TIP, "player": "Backup Guard", "book": "draftkings", "market": "player_points",
      "point": "10.5", "price": "-110", "result": ""}
assert L.update_close({"x": r1}, T0 + 120) == 1
assert r1["close_point"] == 17.5 and r1["close_at"] == S.iso(T0 - 60), r1  # the last pre-tip snapshot, not the in-play one
# the Odds API's start 10 min after ESPN's (the row's), and two snapshots in one tick: the close is the one before ESPN's tip
L.HIST.clear()
late = dict(meta, commence=S.iso(T0 + 600))
r2 = dict(r1, close_at="", close_point="")
L.add_snap("m3", T0 - 600, S.quotes(ev(10.5, 10.5), "prop"), late)
L.update_close({"x": dict(r2, event_id="m3")}, T0 - 600)
L.add_snap("m3", T0 - 60, S.quotes(ev(12.5, 12.5), "prop"), late)
L.add_snap("m3", T0 + 240, S.quotes(ev(13.5, 13.5), "prop"), late)
r2["event_id"] = "m3"
L.update_close({"x": r2}, T0 + 240)
assert r2["close_point"] == 12.5 and r2["close_at"] == S.iso(T0 - 60), r2
# no start time known yet: nothing is dropped
L.HIST.clear(); L.EVENTS.pop("m2", None)
for i in range(3):
    L.add_snap("m2", NOW + 60 * i, S.quotes(ev(10.5, 10.5), "prop"))
assert all(x[2] is not None for x in L.HIST["m2"])
L.HIST.clear()

# the alert scanner parses the official report without loading pandas (about 74 MB it never used; self-audit 2026-12-19)
import subprocess
code = ("import sys; sys.path.insert(0, sys.argv[1]); import late_scratch as L; "
        "L.parse_report(sys.argv[2:]); print('pandas' in sys.modules)")
out = subprocess.run([sys.executable, "-c", code, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))] + REP1,
                     capture_output=True, text=True, timeout=120)
assert out.returncode == 0 and out.stdout.strip() == "False", (out.stdout, out.stderr[-500:])
print("late_scratch OK")
