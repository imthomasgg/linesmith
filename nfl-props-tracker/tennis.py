"""Runs the tennis longshot trackers (Documents\\Model\\tennis-longshots) inside the dashboard.

- lowtier.py (Challenger / WTA 125 / ITF, OddsPapi free plan, 250 requests a month):
  scan every 4 hours (Thomas, 2026-12-07: spend the free 250 over ~9 days, then decide on a paid plan). The last scan time is saved to disk, so
  restarting the dashboard does not trigger extra scans. lowtier.scan() itself skips when fewer than
  20 requests are left. Grading uses OddsPapi's free history endpoint, every 2 hours.
- longshots.py (ATP / WTA tour, The Odds API, ~1 credit per active tournament): scan every 30 minutes,
  grade hourly.
These are paper trackers of +500 underdogs and warning signs on the favourite, not bet picks.

All of it is OFF since 2026-12-22 (Thomas: "Shut them down"), unless TENNIS_LOGS=1. The free OddsPapi plan had run
out of requests for the month on Dec 13 and the logs had stalled with it; no page tab showed them. Nothing is scanned,
graded or spent. The saved logs in tracking/ stay, and /api/tennis and /api/tennis_results still read them.
"""
import json, os, sys, threading, time, traceback
from datetime import datetime

DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "Model", "tennis-longshots"))
STATE_FILE = os.path.join(DIR, "tracking", "dashboard_state.json")
EVERY = {"lowtier_scan": 4 * 3600, "lowtier_grade": 2 * 3600, "tour_scan": 30 * 60, "tour_grade": 3600,
         "fav_sets_sweep": 3600, "elo_refresh": 6 * 3600,
         "fd_kalshi_paper": 3600, "fd_vs_kalshi_paper": 3600}
# elo_refresh (Thomas, 2026-12-09): rebuild tracking/elo_current.csv from local files (no API calls) so the tennis
# tabs can show each player's internal Elo. Display only: it is not a warning sign and nothing filters on it.
# fav_sets_sweep (Thomas, 2026-12-09): research paper log of favourite -1.5 sets on every finished low-tier match,
# free history calls only (at most 60 an hour, ~5 minutes), written to tracking/fav_sets.csv; not shown anywhere.
TENNIS_LOGS = os.environ.get("TENNIS_LOGS") == "1"  # also read by kalshi_tracker.py and deploy/health.py
STATE = {"available": os.path.isdir(DIR), "last": {}, "error": None, "quota": None, "running": None, "off": not TENNIS_LOGS}

def _load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except Exception:
        return {}

def _save_state(s):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    with open(STATE_FILE, "w") as f:
        json.dump(s, f)

def _mods():
    if DIR not in sys.path:
        sys.path.insert(0, DIR)
    import lowtier, longshots
    return lowtier, longshots

def _fd_kalshi_paper():
    # Thomas, 2026-12-09: paper log of "buy the Kalshi dog after FanDuel moves". Since 2026-12-10 only ATP rule A runs
    # (Challenger / ITF failed testing and are off; see fd_kalshi_paper.ACTIVE).
    # Free OddsPapi history (reuses fav_sets_sweep's cache) + Kalshi public API; never a paid call; not on the dashboard.
    import fd_kalshi_paper
    fd_kalshi_paper.sweep(40)

def _fd_vs_kalshi_paper():
    # Thomas, 2026-12-11: paper log of "bet FanDuel when its price beats Kalshi by 10%+" on Challenger / ITF singles,
    # checked after each match from free OddsPapi history + Kalshi's public API. Never a paid call; not on the dashboard.
    import fd_vs_kalshi_paper
    fd_vs_kalshi_paper.sweep(40)

def worker():
    if not STATE["available"]:
        return
    saved = _load_state()
    STATE["last"] = saved.get("last", {})
    STATE["quota"] = saved.get("quota")
    while True:
        try:
            L, S = _mods()
            jobs = {"lowtier_scan": lambda: L.scan(), "lowtier_grade": L.grade,
                    "tour_scan": lambda: S.scan(), "tour_grade": S.grade,
                    "fav_sets_sweep": lambda: L.fav_sets_sweep(60), "elo_refresh": _elo_refresh,
                    "fd_kalshi_paper": _fd_kalshi_paper, "fd_vs_kalshi_paper": _fd_vs_kalshi_paper}
            for name, fn in jobs.items():
                if time.time() - STATE["last"].get(name, 0) < EVERY[name]:
                    continue
                quiet = name in ("fav_sets_sweep", "elo_refresh", "fd_kalshi_paper", "fd_vs_kalshi_paper")  # research job: keep it out of the dashboard's status line
                if not quiet:
                    STATE["running"] = name
                try:
                    fn()
                    if not quiet:
                        STATE["error"] = None
                except BaseException as e:  # the scripts use sys.exit() for quota/key problems
                    if not quiet:
                        STATE["error"] = f"{name}: {type(e).__name__}: {e}"
                    traceback.print_exc()
                STATE["last"][name] = time.time()
                if name == "lowtier_scan":
                    try:
                        STATE["quota"] = list(L.Api().quota())  # free call
                    except BaseException:
                        pass
                _save_state({"last": STATE["last"], "quota": STATE["quota"]})
            STATE["running"] = None
        except BaseException as e:
            STATE["error"] = f"{type(e).__name__}: {e}"
            traceback.print_exc()
        time.sleep(5 * 60)

def start():
    if TENNIS_LOGS:
        threading.Thread(target=worker, daemon=True).start()

def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None

def _rows(path):
    import csv
    try:
        with open(path, newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    except FileNotFoundError:
        return []
    except Exception:
        return []

def _summ(rows):
    done = [r for r in rows if r.get("result") in ("dog_won", "fav_won")]
    bc = [r["beat_close"] for r in rows if r.get("beat_close") in ("True", "False")]
    profit = sum(_f(r.get("profit")) or 0 for r in done)
    return {"logged": len(rows), "graded": len(done), "open": sum(1 for r in rows if not r.get("result")),
            "dog_wins": sum(r["result"] == "dog_won" for r in done), "units": round(profit, 2),
            "roi": round(100 * profit / len(done), 1) if done else None,
            "beat_close": round(100 * bc.count("True") / len(bc)) if bc else None}

# ---------------------------------------------------------------- UTR (entered by hand)
# UTR (Universal Tennis Rating) is typed in from the UTR app/site for both players; we don't scrape it.
# Stored separately from the trackers' own CSVs so their scans never overwrite it.
UTR_FILE = os.path.join(DIR, "tracking", "utr.csv")
UTR_COLS = ["source", "match_id", "fav_utr", "dog_utr", "entered_at", "fav_from", "dog_from"]
# Per-player store (Thomas, 2026-12-07: "UTRs saved per player"). Typing a UTR for a match also saves it
# for the player; open matches with no UTR yet get it filled in from here. fav_from / dog_from in utr.csv
# say where a match's value came from: "" = typed for that match, "saved <date>" = filled in from the player.
UTR_PLAYERS_FILE = os.path.join(DIR, "tracking", "utr_players.csv")
UTR_PLAYER_COLS = ["player", "key", "player_id", "utr", "updated_at", "match_id"]
UTR_K = 1.2          # logistic slope: a 1.0 UTR gap ~ 77% for the higher-rated player (rough rule of thumb)
UTR_CLOSE = 0.5      # warning sign: dog's UTR is within 0.5 of the favourite's, or higher
_ulock = threading.Lock()

def utr_dog_prob(fav_utr, dog_utr):
    import math
    return 1 / (1 + math.exp(UTR_K * (fav_utr - dog_utr)))

def _utr():
    return {(r["source"], r["match_id"]): r for r in _rows(UTR_FILE)}

def _write(path, cols, rows):
    import csv
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore"); w.writeheader(); w.writerows(rows)
    os.replace(tmp, path)

def pkey(name):
    """Normalized player name: '(IND)'-style suffixes dropped, 'Last, First' -> 'First Last', accents stripped, lowercase."""
    import re, unicodedata
    s = re.sub(r"\(.*?\)", "", str(name or "")).strip()
    if "," in s and "/" not in s:
        last, first = s.split(",", 1)
        s = f"{first.strip()} {last.strip()}"
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return " ".join(t for t in re.split(r"[^a-z]+", s) if t)

def _players():
    return _rows(UTR_PLAYERS_FILE)

def _player_utr(players, name, pid):
    """Saved UTR row for a player: by participant id first, then by normalized name."""
    pid = str(pid or "").strip()
    if pid:
        for p in players:
            if p.get("player_id") == pid:
                return p
    k = pkey(name)
    if k:
        for p in players:
            if p.get("key") == k:
                return p
    return None

def _upsert_player(players, name, pid, utr, match_id, when):
    if not pkey(name) or utr is None:
        return
    row = {"player": name, "key": pkey(name), "player_id": str(pid or ""), "utr": utr, "updated_at": when, "match_id": match_id}
    p = _player_utr(players, name, pid)
    if p is not None:
        if not row["player_id"]:
            row["player_id"] = p.get("player_id", "")
        p.clear(); p.update(row)
    else:
        players.append(row)

def _match(source, match_id):
    fn = "lowtier.csv" if source == "lowtier" else "longshots.csv"
    for r in _rows(os.path.join(DIR, "tracking", fn)):
        if r.get("match_id") == str(match_id):
            return r
    return None

def save_utr(source, match_id, fav_utr, dog_utr):
    if source not in ("lowtier", "tour") or not str(match_id):
        raise ValueError("bad match")
    f, d = _f(fav_utr), _f(dog_utr)
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    with _ulock:
        rows = _utr()
        old = rows.get((source, str(match_id))) or {}
        if f is None and d is None:
            rows.pop((source, str(match_id)), None)
        else:
            new = {"source": source, "match_id": str(match_id),
                   "fav_utr": "" if f is None else f, "dog_utr": "" if d is None else d, "entered_at": now}
            # a side whose value didn't change keeps its origin (e.g. still "saved Dec 7" from the player)
            for side, v in (("fav", f), ("dog", d)):
                new[f"{side}_from"] = old.get(f"{side}_from", "") if v is not None and _f(old.get(f"{side}_utr")) == v else ""
            rows[(source, str(match_id))] = new
        _write(UTR_FILE, UTR_COLS, rows.values())
        # save the players whose UTR was typed now (unchanged prefilled sides are not re-dated)
        m = _match(source, match_id)
        if m:
            players = _players()
            typed = []
            for side, name, pid, v in (("fav", m.get("favorite"), m.get("fav_id"), f), ("dog", m.get("dog"), m.get("dog_id"), d)):
                if v is not None and _f(old.get(f"{side}_utr")) != v:
                    _upsert_player(players, name, pid, v, str(match_id), now)
                    typed.append(_player_utr(players, name, pid))
            _write(UTR_PLAYERS_FILE, UTR_PLAYER_COLS, players)
            # other upcoming matches that were filled in from this player's old value get the new one
            if typed:
                from datetime import timezone
                now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M")
                hit = False
                for src2, fn in (("lowtier", "lowtier.csv"), ("tour", "longshots.csv")):
                    for r in _rows(os.path.join(DIR, "tracking", fn)):
                        u = rows.get((src2, r.get("match_id")))
                        if not u or r.get("result") or (r.get("commence") or "") < now_iso:
                            continue
                        for side, name, pid in (("fav", r.get("favorite"), r.get("fav_id")), ("dog", r.get("dog"), r.get("dog_id"))):
                            if u.get(f"{side}_from") and _player_utr(players, name, pid) in typed:
                                p = _player_utr(players, name, pid)
                                u[f"{side}_utr"] = _f(p["utr"]); u[f"{side}_from"] = "saved " + now[:10]; hit = True
                if hit:
                    _write(UTR_FILE, UTR_COLS, rows.values())

def _prefill(source, rows, utr):
    """Open matches with no UTR for a side get that player's saved UTR, written into utr.csv once so the
    match keeps the value that was current before it was played (graded history stays as it was)."""
    players = _players()
    if not players:
        return
    changed = False
    from datetime import timezone
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M")
    with _ulock:
        for r in rows:
            if r.get("result") or (r.get("commence") or "") < now_iso:  # only matches not started yet
                continue
            k = (source, r.get("match_id"))
            u = dict(utr.get(k) or {"source": source, "match_id": r.get("match_id"), "fav_utr": "", "dog_utr": "",
                                     "entered_at": datetime.now().strftime("%Y-%m-%d %H:%M")})
            hit = False
            for side, name, pid in (("fav", r.get("favorite"), r.get("fav_id")), ("dog", r.get("dog"), r.get("dog_id"))):
                if _f(u.get(f"{side}_utr")) is None:
                    p = _player_utr(players, name, pid)
                    if p and _f(p.get("utr")) is not None:
                        u[f"{side}_utr"] = _f(p["utr"])
                        u[f"{side}_from"] = "saved " + (p.get("updated_at") or "")[:10]
                        hit = True
            if hit:
                utr[k] = u; changed = True
        if changed:
            _write(UTR_FILE, UTR_COLS, utr.values())

def backfill_players():
    """One-off: build utr_players.csv from utr.csv + the trackers' names/ids; latest entry wins per player."""
    with _ulock:
        players = _players()
        for u in sorted(_rows(UTR_FILE), key=lambda u: u.get("entered_at") or ""):
            m = _match(u.get("source"), u.get("match_id"))
            if not m:
                continue
            for side, name, pid in (("fav", m.get("favorite"), m.get("fav_id")), ("dog", m.get("dog"), m.get("dog_id"))):
                if not u.get(f"{side}_from"):
                    _upsert_player(players, name, pid, _f(u.get(f"{side}_utr")), u.get("match_id"), u.get("entered_at") or "")
        _write(UTR_PLAYERS_FILE, UTR_PLAYER_COLS, players)
        return players

def _american_payout(a):
    a = _f(a)
    if a is None or a == 0:
        return None
    return a / 100 if a > 0 else 100 / -a

# ---------------------------------------------------------------- internal Elo (display only)
ELO_FILE = os.path.join(DIR, "tracking", "elo_current.csv")
_ELO = {"mtime": None, "map": {}}

def _elo_refresh():
    """Rebuild tracking/elo_current.csv with analysis/elo_current.py (reads local files only)."""
    a = os.path.join(DIR, "analysis")
    if a not in sys.path:
        sys.path.insert(0, a)
    import elo_current
    elo_current.main()

def _elo():
    try:
        m = os.path.getmtime(ELO_FILE)
    except OSError:
        return {}
    if m != _ELO["mtime"]:
        _ELO["map"] = {(r["g"], r["key"]): (int(r["elo"]), int(r["matches"])) for r in _rows(ELO_FILE)}
        _ELO["mtime"] = m
    return _ELO["map"]

def _elo_key(name):
    return " ".join(sorted(pkey(name).split()))

def _add_elo(r, E):
    """Attach both players' internal Elo and the Elo-implied dog win %, for information only (no flag, no filter)."""
    r["flags"] = (r.get("fav_flags") or "").split()
    s = f"{r.get('tier', '')} {r.get('tournament', '')}".lower()
    g = "W" if ("women" in s or "wta" in s or "girls" in s) else "M"
    fe, de = E.get((g, _elo_key(r.get("favorite")))), E.get((g, _elo_key(r.get("dog"))))
    r["fav_elo"], r["fav_elo_n"] = fe if fe else (None, 0)
    r["dog_elo"], r["dog_elo_n"] = de if de else (None, 0)
    r["elo_dog_pct"] = (round(100 / (1 + 10 ** ((r["fav_elo"] - r["dog_elo"]) / 400)), 1)
                        if fe and de else None)
    return r

def _add_utr(r, u):
    """Attach UTR numbers, the UTR-implied dog win %, EV at FanDuel's dog price, and the utr_close flag."""
    fu, du = (_f(u.get("fav_utr")), _f(u.get("dog_utr"))) if u else (None, None)
    r["fav_utr"], r["dog_utr"] = fu, du
    r["fav_utr_from"], r["dog_utr_from"] = (u.get("fav_from") or "", u.get("dog_from") or "") if u else ("", "")
    r["utr_gap"] = r["utr_dog_pct"] = r["utr_ev_pct"] = None
    r["flags"] = (r.get("fav_flags") or "").split()
    if fu is not None and du is not None:
        p = utr_dog_prob(fu, du); b = _american_payout(r.get("dog_price"))
        r["utr_gap"] = round(fu - du, 2)
        r["utr_dog_pct"] = round(100 * p, 1)
        r["utr_ev_pct"] = round(100 * (p * b - (1 - p)), 1) if b else None
        if fu - du <= UTR_CLOSE:
            r["flags"].append("utr_close")
    return r

# ---------------------------------------------------------------- results tab (read-only)
PLAYER_FLAGS = ["played_yesterday", "long_match_3d", "heavy_week", "doubles_3d", "deep_run_8d", "travel", "cancelled_8d"]
MARKET_FLAGS = ["dog_steamed"]
DROPPED_FLAGS = {"fd_dog_above_fair"}  # dropped 2026-12-10, still in older rows

def _imp(a):
    a = _f(a)
    if a is None or a == 0:
        return None
    return 100 / (a + 100) if a > 0 else -a / (-a + 100)

def _flagset(r):
    return set((r.get("fav_flags") or "").split())

def _hist_n(r):
    return int(_f(r.get("fav_hist_n") if r.get("fav_hist_n") not in (None, "") else r.get("fav_espn_matches")) or 0)

def _line(label, rs):
    """One row of `lowtier.py report`: n, dog win %, logged / close implied %, ROI, CLV pts."""
    if not rs:
        return None
    n = len(rs); w = sum(r["result"] == "dog_won" for r in rs)
    op = [(_f(r.get("dog_implied_pct")) or (100 * (_imp(r.get("dog_price")) or 0))) for r in rs]
    cl = [100 * _imp(c) for c in (r.get("close_dog_price") or r.get("last_dog_price") for r in rs) if _imp(c) is not None]
    prof = sum(_f(r.get("profit")) or 0 for r in rs)
    clv = [_f(r.get("clv_pts")) for r in rs if _f(r.get("clv_pts")) is not None]
    return {"group": label, "n": n, "dog_wins": w, "dog_win_pct": round(100 * w / n, 1),
            "logged_pct": round(sum(op) / n, 1), "close_pct": round(sum(cl) / len(cl), 1) if cl else None,
            "units": round(prof, 2), "roi": round(100 * prof / n, 1),
            "clv": round(sum(clv) / len(clv), 2) if clv else None}

def _report(allrows, ids=False):
    rows = [r for r in allrows if r.get("result") in ("dog_won", "fav_won")]
    pf = set(PLAYER_FLAGS)
    groups = [("all longshots", rows),
              ("favourite unflagged", [r for r in rows if not _flagset(r) & pf and _hist_n(r) > 0]),
              ("fav 1+ player flags", [r for r in rows if _flagset(r) & pf]),
              ("fav 2+ player flags", [r for r in rows if len(_flagset(r) & pf) >= 2]),
              ("no history found", [r for r in rows if _hist_n(r) == 0])]
    groups += [(f"tier: {t}", [r for r in rows if r.get("tier") == t]) for t in sorted({r.get("tier") for r in rows if r.get("tier")})]
    seen = set().union(*[_flagset(r) for r in rows]) if rows else set()
    extra = sorted(seen - pf - set(MARKET_FLAGS) - DROPPED_FLAGS)
    groups += [(k, [r for r in rows if k in _flagset(r)]) for k in PLAYER_FLAGS + MARKET_FLAGS + extra]
    lines = []
    for label, rs in groups:
        x = _line(label, rs)
        if x:
            if ids:  # which graded matches make up the group, so the dashboard can list them under the row
                x["ids"] = [r.get("match_id") for r in rs]
            lines.append(x)
    return {"logged": len(allrows), "graded": len(rows), "lines": lines}

def _backtests():
    """All tracking/lowtier_backtest*.csv de-duplicated by match_id (same as lowtier.all_backtests)."""
    seen, files = {}, []
    track = os.path.join(DIR, "tracking")
    try:
        names = sorted(os.listdir(track))
    except Exception:
        names = []
    for fn in names:
        if fn.startswith("lowtier_backtest") and fn.endswith(".csv"):
            rs = _rows(os.path.join(track, fn))
            files.append({"file": fn, "rows": len(rs)})
            for r in rs:
                if r.get("match_id"):
                    seen.setdefault(r["match_id"], r)
    return list(seen.values()), files

def results():
    if not STATE["available"]:
        return {"available": False}
    keep = ["source", "match_id", "commence", "tier", "tournament", "favorite", "dog", "fav_price", "dog_price",
            "close", "result", "profit", "clv_pts", "beat_close", "flags", "fav_elo", "dog_elo", "elo_dog_pct"]
    out = {"available": True, "live": {}, "graded": []}
    E = _elo()
    for key, fn, name in (("lowtier", "lowtier.csv", "Challenger / ITF"), ("tour", "longshots.csv", "ATP / WTA")):
        try:
            rows = [_add_elo(r, E) for r in _rows(os.path.join(DIR, "tracking", fn))]
            out["live"][key] = dict(name=name, **_report(rows, ids=True))
            for r in rows:
                if r.get("result"):
                    r["source"], r["close"] = key, r.get("close_dog_price") or r.get("last_dog_price") or ""
                    out["graded"].append({k: r.get(k, "") for k in keep})
        except Exception as e:
            out["live"][key] = {"name": name, "error": f"{type(e).__name__}: {e}", "logged": 0, "graded": 0, "lines": []}
    out["graded"].sort(key=lambda r: r.get("commence") or "", reverse=True)  # newest first
    try:
        bt, files = _backtests()
        out["backtest"] = dict(files=files, **_report(bt))
    except Exception as e:
        out["backtest"] = {"error": f"{type(e).__name__}: {e}", "files": [], "logged": 0, "graded": 0, "lines": []}
    return out

def data():
    if not STATE["available"]:
        return {"available": False}
    keep = ["match_id", "commence", "tier", "tournament", "favorite", "dog", "fav_price", "dog_price", "last_dog_price",
            "fav_flags", "notes", "result", "profit", "beat_close", "flags",
            "fav_elo", "dog_elo", "fav_elo_n", "dog_elo_n", "elo_dog_pct"]
    E = _elo()  # UTR columns retired 2026-12-09 (utr.csv / utr_players.csv kept, no longer shown or prefilled)
    out = {"available": True, "off": STATE["off"], "error": STATE["error"], "running": STATE["running"], "quota": STATE["quota"],
           "last": {k: datetime.fromtimestamp(v).strftime("%a %I:%M %p") for k, v in STATE["last"].items()}}
    for key, fn in (("lowtier", "lowtier.csv"), ("tour", "longshots.csv")):
        rows = [_add_elo(r, E) for r in _rows(os.path.join(DIR, "tracking", fn))]
        flags = {}
        for r in rows:
            if r.get("result") in ("dog_won", "fav_won"):
                for fl in r["flags"] or ["(no flags)"]:
                    d = flags.setdefault(fl, [])
                    d.append(r)
        # Thomas (2026-12-08): list every open longshot, with or without a warning sign, soonest start
        # at the top. The summary still covers flagged ones; graded rows stay flagged-only (they're only counted).
        flagged = [r for r in rows if r["flags"]]
        open_all = sorted([r for r in rows if not r.get("result")], key=lambda r: r.get("commence") or "")
        graded_flagged = sorted([r for r in flagged if r.get("result")], key=lambda r: r.get("commence") or "")[-100:]
        out[key] = {"summary": _summ(flagged), "hidden": 0, "unflagged_open": [],
                    "by_flag": sorted([dict(flag=k, **_summ(v)) for k, v in flags.items()], key=lambda x: -x["graded"]),
                    "rows": [{k: r.get(k, "") for k in keep} for r in open_all + graded_flagged]}  # open: soonest start first
    return out
