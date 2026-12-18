"""Offline test for the nflverse downloads (props.download): a stalled server times out instead of hanging the
scan / grader thread for good, and a failed or cut-off download leaves no file behind. Local sockets only."""
import os, socket, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import props as P

def server(reply):
    s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(5)
    def run():
        while True:
            c, _ = s.accept()
            c.recv(65536)
            if reply:
                c.sendall(reply); c.close()
            # else: never answer (a stalled download)
    threading.Thread(target=run, daemon=True).start()
    return f"http://127.0.0.1:{s.getsockname()[1]}/stats_player_week_2026.csv"

tmp = tempfile.mkdtemp()
dest = os.path.join(tmp, "stats.csv")

# good answer: the file lands in place, no temp file left
ok = server(b"HTTP/1.0 200 OK\r\nContent-Length: 6\r\n\r\na,b\n1,")
P.download(ok, dest)
assert open(dest, "rb").read() == b"a,b\n1," and os.listdir(tmp) == ["stats.csv"], os.listdir(tmp)

# stalled server: gives up after the timeout and keeps the old file
t0 = time.time()
try:
    P.download(server(None), dest, timeout=1)
    raise AssertionError("no timeout")
except OSError:
    pass
assert time.time() - t0 < 10 and open(dest, "rb").read() == b"a,b\n1,"

# connection cut before Content-Length: error, nothing half-written left behind
new = os.path.join(tmp, "games.csv")
try:
    P.download(server(b"HTTP/1.0 200 OK\r\nContent-Length: 1000\r\n\r\ngame_id,season\n2026_15"), new)
    raise AssertionError("short body accepted")
except Exception as e:
    assert not isinstance(e, AssertionError), e
assert not os.path.exists(new) and sorted(os.listdir(tmp)) == ["stats.csv"], os.listdir(tmp)

print("download tests passed")
