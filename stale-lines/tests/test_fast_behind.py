"""Offline checks from the 2027-01-01 self-audit (fake Odds API, fake clock, temp files): the scanner's log says what all
its loops spent, not only the 5-minute poll, and says so when the fast loop can't keep its plan."""
import json, os, re, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.pop("ODDS_API_KEY", None)
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK = tmp
S.MORE_SPORTS = S.KALSHI_BOT = S.SHADOW_PIN = S.ALT = False
S.LOG_CSV, S.BOARD, S.LOG, S.KELLY, S.OTHER_CSV, S.DISAGREE_CSV, S.OFF_CSV, S.CREDITS = (
    os.path.join(tmp, f) for f in ("f.csv", "b.json", "l.log", "k.json", "o.csv", "d.csv", "off.csv", "c.json"))
logged = []
S.log = logged.append
S.alert = lambda new: None
NOW = S.ts("2026-12-30T23:00:00Z")


class Reply:
    def __init__(self, body, last):
        self.body = json.dumps(body).encode()
        self.headers = {"x-requests-remaining": "5000", "x-requests-last": str(last), "x-requests-used": "100"}
    def read(self):
        return self.body
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False


# ---------------------------------------------------------------- every loop's credits reach the 5-minute line
real = S.urllib.request.urlopen
S.urllib.request.urlopen = lambda req, timeout=None: Reply([], 3)
S._TL.quick = True                                     # the fast loop's thread
S.get("basketball_nba/odds"); S.get("basketball_nba/odds")
S._TL.paper = True                                     # a paper log's
S.get("basketball_nba/events/e1/odds")
S._TL.quick = S._TL.paper = False
assert S.OWN == {"poll": 0, "fast": 6, "paper": 3}, S.OWN
S.poll({}, NOW)                                        # the 5-minute poll's own pulls, 3 credits each
line = next(x for x in logged if x.startswith("poll: "))
m = re.fullmatch(r"poll: 0 flags, (\d+) credits, 5000 left, all loops since the last poll (\d+) \(fast 6, paper 3\)", line)
assert m and int(m[1]) > 0 and int(m[2]) == int(m[1]) + 9, line
assert S.OWN == {"poll": 0, "fast": 0, "paper": 0}     # counted once
logged.clear()
S.poll({}, NOW + 300)
assert re.fullmatch(r"poll: 0 flags, (\d+) credits, 5000 left, all loops since the last poll \1 \(fast 0, paper 0\)",
                    next(x for x in logged if x.startswith("poll: "))), logged
S.urllib.request.urlopen = real

# ---------------------------------------------------------------- behind(): only after two minutes of it, once an hour
said = lambda: [x for x in logged if x.startswith("fast: behind its plan")]
logged.clear(); S.FAST_LAST.clear()
jobs = [(("alt", str(i)), "NBA", "alt", 60, None) for i in range(5)]
t = 1e6
for j in jobs[:3]:
    S.FAST_LAST[j[0]] = t - 100                        # 40 s overdue
S.FAST_LAST[jobs[3][0]] = t - 10                       # not due yet; the fifth was never pulled
S.behind(jobs, t); S.behind(jobs, t + 119)
assert not said() and S.BEHIND["since"] == t
S.behind(jobs, t + 121)
assert said() == ["fast: behind its plan for 2 min: 4 pulls overdue, the latest by 161 s, 1 not pulled once "
                  "(alternate lines wait first, then the extra leagues and props)"], logged
S.behind(jobs, t + 500)
assert len(said()) == 1                                # once an hour
S.behind([], t + 600)                                  # a pass that ended with nothing due: caught up
assert S.BEHIND["since"] is None
S.behind(jobs, t + 700); S.behind(jobs, t + 3700)
assert len(said()) == 1 and S.BEHIND["since"] == t + 700
S.behind(jobs, t + 3800)
assert len(said()) == 2
S.behind([(("alt", "9"), "NBA", "alt", 60, None)], t + 3900)   # only a pull never made yet
assert S.BEHIND["since"] == t + 700
S.BEHIND.update(since=t - 200, said=-1e18); logged.clear(); S.FAST_LAST.clear()
S.FAST_LAST[jobs[0][0]] = t - 59.2                     # due within the second's grace, not yet late: never a minus
S.behind(jobs[:1], t)
assert said() == ["fast: behind its plan for 3 min: 1 pull overdue, the latest by 0 s "
                  "(alternate lines wait first, then the extra leagues and props)"], logged
S.BEHIND.update(since=None, said=-1e18); logged.clear(); S.FAST_LAST.clear()
S.behind(jobs[:2], t); S.behind(jobs[:2], t + 120)     # none pulled yet: no "latest by" to give
assert said() == ["fast: behind its plan for 2 min: 2 not pulled once (alternate lines wait first, then the extra leagues and props)"], logged

# ---------------------------------------------------------------- through fast_poll, on a clock the pulls move
clock = {"t": NOW, "pull": 3.0}
real_time, S.time.time = S.time.time, lambda: clock["t"]
try:
    def pull():
        clock["t"] += clock["pull"]
        return []
    # 24 s of pulls wanted every 5 s: never fits. The first two in the order are due again before the third gets its turn
    plan = [(("game", f"sport{i}"), f"S{i}", "game", 5, pull) for i in range(8)]
    S.fast_jobs = lambda now, logged=(): plan
    S.FAST = False                                     # no events lists: nothing here may reach the network
    S.FAST_LAST.clear(); S.BEHIND.update(since=None, said=-1e18); logged.clear()
    rows, passes = {}, 0
    while clock["t"] < NOW + 110:
        S.fast_poll(rows); clock["t"] += S.FAST_TICK; passes += 1
    assert not said() and S.BEHIND["since"] is not None and passes < 12   # each pass was cut off after about 10 s
    while clock["t"] < NOW + 400:
        S.fast_poll(rows); clock["t"] += S.FAST_TICK
    assert len(said()) == 1 and "behind its plan for 2 min: 1 pull overdue, the latest by 1 s, 6 not pulled once" in said()[0], logged
    assert set(S.FAST_LAST) == {("game", "sport0"), ("game", "sport1")}   # the other six were never pulled
    clock["pull"] = 0.0                                # pulls answer at once: it catches up, and the count starts over
    S.fast_poll(rows)
    assert S.BEHIND["since"] is None and len(said()) == 1
finally:
    S.time.time = real_time
import shutil
shutil.rmtree(tmp, ignore_errors=True)
print("fast behind OK")
