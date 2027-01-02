"""Offline test: the nightly 3s odds pull never lets the Odds API key into an error (self-audit 2026-12-22). A malformed
event id from the feed makes Python's error quote the whole URL, and server_paper.py puts a step's error in status.json,
which the dashboard shows and the nightly backup keeps."""
import contextlib, io, json, os, sys, tempfile, types
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp()
os.environ["NBA_DATA"] = TMP
sys.path.insert(0, HERE)
import paper_pull as P

P.k = "SECRETKEY123"
P.time.sleep = lambda s: None


def fails(path):
    try:
        P.get(path, regions="us")
    except Exception as e:
        return e
    raise AssertionError("no error")


e = fails("/historical/sports/basketball_nba/events/abc def/odds")  # refused before any connection is made
assert "InvalidURL" in str(e) and "apiKey=***" in str(e) and "SECRETKEY123" not in str(e), e
assert e.__suppress_context__                                      # the traceback in run.log doesn't quote it either

# a refused key still stops the run at once, and a busy server is still asked again (as before)
calls = []


def answer(code):
    def urlopen(url, timeout=None):
        calls.append(code)
        raise P.urllib.error.HTTPError("https://x", code, "no", {}, None)
    return urlopen


real, P.urllib.request.urlopen = P.urllib.request.urlopen, answer(401)
assert isinstance(fails("/x"), P.urllib.error.HTTPError) and len(calls) == 1
P.urllib.request.urlopen = answer(503)
assert "API failed 6 times" in str(fails("/x")) and len(calls) == 7
P.urllib.request.urlopen = answer(404)
assert P.get("/x") is None
P.urllib.request.urlopen = real

# a restart in the middle of a pull (a deploy, a reboot) leaves nothing cut off behind: the next night asks for those
# snapshots again, and every file reads to the end (self-audit 2026-12-31: a cut-off .csv.gz stopped every later scoring)
import glob, gzip, subprocess
code = """
import datetime as dt, os, signal, sys
sys.path.insert(0, sys.argv[1])
import paper_pull as P
how, die, n = sys.argv[3], int(sys.argv[4]), 0
P.key = lambda: "k"
P.START = dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=2)
P.SEASON_END = P.START
def get(path, **p):
    global n
    n += 1
    if n == die and how == "kill":
        os._exit(9)
    if n == die and how == "restart":
        os.kill(os.getpid(), signal.SIGTERM)
    P.spent += 1
    if path.endswith("/events"):
        return {"data": [{"id": x, "commence_time": "2026-12-20T00:10:00Z", "home_team": "H", "away_team": "A"} for x in "ab"]}
    return {"timestamp": "t", "data": {"bookmakers": [{"key": "fanduel", "markets": [{"key": "player_threes", "outcomes": [
        {"name": "Over", "description": path + str(i), "point": 2.5, "price": -110} for i in range(500)]}]}]}}
P.get = get
replace = os.replace
def between(a, b):
    replace(a, b)
    if how == "between" and b.endswith("csv.gz"):
        os._exit(9)
P.os.replace = between
print(P.main(sys.argv[2], sys.argv[2] + "/stats")["spent"], n)
"""


def night(folder, die=0, how="kill"):
    r = subprocess.run([sys.executable, "-c", code, HERE, folder, how, str(die)], capture_output=True, text=True)
    assert r.returncode == (-15 if how == "restart" else 9 if die else 0), (r.returncode, r.stderr)
    return r.stdout.split("\n")[-2] if not die else None


def rows(folder):
    out = []
    for f in sorted(glob.glob(os.path.join(folder, "paper_props_r*.csv.gz"))):
        with gzip.open(f, "rt") as fh:                             # EOFError when it is cut off
            out += fh.read().splitlines()[1:]
    return out


for die in (1, 2, 4):                                              # before the day's games, the first and the third snapshot
    box = os.path.join(TMP, f"kill{die}")
    night(box, die)
    assert not rows(box)
    before = int((open(os.path.join(box, "paper_spent.txt")).read() or 0) if die > 1 else 0)
    got = night(box).split()
    assert len(rows(box)) == len(set(rows(box))) == 2000, (die, len(rows(box)))
    assert got == [str(before + int(got[1])), "4" if die > 1 else "5"], (die, before, got)      # credits: kept, and counted
    assert night(box).split() == [got[0], "0"] and len(rows(box)) == 2000                       # nothing left to pull
    assert not glob.glob(os.path.join(box, "*.tmp")), os.listdir(box)

# killed between the two renames: the prices are there but not marked as pulled, so they are asked for again, never missed
box = os.path.join(TMP, "between")
night(box, 9, "between")
assert len(rows(box)) == 2000 and not glob.glob(os.path.join(box, "paper_raw_r*.gz"))
assert night(box).split()[1] == "4" and len(rows(box)) == 2000 and night(box).split()[1] == "0"
# a restart that asks first (systemd's SIGTERM) keeps the snapshots already paid for, and the run ends there
box = os.path.join(TMP, "restart")
night(box, 3, "restart")                                           # during the second of the four snapshots
assert len(rows(box)) == 1000 and night(box).split() == ["5", "2"] and len(rows(box)) == 2000

# a question the feed refuses (404 or 422) is asked again on the next run: it used to count as done, so the day's games or
# a game's prices stayed missing for good (self-audit 2027-01-02). A snapshot is asked again on the next three nights, a day until it answers
import datetime as dt
kept, today = (P.get, P.key, P.START, P.SEASON_END), (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=5)).date()
asked, refuse = [], set()


def feed(path, **p):
    what = "day" if path.endswith("/events") else path.split("/")[-2] + (" close" if p["date"][11:16] == "00:05" else " bet")
    asked.append(what)
    if what in refuse:
        return None
    if what == "day":
        return {"data": [{"id": x, "commence_time": "2026-12-20T00:10:00Z", "home_team": "H", "away_team": "A"} for x in "ab"]}
    return {"timestamp": "t", "data": {"bookmakers": [{"key": "fanduel", "markets": [{"key": "player_threes", "outcomes": [
        {"name": "Over", "description": what, "point": 2.5, "price": -110}]}]}]}}


def again(box, age, *no):                                          # one night, age days after the games, with these refused
    P.START = P.SEASON_END = today - dt.timedelta(days=age)
    refuse.clear(); refuse.update(no); asked.clear()
    with contextlib.redirect_stdout(io.StringIO()):
        P.main(box, box + "/stats")
    return list(asked), sorted(r.split(",")[9] for r in rows(box))


P.get, P.key = feed, lambda: "k"
every = ["a bet", "a close", "b bet", "b close"]
box = os.path.join(TMP, "refused")
assert again(box, 1, "day") == (["day"], [])                       # the day refused: nothing known, and not marked as done
assert again(box, 1, "a close", "b bet") == (["day"] + every, ["a bet", "b close"])
assert again(box, 1, "b bet") == (["a close", "b bet"], ["a bet", "a close", "b close"])
assert again(box, 1) == (["b bet"], every) and again(box, 1) == ([], every)
for age, nights in ((3, [["day", *every], ["a bet"], ["a bet"]]), (4, [["day", *every], [], []])):
    box = os.path.join(TMP, f"old{age}")                           # four days on, a refusal is final: not asked every night
    assert [again(box, age, "a bet")[0] for _ in nights] == nights, age
P.get, P.key, P.START, P.SEASON_END = kept

# the whole nightly step: neither the status file nor the log holds the key
import server_paper as R
sys.modules["paper"] = types.SimpleNamespace(refresh_box=lambda *a, **k: None, main=lambda refresh=None: "ok")
import nbaprops.injury_fetch as F
F.fetch = lambda *a, **k: (0, 0, False)
P.main = lambda *a: P.get("/historical/sports/basketball_nba/events/abc def/odds")
err = io.StringIO()
with contextlib.redirect_stderr(err):
    st = R.run()
assert st["ok"] is False and "apiKey=***" in st["steps"]["odds"]["error"], st
assert "SECRETKEY123" not in open(R.STATUS).read() + err.getvalue() and "apiKey=***" in err.getvalue()
import shutil
shutil.rmtree(TMP, ignore_errors=True)
print("paper pull ok")
