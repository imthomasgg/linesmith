"""The lock on Thomas's rule (2026-12-20): "under no circumstances are orders placed by you or the system itself
without my permission." Nothing in Linesmith trades, logs in to an exchange or holds an exchange key, and this test
keeps it that way: it fails, and deploy/test.sh then refuses to put the commit live, if any file in the repository
names an order, portfolio or account endpoint of Polymarket US, signs a Polymarket US request, touches the Polymarket
US key, or names a Kalshi login.

Until 2026-12-21 one module (pmus_stream.py, the tennis retirement logger's live order book) was allowed to hold the
Polymarket US key for market data only. Thomas scrapped the logger that day, so no file may touch the key now."""
import ast, hashlib, os, re, subprocess
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(os.path.dirname(HERE))

KEY = ("pmus_key", "pmus_stream", "load_key(", "X-PM-" + "Access-Key", "X-PM-" + "Signature", "Ed25519",
       "api.polymarket" + ".us")
NOWHERE = ("/v1/" + "orders", "/v1/" + "order/", "ws/" + "private", "polymarket" + "_us", "portfolio/",
           "KALSHI-ACCESS" + "-KEY", "KALSHI-ACCESS" + "-SIGNATURE", "KALSHI-ACCESS" + "-TIMESTAMP",
           # self-audit 2026-12-21: Polymarket's main order API and the usual exchange client libraries and order calls,
           # in code, packages or workflows (and an exchange login, LOGIN below)
           "clob." + "polymarket", "py_clob" + "_client", "py-clob" + "-client", "kalshi" + "_python", "kalshi" + "-python",
           "create" + "_order", "post" + "_order", "place" + "_order", "cancel" + "_order", "http" + "x", "aio" + "http")
# header names and addresses work in any case, so they are looked for in any case (self-audit 2026-12-25); "Ed25519" as it
# is written, because the server's setup file names an ssh key of that kind
ANY_CASE = [w.lower() for w in NOWHERE + KEY if w != "Ed25519"]
LOGIN = re.compile(r"/log" + r"in(?![a-z])", re.I)
# Tests name the strings above to forbid them, so these two are left out of the text search (nothing else is):
# this lock, and the dashboard test that checks the old key box is gone.
EXEMPT = {"Model/tennis-longshots/tests/test_no_orders.py", "nfl-props-tracker/tests/test_dashboard.py"}

# The only places anything sends a request with a body: Discord messages and the health check pings. A new one
# (a webhook, an exchange call, a form login) has to be added here on purpose, with a look at what it sends.
BODY = {"stale-lines/stale_lines.py": 1, "stale-lines/weekly_report.py": 1, "deploy/health.py": 1,   # the senders
        "deploy/update.sh": 1, "deploy/linesmith-update": 1,
        # calls to stale_lines.post, the Discord sender (S.post): the new-series digest, scratch alerts and the daily
        # recap, and the Discord test's fake posts
        "stale-lines/kalshi_new_series.py": 1, "stale-lines/late_scratch.py": 2, "stale-lines/tests/test_discord.py": 4,
        # the live NBA plays' alerts, in their own Discord channel (Thomas, 2026-12-22): one call to S.post
        "Model/tennis-longshots/nba_live_alerts.py": 1,
        # and their daily results in the same channel (Thomas, 2026-12-23): one call to S.post
        "Model/tennis-longshots/nba_live_daily.py": 1,
        # the daily results graphics' test: fake posts to a stand-in Discord (2026-12-27); the graphics go out through the
        # two daily results messages above, no new sender
        "stale-lines/tests/test_results_card.py": 5}
SENDS = {"post", "put", "patch", "delete"}
CURL = re.compile(r"(^|[\s/;|&(\"'])(curl|wget)(\.exe)?(\s+[-$\"']|\s+http|\s*$)", re.I)  # run from Python: none may


def py_bodies(text):
    """Calls in Python code that send a body: Request(url, data) / urlopen(url, data) in any spelling, any .post /
    .put / .patch / .delete method, method="POST" (or PUT, PATCH, DELETE) in any case, a method that is only known when it
    runs (conn.request(method, ...), self-audit 2026-12-27), a body set afterwards (request.data = ...), and curl or wget
    run as a command."""
    n = 0
    for node in ast.walk(ast.parse(text.lstrip("\ufeff"))):
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            to = node.targets if isinstance(node, ast.Assign) else [node.target]
            n += any(isinstance(t, ast.Attribute) and t.attr == "data" for t in to)
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            n += bool(CURL.search(node.value))
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
        kws = {k.arg for k in node.keywords}
        meth = [k.value for k in node.keywords if k.arg == "method"]
        if isinstance(f, ast.Attribute) and name.lower() in ("request", "putrequest") and name != "Request":
            meth += node.args[:1]
        if ((name in ("Request", "urlopen") and (len(node.args) >= 2 or "data" in kws))
                or (isinstance(f, ast.Attribute) and name.lower() in SENDS)
                or any(not isinstance(m, ast.Constant) or str(m.value).lower() in SENDS for m in meth)
                or (name.lower() in ("request", "putrequest") and node.args and isinstance(node.args[0], ast.Constant)
                    and str(node.args[0].value).lower() in SENDS)):
            n += 1
    return n


SHELL_OLD = re.compile(r"\bdata\s*=|\bcurl\b[^\n]*\s(-d|--data\S*|-F|--form|-T|--upload-file|-X\s*(POST|PUT|PATCH|DELETE))\b"
                       r"|Invoke-(RestMethod|WebRequest)[^\n]*-Method\s+(Post|Put|Patch|Delete)", re.I)
# the same with the other spellings: -sSd, -sXPOST, --request POST, --json, wget (self-audit 2026-12-27)
SHELL_BODY = re.compile(r"\bdata\s*=|\bcurl\b[^\n]*?\s(?:(?:-d|--data\S*|-F|--form|-T|--upload-file|--json)\b"
                        r"|(?-i:-[A-Za-z]*[dFT])|(?:-[a-z]*X|--request)[\s=]*[\"']?(?:POST|PUT|PATCH|DELETE)\b)"
                        r"|\bwget\b[^\n]*?\s--(?:post|body|method)"
                        r"|Invoke-(?:RestMethod|WebRequest)[^\n]*?-Method\s+(?:Post|Put|Patch|Delete)", re.I)


def shell_bodies(text):
    """Requests with a body in a script; one command can go on over several lines. Never fewer than the first pattern saw."""
    return max(len(SHELL_OLD.findall(text)), len(SHELL_BODY.findall(text.replace("\\\n", " "))))


PAGE_BODY = re.compile(r"\bmethod\s*[:=]\s*['\"`]?\s*(post|put|patch|delete)\b|\bsendBeacon\s*\("
                       r"|\.open\s*\(\s*['\"`]\s*(post|put|patch|delete)\b", re.I)
PAGES, DATA = (".html", ".js", ".ipynb"), (".txt", ".json", ".toml", ".cfg", ".ini", ".timer")
# Everything in git is read, whatever its ending (a script needs none), but for write-ups and data, which don't run
SKIP = (".md", ".csv")
# A binary file can't be searched, and loading a saved model (pickle) can run code, so each one has to be exactly the file
# named here (self-audit 2026-12-26). A refitted model comes with its new SHA-256 in the same change.
PINNED = {"nba-props/frozen/model_for_2027.pkl": "39ee5ad9c3b4baa401d6c4e0c1fbb198f469c329bf390c0a373a3342678e1f18",
          # the daily results graphics' letters and logo (2026-12-27): fonts and a picture, only drawn with, by Pillow
          "stale-lines/card_assets/archivo-condensed-800.ttf": "3b34a3514e69db1b4708b9e318a1e307468d0ed88b4c140048b7249336539a69",
          "stale-lines/card_assets/archivo-wide-800.ttf": "868e5fca367b866280d7a1cf66bf5d42c2cb3266f9da23faf2aecabc17e4f7c5",
          "stale-lines/card_assets/inter-tight-500.ttf": "6b01b683bf46205b7d8bca364fa178e60929c492a1631e1c8da5be360164bf90",
          "stale-lines/card_assets/inter-tight-600.ttf": "a4ebf4b60b8c803065e1657c5ac0536f1e60977f3565c39a69bb6d06e4768da6",
          "stale-lines/card_assets/jetbrains-mono-500.ttf": "70889474cf98e401014637aecb3ade3193ff71c910a294e035d5b3b4e3c9d370",
          "stale-lines/card_assets/jetbrains-mono-700.ttf": "c2bbc5251688720b409e6a11de65dc5d0075c21a6c9b573f5f0925ed1fcd047b",
          "stale-lines/card_assets/lockup.png": "6a456f80ef0d397c55e392ae12353fa198686a72f0537568e473493cd31049bd"}
try:   # what is in git: what deploys (a local cache or data folder can't trip it)
    files = os.fsdecode(subprocess.run(["git", "-C", REPO, "ls-files", "-z"], capture_output=True, check=True).stdout).split("\0")
except (OSError, subprocess.CalledProcessError):
    files = [os.path.relpath(os.path.join(r, n), REPO) for r, ds, ns in os.walk(REPO) for n in ns
             if not {".git", ".venv", "venv", "__pycache__", "tracking", "node_modules"} & set(r.split(os.sep))]
bodies = {}
checked = 0
for rel in sorted(f.replace(os.sep, "/") for f in files if f):
    name = rel.rsplit("/", 1)[-1]
    assert "/tracking/" not in "/" + rel, f"{rel}: the tracking folders hold the server's own data, nothing in git goes there"
    with open(os.path.join(REPO, rel), "rb") as f:   # one that can't be read fails the check: it can't be vouched for
        raw = f.read()
    if b"\0" in raw or name.endswith((".pkl", ".pickle", ".joblib")) or rel in PINNED:
        assert hashlib.sha256(raw).hexdigest() == PINNED.get(rel), f"{rel}: a binary file this lock doesn't know"
        continue
    if name.endswith(SKIP):
        continue
    text = raw.decode("utf-8", errors="replace")
    checked += 1
    if rel not in EXEMPT:
        low = text.lower()
        for bad in ANY_CASE + ["Ed25519"]:
            assert bad not in (text if bad == "Ed25519" else low), \
                f"{rel} names {bad!r}: nothing in Linesmith may trade, log in or hold an exchange key"
        assert not LOGIN.search(text), f"{rel} names a /login endpoint: nothing in Linesmith may log in to an exchange"
    if name.endswith(".py"):
        n = py_bodies(text)
    elif name.endswith(PAGES):
        n = len(PAGE_BODY.findall(text))
    elif name.endswith(DATA):
        n = 0
    else:                      # shell scripts, services, workflows, and any file without a known ending
        n = shell_bodies(text)
    if n:
        bodies[rel] = n
assert checked > 40, checked
assert bodies == BODY, f"requests with a body: {bodies}; only Discord and the health pings may send one"
# the body finder itself: each of these must count as sending a body
CU = "cur" + "l"  # in pieces, so this file doesn't count as running it
for probe in ('urllib.request.Request(u, payload)', 'urllib.request.Request(u, data=x)', 'urlopen(u, b"x")',
              's.post(u, json=x)', 'requests.Session().put(u)', 'Request(u, method="post")', 'pool.request("POST", u)',
              'x.delete(u)', 'r.data = body', 'c.putrequest("POST", u)', 'c.request(m, u, b, h)', 'c.putrequest(m, u)',
              's.request(method=m, url=u)', f'run(["{CU}", "-X", "POST", u])',
              f'run(["/usr/bin/{CU}", u])', f'os.system("{CU} -d a=b https://x")', f'os.system("cd /x && {CU} $URL")', f'run(f"{CU} {{u}} -d x", shell=True)'):
    assert py_bodies(probe) == 1, probe
assert py_bodies('c.request("GET", u); s.request(method="HEAD", url=u); urllib.request.Request(u)') == 0
assert py_bodies("x = r.data") == py_bodies(f'"""health.py and {CU} do not ask"""') == 0
for probe in ("fetch(u,{method:'POST',body:b})", 'fetch(u, {method: "delete"})', "navigator.sendBeacon(u, b)",
              "x.open('POST', u)", '<form action="https://x" method="post">', "<form method=POST>"):
    assert PAGE_BODY.search(probe), probe
for probe in (f"{CU} -d a=b https://x", f"{CU} -sS -X POST https://x", f"{CU} --data-binary @f https://x",
              "Invoke-RestMethod -Uri $u -Method Post", f"{CU} -sSd a=b https://x", f"{CU} -sXPOST https://x",
              f"{CU} --request POST https://x", f"{CU} --json '{{}}' https://x", f"{CU} -Fa=b https://x",
              "wg" + "et --post-file=f https://x"):
    assert shell_bodies(probe) == 1, probe
assert shell_bodies(f"{CU} -fsSL -o out --max-time 5 https://x; {CU} -X GET https://x") == 0
assert shell_bodies(f"{CU} -s \\\n  -d a=b https://x") == 1            # on two lines
assert shell_bodies(f"{CU} -d a=b https://x \\\n ; {CU} -sSd x=y https://y") == 2
assert not LOGIN.search("/usr/bin/loginctl /run/systemd/logind") and LOGIN.search('KB + "/login"')
for gone in ("pmus_stream.py", "tennis_retire_log.py"):
    assert not os.path.exists(os.path.join(HERE, gone)), gone
dash = open(os.path.join(REPO, "nfl-props-tracker", "dashboard.py"), encoding="utf-8").read()
assert "/api/tennis_retire" not in dash and "save_key" not in dash and "clear_key" not in dash
print("no orders ok")
