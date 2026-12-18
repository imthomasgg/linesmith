"""Tennis longshot scanner: flags public warning signs on the favourite when FanDuel has a big underdog.

Paper record only. Every FanDuel tennis match with a dog at +500 or longer is logged once, at the
first scan that sees it, with the warning signs found on the favourite (and the dog, for contrast).
Later scans before the start record the latest price, so closing-line value can be measured.
After the match, ESPN results grade a notional 1-unit bet on the dog. The point is to learn
whether flagged favourites lose more often than the price says, before any real money goes near it.

  python longshots.py scan [--min-dog 500] [--hours 36]   log longshot matches and refresh prices
  python longshots.py grade                               grade finished matches from ESPN
  python longshots.py report                              results by flag
  python longshots.py run [--every 15]                    scan every N minutes, grade every hour

Data (all public):
  odds     The Odds API, h2h, bookmakers fanduel + pinnacle + betfair_ex_eu (1 credit per active
           tennis tournament per scan). Key: ODDS_API_KEY env var, same as the NFL tracker.
  results  ESPN's public tennis scoreboard (ATP + WTA tour, some WTA 125). No key. Challengers and
           ITFs are not covered, so fatigue flags for those players will be blank, not "clean".

Flags on a player (see FLAG_HELP): played_yesterday, long_match_3d, heavy_week, doubles_3d,
retired_30d, walkover_30d, travel, won_title_last_week, bigger_event_next_week, and on the match:
dog_steamed (FanDuel dog price shortened since first seen). fd_dog_above_fair was dropped on 2026-12-10:
it lost in every tier (analysis/tier_split.py).

Files: tracking/longshots.csv (one row per match), tracking/prices.csv (every FanDuel price seen).
"""
import argparse, csv, json, os, re, sys, time, unicodedata, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
TRACK = os.path.join(HERE, "tracking")
LOG = os.path.join(TRACK, "longshots.csv")
PRICES = os.path.join(TRACK, "prices.csv")
ODDS = "https://api.the-odds-api.com/v4"
ESPN = "https://site.api.espn.com/apis/site/v2/sports/tennis/{tour}/scoreboard?dates={d0}-{d1}"
UA = {"User-Agent": "Mozilla/5.0 (tennis-longshots paper tracker)"}
BOOKS = "fanduel,pinnacle,betfair_ex_eu"
STEAM_PTS = 2.0          # dog implied probability up this many points since first seen
# Retirement grading. Books differ: many let the bet stand once one set is complete, others void.
# Check FanDuel's house rules for your state and change this if needed.
RETIRE_RULE = "one_set"  # "one_set" | "void" | "stands"

FLAG_HELP = {
    "played_yesterday": "played a match (singles or doubles) in the 30 hours before this one",
    "long_match_3d": "a deciding-set match, or 30+ games in best of 3, in the last 3 days",
    "heavy_week": "4+ matches (singles + doubles) in the last 7 days",
    "doubles_3d": "played doubles in the last 3 days",
    "retired_30d": "retired mid-match in the last 30 days",
    "walkover_30d": "gave a walkover (withdrew before a match) in the last 30 days",
    "travel": "last match was on another continent within the last 5 days",
    "won_title_last_week": "won a tournament final in the last 9 days",
    "bigger_event_next_week": "a bigger event (Slam / 1000 / Finals) starts within 10 days and this one isn't",
    "dog_steamed": f"FanDuel dog price shortened by {STEAM_PTS:g}+ implied-probability points since first seen",
}
PLAYER_FLAGS = list(FLAG_HELP)[:9]

COLS = (["match_id", "logged_at", "commence", "tournament", "favorite", "dog", "fav_price", "dog_price",
         "dog_implied_pct", "pin_dog_fair_pct", "fav_flags", "dog_flags", "n_fav_flags", "fav_espn_matches",
         "fav_last_match", "notes"] +
        ["last_dog_price", "last_seen_at", "dog_open_price", "result", "score", "profit", "beat_close", "clv_pts"])

# ---------------------------------------------------------------- helpers
def now():
    return datetime.now(timezone.utc)

def ts(s):
    return datetime.fromisoformat(str(s).replace("Z", "+00:00"))

def implied(a):
    a = float(a)
    return 100 / (a + 100) if a > 0 else -a / (-a + 100)

def fetch(url, tries=4):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return json.load(r), r.headers.get("x-requests-remaining")
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and i < tries - 1:
                time.sleep(2 ** i); continue
            if e.code in (404, 422):
                return None, None
            raise
        except urllib.error.URLError:
            if i < tries - 1:
                time.sleep(2 ** i); continue
            raise

def api_key():
    k = os.environ.get("ODDS_API_KEY")
    if not k:
        p = os.path.expanduser("~/.config/nfl/odds_api_key")
        k = open(p).read().strip() if os.path.exists(p) else None
    if not k:
        sys.exit("Set ODDS_API_KEY (same key as the NFL tracker)")
    return k

def norm(name):
    s = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode().lower()
    return [t for t in re.split(r"[^a-z]+", s) if t]

def same_player(a, b):
    ta, tb = norm(a), norm(b)
    if not ta or not tb:
        return False
    if sorted(ta) == sorted(tb):
        return True
    # same surname (last token of either order) and same first initial: "J. Sinner" / "Jannik Sinner"
    for sa in (ta[-1], ta[0]):
        for sb in (tb[-1], tb[0]):
            if sa == sb and len(sa) > 2 and (sa == ta[-1] or sb == tb[-1]):
                ra = [t for t in ta if t != sa]; rb = [t for t in tb if t != sb]
                if ra and rb and ra[0][0] == rb[0][0]:
                    return True
    return False

def read_csv(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))

def write_csv(path, rows, cols):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader(); w.writerows(rows)
    os.replace(tmp, path)

# ---------------------------------------------------------------- ESPN results
CONTINENT = {}
for cont, names in {
    "Europe": "Austria Belgium Bulgaria Croatia Czechia Czech Republic Denmark Estonia Finland France Germany Greece "
              "Hungary Ireland Italy Latvia Monaco Netherlands Norway Poland Portugal Romania Serbia Slovakia Slovenia "
              "Spain Sweden Switzerland Turkey Türkiye Ukraine United Kingdom Great Britain England Scotland Wales "
              "Bosnia and Herzegovina Montenegro Luxembourg Lithuania Georgia",
    "Asia": "China Japan Korea South Korea Hong Kong Taiwan Chinese Taipei India Thailand Singapore Malaysia "
            "Indonesia Philippines Vietnam Kazakhstan Uzbekistan Qatar UAE United Arab Emirates Saudi Arabia Israel",
    "North America": "USA United States Canada Mexico",
    "South America": "Argentina Brazil Chile Colombia Ecuador Peru Uruguay Paraguay Bolivia",
    "Oceania": "Australia New Zealand",
    "Africa": "Morocco Tunisia Egypt South Africa",
}.items():
    # multi-word countries first so "South Korea" wins over "Korea"
    for n in ["Czech Republic", "Great Britain", "United Kingdom", "South Korea", "Hong Kong", "Chinese Taipei",
              "United States", "United Arab Emirates", "Saudi Arabia", "New Zealand", "South Africa",
              "Bosnia and Herzegovina"]:
        if n in names:
            CONTINENT[n.lower()] = cont; names = names.replace(n, "")
    for n in names.split():
        CONTINENT[n.lower()] = cont

US_STATES = set("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC "
                "ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split())

def continent(venue):
    if not venue:
        return None
    last = venue.split(",")[-1].strip()
    if last.upper() in US_STATES or last in ("California", "Florida", "Ohio", "New York", "North Carolina", "Texas"):
        return "North America"
    return CONTINENT.get(last.lower())

def big_event(name, major=False):
    return bool(major) or bool(re.search(r"masters|1000|finals|open de france|australian open|roland|wimbledon|us open",
                                         str(name), re.I))

def espn_matches(start, end):
    """All ESPN ATP + WTA matches (singles and doubles) for tournaments overlapping [start, end]."""
    out, events = [], []
    for tour in ("atp", "wta"):
        data, _ = fetch(ESPN.format(tour=tour, d0=start.strftime("%Y%m%d"), d1=end.strftime("%Y%m%d")))
        for ev in (data or {}).get("events", []):
            ev_venue = (ev.get("venue") or {}).get("displayName")
            events.append({"tour": tour, "event": ev.get("name"), "start": ev.get("date"), "end": ev.get("endDate"),
                           "major": ev.get("major"), "venue": ev_venue})
            for g in ev.get("groupings", []):
                for c in g.get("competitions", []):
                    kind = (c.get("type") or {}).get("slug", "")
                    st = ((c.get("status") or {}).get("type") or {})
                    sides = []
                    for comp in c.get("competitors", []):
                        if comp.get("athlete"):
                            names = [comp["athlete"].get("displayName")]
                        else:
                            names = [a.get("displayName") for a in ((comp.get("roster") or {}).get("athletes") or [])]
                        ls = [l.get("value") or 0 for l in comp.get("linescores") or []]
                        sides.append({"names": names, "winner": comp.get("winner"), "games": ls})
                    if len(sides) != 2:
                        continue
                    venue = (c.get("venue") or {}).get("fullName") or ev_venue
                    out.append({"id": c.get("id"), "date": c.get("date"), "event": ev.get("name"),
                                "major": ev.get("major"), "venue": venue, "doubles": "doubles" in kind,
                                "round": (c.get("round") or {}).get("displayName", ""),
                                # ESPN's format field says 5 even for best-of-3 events, so infer it
                                "best_of": 5 if (ev.get("major") and kind.startswith("mens-singles")) else 3,
                                "status": st.get("name", ""), "completed": bool(st.get("completed")),
                                "note": " ".join(n.get("text", "") for n in c.get("notes") or []), "sides": sides})
    return out, events

def side_of(m, player):
    for i, s in enumerate(m["sides"]):
        if any(same_player(player, n) for n in s["names"] if n):
            return i
    return None

def player_flags(player, opponent, commence, matches, events):
    """Warning signs for `player` from public results before `commence`."""
    t0 = ts(commence)
    hist = []
    for m in matches:
        i = side_of(m, player)
        if i is None or not m["completed"] or not m["date"]:
            continue
        d = ts(m["date"])
        if d >= t0 - timedelta(hours=1):
            continue
        hist.append((d, m, i))
    hist.sort(key=lambda x: x[0])
    f = {k: False for k in PLAYER_FLAGS}
    info = {"n": len(hist), "last": ""}
    if not hist:
        return f, info  # no ESPN coverage: leave everything False, n=0 marks it as unknown
    d_last, m_last, _ = hist[-1]
    info["last"] = f"{d_last:%Y-%m-%d} {m_last['event']} {m_last['round']} ({m_last['status'].replace('STATUS_', '').lower()})"
    for d, m, i in hist:
        age = t0 - d
        me, opp = m["sides"][i], m["sides"][1 - i]
        sets = max(len(me["games"]), len(opp["games"]))
        games = sum(me["games"]) + sum(opp["games"])
        if age <= timedelta(hours=30):
            f["played_yesterday"] = True
        if age <= timedelta(days=3):
            if m["doubles"]:
                f["doubles_3d"] = True
            elif sets >= m["best_of"] or (m["best_of"] == 3 and games >= 30) or games >= 50:
                f["long_match_3d"] = True
        if age <= timedelta(days=30) and me["winner"] is False:
            if m["status"] == "STATUS_RETIRED":
                f["retired_30d"] = True
            if m["status"] == "STATUS_WALKOVER":
                f["walkover_30d"] = True
        if (age <= timedelta(days=9) and not m["doubles"] and me["winner"]
                and re.fullmatch(r"(the )?finals?|championship", m["round"].strip(), re.I)):
            f["won_title_last_week"] = True
    f["heavy_week"] = sum(1 for d, _, _ in hist if t0 - d <= timedelta(days=7)) >= 4

    # current tournament: the ESPN match between these two players around the start time, if listed
    cur = None
    for m in matches:
        a, b = side_of(m, player), side_of(m, opponent)
        if a is not None and b is not None and a != b and m["date"] and abs(ts(m["date"]) - t0) <= timedelta(days=2):
            cur = m; break
    cur_event = cur["event"] if cur else None
    cur_cont = continent(cur["venue"]) if cur else None
    prev = [(d, m) for d, m, _ in hist if m["event"] != cur_event] if cur_event else []
    if prev and cur_cont:
        d, m = prev[-1]
        pc = continent(m["venue"])
        if pc and pc != cur_cont and t0 - d <= timedelta(days=5):
            f["travel"] = True
    if cur and not big_event(cur["event"], cur["major"]):
        for e in events:
            if e["event"] != cur_event and e["start"] and big_event(e["event"], e["major"]):
                if timedelta(days=0) < ts(e["start"]) - t0 <= timedelta(days=10):
                    f["bigger_event_next_week"] = True
    return f, info

# ---------------------------------------------------------------- odds
def tennis_sports():
    data, _ = fetch(f"{ODDS}/sports?apiKey={api_key()}")  # free call
    return [s for s in data or [] if s.get("group") == "Tennis" and s.get("active") and not s.get("has_outrights")]

def h2h(ev, book):
    for b in ev.get("bookmakers", []):
        if b["key"] == book:
            for m in b["markets"]:
                if m["key"] == "h2h" and len(m["outcomes"]) == 2:
                    return {o["name"]: o["price"] for o in m["outcomes"]}
    return None

def scan(min_dog=500, hours=36):
    rows = read_csv(LOG)
    by_id = {r["match_id"]: r for r in rows}
    prices = []  # new rows only: prices.csv is appended to, never read back
    t = now()
    found, credits = [], None
    sports = tennis_sports()
    if not sports:
        print("No active tennis tournaments on The Odds API right now.")
    for s in sports:
        data, credits = fetch(f"{ODDS}/sports/{s['key']}/odds?" + urllib.parse.urlencode(
            {"apiKey": api_key(), "bookmakers": BOOKS, "markets": "h2h", "oddsFormat": "american"}))
        for ev in data or []:
            start = ts(ev["commence_time"])
            fd = h2h(ev, "fanduel")
            if not fd or start <= t or start - t > timedelta(hours=hours):
                continue
            dog = max(fd, key=fd.get); fav = min(fd, key=fd.get)
            if dog == fav:
                continue
            prices.append({"match_id": ev["id"], "seen_at": t.strftime("%Y-%m-%d %H:%M UTC"),
                           "commence": ev["commence_time"], "dog": dog, "dog_price": fd[dog], "fav_price": fd[fav]})
            if ev["id"] in by_id:  # already logged: refresh closing price only
                r = by_id[ev["id"]]
                if r["dog"] == dog or r["dog"] in fd:
                    r["last_dog_price"] = fd[r["dog"]]; r["last_seen_at"] = t.strftime("%Y-%m-%d %H:%M UTC")
                continue
            if fd[dog] < min_dog:
                continue
            sharp = h2h(ev, "pinnacle") or h2h(ev, "betfair_ex_eu")
            pin_fair = ""
            if sharp and dog in sharp and len(sharp) == 2:
                p = {k: implied(v) for k, v in sharp.items()}
                pin_fair = round(100 * p[dog] / sum(p.values()), 1)
            found.append((s, ev, fav, dog, fd, pin_fair))

    if found:
        lo = t - timedelta(days=35); hi = t + timedelta(days=12)
        matches, events = espn_matches(lo, hi)
    for s, ev, fav, dog, fd, pin_fair in found:
        ff, finfo = player_flags(fav, dog, ev["commence_time"], matches, events)
        df, _ = player_flags(dog, fav, ev["commence_time"], matches, events)
        fav_list = [k for k, v in ff.items() if v]
        r = {"match_id": ev["id"], "logged_at": t.strftime("%Y-%m-%d %H:%M UTC"), "commence": ev["commence_time"],
             "tournament": s.get("title", s["key"]), "favorite": fav, "dog": dog, "fav_price": fd[fav],
             "dog_price": fd[dog], "dog_implied_pct": round(100 * implied(fd[dog]), 1), "pin_dog_fair_pct": pin_fair,
             "fav_flags": " ".join(fav_list), "dog_flags": " ".join(k for k, v in df.items() if v),
             "n_fav_flags": len(fav_list), "fav_espn_matches": finfo["n"], "fav_last_match": finfo["last"],
             "notes": "" if finfo["n"] else "no ESPN history for favourite (flags unknown)",
             "last_dog_price": fd[dog], "last_seen_at": t.strftime("%Y-%m-%d %H:%M UTC"), "dog_open_price": fd[dog]}
        rows.append(r); by_id[ev["id"]] = r
        print(f"NEW  {r['tournament']}: {fav} {fd[fav]:+d} vs {dog} {fd[dog]:+d}  flags: {r['fav_flags'] or '-'}")

    # line movement toward the dog since first seen (counts as a flag on the favourite)
    for r in rows:
        if r.get("result") or not r.get("last_dog_price"):
            continue
        moved = 100 * (implied(r["last_dog_price"]) - implied(r["dog_open_price"] or r["dog_price"]))
        fl = set(r["fav_flags"].split())
        if moved >= STEAM_PTS and "dog_steamed" not in fl:
            fl.add("dog_steamed"); r["fav_flags"] = " ".join(sorted(fl)); r["n_fav_flags"] = len(fl)
            print(f"STEAM {r['favorite']} vs {r['dog']}: dog {int(float(r['dog_open_price'])):+d} -> "
                  f"{int(float(r['last_dog_price'])):+d}")
    write_csv(LOG, rows, COLS)
    new = not os.path.exists(PRICES) or os.path.getsize(PRICES) == 0
    os.makedirs(os.path.dirname(PRICES), exist_ok=True)
    with open(PRICES, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["match_id", "seen_at", "commence", "dog", "dog_price", "fav_price"])
        if new:
            w.writeheader()
        w.writerows(prices)
    print(f"{len(found)} new longshot matches, {len(rows)} logged in total. Odds API credits left: {credits}")

# ---------------------------------------------------------------- grading and report
def grade():
    rows = read_csv(LOG)
    todo = [r for r in rows if not r.get("result") and ts(r["commence"]) < now() - timedelta(hours=2)]
    if not todo:
        print("Nothing to grade."); return
    t0 = min(ts(r["commence"]) for r in todo) - timedelta(days=2)
    matches, _ = espn_matches(t0, now())
    n = 0
    for r in todo:
        c = ts(r["commence"])
        for m in matches:
            if m["doubles"] or not m["completed"] or not m["date"] or abs(ts(m["date"]) - c) > timedelta(days=2):
                continue
            i, j = side_of(m, r["dog"]), side_of(m, r["favorite"])
            if i is None or j is None or i == j:
                continue
            dog_won = bool(m["sides"][i]["winner"])
            sets_done = sum(1 for a, b in zip(*(s["games"] for s in m["sides"]))  # won sets only: not 6-5 or 6-6
                            if (max(a, b) >= 6 and abs(a - b) >= 2) or sorted((a, b)) == [6, 7])
            void = (m["status"] == "STATUS_WALKOVER" or
                    (m["status"] == "STATUS_RETIRED" and
                     (RETIRE_RULE == "void" or (RETIRE_RULE == "one_set" and sets_done < 1))))
            r["score"] = m["note"] or m["status"]
            if void:
                r["result"], r["profit"] = "void", 0
            else:
                r["result"] = "dog_won" if dog_won else "fav_won"
                r["profit"] = round(float(r["dog_price"]) / 100, 2) if dog_won else -1
            last = r.get("last_dog_price") or r["dog_price"]
            pts = round(100 * (implied(last) - implied(r["dog_price"])), 1)  # >0: dog shortened after we logged
            r["clv_pts"] = pts; r["beat_close"] = pts > 0 if pts != 0 else ""
            n += 1
            break
        else:
            if ts(r["commence"]) < now() - timedelta(days=4):
                r["result"], r["notes"] = "ungraded", (r.get("notes", "") + " no ESPN result found").strip()
    write_csv(LOG, rows, COLS)
    print(f"Graded {n} of {len(todo)} matches.")

def report():
    rows = [r for r in read_csv(LOG) if r.get("result") in ("dog_won", "fav_won")]
    allrows = read_csv(LOG)
    print(f"{len(allrows)} logged, {len(rows)} graded (voids and ungraded excluded).\n")
    if not rows:
        return
    def line(label, rs):
        if not rs:
            return
        n = len(rs); w = sum(r["result"] == "dog_won" for r in rs)
        exp = sum(float(r["dog_implied_pct"]) for r in rs) / n
        cl = sum(100 * implied(r.get("last_dog_price") or r["dog_price"]) for r in rs) / n
        prof = sum(float(r["profit"]) for r in rs)
        clv = [float(r["clv_pts"]) for r in rs if r.get("clv_pts") not in ("", None)]
        bc = [r for r in rs if r.get("beat_close") in ("True", "False")]
        print(f"{label:<26}{n:>5}{100*w/n:>9.1f}%{exp:>10.1f}%{cl:>10.1f}%{100*prof/n:>+9.1f}%"
              f"{(sum(clv)/len(clv) if clv else 0):>+9.2f}"
              f"{(100*sum(r['beat_close']=='True' for r in bc)/len(bc) if bc else 0):>9.0f}%")
    print(f"{'group':<26}{'n':>5}{'dog win':>10}{'open px':>11}{'close px':>11}{'ROI':>10}{'CLV pts':>9}{'beat CL':>10}")
    line("all longshots", rows)
    line("favourite unflagged", [r for r in rows if not r["fav_flags"] and int(r["fav_espn_matches"] or 0) > 0])
    line("favourite 1+ flags", [r for r in rows if r["fav_flags"]])
    line("favourite 2+ flags", [r for r in rows if int(r["n_fav_flags"] or 0) >= 2])
    line("no ESPN history", [r for r in rows if int(r["fav_espn_matches"] or 0) == 0])
    for k in FLAG_HELP:
        line(k, [r for r in rows if k in r["fav_flags"].split()])
    print("\n'open px' / 'close px' = average FanDuel implied win chance for the dog when logged / at the last"
          "\nscan before the start. A flag only matters if dog win % beats close px over a few hundred matches."
          "\ndog_steamed beats the close by construction, so judge it on win % vs close px, not on CLV.")

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["scan", "grade", "report", "run", "flags"])
    ap.add_argument("--min-dog", type=int, default=500, help="minimum FanDuel dog price, American (default 500)")
    ap.add_argument("--hours", type=float, default=36, help="only matches starting within N hours")
    ap.add_argument("--every", type=float, default=15, help="minutes between scans for 'run'")
    a = ap.parse_args()
    if a.cmd == "scan":
        scan(a.min_dog, a.hours)
    elif a.cmd == "grade":
        grade()
    elif a.cmd == "report":
        report()
    elif a.cmd == "flags":
        for k, v in FLAG_HELP.items():
            print(f"{k:<24}{v}")
    else:
        last_grade = 0
        while True:
            try:
                scan(a.min_dog, a.hours)
                if time.time() - last_grade > 3600:
                    grade(); last_grade = time.time()
            except Exception as e:  # keep running through network blips
                print("error:", e)
            time.sleep(a.every * 60)

if __name__ == "__main__":
    main()
