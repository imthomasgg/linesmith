"""Offline test for the Unders test (Thomas, 2026-12-27; nba_live_unders.py): what the book's next price update found, which
plays count, the verdict by the locked marks, and a game played through nba_live_props.poll() on a fake clock."""
import csv, os, random, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import nba_live_props as N
import nba_live_unders as U

tmp = tempfile.mkdtemp()
N.TRACK = tmp
N.CSV, N.POLLS, N.STATE, N.LOG, N.SKIPS = (os.path.join(tmp, f) for f in ("b.csv", "polls", "st.json", "l.log", "skip.csv"))
os.environ["ODDS_API_KEY"] = "test"
N.A.alert = lambda *a: None
ts, iso = N.ts, N.iso

# ---- the marks are the ones written down before the first game: changing one is a new test, not an edit
assert (U.SINCE, U.BOOKS, U.WITHIN) == ("2026-12-27T20:00:00Z", ("fanduel", "draftkings"), 150)
assert (U.NEED, U.HALF, U.LEAST, U.END, U.EDGE_5M, U.Z, U.Z_EARLY) == (1500, 750, 800, "2027-03-14", 3.0, 1.96, 3.0)

# ---- one play against the scans after it
T = ts("2026-12-28T01:00:00Z")
ROW = {c: "" for c in N.COLS}


def play(**k):
    return dict(ROW, **dict({"logged_at": iso(T), "game": "26DEC27UTABOS", "tip": "2026-12-28T00:10:00Z", "player": "Al Pha",
                             "stat": "PTS", "side": "Under", "line": "24.5", "book": "fanduel", "american": "-110",
                             "decimal": "1.9091", "edge": "0.12", "quote_age_s": "20"}, **k))


def scan(under=-110, age=5, line=24.5, name="Al Pha", stat="PTS", bk="fanduel", over=-110):
    """A scan with that Under, and another player so the book's prices for the stat are always there."""
    out = {(stat, "be ta", 9.5): {"name": "Be Ta", "q": {bk: {"Over": (100, age), "Under": (-120, age)}}, "links": {}}}
    if under is not None or over is not None:
        q = {s: (p, age) for s, p in (("Over", over), ("Under", under)) if p is not None}
        out[(stat, N.norm(name), line)] = {"name": name, "q": {bk: q}, "links": {}}
    return out


said = lambda *a, r=play(), at=60, **k: (U.look(r, scan(*a, **k), T + at) or {}).get("found")
assert said() == "up" and said(-105) == "up" and said(+100) == "up"      # the same or better
assert said(-111) == "worse" and said(-150) == "worse"
assert said(line=23.5) == "moved" and said(name="Ga Mma") == "gone" and said(None) == "gone"
assert said(age=80) is None and said(age=77) is None and said(age=76) == "up"      # the old reading again says nothing
assert said(-150, age=80) is None                                                   # whatever it shows
assert said(bk="draftkings") is None and said(stat="REB") is None                   # another book or stat was read, not this
assert said(at=129, age=0) == "up" and said(at=131, age=0) == "none"                 # 150 s between the two readings at most
assert said(at=130, age=150) is None and said(at=131, age=151) == "none"            # never read again: can't be told
assert said(at=300, age=200) == "up"                                                 # seen late, but read in time
got = U.look(play(), scan(-105), T + 60)
assert (got["read_at"], got["next_read_at"], got["gap_s"], got["next_american"]) == (iso(T - 20), iso(T + 55), 75, -105), got

# ---- which plays are followed, and each once
rows = [play(), play(player="Be Ta", side="Over", line="9.5"), play(player="Old", tip="2026-12-27T18:00:00Z"),
        play(player="Else", game="26DEC27MIADEN")]
U.check(rows, "26DEC27UTABOS", scan(age=80), T + 60)
assert not os.path.exists(U.path())
U.check(rows, "26DEC27UTABOS", scan(), T + 60)
U.check(rows, "26DEC27UTABOS", scan(-200), T + 140)       # later updates change nothing
assert [r["found"] for r in U.load().values()] == ["up"] and list(U.load()) == [("26DEC27UTABOS", "al pha", "PTS")]
assert open(U.path(), encoding="utf-8").read().count("\n") == 2
keep, N.reread = N.reread, None                             # broken: the log goes on, and says so
U.check(rows, "26DEC27MIADEN", scan(), T + 60)
N.reread = keep
assert "unders test: TypeError" in open(N.LOG, encoding="utf-8").read()

# ---- the tab's figures: FanDuel and DraftKings are the test, Fanatics is apart
os.remove(U.path())
mix = [("fanduel", "up", "won", "0.9091"), ("draftkings", "up", "lost", "-1.0"), ("draftkings", "worse", "won", "0.9091"),
       ("fanatics", "up", "won", "0.9091"), ("fanduel", "moved", "lost", "-1.0"), ("fanduel", "none", "won", "0.9091"),
       ("fanduel", "up", "", ""), ("fanduel", "", "won", "0.9091")]
rows = [play(player=f"P {'abcdefgh'[i]}", book=b, result=res, pl=pl, edge_5m="0.05") for i, (b, _, res, pl) in enumerate(mix)]
N.save_rows(rows + [play(side="Over", result="won", pl="0.9091")])
with open(U.path(), "w", encoding="utf-8", newline="") as f:
    w = csv.DictWriter(f, U.COLS); w.writeheader()
    w.writerows({c: r.get(c, "") for c in U.COLS} | {"found": m[1], "next_american": "-110", "gap_s": "70"} for r, m in zip(rows, mix) if m[1])
v = U.view(T + 60)
t = v["test"]
assert (t["logged"], t["told"], t["bets"], t["w"], t["settled"], t["units"], t["open"]) == (7, 5, 3, 1, 2, -0.09, 1), t
assert t["found"] == {"up": 3, "worse": 1, "moved": 1, "gone": 0, "none": 1, "waiting": 1}, t["found"]
assert U.view(T + 9999)["test"]["found"]["none"] == 2      # no scan came after it
assert [v["by_book"][b]["bets"] for b in N.BOOKS] == [2, 1, 1] and v["by_book"]["fanatics"]["units"] == 0.91
assert v["verdict"] == {"state": "running", "early": False} and v["today"]["bets"] == 3 and len(v["rows"]) == 4
assert N.view()["unders"]["test"]["bets"] == 3
keep, U.load = U.load, None
assert N.view()["unders"] == {"error": "TypeError: 'NoneType' object is not callable"} and N.view()["bets"] == 9
U.load = keep

# ---- the verdict by the locked marks
random.seed(8)


def season(n, win, edge="0.05", start=0, day="2027-01-10"):
    """n settled plays at even money, 5 a game, exactly `win` of them won, in a random order."""
    res = [i < round(n * win) for i in range(n)]
    random.shuffle(res)
    return [play(game=f"G{start + i // 5}", logged_at=iso(T + start * 5 + i), tip=f"{day}T23:00:00Z", result="won" if x else "lost",
                 pl="1.0" if x else "-1.0", edge_5m=edge) for i, x in enumerate(res)]


judge = lambda rows, day="2027-01-12": U.judge(rows, day)
is_ = lambda rows, day="2027-01-12": (lambda v: (v["state"], v["early"], v.get("n")))(judge(rows, day))
assert is_(season(749, .9)) == ("running", False, None)
assert is_(season(750, .60)) == ("passed", True, 750) and is_(season(750, .53)) == ("running", False, None)
assert is_(season(750, .60, "0.02")) == ("running", False, None)      # Kalshi doesn't agree: no early pass
assert is_(season(750, .44)) == ("failed", True, 750) and is_(season(750, .48)) == ("running", False, None)
assert is_(season(1500, .54)) == ("passed", False, 1500) and is_(season(1500, .54, "0.02")) == ("unproven", False, 1500)
assert is_(season(1500, .51)) == ("unproven", False, 1500) and is_(season(1500, .495)) == ("failed", False, 1500)
assert is_(season(1500, .5)) == ("failed", False, 1500)                # exactly zero is not above zero
more = season(1500, .51)
assert is_(more + season(900, .7, start=400)) == ("unproven", False, 1500)       # plays after the check don't rescue it
hole = [dict(r) for r in season(1500, .54)]
hole[3].update(result="", pl="")
assert is_(hole, "2027-01-13")[0] == "running" and is_(hole, "2027-01-14")[0] == "running"     # 1,499 are in
assert is_(hole + season(1, 1, start=400), "2027-01-13")[0] == "running"                       # waits for the open one
assert is_(hole + season(1, 1, start=400), "2027-01-14") == ("passed", False, 1500)            # but not over 3 days
hole[3].update(result="void", pl="0.0")
assert is_(hole + season(1, 1, start=400)) == ("passed", False, 1500)
early = season(900, .53)                                                # the end date comes first
assert is_(early, "2027-03-14")[0] == "running" and is_(early, "2027-03-15") == ("unproven", False, 900)
assert is_(season(790, .53), "2027-03-15") == ("unproven", False, 790)   # too few
late = season(850, .54) + season(100, 1, start=400, day="2027-03-20")
assert is_(late, "2027-03-22") == ("passed", False, 850)                 # games after the end date don't count
assert is_([], "2027-03-15") == ("unproven", False, 0)

# ---- a game through poll(): FanDuel re-read every 70 s, a scan about every 20 s
for f in (N.CSV, U.path()):
    os.remove(f)
N.MEM.clear()
TIP = ts("2026-12-29T00:10:00Z")
now = {"t": TIP + 700}
NAMES = {"Al Pha": lambda t: -110 if t >= 140 else 125, "Be Ta": lambda t: 125, "Ga Mma": lambda t: 125 if t < 70 else None}
reads = lambda: 70 * int((now["t"] - TIP - 700) // 70)          # when the feed last read the book, from the first scan


def http(url, want_headers=False):
    hdr = {"x-requests-remaining": "2000000", "x-requests-last": "4"}
    if url.startswith(N.EVENTS + "?"):
        return [{"id": "a", "commence_time": iso(TIP), "home_team": "Boston Celtics", "away_team": "Utah Jazz"}], hdr
    if "/odds?" in url:
        at = reads()
        outs = [{"name": s, "description": n, "price": p, "point": 24.5} for n, f in NAMES.items() if f(at) is not None
                for s, p in (("Over", -160), ("Under", f(at)))]
        return {"bookmakers": [{"key": "fanduel", "markets": [{"key": "player_points", "last_update": iso(TIP + 700 + at), "outcomes": outs}]}]}, hdr
    if url.endswith("/orderbook"):
        return {"orderbook_fp": {"yes_dollars": [["0.49", "9"]], "no_dollars": [["0.49", "9"]]}}
    if "series_ticker=KXNBAPTS" in url:
        return {"markets": [{"ticker": f"KXNBAPTS-26DEC28UTABOS-{n[:2]}", "event_ticker": "KXNBAPTS-26DEC28UTABOS", "floor_strike": 24.5,
                             "yes_sub_title": f"{n}: 25+", "status": "active", "yes_bid_dollars": "0.49", "yes_ask_dollars": "0.51"} for n in NAMES]}
    return {"markets": []}


keep, N.http = N.http, http
while now["t"] < TIP + 700 + 400:
    N.poll(now["t"])
    now["t"] += 20
N.http = keep
log = {r["player"]: r for r in N.load_rows()}
assert set(log) == set(NAMES) and all(r["side"] == "Under" for r in log.values()), log
found = {r["player"]: (r["found"], r["gap_s"]) for r in U.load().values()}
assert found == {"Al Pha": ("up", "70"), "Be Ta": ("up", "70"), "Ga Mma": ("gone", "70")}, found    # the first update decides
print("nba live unders OK")
