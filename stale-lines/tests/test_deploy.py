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
assert 'git clone -q "$REPO" $S' in fin and "https://github.com/imthomasgg/linesmith.git" not in fin   # the repo can be private
sed = re.search(r"sed -i '([^']+)' /usr/local/sbin/linesmith-finish", inst).group(1)
with tempfile.NamedTemporaryFile("w+", suffix=".sh") as old:   # the helper as cloud-config installed it before
    old.write('[ -d $R/.git ] || { mkdir -p $R; }\n$R/deploy/setup.sh\necho; echo "STEP B."\n'); old.flush()
    subprocess.run(["sed", "-i", sed, old.name], check=True)
    assert open(old.name).read() == ('[ -d $R/.git ] || { mkdir -p $R; }\n/var/lib/linesmith/src/deploy/setup.sh\n'
                                     'echo; echo "STEP B."\n')

# linesmith-update: root's own copy of main, fetched from GitHub itself (not from the live checkout's remote), then
# update.sh from that copy
boot = read("linesmith-update")
assert "\nURL=${LINESMITH_REPO_URL:-git@github.com:imthomasgg/linesmith.git}" in boot
assert "STATE=/var/lib/linesmith\n" in boot and "SRC=$STATE/src\n" in boot
assert 'exec "$SRC/deploy/update.sh"' in boot and "/srv/linesmith" not in boot.split("set -uo pipefail")[1]
assert "\ncd /" in boot and "export GIT_TERMINAL_PROMPT=0" in boot

# the fetch signs in with the server's deploy key, so it works on a private repo (Thomas, 2026-12-23): GitHub's host key
# is pinned, root's ssh reads no config or host list the app's user could edit, and the signed-in address comes first
import base64, hashlib
pin = re.search(r'echo "github\.com ssh-ed25519 (\S+)" > "\$STATE/github_known_hosts"', boot).group(1)
assert base64.b64encode(hashlib.sha256(base64.b64decode(pin)).digest()) == b"+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU="
sshc = re.search(r'export GIT_SSH_COMMAND="([^"]+)"', boot).group(1)
for o in ("-F /dev/null", "-i $KEY", "IdentitiesOnly=yes", "BatchMode=yes", "StrictHostKeyChecking=yes",
          "UserKnownHostsFile=$STATE/github_known_hosts", "GlobalKnownHostsFile=/dev/null"):
    assert o in sshc, o
assert boot.index("export GIT_SSH_COMMAND") < boot.index("git clone")

# run its fetch part for real on two local repos: signed in when that works, else the public address, else "failed"
part = boot[boot.index("fetch_main() {"):boot.index('exec "$SRC/deploy/update.sh"')]
with tempfile.TemporaryDirectory() as t:
    git = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *a],
                                    check=True, capture_output=True, text=True).stdout.strip()
    heads = {}
    git("init", "-q", "-b", "main", t + "/signed"); git("-C", t + "/signed", "commit", "-q", "--allow-empty", "-m", "a")
    git("clone", "-q", t + "/signed", t + "/public"); git("clone", "-q", t + "/public", t + "/src")
    for n in ("signed", "public"):
        git("-C", t + "/" + n, "commit", "-q", "--allow-empty", "-m", n)
        heads[n] = git("-C", t + "/" + n, "rev-parse", "HEAD")
    for url, public, want, head in (("signed", "public", "fetch ok (signed in)", "signed"),
                                    ("gone", "public", "fetch ok (public address, the signed-in fetch failed)", "public"),
                                    ("gone", "gone", "fetch failed (both addresses)", "public"),   # keeps the last good copy
                                    ("signed", "gone", "fetch ok (signed in)", "signed")):         # a private repo
        env = dict(os.environ, SRC=t + "/src", STATE=t, URL=t + "/" + url, PUBLIC_URL=t + "/" + public)
        r = subprocess.run(["bash", "-c", "set -uo pipefail\n" + part + '\necho "$LINESMITH_SRC_FETCH"'], env=env,
                           capture_output=True, text=True)
        line = open(t + "/src_head").read()
        assert want in line and line.startswith(heads[head]), (url, public, line, r.stderr)
        assert r.stdout.strip() == ("failed" if "failed (both" in want else "ok"), r.stdout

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

# backup.sh reads the data as linesmith; root only writes the archive into its own folder
bk = read("backup.sh")
assert "runuser -u linesmith -- tar -C \"$R\" -czf - " in bk and "\ncd /" in bk
print("deploy OK")
