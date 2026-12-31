"""Offline checks from the 2026-12-28 self-audit: a quote with no line, an absurd price, a market nobody asked for or a time
that can't be right costs that quote, not the alerts, the grading or the 9 AM message beside it. And stale_lines.py run
by hand while the scanner service runs starts nothing."""
import os, subprocess, sys, tempfile, time
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
os.environ.pop("ODDS_API_KEY", None)
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
for k, n in (("LOG_CSV", "f.csv"), ("LOG", "log"), ("BOARD", "b.json"), ("OTHER_CSV", "o.csv"), ("DISAGREE_CSV", "d.csv"),
             ("OFF_CSV", "off.csv"), ("CREDITS", "c.json"), ("KELLY", "k.json")):
    if hasattr(S, k):
        setattr(S, k, os.path.join(tmp, n))
logged, cards = [], []
S.log = logged.append
S.KALSHI_BOT = S.SHADOW_PIN = S.MORE_SPORTS = False
S.post = lambda url, payload, what="", png=None: cards.extend(e["title"] for e in payload["embeds"]) or True
os.environ["STALE_WEBHOOK"] = "https://example.invalid/hook"
now = time.time()


def market(name, over, under, player, pt, at):
    side = lambda n, a: dict({"name": n, "description": player, "price": a}, **({} if pt is None else {"point": pt}))
    return dict({"key": name, "outcomes": [side("Over", over), side("Under", under)]}, **({"last_update": at} if at else {}))


def game(i, player="Good Player", name="player_assists", pt=6.5, sharp=(-110, -110), dk=(-150, 120), nv=(-105, -105), **at):
    """One NBA game with a stale assists Under at DraftKings (+120), FanDuel and Novig both fair at even money."""
    t = lambda b: at.get(b, S.iso(now))
    return {"id": f"e{i}", "commence_time": S.iso(now + 3600), "home_team": "Boston Celtics", "away_team": "Utah Jazz",
            "sport_key": "basketball_nba", "bookmakers": [
                {"key": b, "markets": [market(name, *px, player, pt, t(b))]}
                for b, px in (("fanduel", sharp), ("draftkings", dk), ("novig", nv))]}


def poll(*games):
    """One 5-minute poll over these games: (the log's rows, the cards Discord got)."""
    logged.clear(); cards.clear(); S.NEW.clear(); S.EVENTS.clear(); S.FAST_CACHE.clear(); S.OLD_SOURCE.clear()
    by, rows = {g["id"]: g for g in games}, {}
    S.get = lambda path, **k: S.usable(list(by.values()), path) if path == "basketball_nba/events" else \
        S.usable(by[path.split("/")[2]], path) if path.startswith("basketball_nba/events/") else []
    S.poll(rows, now)
    return rows, list(cards)


rows, sent = poll(game(1))
assert len(rows) == 1 and len(sent) == 1 and "Good Player" in sent[0], (rows, sent)

# ---------------------------------------------------------------- beside each broken game, the good play still goes out
for broken in (game(2, "No Line", pt=None), game(2, "Odd Market", "player_points_assists", 30.5),
               game(2, "Big Price", sharp=(1000, -1e18), dk=(1000, -900), nv=(5000, -6000))):
    rows, sent = poll(broken, game(1))
    assert [r["player"] for r in rows.values()] == ["Good Player"] and len(sent) == 1, (rows, sent)
q = S.quotes({"bookmakers": [{"key": "pinnacle", "last_update": S.iso(now), "markets": [
    {"key": "h2h", "outcomes": [{"name": "A", "price": -110}, {"name": "B", "price": 1e6}]},          # needs no line
    {"key": "spreads", "outcomes": [{"name": "A", "price": -110}, {"name": "B", "price": -110, "point": 0}]}]}]}, "game")
assert set(q["pinnacle"]) == {("h2h", "", "A", None), ("h2h", "", "B", None), ("spreads", "", "B", 0.0)}, q

# every market the scanner asks for has a name in MKT, or quotes() would leave it out
asked = set(S.GAME_MARKETS) | set(S.ALT_MARKETS) | {m for c in S.PROPS.values() for m in c["markets"]}
assert asked <= set(S.MKT), asked - set(S.MKT)
assert all(set(c["markets"]) <= set(c["stat"]) for c in S.PROPS.values())

# ---------------------------------------------------------------- a price without a time that can be right is never fresh
old = S.iso(now - 7200)
ahead = S.iso(now + 5 * 3600)       # what a time without its zone would read as on a server in New York
for bad in (dict(fanduel=None), dict(novig=None), dict(fanduel=ahead), dict(novig=ahead), dict(fanduel=old), dict(novig=old)):
    rows, sent = poll(game(1, **bad))
    assert not rows and not sent, (bad, rows)
    want = "no time" if None in bad.values() else "a time that cannot be right" if ahead in bad.values() else None
    said = [x for x in logged if "they back no play" in x]
    assert len(said) == (1 if want else 0) and (not want or want in said[0]), (bad, logged)          # and the log says so
    S.poll({}, now)                                                                                  # once an hour a book
    assert [x for x in logged if "they back no play" in x] == said, (bad, logged)
# nor is a play at a sportsbook whose own price is over 10 minutes old, or has no time that can be right (Thomas, 2026-12-30)
for t in (None, ahead, old, S.iso(now - 602)):
    rows, sent = poll(game(1, draftkings=t))
    assert not rows and not sent and not S.BOARDS["main"], (t, rows)
    said = [x for x in logged if "no play at them" in x]
    assert len(said) == 1 and said[0].startswith("DraftKings's own prices are over 10 min old"), (t, logged)
    S.poll({}, now)                                                                                  # once an hour a book
    assert [x for x in logged if "no play at them" in x] == said, (t, logged)
poll(game(1, dk=(-110, -110), draftkings=old))                                                       # no play to lose: nothing said
assert not any("no play at them" in x for x in logged), logged
rows, sent = poll(game(1, draftkings=S.iso(now - 590)))                                              # inside the limit, as before
assert len(rows) == len(sent) == 1 and 589 <= S.BOARDS["main"][0]["book_age"] * 60 <= 600, S.BOARDS["main"]
# a play already logged keeps its closing price up to date after its book's feed stops
r = next(iter(rows.values()))
S.LAST_PULL.clear()
later = game(1, draftkings=S.iso(now - 590), sharp=(-105, -115))
S.get = lambda path, **k: S.usable([later], path) if path == "basketball_nba/events" else \
    S.usable(later, path) if path.startswith("basketball_nba/events/") else []
was, S.EVENTS = r["close_fair"], {}
S.poll(rows, now + 60)
assert len(rows) == 1 and r["polls"] == 1 and r["close_fair"] > was and r["close_at"] == S.iso(now + 60), r
assert len(poll(game(1, fanduel=S.iso(now + 30), novig=S.iso(now + 30)))[0]) == 1                     # clocks a little apart

# Pinnacle's alternate lines without a time, its main line at the same number with one: priced, and aged, by the main line
two = lambda k, over, under, at: dict({"key": k, "outcomes": [{"name": "Over", "price": over, "point": 140.5},
                                                              {"name": "Under", "price": under, "point": 140.5}]},
                                      **({"last_update": at} if at else {}))
alt = {"id": "e9", "commence_time": S.iso(now + 3600), "home_team": "B", "away_team": "A", "bookmakers": [
    {"key": b, "markets": [two("alternate_totals", *px, t)]} for b, px, t in (
        ("pinnacle", (-110, -110), None), ("draftkings", (-150, 120), S.iso(now)), ("novig", (-105, -105), S.iso(now)))]}
main = S.quotes({"bookmakers": [{"key": "pinnacle", "markets": [two("totals", -110, -110, S.iso(now - 60))]}]}, "game")
flags, _ = S.scan_event(alt, "game", now, base=main)
assert len(flags) == 1 and 58 < flags[0]["sharp_age"] < 62, flags

# ---------------------------------------------------------------- one card that can't be written, one card lost
base = {"sport": "NBA", "market": "player_assists", "kind": "prop", "pick": "Under", "book": "draftkings", "price": 120, "fair": 0.5,
        "ev": 10.0, "fair_odds": 100, "playable_to": 110, "commence": S.iso(now + 3600), "game": "Utah Jazz @ Boston Celtics",
        "event_id": "e1", "confirm": {"novig": 10.0}, "first_seen": S.iso(now)}
new = [dict(base, id="a", player="Bad Card", point=""), dict(base, id="b", player="Good Player", point=6.5)]
logged.clear(); cards.clear()
S.alert(new)
assert len(cards) == 1 and "Good Player" in cards[0] and any("no card for 'a'" in x for x in logged), (cards, logged)
cards.clear()
S.alert(new[:1])
assert cards == []

# ---------------------------------------------------------------- a play in a market with no stat doesn't stop the grading
S.box = lambda *a, **k: {"good player": {"AST": 3.0}, "odd market": {"AST": 5.0}}
play = lambda i, **kw: dict({"id": i, "kind": "prop", "event_id": i, "sport": "NBA", "sport_key": "", "commence": S.iso(now),
                             "game": "Utah Jazz @ Boston Celtics", "market": "player_assists", "player": "Good Player",
                             "pick": "Under", "point": "6.5", "price": "120", "result": ""}, **kw)
rows = {"a": play("a", market="player_blocks", player="Odd Market"), "b": play("b")}
assert S.grade(rows, now + 4 * 3600) == 1 and rows["b"]["result"] == "win" and rows["a"]["result"] == ""
assert S.grade(rows, now + S.GIVE_UP + 60) == 1 and rows["a"]["result"] == "no result"

# ---------------------------------------------------------------- run by hand beside the service: nothing starts
ran = []
S.poll = lambda *a: ran.append("poll") or []


def start():
    raise AssertionError("started beside the service")


S.start = start
lock = os.path.join(tmp, "scanner.lock")
assert S.main([]) == S.main(["--once"]) == 1 and not os.path.exists(lock)      # no key: the lock is left to the service
os.environ["ODDS_API_KEY"] = "test"
holder = subprocess.Popen([sys.executable, "-c", f"import sys; sys.path.insert(0, {HERE!r}); import scanner; "
                           f"f = scanner.acquire({lock!r}); print('held', flush=True); sys.stdin.read()"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
try:
    assert holder.stdout.readline().strip() == "held"
    assert S.main(["--once"]) == S.main([]) == 1 and ran == []
finally:
    holder.stdin.close(); holder.wait(30)
S.main(["--once"])
os.environ.pop("ODDS_API_KEY")
assert ran == ["poll"]                                                                               # the lock is free
print("ALL TESTS PASSED")
