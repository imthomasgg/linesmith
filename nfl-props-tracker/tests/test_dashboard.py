"""Offline test for the dashboard's /api answers: strict JSON only (NaN / Infinity from pandas averages become null,
because the browser's JSON.parse rejects them and the whole tab would fail). Fake tracker modules, no network."""
import io, json, math, os, sys, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dashboard as D


def raw_get(path, **hdr):
    import email.message
    h = D.H.__new__(D.H)
    h.path, h.command, h.request_version, h.requestline, h.client_address = path, "GET", "HTTP/1.0", "GET " + path, ("t", 0)
    h.headers = email.message.Message()
    for k, v in hdr.items():
        h.headers[k.replace("_", "-")] = v
    h.wfile = io.BytesIO()
    h.do_GET()
    raw = h.wfile.getvalue()
    i = raw.index(b"\r\n\r\n")
    return raw[:i].decode("latin-1").lower(), raw[i + 4:]


def get(path):
    return raw_get(path)[1]


def strict(body):  # what JSON.parse in the browser accepts
    def bad(c):
        raise ValueError(f"not JSON: {c}")
    return json.loads(body, parse_constant=bad)


nan, inf = float("nan"), float("inf")
# the NBA live favourites tracker and the 3s paper test, as the handler imports them
sys.modules["nba_live_fav"] = types.SimpleNamespace(view=lambda: {"rows": [{"pl": 1.5, "edge": nan}], "avg_edge": nan, "n": 3})
sys.modules["nba_live_props"] = types.SimpleNamespace(view=lambda: {"rows": [], "roi": nan, "by_stat": {"PTS": {"roi": inf}}})
sys.modules["paper_view"] = types.SimpleNamespace(view=lambda: {"summary": {"avg_clv": nan, "logloss_model": inf, "bets": 2},
                                                                    "variants": [{"key": "blend25", "summary": {"z": -inf}}]})
v = strict(get("/api/nba"))
assert v["avg_edge"] is None and v["rows"] == [{"pl": 1.5, "edge": None}] and v["n"] == 3, v
assert v["live_props"] == {"rows": [], "roi": None, "by_stat": {"PTS": {"roi": None}}}, v["live_props"]
assert v["props3"]["summary"] == {"avg_clv": None, "logloss_model": None, "bets": 2}, v["props3"]
assert v["props3"]["variants"][0]["summary"]["z"] is None

# finite answers are unchanged
sys.modules["late_scratch"] = types.SimpleNamespace(view=lambda: {"rows": [], "summary": {"avg_clv": 1.25, "open": 0}, "ok": True})
assert strict(get("/api/scratch")) == {"rows": [], "summary": {"avg_clv": 1.25, "open": 0}, "ok": True}

# a view that raises still answers with its error, as JSON
def boom():
    raise RuntimeError("csv locked")
sys.modules["clv"] = types.SimpleNamespace(view=boom)
assert strict(get("/api/clv")) == {"error": "RuntimeError: csv locked", "markets": []}

# the new-series watcher (2026-12-18) answers on its own path (not the older /api/kalshi tracker's)
sys.modules["kalshi_new_series"] = types.SimpleNamespace(view=lambda: {"paper": True, "taker": {"per_contract": inf}, "who": "new"})
assert strict(get("/api/kalshi_new")) == {"paper": True, "taker": {"per_contract": None}, "who": "new"}
sys.modules["kalshi_new_series"] = types.SimpleNamespace(view=boom)
assert strict(get("/api/kalshi_new")) == {"error": "RuntimeError: csv locked"}
del sys.modules["kalshi_new_series"]
# the page's Prediction markets section holds only New series: the Kalshi paper test (Longshot NO, weekly gas,
# Nasdaq-100 hourly), temperature market making and the tennis retirement logger were scrapped on 2026-12-21
page = open(os.path.join(os.path.dirname(D.__file__), "app.html"), encoding="utf-8").read()
for need in ("kalshi:{label:'Prediction markets',short:'Markets',subs:[['knew','New series']]}", "kn:'/api/kalshi_new'",
             "function knew()", "knew:['kn']", "const kbar=", "kbar(V,'trades')", "M=v.model||{}", "VIEWS={threes,live,lprops,board,log,knew,scratch,clv:clvv}"):
    assert need in page, need
for gone in ("/api/kalshi_maker", "/api/kalshi_temp", "/api/tennis_retire", "function ktemp()", "function kalshi()",
             "function retire()", "Temp making", "Kalshi bot", "Tennis retirements", "Retirement logger", "pksave", "D.km", "D.kt", "D.tr"):
    assert gone not in page, gone
assert "label:'Kalshi'" not in page
# live props has two records (Thomas, 2026-12-21): every play, and only the ones still up at the next check
for need in ("S=p.still||null", "<h2>Two records</h2>", "Still up at the next check", "lpup(", "localStorage.ls_lpup"):
    assert need in page, need
src = open(D.__file__, encoding="utf-8").read()
for gone in ("kalshi_maker_paper", "kalshi_temp_mm", "tennis_retire_log", "pmus_stream", "/api/tennis_retire", "/api/kalshi_temp", "/api/kalshi_maker"):
    assert gone not in src, gone
assert "import kalshi_new_series; kalshi_new_series.start()" in src


# ---- security (self-audit 2026-12-19)
# the write endpoints take JSON from the dashboard's own page only: a plain form POST that a web page elsewhere could send
# through Thomas's browser, or anything the browser marks cross-site, is refused before it reaches a kill switch
import email.message
kills = []
sys.modules["kalshi_bot"] = types.SimpleNamespace(set_kill=lambda on: kills.append(on) or on)


def post(path, body, **hdr):
    h = D.H.__new__(D.H)
    h.path, h.command, h.request_version, h.requestline, h.client_address = path, "POST", "HTTP/1.0", "POST " + path, ("t", 0)
    m = email.message.Message()
    for k, v in hdr.items():
        m[k.replace("_", "-")] = v
    m["Content-Length"] = str(len(body))
    h.headers, h.rfile, h.wfile = m, io.BytesIO(body), io.BytesIO()
    h.do_POST()
    raw = h.wfile.getvalue()
    return int(raw.split(b" ")[1]), json.loads(raw[raw.index(b"\r\n\r\n") + 4:])


on = b'{"on": true}'
assert post("/api/stale_kalshi/kill", on, Content_Type="text/plain")[0] == 403 and kills == []
assert post("/api/stale_kalshi/kill", b"on=1", Content_Type="application/x-www-form-urlencoded")[0] == 403 and kills == []
assert post("/api/stale_kalshi/kill", on)[0] == 403 and kills == []  # no Content-Type at all
assert post("/api/stale_kalshi/kill", on, Content_Type="application/json", Sec_Fetch_Site="cross-site")[0] == 403 and kills == []
assert post("/api/utr", b'{"source": "x"}', Content_Type="text/plain")[0] == 403
# the page's own request still works (same-origin, JSON), and so does a JSON request with no browser headers (curl)
assert post("/api/stale_kalshi/kill", on, Content_Type="application/json", Sec_Fetch_Site="same-origin") == (200, {"ok": True, "killed": True})
assert post("/api/stale_kalshi/kill", b'{"on": false}', Content_Type="application/json; charset=utf-8") == (200, {"ok": True, "killed": False})
assert kills == [True, False], kills
del sys.modules["kalshi_bot"]

# the page escapes every string from the server as it arrives, so feed text (player and team names, market titles,
# errors) can never become markup or script, and bet-slip links must be https
assert "D[k]=safe(await r.json())" in page
assert "const safe=v=>" in page and "const url=u=>/^https:\\/\\//i.test(u||'')?u:'';" in page
assert "/&(?!(?:amp|lt|gt|quot|#39);)|[<>\"']/g" in page  # esc leaves text it already escaped alone
import re
hrefs = re.findall(r'href="\$\{([^}]*)\}"', page)
assert hrefs and all(x.startswith("url(") for x in hrefs), hrefs
# run the three helpers themselves where node is installed (GitHub's runner has it)
import shutil, subprocess
if shutil.which("node"):
    helpers = "\n".join(l for l in page.splitlines() if l.startswith(("const esc=", "const safe=", "const url=")))
    js = helpers + r"""
const out=[esc(esc("A&M <b> 'x' \"q\"")), esc(null), esc(3), url("javascript:alert(1)"), url(" https://x"), url("https://a.b/c?d=1&e=2"),
  JSON.stringify(safe({"<k>":["a&b",1,null,{x:"<img src=x onerror=alert(1)>"}],n:2.5,t:true,s:"plain"}))];
console.log(JSON.stringify(out));"""
    got = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=60, check=True).stdout)
    assert got == ["A&amp;M &lt;b&gt; &#39;x&#39; &quot;q&quot;", "", "3", "", "", "https://a.b/c?d=1&e=2",
                   '{"&lt;k&gt;":["a&amp;b",1,null,{"x":"&lt;img src=x onerror=alert(1)&gt;"}],"n":2.5,"t":true,"s":"plain"}'], got
else:
    print("node not installed: the page helpers were checked by text only")
print("dashboard tests passed")


# gzip (self-audit 2026-12-20): the page and big JSON answers go gzipped to a browser that asks, plain to everything
# else (health.py, update.sh and curl don't ask); same bytes once unzipped
import gzip
plain_h, plain = raw_get("/")
assert "content-encoding" not in plain_h and f"content-length: {len(plain)}" in plain_h and len(plain) > 2048
gz_h, gz = raw_get("/", Accept_Encoding="gzip, deflate, br")
assert "content-encoding: gzip" in gz_h and "vary: accept-encoding" in gz_h and f"content-length: {len(gz)}" in gz_h
assert gzip.decompress(gz) == plain and len(gz) < len(plain)
assert "content-encoding" not in raw_get("/", Accept_Encoding="gzip;q=0, br")[0]
assert "content-encoding" not in raw_get("/", Accept_Encoding="identity")[0]
small_h, small = raw_get("/api/scratch", Accept_Encoding="gzip")   # under 2 KB: not worth it
assert "content-encoding" not in small_h and json.loads(small)["ok"] is True
assert D._gzip_ok("gzip") and D._gzip_ok("br, GZIP;q=0.5") and not D._gzip_ok("gzip; q=0.0") and not D._gzip_ok(None)
assert not D._gzip_ok("gzip;q=0;x=1") and not D._gzip_ok("gzip;q=0.000;") and D._gzip_ok("gzip;q=0.01")

# no page data inside an inline onclick's JavaScript (self-audit 2026-12-20): the escaping that protects HTML is
# undone by the browser before the handler runs, so a quote in a value would end the string
page = open(D.APP_HTML, encoding="utf-8").read()
assert "onclick=\"logs('${" not in page and 'data-s="${s}" onclick="logs(this.dataset.s)"' in page
assert "go('${s}','${sub}')" not in page and "hasOwnProperty.call(ROUTES,s)" in page
if shutil.which("node"):   # run the page's own nav() on hostile tab values
    nav = next(l.strip() for l in page.splitlines() if l.strip().startswith("const nav=m=>"))
    js = "const ROUTES={stale:{subs:[['live','Live'],['log','Logged']]}};" + nav + r"""
console.log(JSON.stringify(["stale/log","stale/x');alert(1);//","constructor/x","__proto__/y","nope/z","stale",""].map(t=>nav({tab:t}))));"""
    got = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=60, check=True).stdout)
    assert got == ["go('stale','log')", "go('stale','live')", "", "", "", "go('stale','live')", ""], got
print("gzip and onclick OK")

# the NFL props scan and its grader are off unless NFL_SCAN=1 (Thomas, 2026-12-20); /api still answers and says so
assert D.NFL_SCAN is False and D.STATE["off"] is True
main = open(D.__file__, encoding="utf-8").read().split('if __name__ == "__main__":')[1]
gate = main.index("if NFL_SCAN:")
assert gate < main.index("target=worker") and gate < main.index("target=grader"), "worker and grader start only behind NFL_SCAN"
assert strict(get("/api"))["state"]["off"] is True
health = open(os.path.join(os.path.dirname(os.path.dirname(D.__file__)), "deploy", "health.py"), encoding="utf-8").read()
assert 'nfl = s.get("off") or (' in health   # the scan being off on purpose is no fault (what the check says: test_quiet_failures.py)
print("nfl scan off OK")

# the tennis paper logs are off unless TENNIS_LOGS=1 (Thomas, 2026-12-22): no job thread starts, the saved results
# still read, and the Kalshi big-order tracker's service starts, says so and stops for good
import tempfile, threading
os.environ.pop("TENNIS_LOGS", None)
import tennis as TN
assert TN.TENNIS_LOGS is False and TN.STATE["off"] is True
TN.worker = lambda: (_ for _ in ()).throw(AssertionError("a tennis job started"))
before = threading.active_count()
TN.start()
assert threading.active_count() == before
t = strict(get("/api/tennis"))
assert t["off"] is True and t["running"] is None and "lowtier" in t and "tour" in t
assert strict(get("/api/tennis_results"))["available"] is True
root = os.path.dirname(os.path.dirname(D.__file__))
with tempfile.TemporaryDirectory() as tdir:
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import kalshi_tracker as K, os; d = sys.argv[2]\n"
            "K.CSV, K.LOG, K.PID = (os.path.join(d, x) for x in ('t.csv', 't.log', 't.pid'))\n"
            "K.Tracker = None\nsys.argv = ['kalshi_tracker.py']\nK.main()")
    env = {k: v for k, v in os.environ.items() if k != "TENNIS_LOGS"}
    r = subprocess.run([sys.executable, "-c", code, os.path.join(root, "Model", "tennis-longshots"), tdir], env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "off (Thomas" in open(os.path.join(tdir, "t.log")).read(), r.stderr
    r = subprocess.run([sys.executable, "-c", code, os.path.join(root, "Model", "tennis-longshots"), tdir],
                       env=dict(env, TENNIS_LOGS="1"), capture_output=True, text=True, timeout=60)
    assert r.returncode != 0 and "NoneType" in r.stderr   # switched on it goes on to build its tracker (none here)
unit = open(os.path.join(root, "deploy", "systemd", "kalshi-tracker.service"), encoding="utf-8").read()
assert "Restart=on-failure" in unit and "Restart=always" not in unit   # "always" would start it again every 10 s
print("tennis logs off OK")
