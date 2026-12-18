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

print("dashboard tests passed")
