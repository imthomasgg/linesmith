"""The lock on Thomas's rule (2026-12-20): "under no circumstances are orders placed by you or the system itself
without my permission." Nothing in Linesmith trades, logs in to an exchange or holds an exchange key, and this test
keeps it that way: it fails, and deploy/test.sh then refuses to put the commit live, if any file in the repository
names an order, portfolio or account endpoint of Polymarket US, signs a Polymarket US request, touches the Polymarket
US key, or names a Kalshi login.

Until 2026-12-21 one module (pmus_stream.py, the tennis retirement logger's live order book) was allowed to hold the
Polymarket US key for market data only. Thomas scrapped the logger that day, so no file may touch the key now."""
import os
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(os.path.dirname(HERE))

KEY = ("pmus_key", "pmus_stream", "load_key(", "X-PM-" + "Access-Key", "X-PM-" + "Signature", "Ed25519",
       "api.polymarket" + ".us")
NOWHERE = ("/v1/" + "orders", "/v1/" + "order/", "ws/" + "private", "polymarket" + "_us", "portfolio/" + "orders",
           "KALSHI-ACCESS" + "-KEY", "KALSHI-ACCESS" + "-SIGNATURE")
checked = 0
for root, dirs, files in os.walk(REPO):
    dirs[:] = [d for d in dirs if d not in (".git", ".venv", "venv", "__pycache__", "tracking", "node_modules")]
    for name in files:
        if not name.endswith((".py", ".html", ".sh", ".js", ".service")):
            continue
        path = os.path.join(root, name)
        rel = os.path.relpath(path, REPO).replace(os.sep, "/")
        if "/tests/" in "/" + rel:        # tests name these strings to forbid them; they run nothing against an exchange
            continue
        try:
            text = open(path, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        checked += 1
        for bad in NOWHERE + KEY:
            assert bad not in text, f"{rel} names {bad!r}: nothing in Linesmith may trade, log in or hold an exchange key"
assert checked > 40, checked
for gone in ("pmus_stream.py", "tennis_retire_log.py"):
    assert not os.path.exists(os.path.join(HERE, gone)), gone
dash = open(os.path.join(REPO, "nfl-props-tracker", "dashboard.py"), encoding="utf-8").read()
assert "/api/tennis_retire" not in dash and "save_key" not in dash and "clear_key" not in dash
print("no orders ok")
