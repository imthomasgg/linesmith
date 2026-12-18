"""The alert scanner as its own service (scanner.py, linesmith-scanner): one copy at a time, the dashboard no longer
starts it, late scratch's status reaches the dashboard through a file, and update.sh restarts the scanner for exactly
the code it runs. No network, no keys."""
import ast, json, os, re, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
STALE = os.path.dirname(HERE)
ROOT = os.path.dirname(STALE)
sys.path.insert(0, STALE)
os.environ.pop("ODDS_API_KEY", None)
import stale_lines as S, late_scratch as L, scanner

tmp = tempfile.mkdtemp()
S.TRACK = L.TRACK = tmp
S.LOG, L.LOG, L.STATUS = (os.path.join(tmp, f) for f in ("s.log", "l.log", "status.json"))

# ---- no key: nothing starts
assert scanner.main() == 1 and not os.path.exists(os.path.join(tmp, "scanner.lock"))

# ---- one scanner at a time: a second process can't take the lock while the first holds it
lock = os.path.join(tmp, "scanner.lock")
held = scanner.acquire(lock)
assert held is not None and open(lock).read().strip() == str(os.getpid())
other = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {STALE!r}); import scanner; "
                        f"sys.exit(0 if scanner.acquire({lock!r}) is None else 3)"], timeout=60)
assert other.returncode == 0, other.returncode
held.close()  # released: the next one gets it
again = scanner.acquire(lock)
assert again is not None
again.close()

# ---- start() starts the scanner threads here, and main() exits when one of them stops
calls = []
S.start = lambda: calls.append("stale")
L.start = lambda: calls.append("scratch")
assert scanner.start() == ["stale_lines"] + (["stale_lines_fast"] if S.FAST else []) + ["late_scratch"] and calls == ["stale", "scratch"]


def boom():
    raise RuntimeError("no pdf reader")


L.start = boom  # late scratch failing to start doesn't take the stale-line alerts down with it
assert "late_scratch" not in scanner.start() and "late_scratch not started: RuntimeError" in open(S.LOG).read()

stop = threading.Event()
S.start = lambda: [threading.Thread(target=stop.wait, daemon=True, name=n).start() for n in ("stale_lines", "stale_lines_fast")]
L.start = lambda: threading.Thread(target=stop.wait, args=(0.3,), daemon=True, name="late_scratch").start()  # dies early
scanner.CHECK = 0.5
os.environ["ODDS_API_KEY"] = "test"
try:
    t0 = time.time()
    assert scanner.main() == 1 and time.time() - t0 < 20
finally:
    os.environ.pop("ODDS_API_KEY", None)
    stop.set()
assert "thread late_scratch stopped" in open(S.LOG).read()

# ---- late scratch's status crosses to the dashboard's process through a file
L.ST.update(last_check=S.iso(time.time()), espn={"ok": True, "listed": 7}, watching=[{"game": "A @ B"}], error=None)
L.save_status()
saved = dict(L.ST)
L.ST.update(last_check=None, espn=None, watching=[])  # what a process that doesn't run the loop has in memory
L.LOOP_HERE = False
st = L.status()
assert st["last_check"] == saved["last_check"] and st["espn"]["listed"] == 7 and st["watching"] == [{"game": "A @ B"}]
L.LOOP_HERE = True  # the process that runs the loop reads its own memory
assert L.status() is L.ST
L.LOOP_HERE = False
os.remove(L.STATUS)  # no file yet (scanner never ran): the defaults, not a crash
assert L.status()["last_check"] is None and L.status()["watching"] == []

# ---- the dashboard no longer starts the scanner; the service does
with open(os.path.join(ROOT, "nfl-props-tracker", "dashboard.py"), encoding="utf-8-sig") as f:
    dash = f.read()
assert "stale_lines.start()" not in dash and "late_scratch.start()" not in dash
unit = open(os.path.join(ROOT, "deploy", "systemd", "linesmith-scanner.service")).read()
assert "scanner.py" in unit and "Restart=always" in unit and "After=network-online.target linesmith.service" in unit
assert "linesmith-scanner.service" in open(os.path.join(ROOT, "deploy", "systemd", "linesmith.service")).read()

# ---- update.sh restarts the scanner for the code it runs, and only for that
sh = open(os.path.join(ROOT, "deploy", "update.sh")).read()
rule = sh.split("# --- scanner rule\n")[1].split("# --- end scanner rule")[0]
assert "systemctl restart linesmith-scanner" in sh


def scan(*changed):
    out = subprocess.run(["bash", "-c", 'CHANGED="$1"\n' + rule + '\necho "$SCAN"', "rule", "\n".join(changed)],
                         capture_output=True, text=True, timeout=60)
    return out.stdout.strip()


for f in ("stale-lines/stale_lines.py", "stale-lines/late_scratch.py", "stale-lines/kalshi_bot.py", "stale-lines/shadow_pin.py",
          "stale-lines/lateness.py", "stale-lines/scanner.py", "stale-lines/clv.py", "nba-props/nbaprops/injury.py",
          "requirements.txt", "deploy/systemd/linesmith-scanner.service"):
    assert scan(f) == "1", f
for f in ("nfl-props-tracker/app.html", "nfl-props-tracker/dashboard.py", "stale-lines/weekly_report.py",
          "stale-lines/kalshi_temp_mm.py", "stale-lines/kalshi_temp.py", "stale-lines/kalshi_new_series.py",
          "stale-lines/kalshi_maker_paper.py", "stale-lines/tests/test_stale_lines.py", "README.md", "deploy/update.sh",
          "deploy/systemd/linesmith.service", "Model/tennis-longshots/nba_live_props.py", "research/odds_budget.py",
          "nba-props/paper_pull.py"):
    assert scan(f) == "0", f
assert scan("README.md", "nfl-props-tracker/app.html", "stale-lines/stale_lines.py") == "1"

# the modules update.sh leaves the scanner running for must be ones the scanner really doesn't run: nothing the
# scanner imports (followed through stale-lines) may be on that list, and every module on it must exist
skip = set(re.search(r"NOT_SCANNER='stale-lines/\(([^)]*)\)", rule).group(1).split("|"))
assert all(os.path.exists(os.path.join(STALE, m + ".py")) for m in skip), skip


def imports(mod):
    with open(os.path.join(STALE, mod + ".py"), encoding="utf-8-sig") as f:
        tree = ast.parse(f.read())
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            names |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module:
            names.add(n.module.split(".")[0])
    return {n for n in names if os.path.exists(os.path.join(STALE, n + ".py"))}


seen, todo = set(), ["scanner"]
while todo:
    m = todo.pop()
    if m not in seen:
        seen.add(m)
        todo += imports(m)
assert not seen & skip, seen & skip
assert seen == set(scanner.RUNS), (sorted(seen), scanner.RUNS)
print("ok")
