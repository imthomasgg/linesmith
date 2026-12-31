"""Offline checks for the nightly backup's own check (2026-12-22, after Thomas's practice restore): the 9 AM message
says so when last night's copy is missing, old, half its size, cut off or without the play log, and nothing when it is
fine. Also that deploy/backup.sh still packs what a restore needs. Temp files only."""
import io, os, subprocess, sys, tarfile, tempfile
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import stale_lines as S

tmp = tempfile.mkdtemp()
box = os.path.join(tmp, "backups")
logged = []
S.log = logged.append
S.SCANS = os.path.join(tmp, "scans")  # none yet
NOW = S.ts("2026-12-22T14:00:00Z")  # 9 AM Eastern
NIGHT = NOW - 4.75 * 3600           # 4:15 AM
LOGFILE = "stale-lines/tracking/stale_flags.csv"


def backup(day, at, files):
    path = os.path.join(box, f"tracking-{day}.tgz")
    with tarfile.open(path, "w:gz") as t:
        for name, body in files.items():
            i = tarfile.TarInfo(name)
            i.size = len(body)
            t.addfile(i, io.BytesIO(body))
    os.utime(path, (at, at))
    return path


good = {LOGFILE: os.urandom(20000), "nba-props/data/paper/x.csv": b"a,b\n1,2\n"}
assert S.backup_problem(NOW, box, server=False) is None              # a PC or GitHub: nothing to check
assert "can't be read" in S.backup_problem(NOW, box, server=True)
os.mkdir(box)
assert "no backup at all" in S.backup_problem(NOW, box)
backup("2026-12-21", NIGHT - 86400, good)
assert S.backup_problem(NOW, box) == "No backup was made last night. The newest is from Mon Dec 21."
new = backup("2026-12-22", NIGHT, good)
assert S.backup_problem(NOW, box) is None
backup("2026-12-22", NIGHT, {LOGFILE: os.urandom(5000)})
assert "half the size" in S.backup_problem(NOW, box)
backup("2026-12-22", NIGHT, {"stale-lines/tracking/other.csv": os.urandom(20000)})
assert "play log" in S.backup_problem(NOW, box)
backup("2026-12-22", NIGHT, good)
whole = open(new, "rb").read()
for bad in (whole[:-3000], whole[:9000] + b"\0" * 400 + whole[9400:], b"x" * len(whole)):  # cut off, damaged, not a backup
    open(new, "wb").write(bad)
    os.utime(new, (NIGHT, NIGHT))
    assert "can't be opened" in S.backup_problem(NOW, box), S.backup_problem(NOW, box)

backup("2026-12-22", NIGHT, good)

# the live scans are copied apart: one that was finished before the backup and has no whole copy is a problem
os.mkdir(S.SCANS)
os.makedirs(os.path.join(box, "live-scans"))
scan, copy = os.path.join(S.SCANS, "2026-12-21.jsonl.gz"), os.path.join(box, "live-scans", "2026-12-21.jsonl.gz")
open(scan, "wb").write(b"s" * 50)
os.utime(scan, (NIGHT + 60, NIGHT + 60))
assert S.backup_problem(NOW, box) is None                            # still written to after the backup: tomorrow's
os.utime(scan, (NIGHT - 60, NIGHT - 60))
assert S.backup_problem(NOW, box) == "Last night's backup missed the saved live scans of 2026-12-21."
open(copy, "wb").write(b"s" * 49)
assert "missed the saved live scans" in S.backup_problem(NOW, box)
open(copy, "wb").write(b"s" * 50)
assert S.backup_problem(NOW, box) is None
os.symlink(os.path.join(tmp, "nowhere"), os.path.join(S.SCANS, "2026-12-20.jsonl.gz"))
assert S.backup_problem(NOW, box) == "The saved live scans can't be checked (FileNotFoundError)."
os.remove(os.path.join(S.SCANS, "2026-12-20.jsonl.gz"))
os.remove(scan)                                                      # gone from the server: the copy is what's left
assert S.backup_problem(NOW, box) is None
# the first night without the scans in the archive is far smaller than Dec 31's, and that is fine; the next is compared
was, box = box, os.path.join(tmp, "backups2")
os.mkdir(box)
JAN1 = S.ts("2027-01-01T14:00:00Z")
backup("2026-12-31", JAN1 - 28.75 * 3600, {LOGFILE: os.urandom(90000)})
other = os.path.join(S.SCANS, "2026-12-30.jsonl.gz")                 # that archive had the scans in it: no copies apart yet
open(other, "wb").write(b"s")
os.utime(other, (JAN1 - 40 * 3600, JAN1 - 40 * 3600))
assert S.backup_problem(JAN1 - 86400, box) is None
backup("2027-01-01", JAN1 - 4.75 * 3600, good)
assert S.backup_problem(JAN1, box) == "Last night's backup missed the saved live scans of 2026-12-30."
os.remove(other)
backup("2027-01-01", JAN1 - 4.75 * 3600, good)
assert S.backup_problem(JAN1, box) is None
backup("2027-01-02", JAN1 + 19.25 * 3600, {LOGFILE: os.urandom(5000)})
assert "half the size" in S.backup_problem(JAN1 + 86400, box)
box = was
open(new, "wb").write(whole[:-3000])                                 # cut off again
os.utime(new, (NIGHT, NIGHT))

# in the 9 AM message: on top when something is wrong, nothing when it is fine
S.TRACK, S.BACKUPS = tmp, box
S.DAILY_STATE, S.DAILY_FILE = os.path.join(tmp, "daily.json"), os.path.join(tmp, "hook")
with open(S.DAILY_FILE, "w") as f:
    f.write("https://hook.example/daily\n")
os.environ.pop("STALE_DAILY_WEBHOOK", None)
posted = []
S.post = lambda url, m, what="", png=None: posted.append(m) or True
S.grade_save = lambda rows, now: None
assert S.daily({}, NOW)
assert [e["title"] for e in posted[0]["embeds"]] == ["Backup problem", "Daily results · Mon Dec 21", "All time"], posted
assert "can't be opened" in posted[0]["embeds"][0]["description"] and any("backup" in x for x in logged)
os.remove(S.DAILY_STATE)
backup("2026-12-22", NIGHT, good)
assert S.daily({}, NOW) and [e["title"] for e in posted[1]["embeds"]] == ["Daily results · Mon Dec 21", "All time"]

# the script itself: its folder and name are the ones checked, and every tracking folder is in it
with open(os.path.join(os.path.dirname(HERE), "deploy", "backup.sh"), encoding="utf-8") as f:
    sh = f.read()
assert "D=/var/backups/linesmith" in sh and "tracking-$(date +%F).tgz" in sh
for part in ("nfl-props-tracker/tracking", "nfl-props-tracker/props_v2_bets.csv", "Model/tennis-longshots/tracking",
             "stale-lines/tracking", "nba-props/data/paper"):
    assert part in sh, part

# and a real run of it, on scratch folders and as this user: the scans' copies, and a night on which tar says a file changed
R, D, B = (os.path.join(tmp, x) for x in ("live", "copies", "bin"))
SC = os.path.join(R, "Model/tennis-longshots/tracking/nba_live_props_polls")
for d in (B, SC, *(os.path.join(R, x) for x in ("nfl-props-tracker/tracking", "stale-lines/tracking", "nba-props/data/paper"))):
    os.makedirs(d)
for f in ("nfl-props-tracker/props_v2_bets.csv", LOGFILE, "nba-props/data/paper/x.csv", "Model/tennis-longshots/tracking/a.csv"):
    open(os.path.join(R, f), "w").write("x")
script = os.path.join(tmp, "backup.sh")
with open(script, "w") as f:
    f.write(sh.replace("R=/srv/linesmith; D=/var/backups/linesmith\n", f"R={R}; D={D}\n"))
assert R in open(script).read()


def tool(name, body):
    with open(os.path.join(B, name), "w") as f:
        f.write("#!/bin/bash\n" + body)
    os.chmod(os.path.join(B, name), 0o755)


def night(tar_says=0, day="2026-12-30.jsonl.gz", scan=None):
    """Run it with tar's answer set: (exit code, the archive's files, the scans' copies)."""
    tool("runuser", 'shift 3\nexec "$@"\n')                          # runuser -u linesmith -- <command>
    tool("tar", f'/usr/bin/env -i PATH=/usr/bin:/bin tar "$@" || exit\nexit {tar_says}\n')
    if scan is not None:
        open(os.path.join(SC, day), "wb").write(scan)
    r = subprocess.run(["bash", script], capture_output=True, text=True, env=dict(os.environ, PATH=B + ":" + os.environ["PATH"]))
    new = [n for n in os.listdir(D) if n.startswith("tracking-")] if os.path.isdir(D) else []
    with tarfile.open(os.path.join(D, new[0])) as t:
        names = {m.name for m in t if m.isfile()}
    kept = os.path.join(D, "live-scans")
    return r.returncode, names, {n: open(os.path.join(kept, n), "rb").read() for n in os.listdir(kept)}


want = {"nfl-props-tracker/props_v2_bets.csv", LOGFILE, "nba-props/data/paper/x.csv", "Model/tennis-longshots/tracking/a.csv"}
assert night() == (0, want, {})                                      # no scans yet
a, b = "2026-12-30.jsonl.gz", "2026-12-31.jsonl.gz"
assert night(scan=b"one") == (0, want, {a: b"one"})
assert night(scan=b"one two") == (0, want, {a: b"one two"})          # it was still growing: copied again
assert night(scan=b"o") == (0, want, {a: b"one two"})                # cut off since: the good copy stays
os.remove(os.path.join(SC, a))
old = os.path.join(D, "tracking-2020-01-01.tgz")
import shutil
for says, code in ((1, 0), (2, 1)):                                  # 1: a file changed while it was read. 2: it failed
    shutil.copy(os.path.join(D, [n for n in os.listdir(D) if n.startswith("tracking-")][0]), old)
    os.utime(old, (NOW - 40 * 86400, NOW - 40 * 86400))
    got = night(tar_says=says, day=b, scan=b"new" * says)
    assert got[0] == code and os.path.exists(old) == (code != 0), (says, got)
    assert got[2] == {a: b"one two", b: b"new"}, got
os.remove(old)
tool("cat", f'[ "$1" = "{SC}/{b}" ] && exit 1\nexec /bin/cat "$@"\n')
got = night(day=b, scan=b"new and longer")                           # a scan that can't be read: a failed night, the old copy kept
assert got[0] == 1 and got[2] == {a: b"one two", b: b"new"}, got
os.remove(os.path.join(B, "cat"))
tool("runuser", "exit 1\n")                                          # the app's user can't be used: not a good night either
assert subprocess.run(["bash", script], capture_output=True, env=dict(os.environ, PATH=B + ":" + os.environ["PATH"])).returncode == 1
print("backup check OK")
