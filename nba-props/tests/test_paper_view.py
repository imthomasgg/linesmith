"""Plain-script test: the dashboard view of the 3s paper test works with no data and with a small results folder."""
import os, sys, json, tempfile
D = tempfile.mkdtemp()
os.environ["NBA_DATA"] = D
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import paper_view


def test_empty():
    v = paper_view.view()
    assert v["rows"] == [] and v["credits_used"] == 0 and v["summary"] is None


def test_with_results():
    p = os.path.join(D, "paper"); os.makedirs(p, exist_ok=True)
    open(os.path.join(p, "paper_spent.txt"), "w").write("140")
    json.dump({"bets": 1, "flat_units": 0.9}, open(os.path.join(p, "paper_summary.json"), "w"))
    open(os.path.join(p, "paper_bets.csv"), "w").write("date,name,side,point,best_dec,win,pnl_best\n2026-12-11,A B,Under,2.5,1.9,1,0.9\n")
    v = paper_view.view()
    assert v["credits_used"] == 140 and v["rows"][0]["pnl_best"] == 0.9 and v["rows"][0]["name"] == "A B"
    assert [x["key"] for x in v["variants"]] == ["blend25", "calib"] and v["variants"][1]["rows"] == []
    assert v["variants"][0]["curve"] == [0.9] and v["variants"][1]["curve"] == []


def test_curve_past_row_cap():
    """The Cumulative units chart covers every settled bet, oldest first, not just the 200 rows shown (2026-12-21)."""
    p = os.path.join(D, "paper"); os.makedirs(p, exist_ok=True)
    lines = [f"2026-12-{10 + i // 100:02d},P{i},Over,2.5,2.0,{i % 2},{1.0 if i % 2 else -1.0}" for i in range(250)]
    open(os.path.join(p, "paper_bets.csv"), "w").write("date,name,side,point,best_dec,win,pnl_best\n" + "\n".join(lines[::-1]) + "\n2026-12-13,Open,Over,2.5,2.0,,\n")
    v = paper_view.view()["variants"][0]
    assert len(v["rows"]) == 200 and len(v["curve"]) == 250 and sum(v["curve"]) == 0, len(v["curve"])
    assert v["rows"][0]["date"] == "2026-12-13"


if __name__ == "__main__":
    for name, f in list(globals().items()):
        if name.startswith("test_"):
            f(); print("ok", name)
