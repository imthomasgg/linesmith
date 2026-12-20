"""Offline test for the Polymarket US market-data stream (pmus_stream.py) and the lock on Thomas's key.

Thomas, 2026-12-20: "under no circumstances are orders placed by you or the system itself without my permission.
Treat it as if it IS a read only key." A Polymarket US key cannot be made read-only, so this test is the lock:
it fails, and deploy/test.sh then refuses to put the commit live, if
- pmus_stream.py gains any way to make an HTTP request, to sign anything but the market-data sign-in, or to open
  the account stream;
- any other file in the repository touches the key, signs a Polymarket US request, or names an order, portfolio or
  account endpoint of Polymarket US or a Kalshi login."""
import base64, hashlib, json, os, socket, stat, struct, sys, tempfile, threading, time
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import pmus_stream as S
import tennis_retire_log as L

tmp = tempfile.mkdtemp()
S.KEY_FILE = os.path.join(tmp, "cfg", "pmus_key.json")
os.environ.pop("PMUS_STREAM_OFF", None)

# ---------------------------------------------------------------- the lock, part 1: this module
src = open(S.__file__.replace(".pyc", ".py"), encoding="utf-8").read()
code = src.split('"""', 2)[2]                       # everything after the docstring
for bad in ("urllib", "urlopen", "requests", "http.client", "httplib", "aiohttp", "httpx", "subprocess", "os.system",
            "POST", "DELETE", "PATCH", "/order", "portfolio", "account", "balance", "position", "ws/private", "/v1/ws/p",
            "withdraw", "transfer", "polymarket_us", "eval(", "exec(", "__import__"):
    assert bad not in code, f"pmus_stream.py must not contain {bad!r}"
assert (S.HOST, S.SIGN_PATH) == ("api.polymarket.us", "/v1/ws/markets")
assert code.count(".sign(") == 1 and '.sign((stamp + "GET" + SIGN_PATH).encode())' in code   # the one thing it signs
assert code.count("create_connection") == 1 and "create_connection((HOST, 443)" in code      # the one place it connects
assert code.count("/v1/") == 1                                                                # no other API path
assert code.count('"subscribe"') == 2 and code.count('"unsubscribe"') == 1                    # the only messages sent
assert "SUBSCRIPTION_TYPE_MARKET_DATA" in code and "ORDER" not in code.upper().replace("ORDER BOOK", "")

# ---------------------------------------------------------------- the lock, part 2: the rest of the repository
# No other file may read the key, sign for Polymarket US, or name an order / account endpoint or an exchange login.
KEY_ONLY = ("pmus_key", "load_key(", "X-PM-" + "Access-Key", "X-PM-" + "Signature", "Ed25519", "api.polymarket" + ".us")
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
        for bad in NOWHERE:
            assert bad not in text, f"{rel} names {bad!r}: nothing in Linesmith may place orders or log in to trade"
        if rel != "Model/tennis-longshots/pmus_stream.py":
            for bad in KEY_ONLY:
                assert bad not in text, f"{rel} names {bad!r}: only pmus_stream.py may touch the Polymarket US key"
assert checked > 40, checked
# the dashboard hands the key to save_key / clear_key and gets back only key_status(): it never reads it
dash = open(os.path.join(REPO, "nfl-props-tracker", "dashboard.py"), encoding="utf-8").read()
assert "pmus_stream.save_key(" in dash and "pmus_stream.clear_key()" in dash and "KEY_FILE" not in dash
lsrc = open(L.__file__.replace(".pyc", ".py"), encoding="utf-8").read()
used = set(x.split("(")[0] for x in lsrc.split("pmus_stream.")[1:] if x[:1].islower() and "(" in x[:12])
assert used == {"want", "live", "start", "status"}, used    # the logger never asks the stream module for the key

# ---------------------------------------------------------------- the key: saved owner-only, never handed back
SEED = bytes(range(32))
SECRET = base64.b64encode(SEED + b"\x07" * 32).decode()          # 64 bytes, as Polymarket US issues them
KEY_ID = "0f8fad5b-d9cb-469f-a165-70867728950e"
assert S.key_status() == {"set": False, "saved_at": None, "id_tail": ""} and S.load_key() is None
for kid, sec in (("", SECRET), ("ab", SECRET), ("has space in it", SECRET), (KEY_ID, ""), (KEY_ID, "not base64 !!"),
                 (KEY_ID, base64.b64encode(b"short").decode()), (None, None)):
    try:
        S.save_key(kid, sec)
        raise AssertionError((kid, sec))
    except ValueError as e:
        assert SECRET not in str(e) and "short" not in str(e) and "not base64" not in str(e)   # no key text in errors
assert not os.path.exists(S.KEY_FILE)
ks = S.save_key("  " + KEY_ID + "\n", " " + SECRET[:40] + "\n" + SECRET[40:] + " ")           # pasted with stray spaces
assert ks["set"] and ks["id_tail"] == "950e" and set(ks) == {"set", "saved_at", "id_tail"}, ks
assert stat.S_IMODE(os.stat(S.KEY_FILE).st_mode) == 0o600
assert stat.S_IMODE(os.stat(os.path.dirname(S.KEY_FILE)).st_mode) == 0o700
st = S.status()
assert SECRET not in json.dumps(st) and KEY_ID not in json.dumps(st) and st["key"]["set"]
key = S.load_key()
assert key["key_id"] == KEY_ID and key["seed"] == SEED
S.save_key(KEY_ID, base64.b64encode(SEED).decode())               # a 32-byte secret is fine too
assert S.load_key()["seed"] == SEED

# ---------------------------------------------------------------- signing: the sign-in string and nothing else
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
h = S.sign_in_headers(key, 1797747366.631)
assert set(h) == {"X-PM-Access-Key", "X-PM-Timestamp", "X-PM-Signature"}
assert h["X-PM-Access-Key"] == KEY_ID and h["X-PM-Timestamp"] == "1797747366631"
Ed25519PrivateKey.from_private_bytes(SEED).public_key().verify(base64.b64decode(h["X-PM-Signature"]),
                                                              b"1797747366631GET/v1/ws/markets")   # raises if wrong

# ---------------------------------------------------------------- messages
assert json.loads(S.subscribe_msg("r1", ["a", "b"])) == {"subscribe": {"requestId": "r1", "marketSlugs": ["a", "b"],
                                                                         "subscriptionType": "SUBSCRIPTION_TYPE_MARKET_DATA"}}
assert json.loads(S.subscribe_msg("r1", ["a"], "snake")) == {"subscribe": {"request_id": "r1", "subscription_type": 1,
                                                                            "market_slugs": ["a"]}}
assert json.loads(S.unsubscribe_msg("r1")) == {"unsubscribe": {"requestId": "r1"}}
assert json.loads(S.unsubscribe_msg("r1", "snake")) == {"unsubscribe": {"request_id": "r1"}}
assert S._camel({"market_data": {"market_slug": "x", "bids": [{"px": {"value": "0.5"}, "qty": "1"}]}}) == \
    {"marketData": {"marketSlug": "x", "bids": [{"px": {"value": "0.5"}, "qty": "1"}]}}


# ---------------------------------------------------------------- a fake Polymarket US stream on a socket pair
def frame(payload, op=1, fin=True):
    b = payload if isinstance(payload, bytes) else payload.encode()
    n = len(b)
    return bytes([(0x80 if fin else 0) | op]) + (bytes([n]) if n < 126 else bytes([126]) + struct.pack(">H", n)
                                                 if n < 65536 else bytes([127]) + struct.pack(">Q", n)) + b


def take(sock, n):
    out = b""
    while len(out) < n:
        chunk = sock.recv(n - len(out))
        assert chunk, "client hung up"
        out += chunk
    return out


def client_frame(sock):
    b0, b1 = take(sock, 2)
    assert b1 & 0x80, "client frames must be masked"
    n = b1 & 0x7F
    n = struct.unpack(">H", take(sock, 2))[0] if n == 126 else struct.unpack(">Q", take(sock, 8))[0] if n == 127 else n
    mask = take(sock, 4)
    return b0 & 0x0F, bytes(b ^ mask[i % 4] for i, b in enumerate(take(sock, n)))


def book(slug, bid, bid_q, ask, ask_q, shares="100", spell=lambda k: k):
    return {spell("marketSlug"): slug, "bids": [{"px": {"value": bid, "currency": "USD"}, "qty": bid_q}],
            "offers": [{"px": {"value": ask, "currency": "USD"}, "qty": ask_q}], "state": "MARKET_STATE_OPEN",
            "stats": {spell("sharesTraded"): shares, spell("notionalTraded"): {"value": "50"}},
            spell("transactTime"): "2026-12-20T06:00:00Z"}


def serve(sock, seen, script):
    try:
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += sock.recv(4096)
        lines = buf.decode().split("\r\n")
        seen["request"] = lines[0]
        hd = {k.lower(): v.strip() for k, v in (x.split(":", 1) for x in lines[1:] if ":" in x)}
        seen["headers"] = hd
        if script == "refuse":
            sock.sendall(b"HTTP/1.1 401 Unauthorized\r\nContent-Type: text/plain\r\nContent-Length: 52\r\n\r\n"
                         b"unauthorized: valid API key authentication required\n")
            return
        acc = base64.b64encode(hashlib.sha1((hd["sec-websocket-key"] + S.GUID).encode()).digest()).decode()
        sock.sendall(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                     f"Sec-WebSocket-Accept: {acc}\r\n\r\n".encode())
        op, sub = client_frame(sock)
        seen["sub"] = json.loads(sub)
        if script == "camel-not-understood":
            sock.sendall(frame(json.dumps({"requestId": "x", "error": "unknown field requestId"})))
            return
        rid = seen["sub"]["subscribe"].get("requestId") or seen["sub"]["subscribe"]["request_id"]
        snake = "request_id" in seen["sub"]["subscribe"]
        spell = (lambda k: "".join("_" + c.lower() if c.isupper() else c for c in k)) if snake else (lambda k: k)
        wrap = lambda md: json.dumps({spell("requestId"): rid, spell("marketData"): md})
        one = wrap(book("aec-atp-ann-bea", "0.70", "800", "0.72", "50", spell=spell))
        sock.sendall(frame(one[:40], 1, fin=False) + frame(one[40:], 0))             # a message split in two frames
        sock.sendall(frame(b"hi", 9))                                               # a ping: the client must pong
        seen["pong"] = client_frame(sock)
        sock.sendall(frame(json.dumps({"heartbeat": {}})))
        big = book("aec-atp-ann-bea", "0.04", "10", "0.05", "9", shares="900", spell=spell)
        big["offers"] += [{"px": {"value": f"0.{i:02d}"}, "qty": "1"} for i in range(6, 99)]   # > 125 bytes and > 64 KB
        big["pad"] = "x" * 70000
        sock.sendall(frame(wrap(big)))
        sock.sendall(frame(wrap(book("some-other-market", "0.50", "1", "0.51", "1", spell=spell))))
        sock.sendall(frame(struct.pack(">H", 1000) + b"bye", 8))
    except Exception as e:  # pragma: no cover
        seen["server_error"] = repr(e)
    finally:
        time.sleep(0.05)
        sock.close()


def run(script, expect):
    a, b = socket.socketpair()
    seen = {}
    th = threading.Thread(target=serve, args=(b, seen, script), daemon=True)
    th.start()
    try:
        S.session(S.load_key(), connect=lambda: a, until=time.time() + 10)
        raise AssertionError("the session should end when the server hangs up")
    except S.Closed as e:
        assert expect in str(e), str(e)
    th.join(5)
    assert "server_error" not in seen, seen
    return seen


got = []
S._state["cb"] = lambda slug, t, md: got.append((slug, t, md))
S.want(["aec-atp-ann-bea"])
assert S.live("aec-atp-ann-bea") is False

# 1. no valid key: the sign-in is refused, and the reason shown has nothing of the key in it
seen = run("refuse", "sign-in refused (HTTP 401): unauthorized: valid API key authentication required")
assert seen["request"] == "GET /v1/ws/markets HTTP/1.1" and seen["headers"]["host"] == "api.polymarket.us"
assert seen["headers"]["x-pm-access-key"] == KEY_ID and seen["headers"]["upgrade"] == "websocket"
stamp = seen["headers"]["x-pm-timestamp"]
assert abs(int(stamp) / 1000 - time.time()) < 5
Ed25519PrivateKey.from_private_bytes(SEED).public_key().verify(base64.b64decode(seen["headers"]["x-pm-signature"]),
                                                              (stamp + "GET/v1/ws/markets").encode())
assert not S.STATUS["connected"] and got == []

# 2. the subscribe message in the first spelling is not understood: the next connection says it the other way
assert S.STATUS["style"] == "camel"
seen = run("camel-not-understood", "Polymarket US said: unknown field requestId")
assert set(seen["sub"]["subscribe"]) == {"requestId", "subscriptionType", "marketSlugs"}
assert S.STATUS["style"] == "snake" and not S.STATUS["connected"] and S.SUBS == {}
seen = run("ok", "the server closed the connection (bye)")
assert seen["sub"] == {"subscribe": {"request_id": seen["sub"]["subscribe"]["request_id"], "subscription_type": 1,
                                     "market_slugs": ["aec-atp-ann-bea"]}}
assert [g[0] for g in got] == ["aec-atp-ann-bea", "aec-atp-ann-bea", "some-other-market"], [g[0] for g in got]
assert got[0][2]["bids"][0] == {"px": {"value": "0.70", "currency": "USD"}, "qty": "800"} and got[0][2]["stats"]["sharesTraded"] == "100"
assert len(got[1][2]["offers"]) == 94 and got[1][2]["transactTime"] == "2026-12-20T06:00:00Z"
assert seen["pong"] == (10, b"hi")
assert S.STATUS["books"] == 3 and S.STATUS["msgs"] == 5 and S.STATUS["connects"] == 2 and not S.STATUS["connected"]

# 3. the usual spelling works first time; while connected the market counts as live
S.STATUS.update(style="camel", books=0, msgs=0)
got.clear()
state = {}
S._state["cb"] = lambda slug, t, md: (got.append(slug), state.update(live=S.live("aec-atp-ann-bea"), n=S.STATUS["markets"]))
seen = run("ok", "the server closed the connection (bye)")
assert seen["sub"]["subscribe"]["subscriptionType"] == "SUBSCRIPTION_TYPE_MARKET_DATA" and S.STATUS["style"] == "camel"
assert seen["sub"]["subscribe"]["marketSlugs"] == ["aec-atp-ann-bea"] and len(got) == 3
assert state == {"live": True, "n": 1} and S.live("aec-atp-ann-bea") is False       # live only while connected

# 4. removing the key
S.want([])
assert S.clear_key() == {"set": False, "saved_at": None, "id_tail": ""} and not os.path.exists(S.KEY_FILE) and S.load_key() is None
assert S.clear_key()["set"] is False                                               # removing twice is fine

# ---------------------------------------------------------------- the logger: live books in a retirement's write-up
T = 1_800_000_000.0
lad = lambda *xs: L.ladder({int(round(p * 100)): q for p, q in zip(xs[::2], xs[1::2])})
from collections import deque
m = {"key": "KXATPMATCH-X", "names": ["Ann Alpha", "Bea Beta"], "tk": ["X-A", "X-B"], "comp": ["ca", "cb"], "tour": "ATP",
     "tournament": "Test Open", "round": "R1", "vol": 1000, "result": ["", ""], "first_live": T - 900, "end": T + 2,
     "feed": {"status": "ended", "ms": "retired", "stop": "", "winner": "cb", "score": "6-4 1-0"}, "sig": {"feed": T + 2},
     "feed_log": [], "k": deque(), "p": deque(), "pb": deque(), "pb_at": 0.0,
     "pm": {"slug": "aec-atp-ann-bea", "league": "atp", "long": 0, "fee": 0.0695}}
for t in range(-300, 131):       # Kalshi: Bea cost 30c, the run starts at T, no old price is left from T+4
    b = lad(0.30, 1000, 0.35, 500) if t < 0 else lad(0.50, 200) if t < 4 else lad(0.97, 100) if t < 10 else lad(0.99, 50)
    m["k"].append((T + t, lad(0.71, 100) if t < 0 else lad(0.99, 5), b))
L.M.clear(); L.SLUGS.clear()
L.M[m["key"]] = m
L.SLUGS["aec-atp-ann-bea"] = m["key"]
pmb = lambda bid, q: {"bids": [{"px": {"value": bid}, "qty": q}], "offers": [{"px": {"value": "0.99"}, "qty": "5"}],
                      "stats": {"sharesTraded": "10", "notionalTraded": {"value": "4"}}}
L.on_stream("unknown-market", T - 200, pmb("0.70", "1"))                 # not one of ours: ignored
L.on_stream("aec-atp-ann-bea", T - 100.6, pmb("0.70", "700"))             # Ann is long: a 70c bid offers Bea at 30c
L.on_stream("aec-atp-ann-bea", T - 100.2, pmb("0.70", "800"))             # same second: the later book replaces it
L.on_stream("aec-atp-ann-bea", T + 1.5, pmb("0.70", "600"))
L.on_stream("aec-atp-ann-bea", T + 2.5, pmb("0.70", "300"))
L.on_stream("aec-atp-ann-bea", T + 3.5, pmb("0.04", "50"))                # repriced: Bea is 96c there now
L.on_stream("aec-atp-ann-bea", T + 20, pmb("0.01", "50"))
assert len(m["pb"]) == 5 and all(len(x) == 7 for x in m["pb"]) and len(m["p"]) == 6
assert m["p"][0] == (T - 100.6, 0.70, 0.99) and list(m["pb"][0][3]) == [0.30, 800.0]
r, win = L.analyse(dict(m, k=list(m["k"]), p=list(m["p"]), pb=[list(x) for x in m["pb"]]), trades=lambda *a: [])
g = lambda q: round(q * (0.70 - 0.0695 * 0.30 * 0.70), 2)
assert (r["how"], r["surprise"], r["winner"], r["first"]) == ("retired", 1, "Bea Beta", "kalshi price"), r
assert (r["k_move"], r["k_clear"], r["feed"], r["p_move"], r["p_clear"]) == (0.0, 4.0, 2.0, 3.5, 3.5), r
assert (r["p_src"], r["p_pool_age"], r["p_pool_sh"], r["p_pool_usd"], r["p_pool_gain"]) == ("stream", 0.0, 300.0, 90.0, g(300)), r
assert (r["p_gain_0"], r["p_gain_1"], r["p_gain_2"], r["p_gain_5"]) == (g(600), g(300), 0.0, 0.0), r   # after the score feed
assert (r["p_gain_k0"], r["p_gain_k1"], r["p_gain_k2"]) == (g(800), g(800), g(600)), r                # after Kalshi moved
assert win["pm_books"][0][6] == 1 and len(win["pm_books"]) == 5
assert set(L.COLS) >= {"p_src", "p_gain_0", "p_gain_k2"} and len(L.COLS) == len(set(L.COLS))
# without the stream the same match has no such numbers, and its book snapshot says how old it was
m2 = dict(m, k=list(m["k"]), p=list(m["p"]), pb=[[T - 20, T - 8, x[2], x[3], x[4], x[5]] for x in list(m["pb"])[:1]])
r2, _ = L.analyse(m2, trades=lambda *a: [])
assert (r2["p_src"], r2["p_pool_age"], r2["p_gain_0"], r2["p_gain_k1"]) == ("snapshot", 11.5, "", ""), r2

# an update that adds columns rewrites the rows file under the new header and keeps the old rows
L.TRACK = tmp
L.CSV = os.path.join(tmp, "rows.csv")
with open(L.CSV, "w", encoding="utf-8") as f:
    f.write("ended_at,key,how,surprise,p_pool_age,note\n2026-12-20T06:16:56Z,K1,finished,0,,old row\n")
L.migrate()
rows = L.load_rows()
assert open(L.CSV, encoding="utf-8").readline().strip().split(",") == L.COLS
assert len(rows) == 1 and rows[0]["key"] == "K1" and rows[0]["note"] == "old row" and rows[0]["p_gain_0"] == ""
L.append_row(r)
assert [x["key"] for x in L.load_rows()] == ["K1", "KXATPMATCH-X"] and L.load_rows()[1]["p_src"] == "stream"
L.migrate()                                                             # already current: left alone
assert len(L.load_rows()) == 2
print("ok")
