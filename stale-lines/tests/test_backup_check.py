"""Offline checks for the nightly backup's own check (2026-12-22, after Thomas's practice restore): the 9 AM message
says so when last night's copy is missing, old, half its size, cut off or without the play log, and nothing when it is
fine. Also that deploy/backup.sh still packs what a restore needs. Temp files only."""
import io, os, sys, tarfile, tempfile
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import stale_lines as S

tmp = tempfile.mkdtemp()
box = os.path.join(tmp, "backups")
logged = []
S.log = logged.append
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
print("backup check OK")
