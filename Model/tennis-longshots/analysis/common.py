"""Shared loaders for the research scripts. Read-only: uses cached files in ../tracking only."""
import csv, glob, json, os, sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TRACK = os.path.join(ROOT, "tracking")
OUT = os.path.join(HERE, "out")
os.makedirs(OUT, exist_ok=True)

BANDS = [("+500-700", 500, 700), ("+701-1000", 701, 1000), ("+1001-1500", 1001, 1500), ("+1500 up", 1501, 10 ** 6)]


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def american(dec):
    return round((dec - 1) * 100) if dec >= 2 else round(-100 / (dec - 1))


def dec_from_american(a):
    a = float(a)
    return 1 + a / 100 if a > 0 else 1 + 100 / abs(a)


def band(dog_american):
    a = float(dog_american)
    for name, lo, hi in BANDS:
        if lo <= a <= hi:
            return name
    return None


def hist_cache():
    d = {}
    for line in open(os.path.join(TRACK, "lowtier_hist_cache.jsonl"), encoding="utf-8"):
        try:
            r = json.loads(line); d[r["id"]] = r
        except Exception:
            pass
    return d


def backtest_rows():
    """Backtest longshots from both backtests (dedup by match id), each with its source file."""
    seen = {}
    for fn in sorted(glob.glob(os.path.join(TRACK, "lowtier_backtest*.csv"))):
        for r in csv.DictReader(open(fn, encoding="utf-8")):
            if r.get("result") in ("dog_won", "fav_won"):
                r["_file"] = os.path.basename(fn)
                seen.setdefault(r["match_id"], r)
    return sorted(seen.values(), key=lambda r: r["commence"])


def fixtures():
    """All cached fixtures (both backtests + live cache), dedup by id."""
    out = {}
    for fn in glob.glob(os.path.join(TRACK, "bt_fixtures_*.json")):
        for f in json.load(open(fn, encoding="utf-8")):
            out[f["fixtureId"]] = f
    p = os.path.join(TRACK, "fixtures_cache.json")
    if os.path.exists(p):
        for f in json.load(open(p, encoding="utf-8")).get("fixtures", []):
            out.setdefault(f["fixtureId"], f)
    return out


def md_table(headers, rows):
    s = "| " + " | ".join(headers) + " |\n|" + "|".join("---" for _ in headers) + "|\n"
    for r in rows:
        s += "| " + " | ".join("" if v is None else str(v) for v in r) + " |\n"
    return s
