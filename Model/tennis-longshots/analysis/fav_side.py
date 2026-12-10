"""Item 3: the favourite's side of the backtest longshots (dog +500 or longer at entry).
Uses FanDuel entry/close prices for both players from lowtier_hist_cache.jsonl (no API calls).
Writes out/fav_side.md and out/fav_side.csv."""
import csv, os
from collections import defaultdict
from common import OUT, backtest_rows, band, hist_cache, md_table, american


def main():
    H = hist_cache()
    rows = []
    for r in backtest_rows():
        h = H.get(r["match_id"]) or {}
        e, c, p = h.get("entry"), h.get("close"), h.get("pin_close")
        if not e or None in e:
            continue
        dog = 0 if e[0] > e[1] else 1
        fav = 1 - dog
        fe = e[fav]
        fc = c[fav] if c and c[fav] else None
        won = r["result"] == "fav_won"
        x = {"match_id": r["match_id"], "commence": r["commence"], "tier": r["tier"], "band": band(r["dog_price"]),
             "fav_entry": fe, "fav_close": fc, "won": won,
             "pin_fair_fav": None}
        if p and None not in p:
            x["pin_fair_fav"] = (1 / p[fav]) / (1 / p[0] + 1 / p[1])
        # no-vig entry probability from FanDuel's two prices
        x["fd_fair_fav"] = (1 / e[fav]) / (1 / e[0] + 1 / e[1])
        rows.append(x)

    def summ(rs):
        n = len(rs)
        if not n:
            return None
        wins = sum(r["won"] for r in rs)
        imp = sum(1 / r["fav_entry"] for r in rs) / n
        fair = sum(r["fd_fair_fav"] for r in rs) / n
        roi_e = sum((r["fav_entry"] - 1) if r["won"] else -1 for r in rs) / n
        rc = [r for r in rs if r["fav_close"]]
        roi_c = sum((r["fav_close"] - 1) if r["won"] else -1 for r in rc) / len(rc) if rc else None
        clv = [100 * (1 / r["fav_close"] - 1 / r["fav_entry"]) for r in rc]
        beat = sum(1 for v in clv if v > 0)
        return [n, f"{100 * wins / n:.2f}%", f"{100 * imp:.2f}%", f"{100 * fair:.2f}%",
                f"{100 * roi_e:+.2f}%", f"{100 * roi_c:+.2f}%" if roi_c is not None else "",
                f"{sum(clv) / len(clv):+.2f}" if clv else "", f"{100 * beat / len(clv):.0f}%" if clv else "", n - wins]

    groups = [("all", rows)]
    groups += [(f"dog {b}", [r for r in rows if r["band"] == b]) for b in ["+500-700", "+701-1000", "+1001-1500", "+1500 up"]]
    groups += [(f"tier {t}", [r for r in rows if r["tier"] == t]) for t in sorted({r["tier"] for r in rows})]
    hdr = ["group", "n", "fav won", "implied (FD, with vig)", "FD no-vig", "flat ROI at entry", "flat ROI at close",
           "avg CLV pts (+ = fav shortened)", "beat close", "fav losses"]
    table = [[g] + s for g, rs in groups if (s := summ(rs))]
    md = "## 3. Favourite side of the backtest longshots\n\n" + md_table(hdr, table)
    md += ("\nFavourite = the other side of each backtest longshot (dog +500 or longer, FanDuel 12 h before start). "
           "Flat ROI = 1 unit on the favourite at that price. CLV pts = close implied % minus entry implied %.\n")
    open(os.path.join(OUT, "fav_side.md"), "w", encoding="utf-8").write(md)
    with open(os.path.join(OUT, "fav_side.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    print(md)


if __name__ == "__main__":
    main()
