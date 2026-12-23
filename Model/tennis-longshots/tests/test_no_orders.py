"""The lock on Thomas's rule (2026-12-20): "under no circumstances are orders placed by you or the system itself
without my permission." Nothing in Linesmith trades, logs in to an exchange or holds an exchange key, and this test
keeps it that way: it fails, and deploy/test.sh then refuses to put the commit live, if any file in the repository
names an order, portfolio or account endpoint of Polymarket US, signs a Polymarket US request, touches the Polymarket
US key, or names a Kalshi login.

Until 2026-12-21 one module (pmus_stream.py, the tennis retirement logger's live order book) was allowed to hold the
Polymarket US key for market data only. Thomas scrapped the logger that day, so no file may touch the key now."""
import ast, os, re, subprocess
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(os.path.dirname(HERE))

KEY = ("pmus_key", "pmus_stream", "load_key(", "X-PM-" + "Access-Key", "X-PM-" + "Signature", "Ed25519",
       "api.polymarket" + ".us")
NOWHERE = ("/v1/" + "orders", "/v1/" + "order/", "ws/" + "private", "polymarket" + "_us", "portfolio/" + "orders",
           "KALSHI-ACCESS" + "-KEY", "KALSHI-ACCESS" + "-SIGNATURE",
           # self-audit 2026-12-21: Polymarket's main order API and the usual exchange client libraries and order calls,
           # in code, packages or workflows (and an exchange login, LOGIN below)
           "clob." + "polymarket", "py_clob" + "_client", "py-clob" + "-client", "kalshi" + "_python", "kalshi" + "-python",
           "create" + "_order", "post" + "_order", "place" + "_order", "cancel" + "_order", "http" + "x", "aio" + "http")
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
        "Model/tennis-longshots/nba_live_daily.py": 1}
SENDS = {"post", "put", "patch", "delete"}


def py_bodies(text):
    """Calls in Python code that send a body: Request(url, data) / urlopen(url, data) in any spelling, any .post /
    .put / .patch / .delete method, and method="POST" (or PUT, PATCH, DELETE) in any case."""
    n = 0
    for node in ast.walk(ast.parse(text.lstrip("\ufeff"))):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
        kws = {k.arg for k in node.keywords}
        meth = [k.value.value for k in node.keywords if k.arg == "method" and isinstance(k.value, ast.Constant)]
        if ((name in ("Request", "urlopen") and (len(node.args) >= 2 or "data" in kws))
                or (isinstance(f, ast.Attribute) and name.lower() in SENDS)
                or any(str(m).lower() in SENDS for m in meth)
                or (name.lower() == "request" and node.args and isinstance(node.args[0], ast.Constant)
                    and str(node.args[0].value).lower() in SENDS)):
            n += 1
    return n


SHELL_BODY = re.compile(r"\bdata\s*=|\bcurl\b[^\n]*\s(-d|--data\S*|-F|--form|-T|--upload-file|-X\s*(POST|PUT|PATCH|DELETE))\b"
                        r"|Invoke-(RestMethod|WebRequest)[^\n]*-Method\s+(Post|Put|Patch|Delete)", re.I)
TYPES = (".py", ".html", ".sh", ".js", ".service", ".timer", ".txt", ".yml", ".yaml", ".json", ".ipynb", ".toml",
         ".cfg", ".ini", ".ps1")
try:   # what is in git: what deploys (a local cache or data folder can't trip it)
    files = subprocess.run(["git", "-C", REPO, "ls-files"], capture_output=True, text=True, check=True).stdout.split("\n")
except (OSError, subprocess.CalledProcessError):
    files = [os.path.relpath(os.path.join(r, n), REPO) for r, ds, ns in os.walk(REPO) for n in ns
             if not {".git", ".venv", "venv", "__pycache__", "tracking", "node_modules"} & set(r.split(os.sep))]
bodies = {}
checked = 0
for rel in sorted(f.replace(os.sep, "/") for f in files if f):
    name = rel.rsplit("/", 1)[-1]
    if not (name.endswith(TYPES) or name == "linesmith-update") or "/tracking/" in "/" + rel:
        continue
    try:
        text = open(os.path.join(REPO, rel), encoding="utf-8", errors="replace").read()
    except OSError:
        continue
    checked += 1
    if rel not in EXEMPT:
        for bad in NOWHERE + KEY:
            assert bad not in text, f"{rel} names {bad!r}: nothing in Linesmith may trade, log in or hold an exchange key"
        assert not LOGIN.search(text), f"{rel} names a /login endpoint: nothing in Linesmith may log in to an exchange"
    if name.endswith(".py"):
        n = py_bodies(text)
    elif name.endswith((".sh", ".service", ".yml", ".yaml", ".ps1")) or name == "linesmith-update":
        n = len(SHELL_BODY.findall(text))
    else:
        n = 0
    if n:
        bodies[rel] = n
assert checked > 40, checked
assert bodies == BODY, f"requests with a body: {bodies}; only Discord and the health pings may send one"
# the body finder itself: each of these must count as sending a body
for probe in ('urllib.request.Request(u, payload)', 'urllib.request.Request(u, data=x)', 'urlopen(u, b"x")',
              's.post(u, json=x)', 'requests.Session().put(u)', 'Request(u, method="post")', 'pool.request("POST", u)',
              'x.delete(u)'):
    assert py_bodies(probe) == 1, probe
for probe in ("curl -d a=b https://x", "curl -sS -X POST https://x", "curl --data-binary @f https://x",
              "Invoke-RestMethod -Uri $u -Method Post"):
    assert SHELL_BODY.search(probe), probe
assert not LOGIN.search("/usr/bin/loginctl /run/systemd/logind") and LOGIN.search('KB + "/login"')
for gone in ("pmus_stream.py", "tennis_retire_log.py"):
    assert not os.path.exists(os.path.join(HERE, gone)), gone
dash = open(os.path.join(REPO, "nfl-props-tracker", "dashboard.py"), encoding="utf-8").read()
assert "/api/tennis_retire" not in dash and "save_key" not in dash and "clear_key" not in dash
print("no orders ok")
