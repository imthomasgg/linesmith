"""One dry cycle of the two Kalshi temperature paper tests against the live public feeds, in a temp folder: nothing
under tracking/ is read or written, nothing is posted, no orders (there are none to place anyway).

    python research/kalshi_temp/dry_run.py [--watch]     (--watch also takes the new-series baseline: one 23 MB read)

Prints each open event's model against Kalshi's quotes and the paper quotes / taker entries the cycle would log."""
import json, os, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "stale-lines"))
os.environ["KALSHI_NEW_DIGEST"] = "0"
import stale_lines as S
S.TRACK = tempfile.mkdtemp(prefix="kalshi_temp_dry_")
S.LOG = os.path.join(S.TRACK, "log")
import kalshi_temp as T
import kalshi_temp_mm as M
import kalshi_new_series as W
T.CAL_FILE = os.path.join(S.TRACK, "cal.json")
for mod, names in ((M, ("FILLS", "ACTIONS", "STATE_FILE", "KILL", "EXTRA_FILE")), (W, ("LOG_CSV", "TAKES", "STATE_FILE"))):
    for n in names:
        setattr(mod, n, os.path.join(S.TRACK, mod.__name__ + "_" + n))

print("cycle:", json.dumps(M.run()))
v = M.view()
print("data:", json.dumps(v["data"]), "| counts:", json.dumps(v["counts"]), "| rewards programs:", v["rewards"]["programs"])
for e in v["events"]:
    print(f"{e['event']:24s} {e['city']:10s} {e['kind']:4s} mu {e['mu']} sigma {e['sigma']} lead {e['lead_h']} h, "
          f"seen {e['obs']}" + (f"  NO PRICE: {e['skip']}" if e["skip"] else ""))
    for b in e["bands"]:
        if b["fair"] is not None and (b["fair"] >= 0.02 or b["our_yes"] or b["our_no"]):
            print(f"    {b['band']:12s} fair {b['fair']:.2f}  kalshi {b['yes_bid']} / {b['yes_ask']}  "
                  f"our yes {b['our_yes']} no {b['our_no']}")
if "--watch" in sys.argv:
    print("watch: new", W.watch(M.clock()), json.dumps(W.STATE))
    for r in W.load().values():
        print("   ", r["ticker"], "|", r["title"], "|", r["why"], "|", r["model"], "| markets", r.get("markets"), "open", r.get("open_markets"))
print("taker entries:", W.price(M.clock()), "signals seen:", W.STATE["signals"])
for r in W.load(W.TAKES, "id").values():
    print("   ", r["ticker"], r["side"], "at", r["price"], "fair", r["fair"], "net edge", r["net_edge"], "qty", r["qty"], "of", r["shown"])
print("log:", open(S.LOG).read()[-1500:] if os.path.exists(S.LOG) else "(empty)")
