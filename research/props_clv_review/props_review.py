"""READ-ONLY second review of the stale-lines props pipeline (closing price, CLV, grading, matching).
It writes nothing under /srv/linesmith.
  python props_review.py            on the server, plan only: inventory and the credit cost of the history pull
  python props_review.py --go       on the server, everything: pulls every game's props 1 minute before its start from
                                    the Odds API history (cached under /tmp/props_review_cache), re-grades from ESPN
  python props_review.py --server   on the server, no Odds API key and no credits: inventory, a compact copy of the
                                    prop rows (each line with a checksum), the ESPN re-grade and the shadow test
  python props_review.py --import FILE --go
                                    anywhere with ODDS_API_KEY: the history check on the rows copied by --server"""
import csv, hashlib, json, math, os, sys, time, traceback, urllib.error, urllib.parse, urllib.request, zlib
from collections import defaultdict
from datetime import datetime, timezone

sys.dont_write_bytecode = True
R = os.environ.get("LINESMITH", "/srv/linesmith")
sys.path.insert(0, os.path.join(R, "stale-lines"))
import stale_lines as S

MAX_CREDITS = 4000
CACHE = "/tmp/props_review_cache"
SK = {"NBA": "basketball_nba", "NHL": "icehockey_nhl", "NFL": "americanfootball_nfl"}
BOOKS = "fanduel,draftkings,fanatics,pinnacle,novig"
fair1 = S.fair1
NOW = time.time()

# ---- copied unchanged from pull request 74 (stale_lines.py at 3c4b0a2): the fix under review
PROP_DISP = {("NBA", "player_points"): 2.7, ("NBA", "player_rebounds"): 1.2, ("NBA", "player_assists"): 1.15,
             ("NBA", "player_threes"): 1.1,
             ("NFL", "player_pass_yds"): 24.0, ("NFL", "player_pass_attempts"): 2.5, ("NFL", "player_pass_completions"): 1.8,
             ("NFL", "player_pass_tds"): 1.0, ("NFL", "player_rush_yds"): 18.0, ("NFL", "player_reception_yds"): 20.0,
             ("NFL", "player_receptions"): 1.1, ("NFL", "player_rush_reception_yds"): 20.0,
             ("NHL", "player_shots_on_goal"): 1.1, ("NHL", "player_points"): 1.0, ("NHL", "player_assists"): 1.0,
             ("NHL", "player_total_saves"): 1.4, ("NHL", "player_blocked_shots"): 1.2}


def p_over(mu, line, phi):
    """P(stat > line) for a count with mean mu and variance phi * mu (negative binomial; Poisson when phi <= 1).
    A whole-number line gives P(over | no push), as a devigged two-way price does."""
    import math
    k = math.floor(line)
    if phi <= 1.0001:
        pm, step = math.exp(-mu), lambda j, pm: pm * mu / (j + 1)
    else:
        p, r = 1 / phi, mu / (phi - 1)
        pm, step = p ** r, lambda j, pm: pm * (j + r) / (j + 1) * (1 - p)
    cdf = 0.0
    for j in range(k + 1):
        cdf += pm
        if j < k:
            pm = step(j, pm)
    over = max(0.0, 1 - cdf)
    if line == k:  # push possible: cdf includes P(X = k) = pm
        return over / max(1e-12, 1 - pm)
    return over


def shift_fair(p0, l0, l1, phi):
    """Fair chance of over l1, given a fair chance p0 of over l0 for the same player and stat: the mean that prices
    l0 at p0 (variance phi x mean), read at l1. None at the extremes."""
    if l0 == l1:
        return p0
    if not 0.002 < p0 < 0.998:
        return None
    lo, hi = 1e-3, max(150.0, 3 * max(l0, l1) + 10)
    for _ in range(80):  # P(over l0) rises with the mean: bisect for the mean that prices l0 at p0
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if p_over(mid, l0, phi) < p0 else (lo, mid)
    return p_over((lo + hi) / 2, l1, phi)


def prop_close(q, key, sport):
    """(fair chance of a prop pick, the sharp's line it was read at) once the sharp no longer quotes our number: its
    nearest two-way line for the same player and stat, moved to ours (shift_fair). (None, None) if there is none."""
    mkt, player, pick, pt = key
    phi = PROP_DISP.get((sport, mkt))
    if phi is None or pt is None or pick not in ("Over", "Under"):
        return None, None
    near = sorted((k for k in q or {} if k[0] == mkt and k[1] == player and k[2] == "Over" and k[3] is not None),
                  key=lambda k: (abs(k[3] - pt), k[3]))
    for k in near:
        f = fair1(q, k)
        if f is not None:
            o = shift_fair(f, k[3], pt, phi)
            return (None, None) if o is None else (o if pick == "Over" else 1 - o, k[3])
    return None, None



def f_(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return None if x != x else x


def avg(xs, nd=2):
    xs = [x for x in xs if x is not None]
    return f"{sum(xs) / len(xs):+.{nd}f}" if xs else "-"


def beat(xs):
    xs = [x for x in xs if x is not None]
    return f"{100 * sum(x > 0 for x in xs) / len(xs):.0f}%" if xs else "-"


def se(xs):
    xs = [x for x in xs if x is not None]
    if len(xs) < 2:
        return "-"
    m = sum(xs) / len(xs)
    return f"{(sum((x - m) ** 2 for x in xs) / (len(xs) - 1)) ** 0.5 / len(xs) ** 0.5:.2f}"


def section(title):
    print(f"\n===== {title} =====")


def api_key():
    key = os.environ.get("ODDS_API_KEY")
    if not key:
        try:
            for line in open("/etc/linesmith.env"):
                if line.startswith("ODDS_API_KEY="):
                    key = line.split("=", 1)[1].strip().strip('"').strip("'")
        except OSError:
            pass
    return key


USED = [0]


def hist(sk, eid, markets, at):
    """The Odds API's historical snapshot of one event's props at or just before `at` (cached)."""
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, f"{eid}_{int(at)}_{'-'.join(sorted(markets))}.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    key = api_key()
    u = (f"https://api.the-odds-api.com/v4/historical/sports/{sk}/events/{eid}/odds?" + urllib.parse.urlencode(
        {"apiKey": key, "bookmakers": BOOKS, "markets": ",".join(sorted(markets)), "oddsFormat": "american",
         "date": datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}))
    try:
        with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "linesmith-server"}), timeout=30) as r:
            d = json.loads(r.read())
            USED[0] += int(float(r.headers.get("x-requests-last") or 0))
    except Exception as e:
        print("  pull failed", sk, eid[:8], type(e).__name__, str(e)[:100].replace(key or "-", "KEY"))
        return None
    with open(path, "w", encoding="utf-8") as f:
        json.dump(d, f)
    time.sleep(0.25)
    return d


ESPN_CACHE = {}


def espn(path, league):
    k = (league, path)
    if k in ESPN_CACHE:
        return ESPN_CACHE[k]
    out = None
    for h in ("https://site.web.api.espn.com", "https://site.api.espn.com"):
        try:
            req = urllib.request.Request(h + f"/apis/site/v2/sports/{league}" + path,
                                         headers={"User-Agent": "Mozilla/5.0 (linesmith)"})
            with urllib.request.urlopen(req, timeout=30) as r:
                out = json.load(r)
            break
        except Exception:
            continue
    ESPN_CACHE[k] = out
    return out


def summary_of(r):
    """ESPN's summary of a row's game (same lookup as stale_lines.box), or None; plus whether it is final."""
    league = S.prop_cfg(r["sport"])["espn"]
    away, home = r["game"].split(" @ ")
    day = datetime.fromtimestamp(S.ts(r["commence"]) - 8 * 3600, timezone.utc).strftime("%Y%m%d")
    sb = espn(f"/scoreboard?dates={day}", league)
    for e in (sb or {}).get("events", []):
        t = {c["homeAway"]: S.nick(c["team"]["displayName"]) for c in e["competitions"][0]["competitors"]}
        if t.get("home") != S.nick(home) or t.get("away") != S.nick(away):
            continue
        if not e["status"]["type"].get("completed"):
            return None, "not final"
        return espn(f"/summary?event={e['id']}", league), "final"
    return None, "game not found on ESPN" if sb else "no scoreboard"


def athletes(s):
    """[(display name, group name, didNotPlay, stats list, labels)] of a summary."""
    out = []
    for team in (s or {}).get("boxscore", {}).get("players", []):
        for st in team.get("statistics", []):
            for a in st.get("athletes", []):
                out.append((a["athlete"]["displayName"], st.get("name") or "", bool(a.get("didNotPlay")),
                            a.get("stats") or [], [str(x) for x in (st.get("labels") or st.get("names") or [])]))
    return out


def box_of(s):
    """stale_lines.box()'s parsing, on a summary already fetched (kept in step with the server's own code)."""
    out = {}
    for team in (s or {}).get("boxscore", {}).get("players", []):
        for st in team.get("statistics", []):
            lab = [str(x).upper() for x in (st.get("labels") or st.get("names") or [])]
            for a in st.get("athletes", []):
                v = a.get("stats") or []
                nm = S.norm(a["athlete"]["displayName"])
                if a.get("didNotPlay") or not v:
                    out.setdefault(nm, {}); continue
                d = out.setdefault(nm, {})
                for k, x in zip(lab, v):
                    try:
                        d[k] = float(str(x).split("-")[0])
                    except ValueError:
                        pass
                for k, x in zip(st.get("keys") or [], v):
                    for kk, xx in zip(k.split("/"), str(x).split("/")):
                        try:
                            d[f"{st.get('name')}.{kk}"] = float(xx)
                        except ValueError:
                            pass
                if "PTS" not in d and "G" in d and "A" in d:
                    d["PTS"] = d["G"] + d["A"]
                if "rushing.rushingYards" in d or "receiving.receivingYards" in d:
                    d["RUSHREC"] = d.get("rushing.rushingYards", 0.0) + d.get("receiving.receivingYards", 0.0)
    return out


def short(r):
    return (f"{r['sport']:3s} {S.MKT.get(r['market'], r['market'])[:13]:13s} {r['player'][:20]:20s} {r['pick'][:5]:5s} "
            f"{r['point']:>5s} {int(float(r['price'])):+5d} {r['book'][:4]:4s}")


def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def mins_frozen(r):
    return (S.ts(r["commence"]) - S.ts(r["close_at"])) / 60 if r.get("close_at") else None


MK = {"player_points": "pts", "player_rebounds": "reb", "player_assists": "ast", "player_threes": "3s",
      "player_pass_yds": "pyd", "player_pass_attempts": "pat", "player_pass_completions": "pcm", "player_pass_tds": "ptd",
      "player_rush_yds": "ryd", "player_reception_yds": "cyd", "player_receptions": "rec",
      "player_rush_reception_yds": "rry", "player_shots_on_goal": "sog", "player_total_saves": "sv",
      "player_blocked_shots": "bs"}  # "pts" / "ast" are NHL points / assists too: the sport is on the event line
RES = {"win": "w", "loss": "l", "push": "p", "void": "v", "no result": "n", "": "o"}


def crc(s):
    return f"{zlib.crc32(s.encode()) & 0xffffff:06x}"


def export(wc):
    """The prop rows as short lines, each ending in a checksum of the line, so a copy can be verified."""
    evs = {}
    for r in wc:
        evs.setdefault(r["event_id"], (len(evs), r["sport"], r["commence"]))
    lines = [f"e|{i}|{sp}|{eid}|{com}" for eid, (i, sp, com) in evs.items()]
    for r in wc:
        c = S.ts(r["commence"])
        cf = json.loads(r.get("confirm") or "{}")
        lines.append("|".join(str(x) for x in (
            "r", evs[r["event_id"]][0], MK.get(r["market"], r["market"]), r["player"], r["pick"][0], r["point"], r["book"][0],
            int(float(r["price"])), r["fair"], r["ev"], int(c - S.ts(r["first_seen"])), int(c - S.ts(r["close_at"])),
            r["close_fair"], r["clv"], RES.get(r.get("result") or "", "?"), r.get("actual", ""),
            "".join(sorted(k[0] for k, v in cf.items() if v > 0)))))
    print(f"--- rows: {len(lines)} lines, sha {hashlib.sha256(chr(10).join(lines).encode()).hexdigest()[:12]} ---")
    for s in lines:
        print(f"{s}|{crc(s)}")
    print("--- end rows ---")


def load_import(path):
    """Rows from an export() copy; a line whose checksum doesn't match is reported and left out."""
    evs, rows, bad, body = {}, [], [], []
    rmk = {}
    for k, v in MK.items():
        rmk.setdefault(v, []).append(k)
    res = {v: k for k, v in RES.items()}
    books = {"d": "draftkings", "f": "fanatics"}
    for n, line in enumerate(open(path, encoding="utf-8"), 1):
        line = line.rstrip("\n").strip()
        if not line or line[:2] not in ("e|", "r|"):
            continue
        s, _, c = line.rpartition("|")
        if crc(s) != c:
            bad.append((n, line)); continue
        body.append(s)
        p = s.split("|")
        if p[0] == "e":
            evs[p[1]] = (p[2], p[3], p[4])
            continue
        sport, eid, com = evs[p[1]]
        mkt = next(m for m in rmk[p[2]] if (sport, m) in PROP_DISP)
        c0 = S.ts(com)
        price = float(p[7])
        result = res[p[14]]
        rows.append({"id": f"{eid}|{p[6]}|{mkt}|{p[3]}|{p[4]}|{p[5]}", "sport": sport, "kind": "prop", "event_id": eid,
                     "game": "", "commence": com, "market": mkt, "player": p[3], "pick": {"O": "Over", "U": "Under"}[p[4]],
                     "point": p[5], "book": books.get(p[6], p[6]), "price": p[7], "fair": p[8], "ev": p[9],
                     "first_seen": S.iso(c0 - int(p[10])), "close_at": S.iso(c0 - int(p[11])), "close_fair": p[12],
                     "clv": p[13], "result": result, "actual": p[15],
                     "profit": {"win": round(S.dec(price) - 1, 4), "loss": -1.0, "push": 0.0}.get(result, ""),
                     "confirm": json.dumps({{"n": "novig", "p": "pinnacle"}[x]: 1.0 for x in p[16]})})
    print(f"imported {len(rows)} rows in {len(evs)} games; {len(bad)} lines failed their checksum; "
          f"sha of the good lines {hashlib.sha256(chr(10).join(body).encode()).hexdigest()[:12]}")
    for n, line in bad:
        print(f"   BAD line {n}: {line[:120]}")
    return rows


def main(go, server=False, imp=None):
    if imp:
        props = started = wc = load_import(imp)
    else:
        try:
            import subprocess
            head = subprocess.run(["git", "-C", R, "log", "-1", "--format=%h %s"], capture_output=True, text=True).stdout.strip()
        except Exception:
            head = "?"
        print(f"server code: {head[:90]} | prop_close on the server: {hasattr(S, 'prop_close')} | now {S.iso(NOW)}")
        raw = read_csv(S.LOG_CSV)
        keep = [r for r in raw if r["book"] in S.ALL_TARGETS and S.agree(json.loads(r.get("confirm") or "{}")) == "yes"]
        rows = list(S.dedupe({r["id"]: r for r in keep}).values())
        props = [r for r in rows if r.get("kind") == "prop"]
        started = [r for r in props if S.ts(r["commence"]) < NOW]
        wc = [r for r in started if f_(r.get("clv")) is not None and r.get("close_at")]
        print(f"log rows {len(raw)}, after the dashboard's filters {len(rows)}; props {len(props)}, started {len(started)}, "
              f"with a close {len(wc)}; first flag {min((r['first_seen'] for r in props), default='-')}")

    # ---------------------------------------------------------------- 1
    section("1. inventory (started props)")
    by = defaultdict(list)
    for r in started:
        by["ALL PROPS"].append(r); by[r["sport"]].append(r); by[f"{r['sport']} {S.MKT.get(r['market'], r['market'])}"].append(r)
        by[f"side: {r['pick']}"].append(r); by[f"book: {r['book']}"].append(r)
        cf = json.loads(r.get("confirm") or "{}")
        by["agrees: " + "+".join(sorted(k for k, v in cf.items() if v > 0))].append(r)
    print(f"{'group':26s} {'n':>4s} {'close':>5s} {'W-L-P':>9s} {'void':>4s} {'nores':>5s} {'open':>4s} {'units':>7s} {'avgEV':>6s} {'avgCLV':>7s} {'se':>5s} {'beat':>5s}")
    for g in sorted(by, key=lambda g: (g != "ALL PROPS", g)):
        rs = by[g]
        res = lambda k: sum(r.get("result") == k for r in rs)
        units = sum(f_(r.get("profit")) or 0 for r in rs if r.get("result") in ("win", "loss", "push"))
        c = [f_(r.get("clv")) for r in rs]
        print(f"{g:26s} {len(rs):4d} {sum(x is not None for x in c):5d} {res('win'):3d}-{res('loss'):d}-{res('push'):d}".ljust(47)
              + f" {res('void'):4d} {res('no result'):5d} {sum(not r.get('result') for r in rs):4d} {units:+7.2f} "
              f"{avg([f_(r['ev']) for r in rs]):>6s} {avg(c):>7s} {se(c):>5s} {beat(c):>5s}")

    # ---------------------------------------------------------------- 2
    section("2. when the stored close was last read (minutes before the listed start)")
    bk = [(2, "<=2"), (6, "2-6"), (15, "6-15"), (60, "15-60"), (1e9, "60+")]
    print(f"{'sport':6s} " + " ".join(f"{b[1]:>6s}" for b in bk) + "   | avg stored CLV per bucket")
    for sp in ["ALL"] + sorted({r["sport"] for r in wc}):
        rs = [r for r in wc if sp == "ALL" or r["sport"] == sp]
        cnt, cl = [0] * len(bk), [[] for _ in bk]
        for r in rs:
            m = mins_frozen(r)
            i = next(i for i, b in enumerate(bk) if m <= b[0])
            cnt[i] += 1; cl[i].append(f_(r["clv"]))
        print(f"{sp:6s} " + " ".join(f"{c:6d}" for c in cnt) + "   | " + " ".join(f"{avg(x):>6s}" for x in cl))
    one = [r for r in wc if abs(S.ts(r["close_at"]) - S.ts(r["first_seen"])) < 5]
    same = [r for r in wc if abs(f_(r["clv"]) - f_(r["ev"])) < 0.011]
    print(f"close read only at the flag itself (close_at = first_seen): {len(one)} of {len(wc)}; stored CLV equal to the "
          f"flag's EV: {len(same)} (avg CLV of those {avg([f_(r['clv']) for r in same])})")
    print("by how long before the start the play was flagged:")
    lead = [(10, "<10 min"), (60, "10-60"), (180, "1-3 h"), (1e9, "3 h+")]
    for i, (hi, lab) in enumerate(lead):
        lo = 0 if i == 0 else lead[i - 1][0]
        rs = [r for r in wc if lo < (S.ts(r["commence"]) - S.ts(r["first_seen"])) / 60 <= hi]
        print(f"  {lab:8s} n {len(rs):4d}  avg EV {avg([f_(r['ev']) for r in rs]):>6s}  avg stored CLV {avg([f_(r['clv']) for r in rs]):>6s}"
              f"  frozen 15+ min {sum(mins_frozen(r) > 15 for r in rs):3d}  CLV = EV {sum(r in same for r in rs):3d}")

    # ---------------------------------------------------------------- 3 plan
    section("3. history check: every started prop's close against the Odds API snapshot 1 minute before the start")
    ev = defaultdict(set)
    for r in wc:
        if r["sport"] in SK:
            ev[(r["sport"], r["event_id"], r["commence"])].add(r["market"])
    cost = sum(10 * len(m) for m in ev.values())
    cached = sum(os.path.exists(os.path.join(CACHE, f"{e}_{int(S.ts(c) - 60)}_{'-'.join(sorted(m))}.json"))
                 for (_, e, c), m in ev.items())
    print(f"{len(wc)} props in {len(ev)} games; pull cost about {cost} credits ({cached} of {len(ev)} games already cached)")
    if server:
        export(wc)
        for part in (part4, part5):
            try:
                part(props, started, wc, {}, None, None)
            except Exception:
                traceback.print_exc()
        return
    if not go:
        print("plan only (run with --go to pull)")
        return
    if cost > MAX_CREDITS and cached < len(ev):
        print(f"over {MAX_CREDITS} credits: not pulling"); return
    snap = {}
    for (sport, eid, commence), mk in sorted(ev.items(), key=lambda x: x[0][2]):
        d = hist(SK[sport], eid, mk, S.ts(commence) - 60)
        snap[eid] = (S.quotes(d["data"], "prop") if d and d.get("data") else {}, (d or {}).get("timestamp"))
    print(f"credits used by this run: {USED[0]}")

    def closes(r, mult=1.0, book="fanduel"):
        """(kind, fair, line): A = the sharp still quotes our number; B = another line, moved to ours; C = no line."""
        q = snap.get(r["event_id"], ({}, None))[0].get(book) or {}
        pt = round(float(r["point"]), 1)
        key = (r["market"], r["player"], r["pick"], pt)
        f = S.fair1(q, key)
        if f is not None:
            return "A", f, pt
        old = dict(PROP_DISP)
        try:
            for k in PROP_DISP:
                PROP_DISP[k] = max(1.0, old[k] * mult)
            f, at = prop_close(q, key, r["sport"])
        finally:
            PROP_DISP.update(old)
        return ("B", f, at) if f is not None else ("C", None, None)

    clv_of = lambda r, f: round(100 * (f * S.dec(float(r["price"])) - 1), 2)
    info = {}
    for r in wc:
        k, f, at = closes(r)
        info[r["id"]] = {"kind": k, "fair": f, "at": at, "clv": None if f is None else clv_of(r, f)}
    A = [r for r in wc if info[r["id"]]["kind"] == "A"]
    B = [r for r in wc if info[r["id"]]["kind"] == "B"]
    C = [r for r in wc if info[r["id"]]["kind"] == "C"]
    print(f"A FanDuel still quoted our number: {len(A)} | B FanDuel on another line: {len(B)} | C no FanDuel line for the player: {len(C)}")
    fr = lambda rs, lim=15: sum(mins_frozen(r) > lim for r in rs)
    print(f"stored close older than 15 min at the start: A {fr(A)}, B {fr(B)}, C {fr(C)}  (older than 6 min: A {fr(A, 6)}, B {fr(B, 6)}, C {fr(C, 6)})")
    live = [r for r in A if mins_frozen(r) <= 6]
    d = [100 * (info[r["id"]]["fair"] - f_(r["close_fair"])) for r in live]
    print(f"capture check, A rows read within 6 min of the start ({len(live)}): history fair minus stored close fair, "
          f"mean {avg(d)} pts, mean abs {avg([abs(x) for x in d])} pts, worst {max([abs(x) for x in d], default=0):.1f} pts; "
          f"avg CLV stored {avg([f_(r['clv']) for r in live])} vs from history {avg([info[r['id']]['clv'] for r in live])}")
    gap = [r for r in A if mins_frozen(r) > 15]
    if gap:
        print(f"capture gaps: {len(gap)} plays whose stored close is 15+ min old although FanDuel still quoted our number 1 min before the start:")
        for r in gap[:25]:
            print(f"   {short(r)} close read {mins_frozen(r):5.0f} min before start, stored CLV {f_(r['clv']):+6.2f}, history CLV {info[r['id']]['clv']:+6.2f}, flagged {r['first_seen']}")

    def table(title, new_of):
        print(f"\n{title}")
        print(f"{'group':26s} {'n':>4s} {'chg':>4s} {'stored':>7s} {'new':>7s} {'se new':>6s} {'beat old/new':>12s} | changed rows only: stored -> new")
        gb = defaultdict(list)
        for r in wc:
            gb["ALL PROPS"].append(r); gb[r["sport"]].append(r); gb[f"{r['sport']} {S.MKT.get(r['market'], r['market'])}"].append(r)
            if r.get("result") != "void":
                gb["ALL, voids left out"].append(r)
        for g in sorted(gb, key=lambda g: (not g.startswith("ALL"), g)):
            rs = gb[g]
            old = [f_(r["clv"]) for r in rs]
            new = [new_of(r) for r in rs]
            ch = [(o, n) for o, n in zip(old, new) if abs(o - n) > 0.005]
            print(f"{g:26s} {len(rs):4d} {len(ch):4d} {avg(old):>7s} {avg(new):>7s} {se(new):>6s} {beat(old) + '/' + beat(new):>12s} | "
                  f"{avg([o for o, _ in ch]):>7s} -> {avg([n for _, n in ch]):>7s}")

    fix = lambda r: info[r["id"]]["clv"] if info[r["id"]]["kind"] == "B" else f_(r["clv"])
    table("3a. the fix as it would have run (B rows moved to our number, everything else as stored):", fix)
    allh = lambda r: info[r["id"]]["clv"] if info[r["id"]]["kind"] in "AB" else f_(r["clv"])
    table("3b. every close taken from the history snapshot (A exact, B moved, C as stored):", allh)
    print("\n3c. how much the result leans on the spread values (ALL PROPS, the fix as in 3a):")
    for mult in (0.6, 0.8, 1.0, 1.25, 1.6):
        new = []
        for r in wc:
            if info[r["id"]]["kind"] == "B":
                k, f, _ = closes(r, mult)
                new.append(clv_of(r, f) if f is not None else f_(r["clv"]))
            else:
                new.append(f_(r["clv"]))
        print(f"   spread x {mult:4.2f}: avg CLV {avg(new)}   B rows only {avg([n for n, r in zip(new, wc) if info[r['id']]['kind'] == 'B'])}")
    print("\n3d. B rows (FanDuel on another line at the close) and C rows (no FanDuel line):")
    print(f"   {'play':60s} {'res':>5s} {'froze':>6s} {'EV':>6s} {'stored':>7s} {'FD line':>7s} {'new':>7s}")
    for r in sorted(B + C, key=lambda r: (info[r["id"]]["kind"], r["sport"], r["market"])):
        x = info[r["id"]]
        print(f"   {x['kind']} {short(r)} {(r.get('result') or 'open')[:5]:>5s} {mins_frozen(r):6.0f} {f_(r['ev']):+6.2f} {f_(r['clv']):+7.2f} "
              + (f"{x['at']:7g} {x['clv']:+7.2f}" if x["kind"] == "B" else "      -       -"))

    # cross-book check of the count model: FanDuel's line moved to another book's line vs that book's own fair price
    print("\n3e. count model against the other books (same game, same minute, a different line from FanDuel's):")
    pairs = defaultdict(list)
    for (sport, eid, _), _mk in ev.items():
        q = snap.get(eid, ({}, None))[0]
        fd = q.get("fanduel") or {}
        for k in fd:
            if k[2] != "Over" or k[3] is None or (sport, k[0]) not in PROP_DISP:
                continue
            f0 = S.fair1(fd, k)
            if f0 is None:
                continue
            for b in ("draftkings", "fanatics", "pinnacle", "novig"):
                for k2 in (q.get(b) or {}):
                    if k2[:3] == k[:3] and k2[3] is not None and k2[3] != k[3] and abs(k2[3] - k[3]) <= max(1.0, 0.06 * k[3]):
                        f1 = S.fair1(q[b], k2)
                        m1 = shift_fair(f0, k[3], k2[3], PROP_DISP[(sport, k[0])])
                        if f1 is not None and m1 is not None:
                            sgn = 1 if k2[3] < k[3] else -1  # an easier line: the over should gain
                            pairs[f"{sport} {S.MKT.get(k[0], k[0])}"].append((sgn * (m1 - f0), sgn * (f1 - f0)))
    print(f"   {'market':24s} {'pairs':>5s} {'model gap':>9s} {'books gap':>9s}   (probability points per pair; equal = the spread value fits)")
    for g in sorted(pairs):
        p = pairs[g]
        print(f"   {g:24s} {len(p):5d} {100 * sum(a for a, _ in p) / len(p):9.1f} {100 * sum(b for _, b in p) / len(p):9.1f}")

    # the same plays against each book's own close: FanDuel is the reference for the flag AND for the stored close, so
    # a second opinion on the close shows whether the edge is real or only FanDuel disagreeing with the rest
    print("\n3f. CLV of the same plays against each book's close 1 minute before the start (our number, or its line moved to ours):")
    print(f"   {'close taken from':22s} {'plays':>5s} {'exact':>5s} {'avg CLV':>8s} {'se':>5s} {'beat':>5s} | FanDuel-close CLV on the same plays (corrected)")
    per = {}
    for b in ("fanduel", "pinnacle", "novig", "draftkings", "fanatics"):
        got = {}
        for r in wc:
            k, f, _ = closes(r, 1.0, b)
            if f is not None:
                got[r["id"]] = (clv_of(r, f), k)
        per[b] = got
        same = [fix(r) for r in wc if r["id"] in got]
        print(f"   {b:22s} {len(got):5d} {sum(k == 'A' for _, k in got.values()):5d} {avg([c for c, _ in got.values()]):>8s} "
              f"{se([c for c, _ in got.values()]):>5s} {beat([c for c, _ in got.values()]):>5s} | {avg(same):>8s}")
    for name, bs in (("pinnacle + novig (mean)", ("pinnacle", "novig")), ("the book we bet at", None)):
        vals, same = [], []
        for r in wc:
            src = bs or (r["book"],)
            v = [per[b][r["id"]][0] for b in src if r["id"] in per.get(b, {})]
            if v:
                vals.append(sum(v) / len(v)); same.append(fix(r))
        print(f"   {name:22s} {len(vals):5d} {'':5s} {avg(vals):>8s} {se(vals):>5s} {beat(vals):>5s} | {avg(same):>8s}")
    mv = {"our way": [], "against us": [], "same line": [], "no line": []}
    for r in wc:
        q = snap.get(r["event_id"], ({}, None))[0].get(r["book"]) or {}
        pt = round(float(r["point"]), 1)
        ls = sorted((k[3] for k in q if k[0] == r["market"] and k[1] == r["player"] and k[2] == "Over" and k[3] is not None),
                    key=lambda x: abs(x - pt))
        d = None if not ls else (ls[0] - pt) * (1 if r["pick"] == "Over" else -1)
        mv["no line" if d is None else "same line" if d == 0 else "our way" if d > 0 else "against us"].append(r)
    print("   the bet book's own line 1 minute before the start: " + ", ".join(
        f"{k} {len(v)} (FanDuel-close CLV {avg([fix(r) for r in v])})" for k, v in mv.items()))
    for part in (() if imp else (part4, part5)):
        try:
            part(props, started, wc, snap, closes, clv_of)
        except Exception:
            traceback.print_exc()
    print(f"\ncredits used by this run: {USED[0]} (cache: {CACHE})")


def part4(props, started, wc, snap, closes, clv_of):
    section("4. voids and grading (ESPN box scores fetched again now)")
    vd = [r for r in started if r.get("result") == "void"]
    print(f"void plays: {len(vd)} of {len(started)} started; avg stored CLV of voids {avg([f_(r.get('clv')) for r in vd])} "
          f"vs the rest {avg([f_(r.get('clv')) for r in started if r.get('result') != 'void'])}")
    sums = {}
    def summ(r):
        if r["event_id"] not in sums:
            try:
                sums[r["event_id"]] = summary_of(r)
            except Exception as e:
                sums[r["event_id"]] = (None, f"{type(e).__name__}: {e}"[:60])
        return sums[r["event_id"]]
    print("each void play, and why (name not in the box score = a possible name mismatch):")
    for r in vd:
        s, why = summ(r)
        if s is None:
            print(f"   {short(r)} : {why}"); continue
        at = athletes(s)
        nm = S.norm(r["player"])
        hit = [a for a in at if S.norm(a[0]) == nm]
        if hit:
            dnp = any(a[2] or not a[3] for a in hit)
            print(f"   {short(r)} : listed, {'did not play' if dnp else 'played, stat missing: ' + ','.join(a[1] for a in hit)}")
        else:
            last = nm.split()[-1] if nm else ""
            near = sorted({a[0] for a in at if last and last in S.norm(a[0]).split()})
            print(f"   {short(r)} : NOT in the box score" + (f"; same last name there: {near}" if near else " (no one with that last name)"))
    graded = [r for r in started if r.get("result") in ("win", "loss", "push")]
    bad, checked, nobox = [], 0, 0
    for r in graded:
        s, why = summ(r)
        if s is None:
            nobox += 1; continue
        b = box_of(s)
        cfg = S.prop_cfg(r["sport"])
        stat = cfg["stat"][r["market"]]
        p = b.get(S.norm(r["player"]))
        if p and stat not in p and cfg.get("missing_zero"):
            p = dict(p, **{stat: 0.0})
        checked += 1
        if not p or stat not in p:
            bad.append((r, "now void")); continue
        res = S.settle(r, p[stat])
        if res != r["result"] or abs(p[stat] - (f_(r.get("actual")) or 0)) > 1e-9:
            bad.append((r, f"now {res} on {p[stat]:g}, logged {r['result']} on {r.get('actual')}"))
    print(f"re-graded {checked} graded props from fresh box scores ({nobox} without a box score): {len(bad)} differ")
    for r, why in bad[:20]:
        print(f"   {short(r)} : {why}")
    zero = [r for r in graded if (f_(r.get("actual")) or 0) == 0]
    print(f"graded on a stat of 0: {len(zero)}")
    for r in zero[:25]:
        s, _ = summ(r)
        nm = S.norm(r["player"])
        det = [(a[1], dict(zip(a[4], a[3]))) for a in athletes(s) if S.norm(a[0]) == nm] if s else []
        mins = "; ".join(f"{g}: " + ", ".join(f"{k}={v}" for k, v in d.items() if k.upper() in ("MIN", "TOI", "SV", "SA", "REC", "TGTS", "CAR", "C/ATT"))
                         for g, d in det)
        print(f"   {short(r)} {r['result']:5s} | {mins[:110]}")
    old_open = [r for r in started if not r.get("result") and NOW - S.ts(r["commence"]) > 6 * 3600]
    print(f"started 6+ h ago and still not graded: {len(old_open)}; 'no result': {sum(r.get('result') == 'no result' for r in started)}")
    for g in sorted({(r["sport"], r["game"], r["commence"], summ(r)[1]) for r in old_open})[:15]:
        print("   ", g)
    nhl = next((r for r in started if r["sport"] == "NHL" and summ(r)[0]), None)
    if nhl:
        print(f"how ESPN lists goalies ({nhl['game']}):")
        print("   stat groups:", sorted({a[1] for a in athletes(summ(nhl)[0])}))
        for a in athletes(summ(nhl)[0]):
            if a[1].lower().startswith("goal"):
                print(f"   {a[0]:22s} didNotPlay={a[2]} " + ", ".join(f"{k}={v}" for k, v in zip(a[4], a[3])))
    both = defaultdict(set)
    for r in props:
        both[(r["event_id"], r["market"], r["player"])].add(r["pick"])
    print(f"players with both the Over and the Under logged in the same game and market: {sum(len(v) > 1 for v in both.values())} of {len(both)}")



def part5(props, started, wc, snap, closes, clv_of):
    section("5. shadow test (Pinnacle-priced flags vs random controls): same freeze?")
    sh = [r for r in read_csv(os.path.join(S.TRACK, "shadow_pin.csv")) if S.ts(r["commence"]) < NOW]
    print(f"{'role':8s} {'n':>5s} {'close':>5s} {'froze15':>7s} {'CLV=EV':>6s} {'avgEV':>6s} {'stored CLV':>10s} {'live rows':>9s} {'frozen rows':>11s} | from history: {'A':>4s} {'B':>4s} {'C':>4s} {'covered':>7s} {'stored':>7s} {'fixed':>7s}")
    for role in ("flag", "control"):
        rs = [r for r in sh if r.get("role") == role]
        c = [r for r in rs if f_(r.get("clv")) is not None and r.get("close_at")]
        fz = [r for r in c if mins_frozen(r) > 15]
        eq = [r for r in c if abs(f_(r["clv"]) - f_(r["ev"])) < 0.011]
        g = [r for r in rs if r.get("result") in ("win", "loss", "push")]
        rec = f"{sum(r['result'] == 'win' for r in g)}-{sum(r['result'] == 'loss' for r in g)}, {sum(f_(r.get('profit')) or 0 for r in g):+.2f}u"
        cov, kinds, old, new = 0, defaultdict(int), [], []
        for r in (c if closes else []):
            q = snap.get(r["event_id"], ({}, None))[0].get("pinnacle")
            if q is None or not any(k[0] == r["market"] for k in q):
                continue
            cov += 1
            k, f, _ = closes(r, 1.0, "pinnacle")
            kinds[k] += 1
            old.append(f_(r["clv"])); new.append(clv_of(r, f) if k == "B" else f_(r["clv"]))
        print(f"{role:8s} {len(rs):5d} {len(c):5d} {len(fz):7d} {len(eq):6d} {avg([f_(r['ev']) for r in rs]):>6s} {avg([f_(r['clv']) for r in c]):>10s} "
              f"{avg([f_(r['clv']) for r in c if r not in fz]):>9s} {avg([f_(r['clv']) for r in fz]):>11s} | "
              f"{'':14s}{kinds['A']:4d} {kinds['B']:4d} {kinds['C']:4d} {cov:7d} {avg(old):>7s} {avg(new):>7s} | {rec}")


if __name__ == "__main__":
    try:
        main("--go" in sys.argv, "--server" in sys.argv,
             sys.argv[sys.argv.index("--import") + 1] if "--import" in sys.argv else None)
    except Exception:
        traceback.print_exc()
