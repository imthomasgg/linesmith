"""Current Elo rating for every player, for display on the dashboard only (not used for picks, flags or filters).

Same model as analysis/elo_seeded.py with its tuned settings: seeded from the Sackmann archive (2023 to June 2026),
continued on OddsPapi results from the cached fixtures, K = 1.0 x 250/(n+5)^0.4, newcomers start at the 25th
percentile of 2026 archive ratings for their tier. No API calls: it only reads local files.

  python analysis/elo_current.py      writes tracking/elo_current.csv  (g, key, elo, matches)
"""
import csv, os, sys, time
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import elo as base
import elo_seeded as S

C, PCT = 1.0, 25  # tuned in elo_seeded.py (out/elo_seeded.md)
OUTFILE = os.path.join(os.path.dirname(HERE), "tracking", "elo_current.csv")


def build():
    arch = S.load_archive()
    R, N, pool = S.seed(arch, C)
    st = S.starts(R, pool, PCT)
    R, N = dict(R), defaultdict(int, N)
    ms = base.build_matches()
    for m in ms:
        ka, kb = (m["g"], m["a"]), (m["g"], m["b"])
        for k in (ka, kb):
            if k not in R:
                R[k] = st.get(m["cat"], 1500.0)
        pa = 1 / (1 + 10 ** ((R[kb] - R[ka]) / 400))
        s = 1.0 if m["w"] == 0 else 0.0
        R[ka] += S.kf(C, N[ka]) * (s - pa)
        R[kb] -= S.kf(C, N[kb]) * (s - pa)
        N[ka] += 1; N[kb] += 1
    return R, N, len(arch), len(ms), (ms[-1]["t"][:10] if ms else "")


def main():
    t0 = time.time()
    R, N, n_arch, n_ms, last = build()
    tmp = OUTFILE + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["g", "key", "elo", "matches"])
        for (g, k), r in sorted(R.items()):
            w.writerow([g, k, round(r), N[(g, k)]])
    os.replace(tmp, OUTFILE)
    print(f"elo_current: {len(R)} players from {n_arch} archive + {n_ms} OddsPapi results (to {last}) in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
