"""Polymarket US live order books over its market-data stream: a READ-ONLY use of an API key (Thomas, 2026-12-20).

The tennis retirement logger (tennis_retire_log.py) wants Polymarket US's order book second by second. Polymarket US
serves the public book from a 30-second cache and streams the live one only to a signed-in connection, so this module
signs in with the key Thomas saved from the dashboard and listens. A Polymarket US key cannot be made read-only (the
same key can place orders on his account), so what may be done with it is locked here and by tests/test_pmus_stream.py.

The key keeper (Thomas, 2026-12-20: "Lock it to its own user"). This same file, run as `pmus_stream.py serve` by
deploy/systemd/linesmith-pmus.service, holds the key as its own system user, linesmith-pmus. Only that user can read
it (KEY_FILE, 0600 in a 0700 folder outside git and outside the nightly backup): the dashboard, the alert scanner and
Remote Control run as linesmith and cannot. The keeper has no network at all (systemd gives it none) and runs from
root's own copy of the code on the system Python, with no packages, so nothing the app's user can edit runs with the key.
It answers one ask per connection on a Unix socket that only linesmith can reach:
- sign: the three sign-in headers for the market-data stream, signed now. The key signs one string only: a timestamp
  (the keeper's own clock), the word GET and SIGN_PATH. Nothing else is ever signed, so no order, account or portfolio
  request can be made with it. At most one a second and SIGN_DAY a day.
- save / clear: the dashboard's key box (save checks the key and stores it; clear wipes it).
- status: whether a key is saved, when, and the last 4 characters of its Key ID.
None of them sends the key back, and it is never logged or printed. Thomas can remove it from the page and revoke it at
polymarket.us/developer.

The rest runs in the dashboard (as linesmith): it asks the keeper for a sign-in, then opens the stream. It makes no HTTP
requests at all. The one internet socket it opens goes to HOST and asks for SIGN_PATH (market data); it never opens the
account stream. It sends two kinds of message: subscribe (market data for a list of markets) and unsubscribe.
PMUS_STREAM_OFF=1 or the logger's own kill switch stops it. Without PMUS_KEEPER (the keeper's socket, set by the
dashboard's unit on the server) there is no keeper to ask, so no key and no stream (Thomas's PC, every test run)."""
import base64, hashlib, json, os, re, socket, ssl, stat, struct, sys, threading, time
from datetime import datetime, timezone

HOST, SIGN_PATH = "api.polymarket.us", "/v1/ws/markets"
KEEPER_DIR = "/var/lib/linesmith-pmus"                        # the keeper's own folder (setup.sh makes it)
KEY_FILE = os.path.join(KEEPER_DIR, "key", "pmus_key.json")  # 0600, in a 0700 folder, both linesmith-pmus's
SOCK = os.path.join(KEEPER_DIR, "run", "keeper.sock")       # where the keeper listens (folder: group linesmith)
KEEPER = os.environ.get("PMUS_KEEPER", "")                   # where the dashboard asks; unset = no keeper here
SIGN_GAP, SIGN_DAY = 1.0, 5000   # the keeper signs at most once a second and this many times a (UTC) day
UA = "Mozilla/5.0 (paper research; read-only)"
MAX_SUB = 100                    # markets per subscription (Polymarket US's limit)
QUIET, PING = 60.0, 20.0         # reconnect after this long with nothing from the server; our own keep-alive
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
STYLES = ("camel", "snake")      # Polymarket's two doc pages show the subscribe message in two spellings; try both

WANT, SUBS = set(), {}           # market slugs the logger wants; request id -> slugs subscribed on this connection
STATUS = {"connected": False, "since": None, "last_msg": None, "msgs": 0, "books": 0, "markets": 0, "error": "",
          "connects": 0, "style": STYLES[0]}
LOCK = threading.Lock()
_state = {"cb": None, "started": False, "gen": 0, "last_book": {}}
NO_KEY = {"set": False, "saved_at": None, "id_tail": ""}


def iso(u):
    return datetime.fromtimestamp(u, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def off():
    return os.environ.get("PMUS_STREAM_OFF") == "1"


class KeeperDown(Exception):
    pass


def _line(c, limit, within=5.0):
    """One line (one JSON message) from a Unix socket connection, all of it within `within` seconds."""
    buf, end = b"", time.monotonic() + within
    while b"\n" not in buf:
        left = end - time.monotonic()
        if left <= 0:
            raise ValueError("too slow")
        c.settimeout(left)
        chunk = c.recv(4096)
        if not chunk:
            break
        buf += chunk
        if len(buf) > limit:
            raise ValueError("too long")
    return buf.split(b"\n", 1)[0].decode("utf-8")


# ---------------------------------------------------------------- the key (never logged, never returned)
def _seed(secret):
    s = "".join((secret or "").split())
    try:
        raw = base64.b64decode(s.replace("-", "+").replace("_", "/") + "=" * (-len(s) % 4), validate=True)
    except Exception:
        raw = b""
    if len(raw) not in (32, 64):
        raise ValueError("That does not look like a Polymarket US secret key. Copy the whole Secret Key.")
    return raw[:32]


def _check(key_id, secret):
    """The key as pasted, tidied and checked. Raises ValueError (with no key text in it) if it can't be one."""
    key_id = key_id.strip() if isinstance(key_id, str) else ""
    secret = "".join(secret.split()) if isinstance(secret, str) else ""
    if not re.fullmatch(r"[\x21-\x7e]{6,120}", key_id):
        raise ValueError("That does not look like a Key ID. Copy the whole Key ID.")
    _seed(secret)
    return key_id, secret


def _own_folder():
    """The keeper works only in a key folder that is its own and closed to everyone else."""
    d = os.stat(os.path.dirname(KEY_FILE))
    if d.st_uid != os.getuid() or stat.S_IMODE(d.st_mode) != 0o700:
        raise SystemExit("pmus_stream keeper: the key folder must belong to the keeper and be mode 0700")


def _store(key_id, secret, saved_at=None):
    """Keeper side: write the key owner-only. Raises ValueError (with no key text in it) if it can't be one."""
    key_id, secret = _check(key_id, secret)
    if not (isinstance(saved_at, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", saved_at)):
        saved_at = iso(time.time())
    os.makedirs(os.path.dirname(KEY_FILE), mode=0o700, exist_ok=True)
    tmp = KEY_FILE + ".tmp"
    _wipe(tmp)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"key_id": key_id, "secret": secret, "saved_at": saved_at}, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, KEY_FILE)
    return _key_info()


def _wipe(path):
    """Overwrite a key file with zeros before deleting it, so its text doesn't linger in free disk space. A link, a
    pipe or anything else that is not a plain file is only removed (never followed, never waited on)."""
    try:
        fd = os.open(path, os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return False
    except OSError:
        fd = None
    if fd is not None:
        try:
            st = os.fstat(fd)
            if stat.S_ISREG(st.st_mode) and st.st_size:
                os.write(fd, b"\0" * st.st_size)
                os.fsync(fd)
        finally:
            os.close(fd)
    try:
        os.remove(path)
    except FileNotFoundError:
        return False
    return True


def load_key():
    """Keeper side: the saved key, or None."""
    try:
        with open(KEY_FILE, encoding="utf-8") as f:
            k = json.load(f)
        return {"key_id": k["key_id"], "seed": _seed(k["secret"]), "saved_at": k.get("saved_at")}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _key_info():
    k = load_key()
    return {"set": bool(k), "saved_at": k["saved_at"] if k else None, "id_tail": k["key_id"][-4:] if k else ""}


class Ed25519:
    """RFC 8032 Ed25519 signing in plain Python: the keeper runs on the system Python with no packages, so that nothing
    the app's user can install runs with the key. The scalar walk goes over all 256 bits and adds on every step, so
    its step count doesn't follow the key's bits; Python's big-number maths is still not constant-time, which is one
    reason the keeper signs at most once a second (SIGN_GAP) and SIGN_DAY times a day."""
    P = 2 ** 255 - 19
    L = 2 ** 252 + 27742317777372353535851937790883648493
    D = -121665 * pow(121666, P - 2, P) % P
    GX = 15112221349535400772501151409588531511454012693041857206046113283949847762202
    GY = 46316835694926478169428394003475163141307993866256225615783033603165251855960

    def __init__(self, seed):
        h = hashlib.sha512(seed).digest()
        self._a = int.from_bytes(h[:32], "little") & ((1 << 254) - 8) | (1 << 254)
        self._prefix = h[32:]
        self.public = self._enc(self._times(self._a))

    def _add(self, p, q):
        P = self.P
        a, b = (p[1] - p[0]) * (q[1] - q[0]) % P, (p[1] + p[0]) * (q[1] + q[0]) % P
        c, d = 2 * p[3] * q[3] * self.D % P, 2 * p[2] * q[2] % P
        e, f, g, h = b - a, d - c, d + c, b + a
        return e * f % P, g * h % P, f * g % P, e * h % P

    def _times(self, s):
        """s times the base point, by a walk over all 256 bits that adds on every step."""
        acc, pt = (0, 1, 1, 0), (self.GX, self.GY, 1, self.GX * self.GY % self.P)
        for i in range(256):
            acc = (acc, self._add(acc, pt))[(s >> i) & 1]
            pt = self._add(pt, pt)
        return acc

    def _enc(self, pt):
        zi = pow(pt[2], self.P - 2, self.P)
        x, y = pt[0] * zi % self.P, pt[1] * zi % self.P
        return (y | ((x & 1) << 255)).to_bytes(32, "little")

    def sign(self, msg):
        r = int.from_bytes(hashlib.sha512(self._prefix + msg).digest(), "little") % self.L
        big_r = self._enc(self._times(r))
        k = int.from_bytes(hashlib.sha512(big_r + self.public + msg).digest(), "little") % self.L
        return big_r + ((r + k * self._a) % self.L).to_bytes(32, "little")


def sign_in_headers(key, now):
    """Keeper side: the three sign-in headers for the market-data stream. This is the only place the key signs
    anything, and the only thing it signs is: milliseconds + "GET" + SIGN_PATH."""
    stamp = str(int(now * 1000))
    sig = Ed25519(key["seed"]).sign((stamp + "GET" + SIGN_PATH).encode())
    return {"X-PM-Access-Key": key["key_id"], "X-PM-Timestamp": stamp, "X-PM-Signature": base64.b64encode(sig).decode()}


_SIGNED = {"day": "", "n": 0, "last": 0.0}


def answer(ask):
    """Keeper side: one ask from the dashboard. There are four kinds, and no answer has the key in it."""
    op = ask.get("op") if isinstance(ask, dict) else None
    if op == "status":
        return {"ok": True, "key": _key_info()}
    if op == "sign":
        key = load_key()
        if not key:
            return {"ok": False, "error": "no key saved"}
        time.sleep(max(0.0, min(SIGN_GAP, _SIGNED["last"] + SIGN_GAP - time.time())))
        day = iso(time.time())[:10]
        if _SIGNED["day"] != day:
            _SIGNED.update(day=day, n=0)
        if _SIGNED["n"] >= SIGN_DAY:
            return {"ok": False, "error": f"the keeper signed in {SIGN_DAY} times today, its limit; more after 0:00 UTC"}
        _SIGNED["n"] += 1
        _SIGNED["last"] = time.time()
        return {"ok": True, "headers": sign_in_headers(key, _SIGNED["last"])}
    if op == "save":
        try:
            return {"ok": True, "key": _store(ask.get("key_id"), ask.get("secret"))}
        except ValueError as e:
            return {"ok": False, "error": str(e)}
    if op == "clear":
        _wipe(KEY_FILE)
        return {"ok": True, "key": _key_info()}
    return {"ok": False, "error": "the keeper does not do that"}


def serve(path=None, ready=None):
    """Keeper side: answer the dashboard on a Unix socket, one ask per connection, for as long as it runs."""
    path = path or SOCK
    _own_folder()
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    os.chmod(path, 0o660)   # its folder's group (linesmith, by setup.sh) may connect; nobody else can reach the folder
    srv.listen(16)
    if ready:
        ready.set()
    while True:
        c, _ = srv.accept()
        try:
            c.settimeout(2.0)
            try:
                reply = answer(json.loads(_line(c, 8192, 2.0)))   # the whole ask within 2 s: no caller holds it
            except (OSError, ValueError):
                reply = {"ok": False, "error": "could not read that"}
            except Exception as e:   # one bad ask never stops the keeper; the answer names only the kind of error
                reply = {"ok": False, "error": type(e).__name__}
            c.sendall((json.dumps(reply) + "\n").encode())
        except OSError:
            pass
        finally:
            c.close()


# ---------------------------------------------------------------- the dashboard's side: ask the keeper
_K = {"ks": dict(NO_KEY), "at": 0.0, "up": False}   # up: the keeper answered the last ask


def _ask(ask, timeout=5.0):
    """One ask to the key keeper over its Unix socket, and its answer."""
    if not KEEPER:
        raise KeeperDown("there is no key keeper on this computer")
    c = None
    try:
        c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        c.settimeout(timeout)
        c.connect(KEEPER)
        c.sendall((json.dumps(ask) + "\n").encode())
        got = json.loads(_line(c, 65536, timeout))
    except (OSError, ValueError, AttributeError):
        raise KeeperDown("the server's key keeper isn't answering") from None
    finally:
        if c:
            c.close()
    if not isinstance(got, dict):
        raise KeeperDown("the key keeper's answer made no sense")
    return got


def _keyinfo(x):
    if isinstance(x, dict) and set(x) == set(NO_KEY):
        return {k: x[k] for k in NO_KEY}
    raise KeeperDown("the key keeper's answer made no sense")


def _new_key(r, what):
    if not r.get("ok"):
        raise ValueError(str(r.get("error") or f"The key keeper did not {what}.")[:200])
    ks = _keyinfo(r.get("key"))
    _K.update(ks=ks, at=time.time(), up=True)
    _state["gen"] += 1          # the listener signs in again with the new key
    STATUS["error"] = ""
    return dict(ks)


def save_key(key_id, secret):
    """The dashboard's key box: hand the key to the keeper, which checks and stores it. Only key_status() comes back.
    Raises ValueError (with no key text in it) if it can't be one or the keeper isn't there to take it."""
    key_id, secret = _check(key_id, secret)
    try:
        r = _ask({"op": "save", "key_id": key_id, "secret": secret})
    except KeeperDown:
        raise ValueError("The server's key keeper isn't running, so the key was not saved. Try again in a minute.") from None
    return _new_key(r, "save the key")


def clear_key():
    try:
        r = _ask({"op": "clear"})
    except KeeperDown:
        raise ValueError("The server's key keeper isn't running, so the key was not removed. Try again in a minute.") from None
    return _new_key(r, "remove the key")


def key_status():
    """Whether a key is saved, when, and the last 4 characters of its Key ID (asked of the keeper at most every 5 s;
    if it doesn't answer, the last thing it said)."""
    now = time.time()
    if now - _K["at"] >= 5.0:
        _K["at"] = now
        try:
            _K.update(ks=_keyinfo(_ask({"op": "status"}, 2.0).get("key")), up=True)
        except KeeperDown:
            _K["up"] = False
    return dict(_K["ks"])


def ask_sign_in():
    """The stream's three sign-in headers, signed by the keeper just now."""
    r = _ask({"op": "sign"})
    h = r.get("headers") if r.get("ok") else None
    if not (isinstance(h, dict) and set(h) == {"X-PM-Access-Key", "X-PM-Timestamp", "X-PM-Signature"}
            and all(isinstance(v, str) and re.fullmatch(r"[\x21-\x7e]{1,200}", v) for v in h.values())):
        raise Closed("the key keeper did not sign in: " + str(r.get("error") or "no headers")[:120])
    return h


# ---------------------------------------------------------------- a small WebSocket client (standard library only)
class Closed(Exception):
    pass


class WS:
    """One client connection: text messages in and out, pings answered. `sock` is an open (TLS) socket."""

    def __init__(self, sock, buf=b""):
        self.s, self.buf, self.parts = sock, buf, []

    @classmethod
    def open(cls, sock, host, path, headers, timeout=10):
        sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nUser-Agent: {UA}\r\n"
               + "".join(f"{k}: {v}\r\n" for k, v in headers.items()) + "\r\n")
        sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk or len(buf) > 65536:
                raise Closed("the server closed the connection during sign-in")
            buf += chunk
        head, rest = buf.split(b"\r\n\r\n", 1)
        lines = head.decode("latin-1").split("\r\n")
        code = (lines[0].split(" ") + ["", ""])[1]
        if code != "101":
            said = rest[:120].decode("utf-8", "replace").strip()
            raise Closed(f"sign-in refused (HTTP {code})" + (f": {said}" if said else ""))
        got = {k.strip().lower(): v.strip() for k, v in (x.split(":", 1) for x in lines[1:] if ":" in x)}
        want = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
        if got.get("sec-websocket-accept") != want:
            raise Closed("the server's handshake answer did not match")
        return cls(sock, rest)

    def _read(self, n):
        while len(self.buf) < n:
            chunk = self.s.recv(65536)
            if not chunk:
                raise Closed("the server closed the connection")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def send(self, text, opcode=1):
        data = text if isinstance(text, bytes) else text.encode()
        mask = os.urandom(4)
        n = len(data)
        head = bytes([0x80 | opcode]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n)
                                         if n < 65536 else bytes([0x80 | 127]) + struct.pack(">Q", n))
        self.s.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def recv(self, timeout=1.0):
        """The next text message, or None if nothing complete arrived within `timeout` seconds."""
        end = time.time() + timeout
        while True:
            if len(self.buf) < 2:   # only wait (and give up) between frames, never in the middle of one
                self.s.settimeout(max(0.01, end - time.time()))
                try:
                    chunk = self.s.recv(65536)
                except (socket.timeout, TimeoutError):
                    return None
                except ssl.SSLWantReadError:
                    return None
                if not chunk:
                    raise Closed("the server closed the connection")
                self.buf += chunk
                continue
            self.s.settimeout(15)
            b0, b1 = self._read(2)
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            if n > 32 * 1024 * 1024:
                raise Closed("a message was too large")
            mask = self._read(4) if b1 & 0x80 else None
            data = self._read(n)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            op = b0 & 0x0F
            if op == 8:
                raise Closed("the server closed the connection" + (f" ({data[2:].decode('utf-8', 'replace')})"
                                                                   if len(data) > 2 else ""))
            if op == 9:
                self.send(data, 10)   # ping -> pong
                continue
            if op == 10:
                continue
            self.parts.append(data)
            if b0 & 0x80:
                msg, self.parts = b"".join(self.parts), []
                return msg.decode("utf-8", "replace")

    def close(self):
        try:
            self.send(b"", 8)
        except Exception:
            pass
        try:
            self.s.close()
        except Exception:
            pass


def _connect():
    raw = socket.create_connection((HOST, 443), timeout=10)
    return ssl.create_default_context().wrap_socket(raw, server_hostname=HOST)


# ---------------------------------------------------------------- messages
def subscribe_msg(rid, slugs, style="camel"):
    if style == "snake":
        return json.dumps({"subscribe": {"request_id": rid, "subscription_type": 1, "market_slugs": list(slugs)}})
    return json.dumps({"subscribe": {"requestId": rid, "subscriptionType": "SUBSCRIPTION_TYPE_MARKET_DATA",
                                     "marketSlugs": list(slugs)}})


def unsubscribe_msg(rid, style="camel"):
    return json.dumps({"unsubscribe": {"request_id" if style == "snake" else "requestId": rid}})


def _camel(x):
    """snake_case keys to camelCase, all the way down (the stream may answer in either spelling)."""
    if isinstance(x, dict):
        return {re.sub(r"_([a-z])", lambda m: m.group(1).upper(), k): _camel(v) for k, v in x.items()}
    return [_camel(v) for v in x] if isinstance(x, list) else x


def handle(text, t):
    """One message from the stream. An order book goes to the logger's callback as (market slug, time, book)."""
    try:
        d = _camel(json.loads(text))
    except ValueError:
        return None
    if not isinstance(d, dict):
        return None
    STATUS["msgs"] += 1
    STATUS["last_msg"] = iso(t)
    md = d.get("marketData")
    if isinstance(md, dict) and md.get("marketSlug"):
        STATUS["books"] += 1
        _state["last_book"][md["marketSlug"]] = t
        cb = _state["cb"]
        if cb:
            cb(md["marketSlug"], t, md)
        return "book"
    if d.get("error"):
        STATUS["error"] = "Polymarket US said: " + str(d["error"])[:160]
        return "error"
    return "other"


def want(slugs):
    """The logger says which markets it wants streamed (called every second; cheap when nothing changed)."""
    s = set(slugs)
    if s != WANT:
        with LOCK:
            WANT.clear()
            WANT.update(s)


def live(slug, now=None, within=90.0):
    """True when the stream is connected and subscribed to this market, so its book here is the live one."""
    if not STATUS["connected"] or not any(slug in v for v in SUBS.values()):
        return False
    return (now or time.time()) - _state["last_book"].get(slug, 0.0) <= within


def _sync(ws, n):
    """Bring this connection's subscriptions in line with WANT. Returns the next request number."""
    with LOCK:
        wanted = set(WANT)
    have = {s for v in SUBS.values() for s in v}
    stale = [rid for rid, v in SUBS.items() if not (v & wanted)]
    for rid in stale:       # every market of that subscription is over: drop it
        ws.send(unsubscribe_msg(rid, STATUS["style"]))
        del SUBS[rid]
    new = sorted(wanted - have)
    for i in range(0, len(new), MAX_SUB):
        n += 1
        rid = f"md-{int(time.time())}-{n}"
        ws.send(subscribe_msg(rid, new[i:i + MAX_SUB], STATUS["style"]))
        SUBS[rid] = set(new[i:i + MAX_SUB])
    STATUS["markets"] = len({s for v in SUBS.values() for s in v})
    return n


def session(sign=None, connect=_connect, clock=time.time, until=None):
    """One connection, from sign-in until it drops, the key changes or nothing is wanted any more. The sign-in
    headers come from the key keeper (ask_sign_in); this side never sees the key."""
    gen, n = _state["gen"], 0
    headers = (sign or ask_sign_in)()
    ws = WS.open(connect(), HOST, SIGN_PATH, headers)
    SUBS.clear()
    STATUS.update(connected=True, since=iso(clock()), connects=STATUS["connects"] + 1, error="")
    heard = pinged = subscribed = clock()
    try:
        while until is None or clock() < until:
            if _state["gen"] != gen or off():
                return "stopped"
            if not WANT and not SUBS:
                return "idle"
            n = _sync(ws, n)
            text = ws.recv(1.0)
            now = clock()
            if text is not None:
                heard = now
                kind = handle(text, now)
                if kind == "error" and STATUS["books"] == 0 and now - subscribed < 30:
                    # the subscribe message was not understood: say it the other way on the next connection
                    STATUS["style"] = STYLES[1 - STYLES.index(STATUS["style"])]
                    raise Closed(STATUS["error"])
            elif now - heard > QUIET:
                raise Closed("nothing from Polymarket US for a minute")
            if now - pinged >= PING:
                pinged = now
                ws.send(b"", 9)
        return "done"
    finally:
        STATUS.update(connected=False, markets=0)
        SUBS.clear()
        ws.close()


def _run():
    wait = 1.0
    while True:
        t0 = time.time()
        try:
            if off() or not WANT or not key_status()["set"]:
                time.sleep(1.0)
                continue
            session()
            wait = 1.0
        except Exception as e:   # this side never holds the key: errors here come from the socket, the server or the keeper
            STATUS["error"] = (str(e) if isinstance(e, (Closed, KeeperDown)) else type(e).__name__)[:200]
            wait = 1.0 if time.time() - t0 > 120 else min(60.0, wait * 2)
        time.sleep(wait)


def start(callback):
    """Start the listener thread (once). `callback(slug, time, book)` gets every order book that arrives."""
    _state["cb"] = callback
    if not _state["started"]:
        _state["started"] = True
        threading.Thread(target=_run, daemon=True, name="pmus_stream").start()
    return True


def status():
    """For the page. keeper: True when it answers, False when it doesn't, None when this computer has none."""
    ks = key_status()
    err = STATUS["error"] or ("" if _K["up"] or not KEEPER else "The server's key keeper isn't answering.")
    return dict(STATUS, error=err, key=ks, wanted=len(WANT), off=off(), keeper=_K["up"] if KEEPER else None)


# ---------------------------------------------------------------- the keeper's service, and moving an older key to it
def _old_key_file():
    """Where versions before the keeper kept the key: the app user's home (only that user can read it)."""
    import pwd
    return os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".config", "linesmith", "pmus_key.json")


def main(argv):
    """serve: the keeper (linesmith-pmus.service). setup.sh runs the other four, each as the user that owns the file,
    to move a key an older version saved in the app user's home over to the keeper and wipe the old copy:
    has-old, export-old (as linesmith) | import (as linesmith-pmus), then drop-old (as linesmith)."""
    cmd = argv[0] if argv else ""
    try:
        if cmd == "serve":
            if os.getuid() == 0:
                return "pmus_stream keeper: must not run as root"
            serve()
        elif cmd == "has-old":
            return 0 if os.path.lexists(_old_key_file()) else 1
        elif cmd == "export-old":
            fd = os.open(_old_key_file(), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as f:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise ValueError("not a plain file")
                k = json.loads(f.read(8192))
            key_id, secret = _check(k.get("key_id"), k.get("secret"))
            sys.stdout.write(json.dumps({"key_id": key_id, "secret": secret, "saved_at": k.get("saved_at")}) + "\n")
        elif cmd == "import":
            _own_folder()
            k = json.loads(sys.stdin.read(8192))
            _store(k.get("key_id"), k.get("secret"), k.get("saved_at"))
        elif cmd == "drop-old":
            _wipe(_old_key_file())
        else:
            return "usage: pmus_stream.py serve | has-old | export-old | import | drop-old"
    except Exception as e:   # the kind of error only: never anything read from a key file
        sys.stderr.write(f"pmus_stream {cmd}: {type(e).__name__}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
