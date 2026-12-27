"""The alert scanner as its own service (Thomas, 2026-12-18): linesmith-scanner runs this file.

Before this the stale-line scanner and the late-scratch alerts were threads inside the dashboard, so every code update
that restarted the dashboard also stopped the alerts for a moment (five times on 2026-12-18). Now they run here, in
their own process, and the dashboard only reads what they write (the board, the logs, late_scratch_status.json).
deploy/update.sh restarts this service only when code it runs has changed (see NOT_SCANNER there and RUNS below).

What runs here: stale_lines.start() (the 5-minute poll with the Kalshi paper bot and the Pinnacle shadow log, and the
fast loop) and late_scratch.start() (it reads the scanner's props polls from memory, so it has to share the process).

One scanner at a time: an exclusive lock on tracking/scanner.lock, so a second copy of this file (a stray command-line
run beside the service) exits instead of sending every alert twice. If one of its threads dies the process exits and
systemd starts it again (Restart=always)."""
import os, sys, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

# Modules this process runs. update.sh restarts the scanner for any stale-lines/*.py outside its NOT_SCANNER list;
# tests/test_scanner.py checks that nothing here (or imported from here) is on that list.
RUNS = ["scanner", "stale_lines", "late_scratch", "kalshi_bot", "shadow_pin", "lateness", "clv", "results_card"]
CHECK = 30  # seconds between looks at the threads


def lock_path():
    import stale_lines as S
    return os.path.join(S.TRACK, "scanner.lock")


def acquire(path=None):
    """Take the one-scanner lock. Returns the open file (keep it: closing it drops the lock), or None when another
    process holds it."""
    import fcntl
    path = path or lock_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    f = open(path, "a+")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    f.seek(0); f.truncate(); f.write(f"{os.getpid()}\n"); f.flush()
    return f


def names():
    return {t.name for t in threading.enumerate() if t.is_alive()}


def start():
    """Start the scanner threads in this process. Returns the names of the threads that must stay alive."""
    import stale_lines as S
    S.start()
    want = ["stale_lines"] + (["stale_lines_fast"] if S.FAST else [])
    try:  # late-scratch alerts ride along; the stale-line alerts must not depend on them starting
        import late_scratch
        late_scratch.start()
        want.append("late_scratch")
    except Exception as e:
        S.log(f"scanner: late_scratch not started: {type(e).__name__}: {e}")
    return want


def main():
    if not os.environ.get("ODDS_API_KEY"):
        print("scanner: no ODDS_API_KEY, not started"); return 1
    import stale_lines as S
    held = acquire()
    if held is None:
        print("scanner: another scanner holds the lock, not started"); return 1
    want = start()
    S.log(f"scanner: running as its own service (pid {os.getpid()}), threads {', '.join(want)}")
    while True:
        time.sleep(CHECK)
        dead = [n for n in want if n not in names()]
        if dead:
            S.log(f"scanner: thread {', '.join(dead)} stopped, exiting so systemd restarts the scanner")
            return 1


if __name__ == "__main__":
    sys.exit(main())
