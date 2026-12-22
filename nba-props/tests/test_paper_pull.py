"""Offline test: the nightly 3s odds pull never lets the Odds API key into an error (self-audit 2026-12-22). A malformed
event id from the feed makes Python's error quote the whole URL, and server_paper.py puts a step's error in status.json,
which the dashboard shows and the nightly backup keeps."""
import contextlib, io, json, os, sys, tempfile, types
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp()
os.environ["NBA_DATA"] = TMP
sys.path.insert(0, HERE)
import paper_pull as P

P.k = "SECRETKEY123"
P.time.sleep = lambda s: None


def fails(path):
    try:
        P.get(path, regions="us")
    except Exception as e:
        return e
    raise AssertionError("no error")


e = fails("/historical/sports/basketball_nba/events/abc def/odds")  # refused before any connection is made
assert "InvalidURL" in str(e) and "apiKey=***" in str(e) and "SECRETKEY123" not in str(e), e
assert e.__suppress_context__                                      # the traceback in run.log doesn't quote it either

# a refused key still stops the run at once, and a busy server is still asked again (as before)
calls = []


def answer(code):
    def urlopen(url, timeout=None):
        calls.append(code)
        raise P.urllib.error.HTTPError("https://x", code, "no", {}, None)
    return urlopen


real, P.urllib.request.urlopen = P.urllib.request.urlopen, answer(401)
assert isinstance(fails("/x"), P.urllib.error.HTTPError) and len(calls) == 1
P.urllib.request.urlopen = answer(503)
assert "API failed 6 times" in str(fails("/x")) and len(calls) == 7
P.urllib.request.urlopen = answer(404)
assert P.get("/x") is None
P.urllib.request.urlopen = real

# the whole nightly step: neither the status file nor the log holds the key
import server_paper as R
sys.modules["paper"] = types.SimpleNamespace(refresh_box=lambda *a, **k: None, main=lambda refresh=None: "ok")
import nbaprops.injury_fetch as F
F.fetch = lambda *a, **k: (0, 0, False)
P.main = lambda *a: P.get("/historical/sports/basketball_nba/events/abc def/odds")
err = io.StringIO()
with contextlib.redirect_stderr(err):
    st = R.run()
assert st["ok"] is False and "apiKey=***" in st["steps"]["odds"]["error"], st
assert "SECRETKEY123" not in open(R.STATUS).read() + err.getvalue() and "apiKey=***" in err.getvalue()
import shutil
shutil.rmtree(TMP, ignore_errors=True)
print("paper pull ok")
