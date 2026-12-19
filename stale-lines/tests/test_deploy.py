"""Offline checks of the server's deploy files (self-audit 2026-12-19): root never runs a file the app's user can edit.
The linesmith user owns /srv/linesmith and runs the dashboard, the scanner and Remote Control there, so every file root
runs (the update and backup timers, setup.sh from update.sh) must come from root-owned copies: /usr/local/sbin, or
root's own copy of GitHub main in /var/lib/linesmith/src. A full run of the scripts needs root and systemd, so it was
done on a scratch copy of the server when this changed; here: syntax, and that nothing points root back at /srv."""
import configparser, glob, os, re, subprocess
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
D = os.path.join(ROOT, "deploy")
read = lambda *p: open(os.path.join(D, *p), encoding="utf-8").read()

for f in ("update.sh", "setup.sh", "backup.sh", "test.sh", "linesmith-update"):
    r = subprocess.run(["bash", "-n", os.path.join(D, f)], capture_output=True, text=True)
    assert r.returncode == 0, (f, r.stderr)
    assert os.access(os.path.join(D, f), os.X_OK), f + " must be executable"

# units that run as root (no User=) start only root-owned files, never one in the live checkout
for u in glob.glob(os.path.join(D, "systemd", "*.service")):
    c = configparser.ConfigParser(strict=False, interpolation=None)
    c.read(u)
    sv = c["Service"]
    if "User" not in sv:
        for k in ("ExecStart", "ExecStartPre", "ExecStartPost", "ExecStop"):
            assert "/srv/linesmith" not in sv.get(k, ""), (os.path.basename(u), k, sv.get(k))
unit = lambda n: open(os.path.join(D, "systemd", n), encoding="utf-8").read()
assert "ExecStart=/usr/local/sbin/linesmith-update\n" in unit("linesmith-update.service")
assert "ExecStart=/usr/local/sbin/linesmith-backup\n" in unit("linesmith-backup.service")

# setup.sh installs those two as root-owned copies, from the copy it runs from
setup = read("setup.sh")
inst = setup.split("install_units() {")[1].split("\n}")[0]
assert 'install -o root -g root -m 755 "$HERE/deploy/linesmith-update" /usr/local/sbin/linesmith-update' in inst
assert 'install -o root -g root -m 755 "$HERE/deploy/backup.sh" /usr/local/sbin/linesmith-backup' in inst
assert '"$R"' not in inst and "$R/" not in inst, inst

# linesmith-update: root's own copy of main, fetched from GitHub itself (not from the live checkout's remote), then
# update.sh from that copy
boot = read("linesmith-update")
assert "URL=${LINESMITH_REPO_URL:-https://github.com/imthomasgg/linesmith.git}" in boot
assert "STATE=/var/lib/linesmith\n" in boot and "SRC=$STATE/src\n" in boot
assert 'exec "$SRC/deploy/update.sh"' in boot and "/srv/linesmith" not in boot.split("set -uo pipefail")[1]

# update.sh: refuses to run from the live checkout, deploys root's commit, and runs setup.sh from root's copy
up = read("update.sh")
assert 'SRC=$(cd "$(dirname "$0")/.." && pwd)' in up
assert 'if [ "$SRC" = "$R" ] || [ "$(stat -c %u "$SRC")" != 0 ] || [ "$(stat -c %u "$0")" != 0 ]; then' in up
assert 'NEW=$(git -C "$SRC" rev-parse HEAD)' in up and "origin/main)" not in up
assert '"$SRC/deploy/setup.sh" --units-only' in up and '"$R/deploy/' not in up
# every other command root runs against the live checkout goes through `as` (runuser -u linesmith)
for line in up.replace("\\\n", " ").splitlines():   # one command per line: join `\` continuations
    code = line.split("#", 1)[0]
    for m in re.finditer(r'"\$(R|PY|T)/', code):
        pre = code[:m.start()]
        ok = (re.search(r"\bas\b", pre) or "PY=" in pre or "TPY=" in pre or "stat -c" in pre or "worktree" in pre
              or "rm -rf" in pre or ">>" in pre or "TPY=$T" in code or "-C \"$R\"" in pre)
        assert ok, line
print("deploy OK")
