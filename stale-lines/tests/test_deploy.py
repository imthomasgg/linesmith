"""Offline checks of the server's deploy files (self-audit 2026-12-19): root never runs a file the app's user can edit.
The linesmith user owns /srv/linesmith and runs the dashboard, the scanner and Remote Control there, so every file root
runs (the update and backup timers, setup.sh from update.sh, the first-boot helper) must come from root-owned copies:
/usr/local/sbin, or root's own copy of GitHub main in /var/lib/linesmith/src. A full run of the scripts needs root and
systemd, so it was done on a scratch copy of the server when this changed; here: syntax, and that nothing points root
back at /srv, or runs a command on the live checkout as root instead of as linesmith."""
import os, re, subprocess, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
D = os.path.join(ROOT, "deploy")
read = lambda *p: open(os.path.join(D, *p), encoding="utf-8").read()


def commands(src):
    """Each command of a bash script on one line: `\\` continuations joined, comments dropped."""
    out = []
    for line in src.replace("\\\n", " ").splitlines():
        code = re.sub(r"(^|\s)#.*", "", line).strip()   # a # after a space starts a comment (not ${x##*/})
        if code:
            out.append(code)
    return out


for f in ("update.sh", "setup.sh", "backup.sh", "test.sh", "linesmith-update"):
    r = subprocess.run(["bash", "-n", os.path.join(D, f)], capture_output=True, text=True)
    assert r.returncode == 0, (f, r.stderr)
    assert os.access(os.path.join(D, f), os.X_OK), f + " must be executable"

# units that run as root (no User=, or User=root) name nothing in the live checkout on any line: Exec*, EnvironmentFile,
# WorkingDirectory, repeated keys and all
units = sorted(n for n in os.listdir(os.path.join(D, "systemd")) if n.endswith(".service"))
unit = lambda n: open(os.path.join(D, "systemd", n), encoding="utf-8").read()
root_units = []
for n in units:
    lines = [l.strip() for l in unit(n).splitlines() if l.strip() and not l.strip().startswith(("#", ";"))]
    users = [l.split("=", 1)[1].strip() for l in lines if l.startswith("User=")]
    if not users or users[-1] in ("root", "0"):
        root_units.append(n)
        for l in lines:
            assert "/srv/" not in l, (n, l)
assert {"linesmith-update.service", "linesmith-backup.service"} <= set(root_units), root_units
assert "ExecStart=/usr/local/sbin/linesmith-update\n" in unit("linesmith-update.service")
assert "ExecStart=/usr/local/sbin/linesmith-backup\n" in unit("linesmith-backup.service")

# setup.sh installs those two as root-owned copies, from the copy it runs from, and never runs from the live checkout
setup = read("setup.sh")
inst = setup.split("install_units() {")[1].split("\n}")[0]
assert 'install -o root -g root -m 755 "$HERE/deploy/linesmith-update" /usr/local/sbin/linesmith-update' in inst
assert 'install -o root -g root -m 755 "$HERE/deploy/backup.sh" /usr/local/sbin/linesmith-backup' in inst
assert not re.search(r"(?<!\\)\$\{?R\b", inst), inst   # $R unescaped: the live checkout
assert "sudo /srv/linesmith/deploy/setup.sh" not in setup

# first boot: cloud-config's helper runs setup.sh from root's own copy, and setup.sh repoints an older installed helper
cc = read("cloud-config.yaml")
fin = cc.split("path: /usr/local/sbin/linesmith-finish")[1].split("runcmd:")[0]
assert "$R/deploy/setup.sh" not in fin and "S=/var/lib/linesmith/src" in fin and "\n      $S/deploy/setup.sh\n" in fin
assert "git clone -q https://github.com/imthomasgg/linesmith.git $S" in fin
sed = re.search(r"sed -i '([^']+)' /usr/local/sbin/linesmith-finish", inst).group(1)
with tempfile.NamedTemporaryFile("w+", suffix=".sh") as old:   # the helper as cloud-config installed it before
    old.write('[ -d $R/.git ] || { mkdir -p $R; }\n$R/deploy/setup.sh\necho; echo "STEP B."\n'); old.flush()
    subprocess.run(["sed", "-i", sed, old.name], check=True)
    assert open(old.name).read() == ('[ -d $R/.git ] || { mkdir -p $R; }\n/var/lib/linesmith/src/deploy/setup.sh\n'
                                     'echo; echo "STEP B."\n')

# linesmith-update: root's own copy of main, fetched from GitHub itself (not from the live checkout's remote), then
# update.sh from that copy
boot = read("linesmith-update")
assert "URL=${LINESMITH_REPO_URL:-https://github.com/imthomasgg/linesmith.git}" in boot
assert "STATE=/var/lib/linesmith\n" in boot and "SRC=$STATE/src\n" in boot
assert 'exec "$SRC/deploy/update.sh"' in boot and "/srv/linesmith" not in boot.split("set -uo pipefail")[1]
assert "\ncd /" in boot and "export GIT_TERMINAL_PROMPT=0" in boot

# update.sh: refuses to run from the live checkout, deploys root's commit, runs setup.sh from root's copy, and decides
# on root's side whether the units and root's scripts need reinstalling
up = read("update.sh")
assert 'SRC=$(cd "$(dirname "$0")/.." && pwd)' in up and "\ncd /" in up
assert up.index("\ncd /") < up.index("python3") and boot.index("\ncd /") < boot.index("python3")
assert 'if [ "$SRC" = "$R" ] || [ "$(stat -c %u "$SRC")" != 0 ] || [ "$(stat -c %u "$0")" != 0 ]; then' in up
assert 'NEW=$(git -C "$SRC" rev-parse HEAD)' in up and "origin/main)" not in up
assert '"$SRC/deploy/setup.sh" --units-only' in up and '"$R/deploy/' not in up
assert up.count("units_stale") == 3 and "grep -q '^deploy/'" not in up
assert 'as() { runuser -u linesmith -- "$@" 8>&- 9>&-; }' in up   # root's lock files stay with root
for src in ("\n".join(commands(up)), "\n".join(commands(boot))):
    for m in re.finditer(r"\bpython3\b(?! -m venv)", src):
        assert src[m.end():].startswith(" -I "), src[m.start():m.start() + 40]

# every simple command in update.sh that names the live checkout, its venv or the scratch copy runs as linesmith
# (`as ...`), unless it is one of these, which only test, assign or clean up; a new one needs a look before it goes here
ROOT_OK = {'[ "$SRC" = "$R" ]', 'chown linesmith: "$T"', 'rm -rf "$T"', '[ -n "$TPY" ]', "PY=$R/.venv/bin/python",
           "TPY=$PY", "TPY=$T/venv/bin/python"}
V = re.compile(r"\$\{?(R|PY|TPY|T)\b")
for cmd in commands(up):
    for seg in re.split(r"\$\(|;|&&|\|\||\||\b(?:if|then|else|elif|fi|do|done)\b|^!|\s!\s", cmd):
        seg = re.sub(r"\s*(\d?>>?|<)\s*\S+", "", seg).strip(" )")   # redirections are root's files, not commands
        if V.search(seg):
            assert seg.startswith("as ") or seg in ROOT_OK, ("runs as root on the live checkout:", seg, cmd)

# the server's test run gets an empty home folder, so the code's fallbacks to key and webhook files in ~/.config find
# nothing (self-audit 2026-12-20), and no keys in its environment
assert 'as mkdir -m 700 "$T/home"' in up
test_cmd = next(c for c in commands(up) if '"$T/w/deploy/test.sh"' in c)
for k in ("ODDS_API_KEY", "ODDSPAPI_KEY", "DISCORD_WEBHOOK", "XDG_CONFIG_HOME"):
    assert "-u " + k + " " in test_cmd, k
assert ' HOME="$T/home" ' in test_cmd and test_cmd.index("HOME=") < test_cmd.index('"$T/w/deploy/test.sh"')

# test.sh stops a commit that lost the no-orders lock (self-audit 2026-12-24); `true` stands in for python, so it runs no test
import shutil
with tempfile.TemporaryDirectory() as d:
    lock = "Model/tennis-longshots/tests/test_no_orders.py"
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    for f in ("deploy/test.sh", "nfl-props-tracker/app.html", lock):
        os.makedirs(os.path.dirname(os.path.join(d, f)), exist_ok=True)
        shutil.copy(os.path.join(root, f), os.path.join(d, f))
    run = lambda: subprocess.run(["bash", os.path.join(d, "deploy/test.sh"), d, "true"], capture_output=True, text=True)
    assert run().returncode == 0 and "ALL TESTS PASSED" in run().stdout
    # a setting of the server's env file doesn't reach the tests: it failed one, and with it every later deploy (2026-12-27)
    spy = os.path.join(d, "spy")
    with open(spy, "w") as fh:
        fh.write('#!/bin/sh\nenv >> "$0.out"\n')
    os.chmod(spy, 0o755)
    subprocess.run(["bash", os.path.join(d, "deploy/test.sh"), d, spy], check=True, capture_output=True, env=dict(
        os.environ, HOME="/h", LANG="C.UTF-8", KALSHI_PAPER_OFF="1", NFL_SCAN="1", STALE_DAILY_WEBHOOK="x", ODDS_API_KEY="k", PY="x", R="x"))
    got = {ln.split("=")[0]: ln for ln in open(spy + ".out").read().splitlines()}
    assert got["HOME"] == "HOME=/h" and "PATH" in got and "TMPDIR" in got and got["LANG"] == "LANG=C.UTF-8", got
    assert not {"KALSHI_PAPER_OFF", "NFL_SCAN", "STALE_DAILY_WEBHOOK", "ODDS_API_KEY"} & set(got), got
    open(os.path.join(d, lock), "w").close()          # emptied
    assert run().returncode != 0
    os.remove(os.path.join(d, lock))                  # gone
    assert run().returncode != 0 and "ALL TESTS PASSED" not in run().stdout

# backup.sh reads the data as linesmith; root only writes the archive into its own folder
bk = read("backup.sh")
assert "runuser -u linesmith -- tar -C \"$R\" -czf - " in bk and "\ncd /" in bk
for cmd in commands(bk):   # and touches the live checkout only through it
    for seg in re.split(r"\$\(|;|&&|\|\||\bif\b", cmd):
        if re.search(r"\$\{?(R|f)\b", seg) and not re.match(r"\s*(n=\$\{f##|for f in )", seg):
            assert re.match(r"\s*(size=)?\s*runuser -u linesmith -- ", seg), ("backup.sh reads the live checkout as root:", seg)

# every unit root runs on a timer gives up in the end: one that hung would stop every later update, or backup
for n in ("linesmith-update.service", "linesmith-backup.service"):
    assert re.search(r"^TimeoutStartSec=\d+min$", unit(n), re.M), n

# update.sh: when git can't move the live checkout to the new code, nothing restarts and nothing says "deployed" (self-audit
# 2026-12-31: a leftover lock file did both, every 2 minutes). Its own lines, on a scratch checkout.
part = up[up.index('if ! as git -C "$R" reset -q --hard "$NEW"'):up.index('PIP=""\n')]
locks = next(l for l in up.splitlines() if l.startswith('as find "$R/.git"'))
assert up.index(locks) < up.index('fetch -q origin main')
assert 'if [ "$OLD" = "$NEW" ]; then\n  rm -f "$STATE/reset_fails"\n' in up      # fixed by hand: the next trouble counts from 1
assert up.index(part) < up.index("systemctl restart") and up.index("bad_commit\" 2>/dev/null)\" = ") < up.index(part)
with tempfile.TemporaryDirectory() as d:
    live, state, said = (os.path.join(d, x) for x in ("live", "state", "said"))
    os.makedirs(state)
    git = lambda *a: subprocess.run(["git", "-C", live, "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True,
                                    capture_output=True, text=True).stdout.strip()
    subprocess.run(["git", "init", "-q", live], check=True, capture_output=True)
    code = os.path.join(live, "code.py")
    os.makedirs(os.path.join(live, "z"))
    for body in ("old", "new"):
        for p in (code, os.path.join(live, "z", "last.py")):
            open(p, "w").write(body)
        git("add", "-A"); git("commit", "-qm", body)
    new = git("rev-parse", "HEAD")
    git("reset", "-q", "--hard", "HEAD~1")
    was = git("rev-parse", "HEAD")
    with open(os.path.join(d, "part.sh"), "w") as f:
        f.write(f'set -uo pipefail\nR={live}; STATE={state}; NEW={new}; OLD={was}; SHORT=${{NEW:0:7}}; MSG="a commit"\n'
                f'as() {{ "$@"; }}\nnotify() {{ echo "$1" >> {said}; }}\n{locks}\n{part}\necho RESTART\n')
    step = lambda: subprocess.run(["bash", os.path.join(d, "part.sh")], capture_output=True, text=True)
    text = lambda p: open(p).read() if os.path.exists(p) else ""
    lock, head = (os.path.join(live, ".git", x + ".lock") for x in ("index", "HEAD"))
    for i in range(1, 8):
        here = lock if i < 4 else head
        open(here, "w").close()                                    # somebody's, a moment ago
        r = step()                                                 # with HEAD.lock git moves the files, then fails
        assert r.returncode == 1 and "RESTART" not in r.stdout and text(code) == "old" and os.path.exists(here), (i, r)
        os.remove(here)
        assert text(said).count("couldn't switch to it") == (i >= 5), (i, text(said))
    assert text(os.path.join(state, "deploy.log")).count("could not move the live checkout") == 1
    for x in (lock, head):
        open(x, "w").close()
        os.utime(x, (1e9, 1e9))                                    # left behind long ago: cleared, and the code moves
    r = step()
    assert r.returncode == 0 and "RESTART" in r.stdout and text(code) == "new" and not os.path.exists(lock), r
    assert not os.path.exists(os.path.join(state, "reset_fails"))

# update.sh: a tracked file changed by hand on the live checkout is said once, and again only when the set of files or
# the commit changes (self-audit 2027-01-01). Its own lines, on a scratch checkout.
part = up[up.index("  ALL=$(as timeout 60 git"):up.index("  if [ \"$(cat \"$STATE/bad_commit\" 2>/dev/null)\" != \"$NEW\" ] && units_stale")]
assert "--no-optional-locks status --porcelain --untracked-files=no" in part and part.count("git -C") == 1   # it only looks
with tempfile.TemporaryDirectory() as d:
    live, state, said = (os.path.join(d, x) for x in ("live", "state", "said"))
    os.makedirs(state)
    git = lambda *a: subprocess.run(["git", "-C", live, "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True,
                                    capture_output=True, text=True).stdout.strip()
    subprocess.run(["git", "init", "-q", live], check=True, capture_output=True)
    for n in ("alert_markets.json", "app.html"):
        open(os.path.join(live, n), "w").write("as merged\n")
    git("add", "-A"); git("commit", "-qm", "x")
    new = git("rev-parse", "HEAD")
    with open(os.path.join(d, "part.sh"), "w") as f:
        f.write(f'set -uo pipefail\nR={live}; STATE={state}; NEW=$LIVE_IS\nas() {{ "$@"; }}\n'
                f'notify() {{ echo "$1" >> {said}; }}\n{part}')
    at = {"new": new}                                              # the commit main and the live checkout are both at
    step = lambda sh="part.sh": subprocess.run(["bash", os.path.join(d, sh)], capture_output=True, text=True, timeout=60,
                                               env=dict(os.environ, LIVE_IS=at["new"]))
    text = lambda p: open(p).read() if os.path.exists(p) else ""
    log = os.path.join(state, "deploy.log")
    assert step().returncode == 0 and not text(said) and not text(log)                  # as merged: nothing
    open(os.path.join(live, "new_data.csv"), "w").write("x")                            # a data file: not tracked, not told
    assert step().returncode == 0 and not text(said)
    open(os.path.join(live, "alert_markets.json"), "w").write("changed by hand\n")
    for _ in range(3):                                                                  # told once, however often it runs
        assert step().returncode == 0, step().stderr
    assert text(said).count("differ from GitHub's version " + new[:7] + ": alert_markets.json .") == 1, text(said)
    assert text(log).count("live checkout differs") == 1 and text(os.path.join(live, "alert_markets.json")) == "changed by hand\n"
    open(os.path.join(live, "app.html"), "w").write("too\n")                            # another file: told again
    step(); step()
    assert text(said).count("differ from") == 2 and "alert_markets.json app.html ." in text(said), text(said)
    git("checkout", "-q", "--", "."); step()                                            # put right: forgotten, so a new change is told
    assert not os.path.exists(os.path.join(state, "drift"))
    open(os.path.join(live, "app.html"), "w").write("again\n"); step()
    assert text(said).count("differ from") == 3
    # it only looks: the checkout's index is the same file with the same bytes after a look at touched files (a plain
    # "git status" writes it again)
    index = os.path.join(live, ".git", "index")
    os.utime(os.path.join(live, "alert_markets.json"), (2e9, 2e9))
    was = (os.stat(index).st_ino, open(index, "rb").read())
    step()
    assert (os.stat(index).st_ino, open(index, "rb").read()) == was and not os.path.exists(index + ".lock")
    # more than five files: the first five by name and how many more, and a change among the unnamed is told as well
    git("checkout", "-q", "--", "."); step()
    for i in range(7):
        open(os.path.join(live, f"f{i}.py"), "w").write("as merged\n")
    git("add", "-A"); git("commit", "-qm", "more")
    new2 = at["new"] = git("rev-parse", "HEAD")
    n = text(said).count("differ from")
    for i in range(6):
        open(os.path.join(live, f"f{i}.py"), "w").write("by hand\n")
    step(); step()
    assert text(said).count("differ from") == n + 1 and f"{new2[:7]}: f0.py f1.py f2.py f3.py f4.py (and 1 more) ." in text(said), text(said)
    git("checkout", "-q", "--", "f5.py")                                                # another sixth file, same words:
    open(os.path.join(live, "f6.py"), "w").write("by hand\n"); step(); step()           # told, it is another set
    assert text(said).count("differ from") == n + 2 and text(said).count("f4.py (and 1 more) .") == 2, text(said)
    open(os.path.join(live, "f5.py"), "w").write("by hand\n"); step(); step()
    assert text(said).count("differ from") == n + 3 and "f4.py (and 2 more) ." in text(said), text(said)
    # the same files still changed after a new commit went live: told again, under the new commit
    git("commit", "-qm", "another", "--allow-empty")
    new3 = at["new"] = git("rev-parse", "HEAD")
    step(); step()
    assert text(said).count("differ from") == n + 4 and f"version {new3[:7]}: f0.py" in text(said), text(said)
    # the note kept is a hash, never the names themselves: a name can't be read as an option to echo and empty the note
    assert re.fullmatch(r"[0-9a-f]{32}\n", text(os.path.join(state, "drift"))) and 'echo "$DRIFT"' not in part
    # a status that fails is not read as clean: said once as could not be checked, and the note of it kept
    git("checkout", "-q", "--", "."); step()
    assert not os.path.exists(os.path.join(state, "drift"))
    os.rename(index, index + ".away"); open(index, "w").write("not an index")
    for _ in range(3):
        assert step().returncode == 0
    assert text(said).count("could not compare its files") == 1 and text(log).count("could not be compared") == 1, text(said)
    assert os.path.exists(os.path.join(state, "drift")) and text(said).count("differ from") == n + 4
    os.remove(index); os.rename(index + ".away", index); step()
    assert not os.path.exists(os.path.join(state, "drift"))
    # a note that can't be written (a full disk): nothing is said, rather than the same message every 2 minutes
    open(os.path.join(live, "app.html"), "w").write("once more\n")
    os.mkdir(os.path.join(state, "drift"))                                              # stands in for it: no file can be made there
    n = text(said).count("differ from")
    for _ in range(3):
        assert step().returncode == 0
    assert text(said).count("differ from") == n and text(log).count("live checkout differs") == n, text(said)
    os.rmdir(os.path.join(state, "drift")); step()
    assert text(said).count("differ from") == n + 1
    # a program named in the checkout's own git settings that never ends: the look gives up at its time limit
    assert "as timeout 60 git" in part
    with open(os.path.join(d, "slow.sh"), "w") as f:
        f.write(open(os.path.join(d, "part.sh")).read().replace("as timeout 60 git", "as timeout 2 sh -c 'sleep 30' git"))
    r = step("slow.sh")
    assert r.returncode == 0 and "(git status ended with 124)" in text(said), (r, text(said))
print("deploy OK")
