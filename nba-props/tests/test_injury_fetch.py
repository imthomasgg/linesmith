"""Plain-script test (run: python nba-props/tests/test_injury_fetch.py). No network: the CDN and pdfplumber are faked."""
import os, sys, json, types, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from nbaprops import injury_fetch as F

F.PAUSE = 0
F.time = types.SimpleNamespace(sleep=lambda s: None)


class _Pdf:
    pages = [types.SimpleNamespace(extract_text=lambda: "Injury Report: 01/18/24 06:30 PM")]
    def __enter__(self): return self
    def __exit__(self, *a): pass


sys.modules["pdfplumber"] = types.SimpleNamespace(open=lambda f: _Pdf())


def cdn(down):
    """Reports exist under the new-style names (06_30PM); `down` names time out."""
    def get(url):
        name = url.rsplit("/", 1)[1]
        if url == F.KNOWN:
            return 200, b"%PDF"
        if name in down:
            return None, b""
        return (200, b"%PDF") if name.count("_") == 3 else (403, b"")
    return get


def test_unreachable_report_retried_next_run(tmp):
    out = os.path.join(tmp, "rep.jsonl")
    F._get = cdn({"Injury-Report_2024-01-18_06_30PM.pdf"})
    F.fetch(["2024-01-18"], out, log=lambda s: None)
    # the 6:30 PM report timed out: the day must not be marked done, or that report is never fetched
    assert not os.path.exists(out + ".done") or "2024-01-18" not in open(out + ".done").read().split()
    F._get = cdn(set())
    F.fetch(["2024-01-18"], out, log=lambda s: None)
    assert "2024-01-18" in open(out + ".done").read().split()
    assert "18:30" in {json.loads(line)["slot_et"] for line in open(out)}


def test_day_done_when_every_slot_answered(tmp):
    out = os.path.join(tmp, "rep.jsonl")
    F._get = cdn(set())
    n_days, n_rep, blocked = F.fetch(["2024-01-18"], out, log=lambda s: None)
    assert (n_days, n_rep, blocked) == (1, len(F.SLOTS), False)


if __name__ == "__main__":
    for name, f in list(globals().items()):
        if name.startswith("test_"):
            with tempfile.TemporaryDirectory() as tmp:
                f(tmp)
            print("ok", name)
