"""Credit rules for research pulls of the Odds API (Thomas, 2026-12-18).

Research shares one key with the live alert scanner. On 2026-12-17 one backtest pull took 332,000 credits in 11
minutes: that is credits the scanner needs, at a rate that can get the key's live calls refused, and it reads as a
month's pace to the scanner's alternate-line throttle. So every research script that calls the Odds API goes through
Budget here. stale-lines/tests/test_research_budget.py fails the build for a research script that calls the API any
other way.

The rules, checked before every call:
- RUN_CAP credits a run (25,000). A bigger pull needs Thomas's say-so first, and is then asked for by name for that
  one run: RESEARCH_CREDITS=<credits> in the environment (never in a service file or a shell profile).
- RESERVE (750,000): a pull stops while this many credits are still on the key. They are the live scanner's, which
  slows itself down below 500,000 (stale_lines.CREDIT_FLOOR); research must never be what takes it there.
- PER_MINUTE (6,000): a pull spends at most this many credits in any 60 seconds and waits when it would pass that,
  so it cannot crowd out the scanner's calls.

Use:
    from odds_budget import Budget, Stop
    B = Budget()                       # or Budget(cap=4000) for a script that wants less
    data = B.get("/historical/sports/basketball_nba/odds", cost=10, date=..., regions="us", markets="h2h")
    ...                                # None for a 404 / 422 or after the retries; Stop raised at the cap or reserve
    print(B.note())                    # what the run spent and what is left

cost is what the call is expected to take (10 a market a region for history, 1 for live odds): the budget refuses a
call it can't afford before making it. What a call really took comes from the reply's x-requests-last header."""
import atexit, json, os, socket, sys, threading, time, urllib.error, urllib.parse, urllib.request

API = "https://api.the-odds-api.com/v4"
RUN_CAP = 25_000
RESERVE = 750_000
PER_MINUTE = 6_000
# A run that spends credits leaves lines in the project's shared folder, so a burst on the key can be traced to the pull
# that made it: one at its first credits, one every RECORD_EVERY more, one when the script ends ("state": "end", the
# run's total). A run that was killed has no end line: its last "running" line is what is known of it. Before this a run
# left nothing behind, and each burst was worked out by hand from the time it happened (309k credits on 2026-12-30, 72k
# and 79k the day after; self-audit 2027-01-01). Not written where that folder doesn't exist (the server).
RECORD = "/mnt/project-files/odds-credits/research_runs.jsonl"
RECORD_EVERY = 2_000


class Stop(RuntimeError):
    """The budget refused a call: the run's cap is reached or the key is down to the scanner's reserve."""


def allowed(env=None):
    """Credits one run may spend: RUN_CAP, or RESEARCH_CREDITS when Thomas has approved a bigger (or smaller) run."""
    v = (os.environ if env is None else env).get("RESEARCH_CREDITS")
    try:
        return max(0, int(float(v))) if v not in (None, "") else RUN_CAP
    except ValueError:
        return RUN_CAP


class Budget:
    def __init__(self, cap=None, key=None, reserve=RESERVE, per_minute=PER_MINUTE, opener=None, clock=time.time,
                 sleep=time.sleep, env=None, record=None):
        """cap: what this script wants for the run; it never gets more than allowed()."""
        lim = allowed(env)
        self.cap = lim if cap is None else min(int(cap), lim)
        self.key = key if key is not None else os.environ.get("ODDS_API_KEY", "")
        self.reserve, self.per_minute = reserve, per_minute
        self.spent, self.calls, self.left, self._checked = 0, 0, None, False
        self._open = opener or (lambda req, timeout: urllib.request.urlopen(req, timeout=timeout))
        self._clock, self._sleep = clock, sleep
        self._recent = []  # (time, credits) of the last minute's calls
        self._lock = threading.Lock()
        self._start, self._noted, self._ended = self._clock(), None, False  # _noted: credits at the last line written
        # a made-up feed (the tests) leaves no line unless it names a file of its own
        self._record = record if record is not None else (os.environ if env is None else env).get("RESEARCH_CREDIT_LOG") or (RECORD if opener is None else "")
        if self._record:
            atexit.register(self.record)

    # ---- the rules
    def _check(self, cost):
        if self.spent + cost > self.cap:
            raise Stop(f"research credit cap: {self.spent} spent of {self.cap} allowed this run"
                       + ("" if self.cap < RUN_CAP else " (a bigger run needs Thomas's say-so, then RESEARCH_CREDITS=<credits>)"))
        if self.left is not None and self.left - cost < self.reserve:
            raise Stop(f"scanner reserve: {self.left} credits left on the key, research stops at {self.reserve}")

    def _pace(self, cost):
        """Wait until this call fits in the last minute's allowance. Returns the seconds waited."""
        waited = 0.0
        while True:
            now = self._clock()
            self._recent = [x for x in self._recent if x[0] > now - 60]
            if not self._recent or sum(c for _, c in self._recent) + cost <= self.per_minute:
                return waited
            pause = max(0.5, self._recent[0][0] + 60 - now)
            self._sleep(pause)
            waited += pause

    def _seen(self, headers, cost):
        last, left = headers.get("x-requests-last"), headers.get("x-requests-remaining")
        took = int(float(last)) if last not in (None, "") else cost
        self.spent += took
        self.calls += 1
        self._recent.append((self._clock(), took))
        if left not in (None, ""):
            self.left = int(float(left))

    def _request(self, path, params, timeout):
        q = dict(params, apiKey=self.key)
        req = urllib.request.Request(f"{API}{path}?{urllib.parse.urlencode(q)}", headers={"User-Agent": "linesmith-research"})
        with self._open(req, timeout) as r:
            return json.loads(r.read()), r.headers

    def check_key(self, timeout=30):
        """Learn what is left on the key before spending anything: the sports list is free. Raises Stop when the key
        is already down to the reserve."""
        with self._lock:
            if not self._checked:
                _, h = self._request("/sports", {}, timeout)
                self._checked = True
                left = h.get("x-requests-remaining")
                if left not in (None, ""):
                    self.left = int(float(left))
            self._check(0)
        return self.left

    # ---- calls
    def fetch(self, path, cost=0, timeout=60, **params):
        """One call, no retries: (parsed JSON, headers). Raises Stop before the call when the rules forbid it, and
        urllib's errors as they come."""
        if not self._checked:
            self.check_key()
        with self._lock:
            self._check(cost)
            self._pace(cost)
            self._check(cost)
            # counted as spent while the call is out, so calls running side by side can't pass the cap together
            self.spent += cost
            self._recent.append((self._clock(), cost))
            hold = self._recent[-1]
        try:
            data, headers = self._request(path, params, timeout)
        except BaseException:
            with self._lock:
                self.spent -= cost
                if hold in self._recent:
                    self._recent.remove(hold)
            raise
        with self._lock:
            self.spent -= cost
            if hold in self._recent:
                self._recent.remove(hold)
            self._seen(headers, cost)
            due = bool(self._record) and self.spent > 0 and (self._noted is None or self.spent - self._noted >= RECORD_EVERY)
            if due:
                self._noted = self.spent
        if due:  # outside the lock: a slow shared folder holds up this call alone
            self._write("running")
        return data, headers

    def get(self, path, cost=0, tries=6, timeout=60, **params):
        """fetch with retries: the parsed JSON, or None for a 404 / 422 (no such snapshot) or when every try failed.
        Stop is never swallowed."""
        for i in range(tries):
            try:
                return self.fetch(path, cost=cost, timeout=timeout, **params)[0]
            except urllib.error.HTTPError as e:
                if e.code in (404, 422):
                    return None
                if e.code in (401, 403):
                    raise
                self._sleep(3 * (i + 1))
            except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError):
                self._sleep(5 * (i + 1))
        return None

    def _write(self, state):
        """Append one line of this run (which run, script, machine, session, times, credits, calls, what is left). A
        folder that can't be written costs the line, never the run."""
        try:
            folder = os.path.dirname(self._record)
            if not os.path.isdir(os.path.dirname(folder) or "."):
                return False
            if folder:
                os.makedirs(folder, exist_ok=True)
            stamp = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
            script = os.path.abspath(sys.argv[0] or "?")  # the script and its folder: research has several pull.py
            line = {"run": f"{stamp(self._start)}/{os.getpid()}", "state": state, "start": stamp(self._start),
                    "at": stamp(self._clock()), "spent": self.spent, "calls": self.calls, "left": self.left, "cap": self.cap,
                    "script": os.path.join(os.path.basename(os.path.dirname(script)), os.path.basename(script)),
                    "host": socket.gethostname(), "session": os.environ.get("CLAUDE_CODE_REMOTE_SESSION_ID", "")}
            with open(self._record, "a", encoding="utf-8") as f:
                f.write(json.dumps(line) + "\n")
            return True
        except (OSError, ValueError):
            return False

    def record(self):
        """The run's last line, with its total. A run that spent nothing writes nothing. Once, when the script ends."""
        if not self._record or not self.spent or self._ended:
            return False
        self._ended = self._write("end")
        return self._ended

    def note(self):
        return (f"research credits: {self.spent} spent in {self.calls} calls (cap {self.cap}), "
                f"{'?' if self.left is None else self.left} left on the key (research stops at {self.reserve})")
