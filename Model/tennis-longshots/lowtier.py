"""Challenger / WTA 125 / ITF longshot tracker on OddsPapi (paper record only).

Same idea as longshots.py, for the tiers The Odds API and ESPN don't cover. Every FanDuel singles
match with a dog at +500 or longer is logged with public warning signs on the favourite, then graded:
FanDuel open and closing prices, Pinnacle's closing fair price, and the winner all come from
OddsPapi's free historical odds after the match. Nothing here is a bet recommendation.

  python lowtier.py scan [--min-dog 500] [--hours 30]      log new longshots (about 3 requests)
  python lowtier.py grade                                  grade finished matches (free)
  python lowtier.py run [--every 720]                      scan + grade every N minutes (default 12 h)
  python lowtier.py add "Fav Name" "Dog Name" 650 "2026-12-08 10:00"
                                                           log one you saw on FanDuel yourself (e.g. ITF);
                                                           the time is your PC's local time
  python lowtier.py backtest [--days 30]                   replay past matches from free history
  python lowtier.py report [--backtest]                    results by flag
  python lowtier.py quota                                  requests used this month

Key: ODDSPAPI_KEY env var, or a file oddspapi_key.txt next to this script.
Free plan: 250 requests a month. A scan costs 1 fixtures call plus 1 per 5 tournaments; grading and
backtests use the free historical-odds endpoint (one call every 5 seconds). The script checks
/v4/account (free) before each scan and stops scanning when fewer than RESERVE requests are left.

Flags (all from OddsPapi's fixture list, which includes ITF and UTR matches with start/end times):
  played_yesterday   a match (singles or doubles) that ended in the 30 hours before
  long_match_3d      a singles match of 2.5 hours or more in the last 3 days
  heavy_week         5+ matches, singles and doubles, in the last 7 days
  doubles_3d         played doubles in the last 3 days
  deep_run_8d        4+ singles wins in one other tournament in the last 8 days (title run, travel)
  travel             last match was on another continent within 5 days (Challenger names carry the country)
  cancelled_8d       a cancelled match in the last 8 days (a withdrawal, or the opponent's)
Market flag, worked out at grading from the price history (pre-match information, but only visible
if you watch the line): dog_steamed (FanDuel dog shortened 2+ points from open to close).
fd_dog_above_fair was dropped on 2026-12-10: it lost in every tier (analysis/tier_split.py).

Scans log only ITF (SCAN_TIERS). Challenger and WTA 125K longshots were dropped from the live log on
2026-12-10 because they lost the most in the tier split (-45% and -69% flat ROI over Oct 9 - Dec 6).
They stay in TIERS, so backtests, the favourite-sets sweep and grading of rows already logged still cover them.
Retirements are not flagged: OddsPapi only has them through per-match score calls, which the free
plan can't afford.
"""
import argparse, csv, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from longshots import CONTINENT, implied, norm, read_csv, same_player, ts, write_csv  # noqa: E402

TRACK = os.path.join(HERE, "tracking")
LOG = os.path.join(TRACK, "lowtier.csv")
BT_LOG = os.path.join(TRACK, "lowtier_backtest.csv")
BT_CACHE = os.path.join(TRACK, "lowtier_hist_cache.jsonl")
FX_CACHE = os.path.join(TRACK, "fixtures_cache.json")
FAV_SETS = os.path.join(TRACK, "fav_sets.csv")  # research paper log: favourite -1.5 sets (fav wins 2-0); not shown anywhere
FAV_SETS_COLS = ["match_id", "commence", "tier", "tournament", "favorite", "dog", "entry_at", "fav_ml_entry",
                 "pin_fav_m15_entry", "pin_fav_m15_close", "pin_fav_m15_fair_pct", "fd_dog_no_set_entry",
                 "fd_dog_no_set_close", "fd_fav_20_entry", "winner", "fav_2_0", "result_source", "duration_min",
                 "pl_pin_entry", "pl_pin_close", "pl_fd_entry", "source", "fav_2_0_est_pct"]
FAV_SETS_CHECKED = os.path.join(TRACK, "fav_sets_checked.txt")  # background sweep: fixtures already looked at
# chance a favourite win with no settled set result was 2-0, by match length (minutes), from the Oct-Dec research
# (analysis/fav_sets_research.md); None = length unknown
P20_BY_LENGTH = [(80, 0.98), (95, 0.85), (110, 0.44), (125, 0.15), (140, 0.08), (10 ** 6, 0.04)]
P20_NO_LENGTH = 0.44
BASE = "https://api.oddspapi.io/v4"
TIERS = ["Challenger", "WTA 125K", "ITF Men", "ITF Women"]
SCAN_TIERS = ["ITF Men", "ITF Women"]  # live longshot log only (see the docstring)
RESERVE = 20            # keep this many requests spare each month
STEAM_PTS = 2.0
LONG_MATCH_MIN = 150
WIN, P1, P2 = "121", "121", "122"  # market 121 = match winner; outcome 121 = participant 1
GAP = {"fixtures": 2.1, "odds-by-tournaments": 1.1, "historical-odds": 5.2, "settlements": 2.1, "account": 1.0}

COLS = ["match_id", "source", "logged_at", "commence", "tier", "tournament", "favorite", "dog", "fav_id", "dog_id",
        "fav_price", "dog_price", "dog_implied_pct", "fav_flags", "dog_flags", "n_fav_flags", "fav_hist_n",
        "fav_last_match", "notes", "last_dog_price", "open_dog_price", "close_dog_price", "pin_close_fair_pct",
        "steam_pts", "result", "profit", "clv_pts", "beat_close", "set_score", "dog_won_set",
        "fav_close_price", "fav_pin_close_price"]
PLAYER_FLAGS = ["played_yesterday", "long_match_3d", "heavy_week", "doubles_3d", "deep_run_8d", "travel", "cancelled_8d"]
MARKET_FLAGS = ["dog_steamed"]

def now():
    return datetime.now(timezone.utc)

def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")

def american(dec):
    dec = float(dec)
    return round((dec - 1) * 100) if dec >= 2 else round(-100 / (dec - 1))

# ---------------------------------------------------------------- API
class Api:
    def __init__(self):
        k = os.environ.get("ODDSPAPI_KEY")
        p = os.path.join(HERE, "oddspapi_key.txt")
        if not k and os.path.exists(p):
            k = open(p).read().strip()
        if not k:
            sys.exit("Set ODDSPAPI_KEY or put the key in oddspapi_key.txt next to this script")
        self.key, self.last, self.used = k, {}, 0

    def get(self, path, **params):
        wait = GAP.get(path, 1.1) - (time.time() - self.last.get(path, 0))
        if wait > 0:
            time.sleep(wait)
        params["apiKey"] = self.key
        url = f"{BASE}/{path}?{urllib.parse.urlencode(params)}"
        for i in range(5):
            self.last[path] = time.time()
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0 (tennis-longshots paper tracker)"}),
                                            timeout=120) as r:
                    if path not in ("historical-odds", "account"):
                        self.used += 1
                    return json.load(r)
            except urllib.error.HTTPError as e:
                body = {}
                try:
                    body = json.loads(e.read() or b"{}")
                except Exception:
                    pass
                code = (body.get("error") or {}).get("code")
                if e.code == 429 and code == "RATE_LIMITED" and i < 4:
                    time.sleep((body["error"].get("retryMs", 2000)) / 1000 + 0.5); continue
                if e.code == 429:
                    sys.exit("OddsPapi request quota used up for this month.")
                if e.code in (404, 422, 400):
                    return None
                if e.code == 403 and code == "RESTRICTED_ACCESS":
                    # e.g. free-plan historical odds on a fixture OddsPapi doesn't count as finished (2026-12-12:
                    # one cancelled ITF match returned this and crashed every grade run for two days)
                    return None
                if e.code >= 500 and i < 4:
                    time.sleep(2 ** i); continue
                raise
            except urllib.error.URLError:
                if i < 4:
                    time.sleep(2 ** i); continue
                raise

    def quota(self):
        a = self.get("account") or {}
        sub = next((s for s in a.get("subscriptions", []) if s.get("is_active")), {})
        return int(sub.get("request_count") or 0), int(sub.get("request_limit") or 250)

    def fixtures(self, frm, to):
        out, t = [], frm
        while t < to:  # sportId + from/to must be under 10 days apart
            t2 = min(to, t + timedelta(days=9, hours=20))
            out += self.get("fixtures", sportId=12, **{"from": iso(t), "to": iso(t2)}) or []
            t = t2
        seen = {}
        for f in out:
            seen[f["fixtureId"]] = f
        return list(seen.values())

# ---------------------------------------------------------------- fixtures and flags
def pname(s):
    """'Lopez Morillo, Imanol' -> 'Imanol Lopez Morillo'; drops '(IND)'-style suffixes."""
    s = re.sub(r"\(.*?\)", "", str(s or "")).strip()
    if "," in s and "/" not in s:
        last, first = s.split(",", 1)
        s = f"{first.strip()} {last.strip()}"
    return s

def dbl_name(s):
    """Doubles lists 'Lopez Morillo I' / 'Martin Manzano J C': put the initials first."""
    toks = str(s).split()
    ini = []
    while len(toks) > 1 and len(toks[-1]) <= 2:
        ini.insert(0, toks.pop())
    return " ".join(ini + toks)

def is_doubles(f):
    return "/" in str(f.get("participant1Name")) or "doubles" in str(f.get("tournamentName")).lower()

def country(f):
    m = re.search(r",\s*([A-Za-z .'-]+?)\s+(Men|Women)\b", str(f.get("tournamentName")))
    return m.group(1).strip() if m else None

def cont_of(f):
    c = country(f)
    if not c:
        return None
    if c.lower() in ("usa", "united states"):
        return "North America"
    return CONTINENT.get(c.lower())

def sides(f):
    """[(id, [names])] for both sides; doubles names split on '/'."""
    out = []
    for k in ("1", "2"):
        nm = str(f.get(f"participant{k}Name") or "")
        out.append((f.get(f"participant{k}Id"), [dbl_name(x.strip()) for x in nm.split("/")] if "/" in nm else [pname(nm)]))
    return out

def involves(f, pid, name):
    for i, (sid, names) in enumerate(sides(f)):
        if (pid and sid == pid and "/" not in str(f.get(f"participant{i+1}Name"))) or any(same_player(name, n) for n in names if n):
            return i
    return None

def end_time(f):
    if f.get("trueEndTime") and duration_min(f):
        return ts(f["trueEndTime"])
    return ts(f["startTime"]) + timedelta(hours=2)

def duration_min(f):
    if f.get("trueStartTime") and f.get("trueEndTime"):
        d = (ts(f["trueEndTime"]) - ts(f["trueStartTime"])).total_seconds() / 60
        return d if 0 < d < 360 else None  # longer = suspended overnight, start time unreliable
    return None

def build_index(fixtures):
    """name token -> fixtures, so each player lookup scans only a few hundred rows."""
    idx = defaultdict(list)
    for f in fixtures:
        toks = set()
        for _, names in sides(f):
            for n in names:
                toks.update(t for t in norm(n) if len(t) > 2)
        for t in toks:
            idx[t].append(f)
    return idx

def candidates(idx, name):
    out = {}
    for t in norm(name):
        for f in idx.get(t, []):
            out[f["fixtureId"]] = f
    return list(out.values())

def player_flags(pid, name, fx, idx):
    """Warning signs for one player in fixture fx, from matches that finished before it started."""
    t0 = ts(fx["startTime"])
    hist = []
    for f in candidates(idx, name):
        if f["fixtureId"] == fx["fixtureId"] or f.get("statusId") not in (2, 3):
            continue
        if involves(f, pid, name) is None or ts(f["startTime"]) >= t0 - timedelta(minutes=30):
            continue
        hist.append(f)
    hist.sort(key=lambda f: f["startTime"])
    fl = {k: False for k in PLAYER_FLAGS}
    done = [f for f in hist if f["statusId"] == 2]
    info = {"n": len(done), "last": ""}
    for f in hist:
        if f["statusId"] == 3 and t0 - ts(f["startTime"]) <= timedelta(days=8):
            fl["cancelled_8d"] = True
    if not done:
        return fl, info
    last = done[-1]
    info["last"] = f"{last['startTime'][:10]} {last.get('tournamentName', '')}"
    per_event = defaultdict(int)
    for f in done:
        age = t0 - end_time(f)
        if age <= timedelta(hours=30):
            fl["played_yesterday"] = True
        if age <= timedelta(days=3):
            if is_doubles(f):
                fl["doubles_3d"] = True
            elif (duration_min(f) or 0) >= LONG_MATCH_MIN:
                fl["long_match_3d"] = True
        if age <= timedelta(days=8) and not is_doubles(f) and f.get("tournamentId") != fx.get("tournamentId"):
            per_event[f.get("tournamentId")] += 1
    fl["heavy_week"] = sum(1 for f in done if t0 - end_time(f) <= timedelta(days=7)) >= 5
    # 4+ singles matches in one earlier event means at least 3 wins: semi-final or better
    fl["deep_run_8d"] = any(n >= 4 for n in per_event.values())
    other = [f for f in done if f.get("tournamentId") != fx.get("tournamentId")]
    if other and t0 - end_time(other[-1]) <= timedelta(days=5):
        a, b = cont_of(other[-1]), cont_of(fx)
        if a and b and a != b:
            fl["travel"] = True
    return fl, info

def match_flags(fx, idx, fav_side):
    s = sides(fx)
    fav_id, fav_name = s[fav_side][0], s[fav_side][1][0]
    dog_id, dog_name = s[1 - fav_side][0], s[1 - fav_side][1][0]
    ff, finfo = player_flags(fav_id, fav_name, fx, idx)
    df, _ = player_flags(dog_id, dog_name, fx, idx)
    return ff, df, finfo

# ---------------------------------------------------------------- price history (free endpoint)
CORRECT_SCORE = {"12883": (2, 0), "12884": (2, 1), "12885": (0, 2), "12886": (1, 2)}  # participant1:participant2

def set_result(h, dog_side):
    """Set score (dog first, e.g. '1-2') from FanDuel's or Pinnacle's settled set markets, plus whether the dog
    won a set. Correct-score markets only cover best of 3; falls back to 'to win a set' and total-sets markets."""
    def oc(ms, mid, oid):
        o = ((ms.get(mid) or {}).get("outcomes") or {}).get(oid) or {}
        return sorted((o.get("players") or {}).get("0") or [], key=lambda e: e["createdAt"])
    def settled(e):
        return bool(e) and float(e[-1].get("price") or 0) <= 1.05
    for slug in ("fanduel", "pinnacle"):
        ms = (((h.get("bookmakers") or {}).get(slug) or {}).get("markets")) or {}
        for oid, sc in CORRECT_SCORE.items():
            if settled(oc(ms, "12883", oid)):
                d, f = sc[dog_side], sc[1 - dog_side]
                return f"{d}-{f}", d >= 1
        mid, yes, no = ("12245", "12245", "12246") if dog_side == 0 else ("12247", "12247", "12248")
        if settled(oc(ms, mid, yes)):
            return "", True
        if settled(oc(ms, mid, no)):
            return "", False
    return "", None

def history(api, fixture_id, raw=None):
    h = api.get("historical-odds", fixtureId=fixture_id, bookmakers="fanduel,pinnacle") or {}
    if raw is not None:
        raw.update(h)
    out = {}
    for slug, b in (h.get("bookmakers") or {}).items():
        oc = (((b.get("markets") or {}).get(WIN) or {}).get("outcomes") or {})
        if P1 in oc and P2 in oc:
            out[slug] = {k: sorted(oc[k]["players"].get("0") or [], key=lambda e: e["createdAt"]) for k in (P1, P2)}
    return out

def price_at(entries, t, first_if_none=False):
    ok = [e for e in entries if e.get("active") and float(e.get("price") or 0) > 1 and ts(e["createdAt"]) <= t]
    if ok:
        return float(ok[-1]["price"])
    if first_if_none:
        live = [e for e in entries if e.get("active") and float(e.get("price") or 0) > 1]
        return float(live[0]["price"]) if live else None
    return None

def winner_from(hist):
    """FanDuel settles in-play prices at 1.0 / 101 when a match ends; read the winner from that."""
    for slug in ("fanduel", "pinnacle"):
        if slug not in hist:
            continue
        a, b = hist[slug][P1], hist[slug][P2]
        if not a or not b:
            continue
        pa, pb = float(a[-1]["price"]), float(b[-1]["price"])
        if pa <= 1.05 and pb >= 20:
            return 0
        if pb <= 1.05 and pa >= 20:
            return 1
    return None

def winner_next_round(fx, fixtures):
    s = sides(fx)
    later = [f for f in fixtures if f.get("tournamentId") == fx.get("tournamentId") and f["startTime"] > fx["startTime"]
             and f.get("statusId") in (0, 1, 2, 3)]
    for i in (0, 1):
        if any(involves(f, s[i][0], s[i][1][0]) is not None for f in later):
            return i
    return None

# ---------------------------------------------------------------- live scan
def load_fixtures(api, max_age_h=3, force=False):
    if not force and os.path.exists(FX_CACHE):
        c = json.load(open(FX_CACHE, encoding="utf-8"))
        if now() - ts(c["at"]) < timedelta(hours=max_age_h):
            return c["fixtures"]
    fx = api.fixtures(now() - timedelta(days=8), now() + timedelta(days=1, hours=20))
    os.makedirs(TRACK, exist_ok=True)
    tmp = FX_CACHE + ".tmp"  # replaced in one step: a cut-off write would leave a cache no tennis job can read
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"at": iso(now()), "fixtures": fx}, f)
    os.replace(tmp, FX_CACHE)
    return fx

def fd_prices(entry):
    b = (entry.get("bookmakerOdds") or {}).get("fanduel") or {}
    if b.get("suspended") or not b.get("bookmakerIsActive", True):
        return None
    m = (b.get("markets") or {}).get(WIN) or {}
    try:
        a = m["outcomes"][P1]["players"]["0"]; c = m["outcomes"][P2]["players"]["0"]
    except (KeyError, TypeError):
        return None
    if not (a.get("active") and c.get("active")):
        return None
    return int(float(a["priceAmerican"])), int(float(c["priceAmerican"]))

def scan(min_dog=500, hours=30, tiers=SCAN_TIERS):
    api = Api()
    used, limit = api.quota()
    if limit - used <= RESERVE:
        print(f"Skipping scan: {used}/{limit} OddsPapi requests used this month (reserve {RESERVE}).")
        return
    fixtures = load_fixtures(api, max_age_h=1)
    idx = build_index(fixtures)
    t = now()
    upcoming = [f for f in fixtures if f.get("categoryName") in tiers and f.get("statusId") == 0 and f.get("hasOdds")
                and not is_doubles(f) and t < ts(f["startTime"]) <= t + timedelta(hours=hours)]
    by_id = {f["fixtureId"]: f for f in fixtures}
    tids = sorted({f["tournamentId"] for f in upcoming})
    up_ids = {f["fixtureId"] for f in upcoming}
    print(f"{len(upcoming)} upcoming singles matches with odds in {len(tids)} tournaments ({', '.join(tiers)}).")
    if not tids:
        print("Note: OddsPapi currently lists ITF matches without odds, so ITF longshots need 'add'.")
    rows = read_csv(LOG)
    logged = {r["match_id"]: r for r in rows}
    new = 0
    for i in range(0, len(tids), 5):
        data = api.get("odds-by-tournaments", tournamentIds=",".join(map(str, tids[i:i + 5])), bookmaker="fanduel") or []
        for e in data:
            fx = by_id.get(e["fixtureId"])
            pr = fd_prices(e)
            if not fx or not pr or fx["fixtureId"] not in up_ids:
                continue
            dog_side = 0 if pr[0] > pr[1] else 1
            if e["fixtureId"] in logged:
                r = logged[e["fixtureId"]]
                r["last_dog_price"] = pr[0] if same_player(pname(fx["participant1Name"]), r["dog"]) else pr[1]
                continue
            if pr[dog_side] < min_dog:
                continue
            ff, df, finfo = match_flags(fx, idx, 1 - dog_side)
            s = sides(fx)
            r = {"match_id": fx["fixtureId"], "source": "scan", "logged_at": t.strftime("%Y-%m-%d %H:%M UTC"),
                 "commence": fx["startTime"], "tier": fx["categoryName"], "tournament": fx.get("tournamentName"),
                 "favorite": s[1 - dog_side][1][0], "dog": s[dog_side][1][0], "fav_id": s[1 - dog_side][0],
                 "dog_id": s[dog_side][0], "fav_price": pr[1 - dog_side], "dog_price": pr[dog_side],
                 "dog_implied_pct": round(100 * implied(pr[dog_side]), 1),
                 "fav_flags": " ".join(k for k, v in ff.items() if v), "dog_flags": " ".join(k for k, v in df.items() if v),
                 "n_fav_flags": sum(ff.values()), "fav_hist_n": finfo["n"], "fav_last_match": finfo["last"],
                 "notes": "" if finfo["n"] else "no recent matches found for favourite", "last_dog_price": pr[dog_side]}
            rows.append(r); logged[r["match_id"]] = r; new += 1
            print(f"NEW  {r['tournament']}: {r['favorite']} {r['fav_price']:+d} vs {r['dog']} {r['dog_price']:+d}"
                  f"  flags: {r['fav_flags'] or '-'}")
    write_csv(LOG, rows, COLS)
    used, limit = api.quota()
    print(f"{new} new longshots, {len(rows)} logged. OddsPapi requests used this month: {used}/{limit}")

def add(fav, dog, dog_price, start_local, fav_price=None):
    api = Api()
    start = datetime.strptime(start_local, "%Y-%m-%d %H:%M").astimezone().astimezone(timezone.utc)
    fixtures = load_fixtures(api, max_age_h=6)
    idx = build_index(fixtures)
    fx = None
    for f in candidates(idx, dog):
        if (not is_doubles(f) and involves(f, None, dog) is not None and involves(f, None, fav) is not None
                and abs(ts(f["startTime"]) - start) <= timedelta(hours=36)):
            fx = f; break
    if fx is None:
        fx = {"fixtureId": f"manual-{start:%Y%m%d%H%M}-{norm(dog)[-1]}", "startTime": iso(start), "tournamentId": None,
              "participant1Name": fav, "participant2Name": dog, "participant1Id": None, "participant2Id": None}
    fav_side = involves(fx, None, fav) or 0
    ff, df, finfo = match_flags(fx, idx, fav_side)
    rows = read_csv(LOG)
    r = {"match_id": fx["fixtureId"], "source": "manual", "logged_at": now().strftime("%Y-%m-%d %H:%M UTC"),
         "commence": fx["startTime"], "tier": fx.get("categoryName", ""), "tournament": fx.get("tournamentName", ""),
         "favorite": fav, "dog": dog, "fav_id": sides(fx)[fav_side][0] or "", "dog_id": sides(fx)[1 - fav_side][0] or "",
         "fav_price": fav_price or "", "dog_price": int(dog_price), "dog_implied_pct": round(100 * implied(dog_price), 1),
         "fav_flags": " ".join(k for k, v in ff.items() if v), "dog_flags": " ".join(k for k, v in df.items() if v),
         "n_fav_flags": sum(ff.values()), "fav_hist_n": finfo["n"], "fav_last_match": finfo["last"],
         "notes": ("" if fx.get("tournamentId") else "match not found on OddsPapi, grade by hand; ") +
                  ("" if finfo["n"] else "no recent matches found for favourite"),
         "last_dog_price": int(dog_price)}
    rows = [x for x in rows if x["match_id"] != r["match_id"]] + [r]
    write_csv(LOG, rows, COLS)
    print(f"Logged {fav} vs {dog} {int(dog_price):+d}. Favourite flags: {r['fav_flags'] or 'none'}"
          f" ({finfo['n']} recent matches found). Dog flags: {r['dog_flags'] or 'none'}")

# ---------------------------------------------------------------- grading (shared with backtest)
def grade_fixture(api, fx, dog_side, fixtures, entry_dec=None, keep=None):
    """Returns dict of open/close/pinnacle/result for the dog. entry_dec: price taken (decimal), if any.
    keep: optional dict that receives the raw price history and the winner side (for fav_sets logging)."""
    if fx.get("statusId") == 3:  # cancelled: void, and no history call (free plan refuses it for unfinished fixtures)
        if keep is not None:
            keep["raw"], keep["winner"] = {}, None
        return {"result": "void"}
    raw = {}
    hist = history(api, fx["fixtureId"], raw)
    start = ts(fx.get("trueStartTime") or fx["startTime"])
    out = {}
    sc, won_set = set_result(raw, dog_side)
    if won_set is not None:
        out["set_score"], out["dog_won_set"] = sc, won_set
    fd = hist.get("fanduel")
    dk = P1 if dog_side == 0 else P2
    fk = P2 if dog_side == 0 else P1
    if fd:
        o = price_at(fd[dk], start - timedelta(days=30), first_if_none=True)
        c = price_at(fd[dk], start)
        if o:
            out["open_dog_price"] = american(o)
        if c:
            out["close_dog_price"] = american(c)
        if o and c:
            out["steam_pts"] = round(100 * (1 / c - 1 / o), 1)
        fc = price_at(fd[fk], start)  # favourite's FanDuel close, for favourite-side CLV
        if fc:
            out["fav_close_price"] = american(fc)
    pin = hist.get("pinnacle")
    if pin:
        a, b = price_at(pin[dk], start), price_at(pin[fk], start)
        if a and b:
            out["pin_close_fair_pct"] = round(100 * (1 / a) / (1 / a + 1 / b), 1)
        if b:
            out["fav_pin_close_price"] = american(b)
    w = winner_from(hist)
    if w is None:
        w = winner_next_round(fx, fixtures)
    if w is None and fx.get("statusId") == 2:
        s = api.get("settlements", fixtureId=fx["fixtureId"], outcomeId=int(P1)) or {}
        res = ((((s.get("markets") or {}).get(WIN) or {}).get("outcomes") or {}).get(P1) or {}).get("players", {}).get("0", {})
        if res.get("result") in ("WIN", "LOSE"):
            w = 0 if res["result"] == "WIN" else 1
        elif res.get("result"):
            out["result"] = "void"
    if fx.get("statusId") == 3:
        out["result"] = "void"
    elif w is not None:
        out["result"] = "dog_won" if w == dog_side else "fav_won"
    if keep is not None:
        keep["raw"], keep["winner"] = raw, w
    return out

def fav_sets_row(r, fx, dog_side, raw, w):
    """One paper row for favourite -1.5 sets (favourite wins 2-0), from the free price history already fetched.
    Entry = when the play was logged (12 h before start if unknown); close = last price before the start.
    P/L is per 1 unit; blank while the set result is unknown."""
    def ents(slug, mid, oid):
        ms = (((raw.get("bookmakers") or {}).get(slug) or {}).get("markets")) or {}
        o = ((ms.get(mid) or {}).get("outcomes") or {}).get(oid) or {}
        return sorted((o.get("players") or {}).get("0") or [], key=lambda e: e["createdAt"])
    def settled(e):
        return bool(e) and float(e[-1].get("price") or 0) <= 1.05
    start = ts(fx.get("trueStartTime") or fx["startTime"])
    try:
        entry = datetime.strptime(r["logged_at"], "%Y-%m-%d %H:%M UTC").replace(tzinfo=timezone.utc)
    except (KeyError, ValueError):
        entry = start - timedelta(hours=12)
    entry = min(entry, start)
    fav = 1 - dog_side
    mid, of, od = ("12239", "12239", "12240") if fav == 0 else ("12241", "12242", "12241")
    pe, pc = price_at(ents("pinnacle", mid, of), entry, True), price_at(ents("pinnacle", mid, of), start)
    de, dc = price_at(ents("pinnacle", mid, od), entry, True), price_at(ents("pinnacle", mid, od), start)
    dmid = "12247" if fav == 0 else "12245"
    no = "12248" if fav == 0 else "12246"
    fe, fc = price_at(ents("fanduel", dmid, no), entry, True), price_at(ents("fanduel", dmid, no), start)
    cs = price_at(ents("fanduel", "12883", "12883" if fav == 0 else "12885"), entry, True)
    # result: dog won the match -> no; else any settled set market of either book
    res, src = None, ""
    if w is not None and w == dog_side:
        res, src = False, "dog won match"
    elif w is not None:
        sc, won_set = set_result(raw, dog_side)
        if won_set is not None:
            res, src = (not won_set), "set markets"
        elif settled(ents("pinnacle", mid, of)) or settled(ents("pinnacle", mid, od)):
            res, src = settled(ents("pinnacle", mid, of)), "pinnacle set handicap"
        elif settled(ents("pinnacle", "12231", "12231")) or settled(ents("pinnacle", "12231", "12232")):
            res, src = settled(ents("pinnacle", "12231", "12232")), "pinnacle total sets"
        elif settled(ents("fanduel", "121033", "121033")) or settled(ents("fanduel", "121033", "121034")):
            res, src = settled(ents("fanduel", "121033", "121034")), "fanduel both win a set"
    def pl(p):
        return "" if res is None or not p else (round(p - 1, 3) if res else -1)
    est = ""
    if res is None and w is not None and w != dog_side:
        src, est = "estimated from match length", p20_estimate(duration_min(fx))
    names = sides(fx)
    return {"match_id": fx["fixtureId"], "commence": fx["startTime"], "tier": fx.get("categoryName", ""),
            "tournament": fx.get("tournamentName", ""), "favorite": names[fav][1][0], "dog": names[dog_side][1][0],
            "entry_at": entry.strftime("%Y-%m-%d %H:%M UTC"), "fav_ml_entry": r.get("fav_price", ""),
            "pin_fav_m15_entry": american(pe) if pe else "", "pin_fav_m15_close": american(pc) if pc else "",
            "pin_fav_m15_fair_pct": round(100 * (1 / pe) / (1 / pe + 1 / de), 1) if pe and de else "",
            "fd_dog_no_set_entry": american(fe) if fe else "", "fd_dog_no_set_close": american(fc) if fc else "",
            "fd_fav_20_entry": american(cs) if cs else "",
            "winner": "" if w is None else ("dog" if w == dog_side else "favourite"),
            "fav_2_0": "" if res is None else ("yes" if res else "no"), "result_source": src,
            "duration_min": round(duration_min(fx)) if duration_min(fx) else "",
            "pl_pin_entry": pl(pe), "pl_pin_close": pl(pc), "pl_fd_entry": pl(fe), "source": r.get("_source", "tracker"),
            "fav_2_0_est_pct": est}

def p20_estimate(d):
    if not d:
        return round(100 * P20_NO_LENGTH)
    return round(100 * next(p for lim, p in P20_BY_LENGTH if d < lim))

def fav_sets_sweep(max_calls=60, fixtures=None):
    """Background paper log (Thomas, 2026-12-09): every finished low-tier singles match in the fixture list the
    tracker already downloads, one free history call each, entry = 12 h before start. Logs matches with a
    Pinnacle favourite -1.5 sets price; others are only remembered as checked. Also fills in results for earlier
    background rows from the next round (no calls). Never calls a paid endpoint."""
    if fixtures is None:
        if not os.path.exists(FX_CACHE):
            return 0
        fixtures = json.load(open(FX_CACHE, encoding="utf-8"))["fixtures"]
    old = read_csv(FAV_SETS) if os.path.exists(FAV_SETS) else []
    done = {x["match_id"] for x in old}
    checked = set(open(FAV_SETS_CHECKED, encoding="utf-8").read().split()) if os.path.exists(FAV_SETS_CHECKED) else set()
    plays = {x["match_id"] for x in read_csv(LOG)} if os.path.exists(LOG) else set()
    by_id = {f["fixtureId"]: f for f in fixtures}
    # 1. results for earlier background rows that had no winner yet (next round appears later)
    changed = False
    for x in old:
        if x.get("source") != "background" or x.get("fav_2_0") or x.get("fav_2_0_est_pct"):
            continue
        fx = by_id.get(x["match_id"])
        if not fx:
            continue
        w = winner_next_round(fx, fixtures)
        if w is None:
            continue
        fav_side = 0 if same_player(pname(fx["participant1Name"]), x["favorite"]) else 1
        if w != fav_side:
            x.update(winner="dog", fav_2_0="no", result_source="dog won match (next round)",
                     pl_pin_entry=-1 if x.get("pin_fav_m15_entry") else "", pl_pin_close=-1 if x.get("pin_fav_m15_close") else "",
                     pl_fd_entry=-1 if x.get("fd_dog_no_set_entry") else "")
        else:
            x.update(winner="favourite", result_source="estimated from match length",
                     fav_2_0_est_pct=p20_estimate(duration_min(fx)))
        changed = True
    if changed:
        write_csv(FAV_SETS, old, FAV_SETS_COLS)
    # 2. new finished matches, oldest first
    cutoff = now() - timedelta(hours=4)
    todo = [f for f in fixtures if f.get("categoryName") in TIERS and f.get("statusId") == 2 and not is_doubles(f)
            and ts(f["startTime"]) < cutoff and f["fixtureId"] not in done and f["fixtureId"] not in checked
            and f["fixtureId"] not in plays]
    todo.sort(key=lambda f: f["startTime"])
    api, new, seen = Api(), [], []
    for fx in todo[:max_calls]:
        raw = {}
        try:
            hist = history(api, fx["fixtureId"], raw)
        except SystemExit as e:  # rate limit or key problem: stop, try again next time
            print("fav_sets sweep stopped:", e); break
        except Exception as e:
            print("fav_sets sweep:", fx["fixtureId"], e); hist = {}
        seen.append(fx["fixtureId"])
        save_ml_history(fx["fixtureId"], hist)  # reused by fd_kalshi_paper (saves a second free call)
        start = ts(fx.get("trueStartTime") or fx["startTime"])
        entry = start - timedelta(hours=12)
        ml = None
        for slug in ("fanduel", "pinnacle"):
            if slug in hist:
                a, b = price_at(hist[slug][P1], entry, True), price_at(hist[slug][P2], entry, True)
                if a and b:
                    ml = (a, b); break
        if not ml:
            continue
        dog_side = 0 if ml[0] > ml[1] else 1
        w = winner_from(hist)
        if w is None:
            w = winner_next_round(fx, fixtures)
        r = {"logged_at": entry.strftime("%Y-%m-%d %H:%M UTC"), "fav_price": american(min(ml)), "_source": "background"}
        try:
            row = fav_sets_row(r, fx, dog_side, raw, w)
        except Exception as e:
            print("fav_sets sweep:", fx["fixtureId"], e); continue
        if row["pin_fav_m15_entry"]:
            new.append(row)
    if seen:
        with open(FAV_SETS_CHECKED, "a", encoding="utf-8") as f:
            f.write("".join(x + "\n" for x in seen))
    log_fav_sets(new)
    print(f"fav_sets sweep: checked {len(seen)} of {len(todo)} waiting finished matches, logged {len(new)}.")
    return len(seen)

ML_HIST_CACHE = os.path.join(TRACK, "ml_hist_cache.jsonl")


def save_ml_history(fixture_id, hist):
    """Append the FanDuel/Pinnacle match-winner history of one fixture (compact) for other paper jobs to reuse."""
    if not hist:
        return
    try:
        comp = {slug: {k: [[int(ts(e["createdAt"]).timestamp()), float(e.get("price") or 0), 1 if e.get("active") else 0]
                            for e in v] for k, v in sides_.items()} for slug, sides_ in hist.items()}
        with open(ML_HIST_CACHE, "a", encoding="utf-8") as f:
            f.write(json.dumps({"id": fixture_id, "books": comp}) + "\n")
    except Exception as e:
        print("ml history cache:", fixture_id, e)


def fav_sets_backfill():
    """One-off: fav_sets rows for plays graded before this log existed (free history calls only)."""
    rows = read_csv(LOG)
    have = {x["match_id"] for x in read_csv(FAV_SETS)} if os.path.exists(FAV_SETS) else set()
    todo = [r for r in rows if r.get("result") in ("dog_won", "fav_won") and r["match_id"] not in have
            and not r["match_id"].startswith("manual-")]
    cache = json.load(open(FX_CACHE, encoding="utf-8")) if os.path.exists(FX_CACHE) else {"fixtures": []}
    by_id = {}
    for fn in sorted(os.listdir(TRACK)):
        if fn.startswith("bt_fixtures_") and fn.endswith(".json"):
            by_id.update({f["fixtureId"]: f for f in json.load(open(os.path.join(TRACK, fn), encoding="utf-8"))})
    by_id.update({f["fixtureId"]: f for f in cache["fixtures"]})
    api, out = Api(), []
    for r in todo:
        fx = by_id.get(r["match_id"])
        if not fx:
            continue
        dog_side = 0 if (str(fx.get("participant1Id")) == str(r["dog_id"]) or
                         same_player(pname(fx["participant1Name"]), r["dog"])) else 1
        raw = {}
        history(api, fx["fixtureId"], raw)
        w = None if r["result"] not in ("dog_won", "fav_won") else (dog_side if r["result"] == "dog_won" else 1 - dog_side)
        out.append(fav_sets_row(r, fx, dog_side, raw, w))
    log_fav_sets(out)
    print(f"fav_sets: added {len(out)} of {len(todo)} graded plays ({len(todo) - len(out)} not in the fixture cache).")

def log_fav_sets(rows_new):
    """Add or refresh rows in tracking/fav_sets.csv (one per match)."""
    if not rows_new:
        return
    old = read_csv(FAV_SETS) if os.path.exists(FAV_SETS) else []
    for x in old:
        x["source"] = x.get("source") or "tracker"
    ids = {x["match_id"] for x in rows_new}
    write_csv(FAV_SETS, [x for x in old if x["match_id"] not in ids] + rows_new, FAV_SETS_COLS)

def finish_row(r, g, entry_american):
    r.update({k: v for k, v in g.items()})
    if r.get("result") == "void":
        r["profit"] = 0
    elif r.get("result") in ("dog_won", "fav_won"):
        r["profit"] = round(float(entry_american) / 100, 2) if r["result"] == "dog_won" else -1
    if g.get("close_dog_price"):
        pts = round(100 * (implied(g["close_dog_price"]) - implied(entry_american)), 1)
        r["clv_pts"] = pts
        r["beat_close"] = (pts > 0) if pts != 0 else ""
    fl = set(str(r.get("fav_flags") or "").split())
    if g.get("steam_pts", 0) >= STEAM_PTS:
        fl.add("dog_steamed")
    r["fav_flags"] = " ".join(sorted(fl))

def grade():
    rows = read_csv(LOG)
    todo = [r for r in rows if not r.get("result") and ts(r["commence"]) < now() - timedelta(hours=4)
            and not r["match_id"].startswith("manual-")]
    if not todo:
        print("Nothing to grade."); return
    api = Api()
    cache = json.load(open(FX_CACHE, encoding="utf-8")) if os.path.exists(FX_CACHE) else None
    fixtures = cache["fixtures"] if cache else []
    by_id = {f["fixtureId"]: f for f in fixtures}
    stale = [r for r in todo if r["match_id"] not in by_id or by_id[r["match_id"]].get("statusId") in (0, 1)]
    if stale:
        used, limit = api.quota()
        if limit - used > RESERVE // 2:
            fixtures = load_fixtures(api, max_age_h=4)
            by_id = {f["fixtureId"]: f for f in fixtures}
    n = 0
    fs_rows = []
    for r in todo:
        fx = by_id.get(r["match_id"])
        if not fx or fx.get("statusId") not in (2, 3):
            if ts(r["commence"]) < now() - timedelta(days=4):
                r["result"] = "ungraded"
            continue
        dog_side = 0 if (str(fx.get("participant1Id")) == str(r["dog_id"]) or
                         same_player(pname(fx["participant1Name"]), r["dog"])) else 1
        keep = {}
        try:
            g = grade_fixture(api, fx, dog_side, fixtures, keep=keep)
        except Exception as e:  # one bad fixture must not stop the rest (or the write below)
            print(f"grade {r['match_id']}: {type(e).__name__}: {e}")
            continue
        finish_row(r, g, r["dog_price"])
        if r.get("result"):
            n += 1
            if r["result"] in ("dog_won", "fav_won") and keep.get("raw"):
                try:
                    fs_rows.append(fav_sets_row(r, fx, dog_side, keep["raw"], keep["winner"]))
                except Exception as e:  # research log must never break grading
                    print("fav_sets:", e)
    write_csv(LOG, rows, COLS)
    log_fav_sets(fs_rows)
    print(f"Graded {n} of {len(todo)} finished matches.")

# ---------------------------------------------------------------- backtest
def backtest(days=30, min_dog=500, tiers=TIERS, entry_hours=12, before=None):
    """Replay finished singles matches: entry = FanDuel price entry_hours before the start (or its first
    price if it opened later); flags from fixtures before the start. Resumable: price histories are cached."""
    api = Api()
    end = ts(before) if before else now() - timedelta(hours=6)
    start = end - timedelta(days=days)
    tag = f"{days}d" + (f"_to_{end:%Y%m%d%H%M}" if before else "")
    fx_path = os.path.join(TRACK, f"bt_fixtures_{tag}.json")
    out_csv = BT_LOG if not before else os.path.join(TRACK, f"lowtier_backtest_{tag}.csv")
    print(f"Backtest window: {start:%Y-%m-%d %H:%M} to {end:%Y-%m-%d %H:%M} UTC")
    if os.path.exists(fx_path):
        fixtures = json.load(open(fx_path, encoding="utf-8"))
    else:
        used, limit = api.quota()
        need = days // 9 + 2
        if limit - used - need < RESERVE // 2:
            sys.exit(f"Not enough OddsPapi requests left for {days} days of fixtures ({used}/{limit} used).")
        fixtures = api.fixtures(start - timedelta(days=8), end + timedelta(days=1))
        os.makedirs(TRACK, exist_ok=True)
        json.dump(fixtures, open(fx_path, "w", encoding="utf-8"))
    idx = build_index(fixtures)
    pool = [f for f in fixtures if f.get("categoryName") in tiers and f.get("statusId") == 2 and not is_doubles(f)
            and start <= ts(f["startTime"]) < end]
    pool.sort(key=lambda f: f["startTime"])
    done = {}
    if os.path.exists(BT_CACHE):
        for line in open(BT_CACHE, encoding="utf-8"):
            try:
                d = json.loads(line); done[d["id"]] = d
            except Exception:
                pass
    todo = [f for f in pool if f["fixtureId"] not in done]
    print(f"{len(pool)} finished singles matches in {days} days; {len(todo)} still to fetch "
          f"(~{len(todo) * 5.2 / 60:.0f} min, free endpoint). Ctrl+C is safe: it resumes where it stopped.")
    with open(BT_CACHE, "a", encoding="utf-8") as out:
        for i, f in enumerate(todo, 1):
            hist = history(api, f["fixtureId"])
            fd = hist.get("fanduel")
            t0 = ts(f.get("trueStartTime") or f["startTime"])
            rec = {"id": f["fixtureId"]}
            if fd:
                rec["entry"] = [price_at(fd[k], t0 - timedelta(hours=entry_hours), first_if_none=True) for k in (P1, P2)]
                rec["open"] = [price_at(fd[k], t0 - timedelta(days=30), first_if_none=True) for k in (P1, P2)]
                rec["close"] = [price_at(fd[k], t0) for k in (P1, P2)]
            pin = hist.get("pinnacle")
            if pin:
                rec["pin_close"] = [price_at(pin[k], t0) for k in (P1, P2)]
            rec["winner"] = winner_from(hist)
            out.write(json.dumps(rec) + "\n"); out.flush()
            done[f["fixtureId"]] = rec
            if i % 50 == 0:
                print(f"  {i}/{len(todo)}")
    rows = []
    for f in pool:
        d = done.get(f["fixtureId"]) or {}
        e = d.get("entry")
        if not e or None in e:
            continue
        dog_side = 0 if e[0] > e[1] else 1
        if american(e[dog_side]) < min_dog:
            continue
        w = d.get("winner")
        if w is None:
            w = winner_next_round(f, fixtures)
        if w is None:
            continue
        ff, df, finfo = match_flags(f, idx, 1 - dog_side)
        s = sides(f)
        r = {"match_id": f["fixtureId"], "source": "backtest", "commence": f["startTime"], "tier": f["categoryName"],
             "tournament": f.get("tournamentName"), "favorite": s[1 - dog_side][1][0], "dog": s[dog_side][1][0],
             "fav_price": american(e[1 - dog_side]), "dog_price": american(e[dog_side]),
             "dog_implied_pct": round(100 / e[dog_side], 1),
             "fav_flags": " ".join(k for k, v in ff.items() if v), "dog_flags": " ".join(k for k, v in df.items() if v),
             "n_fav_flags": sum(ff.values()), "fav_hist_n": finfo["n"], "fav_last_match": finfo["last"]}
        g = {"result": "dog_won" if w == dog_side else "fav_won"}
        o, c, p = d.get("open"), d.get("close"), d.get("pin_close")
        if o and o[dog_side]:
            g["open_dog_price"] = american(o[dog_side])
        if c and c[dog_side]:
            g["close_dog_price"] = american(c[dog_side])
            if o and o[dog_side]:
                g["steam_pts"] = round(100 * (1 / c[dog_side] - 1 / o[dog_side]), 1)
        if p and None not in p:
            g["pin_close_fair_pct"] = round(100 * (1 / p[dog_side]) / (1 / p[0] + 1 / p[1]), 1)
        finish_row(r, g, r["dog_price"])
        r["n_fav_flags"] = len(r["fav_flags"].split())
        rows.append(r)
    write_csv(out_csv, rows, COLS)
    print(f"{len(rows)} longshots (dog {min_dog:+d} or longer, {entry_hours}h before start) written to {out_csv}\n")
    report(out_csv)

# ---------------------------------------------------------------- report
def all_backtests():
    """Every backtest file in tracking/, de-duplicated by match, so separate windows can be combined."""
    seen = {}
    for fn in sorted(os.listdir(TRACK)):
        if fn.startswith("lowtier_backtest") and fn.endswith(".csv"):
            for r in read_csv(os.path.join(TRACK, fn)):
                seen.setdefault(r["match_id"], r)
    return list(seen.values())

def report(path=LOG):
    allrows = all_backtests() if path == "ALL" else read_csv(path)
    rows = [r for r in allrows if r.get("result") in ("dog_won", "fav_won")]
    print(f"{len(allrows)} logged, {len(rows)} graded (voids and ungraded left out).\n")
    if not rows:
        return
    def line(label, rs):
        if not rs:
            return
        n = len(rs); w = sum(r["result"] == "dog_won" for r in rs)
        op = sum(float(r["dog_implied_pct"]) for r in rs) / n
        cl = [100 * implied(r["close_dog_price"]) for r in rs if r.get("close_dog_price")]
        prof = sum(float(r["profit"]) for r in rs)
        clv = [float(r["clv_pts"]) for r in rs if r.get("clv_pts") not in ("", None)]
        print(f"{label:<22}{n:>6}{100*w/n:>9.1f}%{op:>9.1f}%"
              + (f"{sum(cl)/len(cl):>9.1f}%" if cl else f"{'-':>10}")
              + f"{100*prof/n:>+9.1f}%" + (f"{sum(clv)/len(clv):>+9.2f}" if clv else f"{'-':>9}"))
    print(f"{'group':<22}{'n':>6}{'dog win':>10}{'logged':>10}{'close':>10}{'ROI':>10}{'CLV pts':>9}")
    line("all longshots", rows)
    line("favourite unflagged", [r for r in rows if not set(r["fav_flags"].split()) & set(PLAYER_FLAGS)
                                 and int(r.get("fav_hist_n") or 0) > 0])
    line("fav 1+ player flags", [r for r in rows if set(r["fav_flags"].split()) & set(PLAYER_FLAGS)])
    line("fav 2+ player flags", [r for r in rows if len(set(r["fav_flags"].split()) & set(PLAYER_FLAGS)) >= 2])
    line("no history found", [r for r in rows if int(r.get("fav_hist_n") or 0) == 0])
    for tier in sorted({r["tier"] for r in rows}):
        line(f"tier: {tier}", [r for r in rows if r["tier"] == tier])
    for k in PLAYER_FLAGS + MARKET_FLAGS:
        line(k, [r for r in rows if k in r["fav_flags"].split()])
    print("\n'logged' / 'close' = average FanDuel implied win chance for the dog at entry / at the start."
          "\nA flag only matters if dog win % clearly beats 'close' over a few hundred matches."
          "\ndog_steamed beats the close by construction, so judge it on win % vs close, not CLV.")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["scan", "grade", "run", "add", "backtest", "report", "quota", "favsets-backfill", "favsets-sweep"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--min-dog", type=int, default=500)
    ap.add_argument("--hours", type=float, default=30)
    ap.add_argument("--every", type=float, default=720, help="minutes between scans for 'run' (default 720)")
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--entry-hours", type=float, default=12)
    ap.add_argument("--tiers", help="comma-separated (default: ITF only for scan, all four tiers for backtest)")
    ap.add_argument("--backtest", action="store_true", help="report on the backtest file")
    ap.add_argument("--backtest-all", action="store_true", help="report on all backtest files combined")
    ap.add_argument("--before", help="backtest window ends here (UTC, e.g. 2026-11-22T23:21:00Z) instead of now")
    a = ap.parse_args()
    tiers = [t.strip() for t in a.tiers.split(",") if t.strip()] if a.tiers else (SCAN_TIERS if a.cmd in ("scan", "run") else TIERS)
    if a.cmd == "scan":
        scan(a.min_dog, a.hours, tiers)
    elif a.cmd == "grade":
        grade()
    elif a.cmd == "add":
        if len(a.args) != 4:
            sys.exit('usage: lowtier.py add "Favourite" "Dog" 650 "YYYY-MM-DD HH:MM"')
        add(a.args[0], a.args[1], int(a.args[2]), a.args[3])
    elif a.cmd == "backtest":
        backtest(a.days, a.min_dog, tiers, a.entry_hours, a.before)
    elif a.cmd == "report":
        report("ALL" if a.backtest_all else BT_LOG if a.backtest else LOG)
    elif a.cmd == "favsets-backfill":
        fav_sets_backfill()
    elif a.cmd == "favsets-sweep":
        fav_sets_sweep(int(a.args[0]) if a.args else 60)
    elif a.cmd == "quota":
        u, l = Api().quota(); print(f"{u}/{l} OddsPapi requests used this month")
    else:
        while True:
            try:
                scan(a.min_dog, a.hours, tiers); grade()
            except SystemExit as e:
                print(e)
            except Exception as e:
                print("error:", e)
            time.sleep(a.every * 60)

if __name__ == "__main__":
    main()
