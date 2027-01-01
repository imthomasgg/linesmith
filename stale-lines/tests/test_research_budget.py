"""The credit rules for research pulls of the Odds API (research/odds_budget.py): a cap a run, a reserve for the live
scanner, a pace, and no research script calling the API around them. No network, no keys."""
import ast, glob, io, json, os, re, sys, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
RES = os.path.join(ROOT, "research")
sys.path.insert(0, RES)
import odds_budget as OB
from odds_budget import Budget, Stop


class Reply:
    def __init__(self, data, headers):
        self.data, self.headers = data, headers
    def read(self):
        return json.dumps(self.data).encode()
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False


class Feed:
    """A stand-in for the Odds API: the sports list is free, everything else costs `cost` credits a call."""
    def __init__(self, left, cost=10):
        self.left, self.cost, self.urls, self.fail = left, cost, [], []
    def __call__(self, req, timeout):
        self.urls.append(req.full_url)
        if self.fail:
            raise self.fail.pop(0)
        took = 0 if "/sports?" in req.full_url else self.cost
        self.left -= took
        return Reply({"ok": True}, {"x-requests-last": str(took), "x-requests-remaining": str(self.left)})


class Clock:
    def __init__(self):
        self.t, self.slept = 1000.0, []
    def now(self):
        return self.t
    def sleep(self, s):
        self.slept.append(s); self.t += s


def budget(feed, clock=None, **kw):
    clock = clock or Clock()
    return Budget(key="k", opener=feed, clock=clock.now, sleep=clock.sleep, env=kw.pop("env", {}), **kw)


# ---- a run gets RUN_CAP and no more, whatever the script asks for; RESEARCH_CREDITS is the only way past it
assert OB.RUN_CAP == 25_000 and OB.RESERVE == 750_000 and OB.RESERVE > 500_000  # above the scanner's own floor
sys.path.insert(0, os.path.join(ROOT, "stale-lines"))
import stale_lines as S
assert OB.RESERVE > S.CREDIT_FLOOR
assert budget(Feed(3_000_000)).cap == 25_000
assert budget(Feed(3_000_000), cap=360_000).cap == 25_000
assert budget(Feed(3_000_000), cap=4_000).cap == 4_000
assert budget(Feed(3_000_000), cap=360_000, env={"RESEARCH_CREDITS": "300000"}).cap == 300_000
assert budget(Feed(3_000_000), env={"RESEARCH_CREDITS": "300000"}).cap == 300_000
assert budget(Feed(3_000_000), env={"RESEARCH_CREDITS": "junk"}).cap == 25_000
assert budget(Feed(3_000_000), env={"RESEARCH_CREDITS": "0"}).cap == 0

# ---- the first call learns what is left from the free sports list, then spends
f = Feed(3_000_000)
b = budget(f, per_minute=10**9)
assert b.get("/historical/sports/basketball_nba/odds", cost=10, date="x") == {"ok": True}
assert "/sports?" in f.urls[0] and "apiKey=k" in f.urls[1] and "date=x" in f.urls[1] and len(f.urls) == 2
assert b.spent == 10 and b.calls == 1 and b.left == 2_999_990

# ---- the cap: refused before the call that would pass it, and nothing is spent on the refusal
f = Feed(3_000_000, cost=10)
b = budget(f, cap=35, per_minute=10**9)
for _ in range(3):
    b.get("/x", cost=10)
n = len(f.urls)
try:
    b.get("/x", cost=10)
    raise AssertionError("no stop at the cap")
except Stop as e:
    assert "research credit cap" in str(e) and "30 spent of 35" in str(e), e
assert len(f.urls) == n and b.spent == 30
# a call that costs more than the script said is counted at what it really took
f = Feed(3_000_000, cost=40)
b = budget(f, cap=100, per_minute=10**9)
b.get("/x", cost=10); b.get("/x", cost=10)
assert b.spent == 80
try:
    b.get("/x", cost=30)
    raise AssertionError("no stop")
except Stop:
    pass

# ---- the reserve: the scanner's credits. Already at the reserve: not one paid call
f = Feed(OB.RESERVE + 5)
b = budget(f)
try:
    b.get("/x", cost=10)
    raise AssertionError("no stop at the reserve")
except Stop as e:
    assert "scanner reserve" in str(e), e
assert len(f.urls) == 1 and "/sports?" in f.urls[0] and b.spent == 0
f = Feed(OB.RESERVE - 1)  # below it before starting: check_key itself refuses
try:
    budget(f).check_key()
    raise AssertionError("no stop below the reserve")
except Stop:
    pass
f = Feed(OB.RESERVE + 25, cost=10)  # runs down to the reserve and stops there, never under it
b = budget(f, per_minute=10**9)
b.get("/x", cost=10); b.get("/x", cost=10)
try:
    b.get("/x", cost=10)
    raise AssertionError("no stop")
except Stop:
    pass
assert f.left == OB.RESERVE + 5 and b.spent == 20

# ---- the pace: at most per_minute credits in any 60 seconds; the next call waits
f, c = Feed(3_000_000, cost=10), Clock()
b = budget(f, c, per_minute=30)
for _ in range(3):
    b.get("/x", cost=10)
assert c.slept == []
c.t += 20
b.get("/x", cost=10)  # the first three are 20 s old: wait the other 40
assert c.slept and abs(sum(c.slept) - 40) < 1.5 and b.spent == 40, c.slept
c.slept.clear(); c.t += 61
b.get("/x", cost=10)  # a minute on: no wait
assert c.slept == []
f, c = Feed(3_000_000, cost=50), Clock()  # one call bigger than the minute's allowance still goes (alone)
b = budget(f, c, per_minute=30)
b.get("/x", cost=50)
assert b.spent == 50 and c.slept == []

# ---- retries, and what counts as "no such snapshot"
err = lambda code: urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(b""))
f, c = Feed(3_000_000), Clock()
b = budget(f, c, per_minute=10**9)
b.check_key()
f.fail = [err(429), err(503), urllib.error.URLError("down")]
assert b.get("/x", cost=10) == {"ok": True} and b.spent == 10 and len(c.slept) == 3
f.fail = [err(404)]
assert b.get("/x", cost=10) is None and b.spent == 10       # nothing counted for a call that failed
f.fail = [err(422)]
assert b.get("/x", cost=10) is None
f.fail = [err(401)]
try:
    b.get("/x", cost=10)
    raise AssertionError("a bad key must not be retried quietly")
except urllib.error.HTTPError as e:
    assert e.code == 401
f.fail = [err(500)] * 3
assert b.get("/x", cost=10, tries=3) is None and b.spent == 10
assert "10 spent in 1 calls (cap 25000)" in b.note() and "research stops at 750000" in b.note()

# ---- a run that spent credits leaves one line in the shared record; one that spent nothing, or a made-up feed, none
import tempfile
rec = os.path.join(tempfile.mkdtemp(), "odds-credits", "runs.jsonl")
clock = Clock()
b = budget(Feed(2_000_000, 30), clock, record=rec)
assert b.record() is False and not os.path.exists(rec)              # nothing spent
b.get("/x", cost=30); clock.t += 90; b.get("/x", cost=30)
assert b.record() is True and b.record() is False                   # once
line = [json.loads(x) for x in open(rec)]
assert len(line) == 1 and line[0]["spent"] == 60 and line[0]["calls"] == 2 and line[0]["cap"] == 25000, line
assert line[0]["left"] == b.left and line[0]["start"] < line[0]["end"] and line[0]["script"], line
assert "apiKey" not in open(rec).read() and '"k"' not in open(rec).read()
assert budget(Feed(2_000_000), Clock())._record == ""                        # the tests' own budgets write nowhere
b = budget(Feed(2_000_000, 30), Clock(), record=os.path.join(os.path.dirname(rec), "no", "such", "x.jsonl"))
b.get("/x", cost=30)
assert b.record() is False                                          # no such folder: the line is lost, not the run
ends, OB.atexit.register = [], lambda f: ends.append(f)               # a real run: the shared file, written as the script ends
real = Budget(key="k", env={})
assert OB.RECORD.startswith("/mnt/project-files/") and real._record == OB.RECORD and ends == [real.record]
assert Budget(key="k", env={"RESEARCH_CREDIT_LOG": rec})._record == rec and len(ends) == 2
budget(Feed(2_000_000), Clock())
assert len(ends) == 2

# ---- no research script calls the Odds API around the budget, and all of them still compile
files = sorted(glob.glob(os.path.join(RES, "**", "*.py"), recursive=True))
assert len(files) > 5, files
users = []
for p in files:
    with open(p, encoding="utf-8-sig") as fh:
        src = fh.read()
    ast.parse(src, p)
    rel = os.path.relpath(p, RES)
    if rel == "odds_budget.py":
        continue
    assert "the-odds-api" not in src, f"{rel} calls the Odds API itself: use research/odds_budget.py (Budget)"
    assert not re.search(r"\b(S|sl|stale_lines)\.get\(", src), f"{rel} pulls the Odds API with the scanner's getter: use Budget"
    if "odds_budget" in src:
        users.append(rel)
assert {os.path.join("late_scratch", "pull_pts_reb.py"), os.path.join("nba_live", "pull_season.py"),
        os.path.join("nba_live_props", "pull.py"), os.path.join("props_clv_review", "props_review.py")} <= set(users), users
print("ok")
