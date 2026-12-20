"""Offline test for the dashboard's /api answers: strict JSON only (NaN / Infinity from pandas averages become null,
because the browser's JSON.parse rejects them and the whole tab would fail). Fake tracker modules, no network."""
import io, json, math, os, sys, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dashboard as D


def get(path):
    h = D.H.__new__(D.H)
    h.path, h.command, h.request_version, h.requestline, h.client_address = path, "GET", "HTTP/1.0", "GET " + path, ("t", 0)
    h.wfile = io.BytesIO()
    h.do_GET()
    raw = h.wfile.getvalue()
    return raw[raw.index(b"\r\n\r\n") + 4:]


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

# the two Kalshi paper tests added 2026-12-18 answer on their own paths (not the older /api/kalshi tracker's)
sys.modules["kalshi_temp_mm"] = types.SimpleNamespace(view=lambda: {"paper": True, "all": {"per_contract": nan}, "who": "temp"})
sys.modules["kalshi_new_series"] = types.SimpleNamespace(view=lambda: {"paper": True, "taker": {"per_contract": inf}, "who": "new"})
sys.modules["kalshi_maker_paper"] = types.SimpleNamespace(view=lambda: {"who": "maker"})
assert strict(get("/api/kalshi_temp")) == {"paper": True, "all": {"per_contract": None}, "who": "temp"}
assert strict(get("/api/kalshi_new")) == {"paper": True, "taker": {"per_contract": None}, "who": "new"}
assert strict(get("/api/kalshi_maker")) == {"who": "maker"}
sys.modules["kalshi_temp_mm"] = types.SimpleNamespace(view=boom)
assert strict(get("/api/kalshi_temp")) == {"error": "RuntimeError: csv locked"}
for name in ("kalshi_temp_mm", "kalshi_new_series", "kalshi_maker_paper"):
    del sys.modules[name]
# the page has the Kalshi section and asks those paths
page = open(os.path.join(os.path.dirname(D.__file__), "app.html"), encoding="utf-8").read()
for need in ("kt:'/api/kalshi_temp'", "kn:'/api/kalshi_new'", "function ktemp()", "function knew()", "ktemp:['kt']", "knew:['kn']", "const kbar=", "kbar(V,'fills')", "kbar(V,'trades')"):
    assert need in page, need

# the tennis retirement logger (2026-12-20) answers on its own path, not /api/tennis's or /api/tennis_results's, and
# its tab sits in the section that used to be called Kalshi and is now Prediction markets
sys.modules["tennis_retire_log"] = types.SimpleNamespace(view=lambda: {"read_only": True, "retired": {"feed_lag": nan}, "who": "retire"})
assert strict(get("/api/tennis_retire")) == {"read_only": True, "retired": {"feed_lag": None}, "who": "retire"}
sys.modules["tennis_retire_log"] = types.SimpleNamespace(view=boom)
assert strict(get("/api/tennis_retire")) == {"error": "RuntimeError: csv locked"}
del sys.modules["tennis_retire_log"]
for need in ("kalshi:{label:'Prediction markets'", "['retire','Tennis retirements']", "tr:'/api/tennis_retire'", "retire:['tr']",
             "function retire()", "retire,scratch",
             # matches only Polymarket US lists (UTR) are shown apart from the ones clocked against Kalshi
             "U=v.pm_only||{}", "x.venue==='polymarket'", "'polymarket score':\"Polymarket's scoreboard\"", "UTR in play on Polymarket US only"):
    assert need in page, need
assert "label:'Kalshi'" not in page


# ---- security (self-audit 2026-12-19)
# the write endpoints take JSON from the dashboard's own page only: a plain form POST that a web page elsewhere could send
# through Thomas's browser, or anything the browser marks cross-site, is refused before it reaches a kill switch
import email.message
kills = []
sys.modules["kalshi_maker_paper"] = types.SimpleNamespace(set_kill=lambda on: kills.append(on) or on)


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
assert post("/api/kalshi_maker/kill", on, Content_Type="text/plain")[0] == 403 and kills == []
assert post("/api/kalshi_maker/kill", b"on=1", Content_Type="application/x-www-form-urlencoded")[0] == 403 and kills == []
assert post("/api/kalshi_maker/kill", on)[0] == 403 and kills == []  # no Content-Type at all
assert post("/api/kalshi_maker/kill", on, Content_Type="application/json", Sec_Fetch_Site="cross-site")[0] == 403 and kills == []
assert post("/api/utr", b'{"source": "x"}', Content_Type="text/plain")[0] == 403
# the page's own request still works (same-origin, JSON), and so does a JSON request with no browser headers (curl)
assert post("/api/kalshi_maker/kill", on, Content_Type="application/json", Sec_Fetch_Site="same-origin") == (200, {"ok": True, "killed": True})
# the Polymarket US key box (2026-12-20): the key goes to pmus_stream.save_key and only "a key is saved" comes back;
# the same from-this-page-only rule applies, and an error never repeats what was typed
saved = []
ks = {"set": True, "saved_at": "2026-12-20T07:00:00Z", "id_tail": "950e"}
def _save(kid, sec):
    if not sec:
        raise ValueError("That does not look like a Polymarket US secret key. Copy the whole Secret Key.")
    saved.append((kid, sec))
    return ks
sys.modules["pmus_stream"] = types.SimpleNamespace(save_key=_save, clear_key=lambda: saved.append("clear") or dict(ks, set=False))
body = b'{"key_id": "my-key-id", "secret": "c2VjcmV0"}'
assert post("/api/tennis_retire/key", body, Content_Type="text/plain")[0] == 403 and saved == []
assert post("/api/tennis_retire/key", body, Content_Type="application/json", Sec_Fetch_Site="cross-site")[0] == 403 and saved == []
code, ans = post("/api/tennis_retire/key", body, Content_Type="application/json", Sec_Fetch_Site="same-origin")
assert (code, ans) == (200, {"ok": True, "key": ks}) and saved == [("my-key-id", "c2VjcmV0")]
assert "c2VjcmV0" not in json.dumps(ans) and "my-key-id" not in json.dumps(ans)
code, ans = post("/api/tennis_retire/key", b'{"key_id": "my-key-id", "secret": ""}', Content_Type="application/json")
assert code == 400 and ans == {"ok": False, "error": "That does not look like a Polymarket US secret key. Copy the whole Secret Key."}
code, ans = post("/api/tennis_retire/key", b'{"key_id": "my-key-id", "secret": "c2Vj', Content_Type="application/json")
assert code == 400 and ans == {"ok": False, "error": "Could not read that. Try again."} and len(saved) == 1
assert post("/api/tennis_retire/key", b'{"clear": true}', Content_Type="application/json") == (200, {"ok": True, "key": dict(ks, set=False)})
assert saved[-1] == "clear"
del sys.modules["pmus_stream"]
for need in ("fetch('/api/tennis_retire/key',{method:'POST'", 'id="pksec" type="password"', "function pksave()", "function pkclear()",
             "Nothing in Linesmith can place an order with it."):
    assert need in page, need
assert post("/api/kalshi_maker/kill", b'{"on": false}', Content_Type="application/json; charset=utf-8") == (200, {"ok": True, "killed": False})
assert kills == [True, False], kills
del sys.modules["kalshi_maker_paper"]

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
