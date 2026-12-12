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


if __name__ == "__main__":
    for name, f in list(globals().items()):
        if name.startswith("test_"):
            f(); print("ok", name)
