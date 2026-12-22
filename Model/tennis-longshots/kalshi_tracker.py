"""Paper tracker: unusually large single orders on Kalshi Challenger / ITF men / ITF women match markets.
Public read-only Kalshi API only (no account, no key, no trading). Not on the dashboard, no notifications.
Logs to tracking/kalshi_big_trades.csv. Run: python kalshi_tracker.py [--once]
Kalshi trades are anonymous, so this tracks order size only (no accounts).
OFF since 2026-12-22 with the other tennis paper logs (Thomas: "Shut them down"), unless TENNIS_LOGS=1: the service
starts, says so in its log and stops. Its rows had no favourite or underdog since mid December, when OddsPapi's start
times ran out. tracking/kalshi_big_trades.csv stays, and view() still reads it.

Order = fills in one market, same taker side, same second. Flagged if any rule holds:
  10x the market's median order so far (20+ earlier orders) and $500+;  $1,000+  ($2,500+ / $5,000+ noted in 'rule').
Side: dog/fav by the Kalshi price at the scheduled start (or at first sight if later). In-play is estimated from Kalshi's
scheduled time, which is often off for lower tiers. next_price = first trade on the same side 30+ s later (copy price);
P/L per 1 unit at next_price incl. Kalshi's taker fee (7% x P x (1-P)).

Match start (for pre-match / in-play): Kalshi's occurrence_datetime is usually hours AFTER the real start (median ~5 h
in the backtest data), so it is only a last resort. The start used is the earliest of OddsPapi's real start, OddsPapi's
scheduled start (from tracking/fixtures_cache.json, which the dashboard's tennis jobs keep fresh) and Kalshi's time.
in_play_est: "1" in play, "0" pre-match, "?" no OddsPapi fixture found (not counted as either). Rows are re-checked
each cycle, so an order logged as pre-match becomes in-play once OddsPapi reports an earlier real start. An order
whose market closed (match over) within an hour of it is in-play too: 90% of these matches take over an hour from
real start to market close, and both listed start times are sometimes after the match.
Dog / fav = the backed player's Kalshi price just before the start used (pre_at). When the start moves earlier, the
price is looked up again (public trades API), so 'dog' always means the dog before the match. Rows with no OddsPapi
start get no side: their only start is Kalshi's (usually late), so the "pre-match" price would be an in-play one."""
import bisect, csv, json, os, sys, time, urllib.error, urllib.request
from longshots import norm, same_player
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
B = "https://api.elections.kalshi.com/trade-api/v2"
SERIES = {"KXATPCHALLENGERMATCH": "Challenger", "KXITFMATCH": "ITF Men", "KXITFWMATCH": "ITF Women"}
CSV = os.path.join(HERE, "tracking", "kalshi_big_trades.csv")
PRE_ARCHIVE = os.path.join(HERE, "tracking", "kalshi_big_trades_prematch_archive.csv")  # settled pre-match rows, moved out
LOG = os.path.join(HERE, "tracking", "kalshi_tracker.log")
PID = os.path.join(HERE, "tracking", "kalshi_tracker.pid")
FX = os.path.join(HERE, "tracking", "fixtures_cache.json")  # OddsPapi fixtures, written by lowtier.py
COLS = ["logged_at", "trade_time", "tier", "event", "market", "order_side", "player", "opponent", "side", "usd", "contracts",
        "price", "pre_price", "pre_at", "in_play_est", "start_used", "start_src", "market_close", "pre_at_try", "rule", "market_median_usd", "first_of_match", "next_price", "next_time",
        "result", "pl_next", "pl_own"]
FEE = 0.07
GAP = 0.25
CYCLE = 60


def log(s):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {s}\n")


def get(path):
    for i in range(5):
        wait = GAP - (time.time() - get.last)
        if wait > 0:
            time.sleep(wait)
        get.last = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(B + path, headers={
                    "Accept": "application/json", "User-Agent": "research paper tracker (read-only)"}), timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(5 * (i + 1)); continue
            if e.code >= 500:
                time.sleep(10); continue
            log(f"HTTP {e.code} {path[:100]}"); return None
        except Exception as e:
            log(f"{e} {path[:100]}"); time.sleep(10)
    return None
get.last = 0


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def iso(u):
    return datetime.fromtimestamp(u, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fee(p):
    return FEE * p * (1 - p)


def pl(p, won):
    if p is None or won is None:
        return ""
    c = p + fee(p)
    return round((1 - c) / c if won else -1.0, 4)


def rule_of(usd, med):
    r = []
    if usd >= 500 and med is not None and usd >= 10 * med:
        r.append("10x median")
    for v in (5000, 2500, 1000):
        if usd >= v:
            r.append(f"${v:,}+"); break
    return "; ".join(r)



def _fixtures():
    """OddsPapi fixtures from the cache file, re-read only when it changes."""
    try:
        m = os.path.getmtime(FX)
    except OSError:
        return {}
    if _fixtures.m != m:
        try:
            with open(FX, encoding="utf-8") as f:
                fx = json.load(f).get("fixtures") or []
            idx = {}
            for f in fx:
                for t in set(norm(f.get("participant1Name") or "") + norm(f.get("participant2Name") or "")):
                    if len(t) > 2:
                        idx.setdefault(t, []).append(f)
            _fixtures.v, _fixtures.m = idx, m
        except (OSError, ValueError):
            return _fixtures.v
    return _fixtures.v
_fixtures.m, _fixtures.v = None, {}


def match_start(player, opp, kalshi_start):
    """(start unix, source): the earliest of OddsPapi's real start, OddsPapi's scheduled start and Kalshi's time.
    source 'kalshi' means no OddsPapi fixture was found for the pair."""
    best, src = kalshi_start, "kalshi"
    if not player or not opp:
        return best, src
    idx = _fixtures()
    cand = {id(f): f for t in norm(player) if len(t) > 2 for f in idx.get(t, [])}
    for f in cand.values():
        try:
            a, b, st = f.get("participant1Name"), f.get("participant2Name"), ts(f["startTime"])
            real = ts(f["trueStartTime"]) if f.get("trueStartTime") else None
        except (KeyError, TypeError, ValueError):
            continue
        if abs(st - kalshi_start) > 36 * 3600 and kalshi_start < 4e9:
            continue
        if not ((same_player(a, player) and same_player(b, opp)) or (same_player(a, opp) and same_player(b, player))):
            continue
        for u, s in ((st, "oddspapi_sched"), (real, "oddspapi_real")):
            if u is not None and u < best:
                best, src = u, s
        if src == "kalshi":
            src = "kalshi_earliest"  # fixture found, but Kalshi's time was already the earliest
    return best, src


def phase(u, start, src):
    if u >= start + 120:
        return "1"
    return "0" if src != "kalshi" else "?"


class Tracker:
    def __init__(self):
        self.mk = {}       # ticker -> dict(info, last_ts, seen_ids, sizes, trades[(u, side, yes_price)])
        self.ev = {}       # event -> [tickers]
        self.pending = []  # rows waiting for next_price
        self.first = set() # (event, phase, side) already flagged once
        self.fx_seen = -1  # fixture-cache mtime at the last reclassify
        self.rows = self.load_rows()
        for r in self.rows:
            if r["first_of_match"] == "1":
                self.first.add((r["event"], r["in_play_est"], r["side"]))

    def load_rows(self):
        if not os.path.exists(CSV):
            return []
        with open(CSV, encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))

    def save(self):
        tmp = CSV + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, COLS); w.writeheader(); w.writerows(self.rows)
        os.replace(tmp, CSV)

    def list_open(self):
        """(open markets, tiers whose list request failed): a partial list must not make open markets look closed."""
        out, failed = {}, set()
        for s, tier in SERIES.items():
            cur = ""
            for _ in range(5):
                d = get(f"/markets?series_ticker={s}&status=open&limit=1000" + (f"&cursor={cur}" if cur else ""))
                if not d:
                    failed.add(tier); log(f"{s}: market list incomplete, its markets keep their open/closed state")
                    break
                for m in d.get("markets") or []:
                    out[m["ticker"]] = m | {"tier": tier}
                cur = d.get("cursor")
                if not cur:
                    break
        return out, failed

    def trades(self, ticker, min_ts=None, pages=20):
        out, cur = [], ""
        for _ in range(pages):
            d = get(f"/markets/trades?ticker={ticker}&limit=1000" + (f"&min_ts={int(min_ts)}" if min_ts else "") +
                    (f"&cursor={cur}" if cur else ""))
            if not d:
                return None
            out += d.get("trades") or []
            cur = d.get("cursor")
            if not cur:
                break
        return sorted(out, key=lambda t: t["created_time"])

    def price_dog(self, event, ticker, upto):
        """(price of this market's yes side, is it the dog) at time `upto`, from both markets' trades."""
        ms = self.ev.get(event, [])
        best = None
        for t in ms:
            for u, side, yp in self.mk[t]["trades"]:
                if u <= upto and (best is None or u >= best[0]):
                    best = (u, yp if t == ticker else 1 - yp)
        return None if best is None else best[1]

    def on_trades(self, ticker, new, seed=False):
        m = self.mk[ticker]
        now = time.time()
        # aggregate to orders (same second, same taker side); only trades at least 5 s old, the rest wait for next cycle
        orders, waiting = [], False
        for t in new:
            if t["trade_id"] in m["seen"]:
                continue
            u = ts(t["created_time"])
            if not seed and u > now - 5:
                waiting = True
                continue
            m["seen"].add(t["trade_id"])
            yp, c, side = float(t["yes_price_dollars"]), float(t["count_fp"]), t["taker_side"]
            m["trades"].append((u, side, yp))
            m["last_ts"] = max(m["last_ts"], u)
            paid = c * (yp if side == "yes" else 1 - yp)
            if orders and int(orders[-1][0]) == int(u) and orders[-1][1] == side:
                o = orders[-1]; orders[-1] = (o[0], side, o[2] + paid, o[3] + c, yp)
            else:
                orders.append((u, side, paid, c, yp))
        m["trades"].sort()
        for u, side, usd, c, yp in orders:
            arr = m["sizes"]
            med = arr[len(arr) // 2] if len(arr) >= 20 else None
            bisect.insort(arr, usd)
            if seed:
                continue
            r = rule_of(usd, med)
            if not r:
                continue
            info = m["info"]
            on_yes = side == "yes"
            kstart = ts(info.get("occurrence_datetime") or info["expected_expiration_time"])
            event = info["event_ticker"]
            others = [t for t in self.ev.get(event, []) if t != ticker]
            player = info.get("yes_sub_title") if on_yes else (self.mk[others[0]]["info"].get("yes_sub_title") if others else "")
            opp = (self.mk[others[0]]["info"].get("yes_sub_title") if others else "") if on_yes else info.get("yes_sub_title")
            start, src = match_start(player, opp, kstart)
            pre_at = min(start, u - 1)
            pre = self.price_dog(event, ticker, pre_at)
            p_side = yp if on_yes else 1 - yp  # price of the side the order bought
            # the side bought = this market's player (yes) or the opponent (no); dog = that player's pre price < 0.5
            pre_side = None if pre is None else (pre if on_yes else 1 - pre)
            sd = "" if pre_side is None else ("dog" if pre_side < 0.5 else "fav")
            ip = phase(u, start, src)
            key = (event, ip, sd)
            first = "1" if sd and key not in self.first else "0"
            if first == "1":
                self.first.add(key)
            row = {"logged_at": iso(now), "trade_time": iso(u), "tier": info["tier"], "event": event, "market": ticker, "order_side": side,
                   "player": player, "opponent": opp, "side": sd, "usd": round(usd, 2), "contracts": round(c, 2),
                   "price": round(p_side, 4), "pre_price": "" if pre_side is None else round(pre_side, 4), "pre_at": iso(pre_at),
                   "in_play_est": ip, "start_used": iso(start), "start_src": src, "rule": r, "market_median_usd": "" if med is None else round(med, 2),
                   "first_of_match": first, "next_price": "", "next_time": "", "result": "", "pl_next": "", "pl_own": ""}
            self.rows.append(row)
            self.pending.append((row, ticker, on_yes, u))
        return waiting  # True: some trades were too fresh and must be fetched again

    def reclassify(self):
        """Re-check each pre-match / unknown row against the latest OddsPapi fixtures (a real start often appears
        only after the match began). A row only moves toward in-play, or from unknown to known."""
        _fixtures()
        if _fixtures.m == self.fx_seen and all(r.get("start_src") for r in self.rows):
            return  # nothing new to check against
        self.fx_seen = _fixtures.m
        for r in self.rows:
            if r["in_play_est"] == "1" and r.get("start_src"):
                continue
            try:
                u = ts(r["trade_time"])
                old = ts(r["start_used"]) if r.get("start_used") else 9e9  # rows from before this fix: fixture decides
            except ValueError:
                continue
            start, src = match_start(r.get("player"), r.get("opponent"), old)
            if src == "kalshi" and old >= 9e9:
                src = "none"
            new = "1" if r["in_play_est"] == "1" else phase(u, start, src if src != "none" else "kalshi")
            if (new, src, iso(start) if start < 9e9 else "") != (r["in_play_est"], r.get("start_src"), r.get("start_used")):
                r["in_play_est"], r["start_src"], r["start_used"] = new, src, iso(start) if start < 9e9 else ""

    def fix_pre(self, budget=60):
        """Make side / pre_price reflect the price just before the start now used (see module doc)."""
        cache = {}
        for r in self.rows:
            src = r.get("start_src") or ""
            if not src:
                continue  # reclassify fills this first
            try:
                late = r["in_play_est"] == "1" and (not r.get("start_used") or ts(r["start_used"]) >= ts(r["trade_time"]))
            except ValueError:
                late = True
            if src in ("none", "kalshi") or late:  # no real start known: the price before the order is an in-play one
                if r.get("pre_at") != "no_start":
                    r["side"], r["pre_price"], r["pre_at"] = "", "", "no_start"
                continue
            try:
                t = min(ts(r["start_used"]), ts(r["trade_time"])) - 1
                done = ts(r["pre_at"]) if r.get("pre_at") not in ("", None, "no_start", "no_trade") else None
            except ValueError:
                continue
            if done is not None and done <= t + 60:
                continue
            if r.get("pre_at") == "no_trade" and r.get("pre_at_try") == str(int(t)):
                continue
            key = (r["market"], int(t))
            if key not in cache:
                m = self.mk.get(r["market"])
                if m and m["trades"] and m["trades"][0][0] <= t:
                    cache[key] = max(z for z in m["trades"] if z[0] <= t)[2]
                else:
                    if budget <= 0:
                        continue
                    budget -= 1
                    d = get(f"/markets/trades?ticker={r['market']}&max_ts={int(t)}&limit=1")
                    if d is None:
                        continue
                    tr = d.get("trades") or []
                    cache[key] = float(tr[0]["yes_price_dollars"]) if tr else None
            yp = cache[key]
            if yp is None:
                r["side"], r["pre_price"], r["pre_at"], r["pre_at_try"] = "", "", "no_trade", str(int(t))
                continue
            p = yp if r["order_side"] == "yes" else 1 - yp
            r["pre_price"], r["side"], r["pre_at"] = round(p, 4), "dog" if p < 0.5 else "fav", iso(t)

    def fill_next(self):
        keep = []
        for row, ticker, on_yes, u in self.pending:
            event = self.mk[ticker]["info"]["event_ticker"]
            best = None
            for t in self.ev.get(event, []):
                same_player = (t == ticker) == on_yes  # this market's yes side is the player the big order backed
                for v, side, yp in self.mk[t]["trades"]:
                    if v >= u + 30 and (side == "yes") == same_player:
                        if best is None or v < best[0]:
                            best = (v, yp if same_player else 1 - yp)
                        break
            if best:
                row["next_price"], row["next_time"] = round(best[1], 4), iso(best[0])
            elif time.time() - u < 6 * 3600:
                keep.append((row, ticker, on_yes, u))
        self.pending = keep

    def market_end(self, t, m):
        """When the match ended: Kalshi's close time, or the event's last trade if earlier (closing can lag)."""
        try:
            end = ts(m["close_time"])
        except (KeyError, TypeError, ValueError):
            return None
        if t in self.mk:
            ev = self.mk[t]["info"]["event_ticker"]
            last = max((self.mk[x]["last_ts"] for x in self.ev.get(ev, []) if x in self.mk), default=0)
            if last:
                end = min(end, last)
        return end

    def mark_closed(self, r, end):
        r["market_close"] = iso(end)
        if r["in_play_est"] != "1" and end - ts(r["trade_time"]) < 3600:
            r["in_play_est"], r["start_src"] = "1", "closed_within_1h"

    def settle(self):
        open_rows = [r for r in self.rows if r["result"] == ""]
        # settled pre-match rows from before the close check: look their markets up once (a few per cycle)
        old = [r for r in self.rows if r["result"] and r["in_play_est"] != "1" and not r.get("market_close")]
        markets = {r["market"] for r in open_rows} | {r["market"] for r in old[:40]}
        res, ends, fetched = {}, {}, set()
        for t in markets:
            if t in self.mk and self.mk[t].get("open"):
                continue
            d = get(f"/markets/{t}")
            if d:
                fetched.add(t)
            m = (d or {}).get("market") or {}
            if m.get("result") in ("yes", "no"):
                res[t] = m["result"]
                ends[t] = self.market_end(t, m)
        for r in old:
            if ends.get(r["market"]):
                self.mark_closed(r, ends[r["market"]])
            elif r["market"] in fetched:
                r["market_close"] = "n/a"  # looked up, no close time: don't ask again
        for r in open_rows:
            if r["market"] not in res:
                continue
            if ends.get(r["market"]):
                self.mark_closed(r, ends[r["market"]])
            yes_won = res[r["market"]] == "yes"
            won = yes_won if r["order_side"] == "yes" else not yes_won
            r["result"] = "won" if won else "lost"
            r["pl_next"] = pl(float(r["next_price"]) if r["next_price"] else None, won)
            r["pl_own"] = pl(float(r["price"]), won)

    def archive_pre(self):
        """Pre-match orders are no longer tracked (backtest showed no edge, Dec 2026). They are still logged at first,
        because a row can move to in-play later (real start reported, or market closed within the hour). Once a row
        is settled, its close checked and it is still pre-match, it moves to PRE_ARCHIVE."""
        done = [r for r in self.rows if r["in_play_est"] == "0" and r["result"] and r.get("market_close")]
        if not done:
            return
        new = not os.path.exists(PRE_ARCHIVE)
        with open(PRE_ARCHIVE, "a", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, COLS, extrasaction="ignore")
            if new:
                w.writeheader()
            w.writerows(done)
        ids = {id(r) for r in done}
        self.rows = [r for r in self.rows if id(r) not in ids]

    def cycle(self):
        opn, failed = self.list_open()
        for t in self.mk.values():
            if t["info"]["tier"] not in failed:
                t["open"] = t["info"]["ticker"] in opn
        for t, m in opn.items():
            if t not in self.mk:
                self.mk[t] = {"info": m, "last_ts": 0, "seen": set(), "sizes": [], "trades": [], "vol": None, "open": True}
                self.ev.setdefault(m["event_ticker"], []).append(t)
                tr = self.trades(t)
                if tr is not None:
                    self.on_trades(t, tr, seed=True)
                    self.mk[t]["vol"] = m.get("volume_fp")
                continue
            x = self.mk[t]
            x["info"] = m | {"tier": x["info"]["tier"]}
            if m.get("volume_fp") != x["vol"]:
                tr = self.trades(t, min_ts=max(0, x["last_ts"] - 2), pages=5)
                if tr is not None:
                    # trades left for the next cycle are already in this volume: fetch again even if it doesn't move
                    x["vol"] = None if self.on_trades(t, tr) else m.get("volume_fp")
        self.fill_next()
        self.reclassify()
        self.fix_pre()
        self.settle()
        self.archive_pre()
        self.save()
        # forget closed markets once their rows are settled and no next-price is pending
        live = {r["market"] for r in self.rows if r["result"] == ""} | {p[1] for p in self.pending}
        for t in [t for t, m in self.mk.items() if not m["open"] and t not in live]:
            ev = self.mk[t]["info"]["event_ticker"]
            del self.mk[t]
            self.ev[ev] = [z for z in self.ev.get(ev, []) if z != t]


VIEW_RULES = [("$5,000+", lambda r: r["usd"] >= 5000), ("$2,500+", lambda r: r["usd"] >= 2500),
              ("$1,000+", lambda r: r["usd"] >= 1000), ("10x median, $500+", lambda r: "10x median" in r["rule"])]


def view(recent=1500):
    """Read-only summary of tracking/kalshi_big_trades.csv for the dashboard (no API calls).
    Copy bets = the first order per match, phase and side that meets each rule (as in the backtest)."""
    rows = []
    if os.path.exists(CSV):
        with open(CSV, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                try:
                    r["usd"] = float(r["usd"]); r["price"] = float(r["price"])
                except (TypeError, ValueError):
                    continue
                for k in ("next_price", "pre_price", "pl_next", "pl_own", "contracts"):
                    r[k] = float(r[k]) if r.get(k) not in ("", None) else None
                rows.append(r)
    rows.sort(key=lambda r: r["trade_time"])
    summary = []
    unverified = sum(1 for r in rows if r["in_play_est"] == "?")
    rows = [r for r in rows if r["in_play_est"] == "1"]  # pre-match orders are no longer tracked (see archive_pre)
    for phase, ph in (("in-play", "1"),):
        for side in ("dog", "fav"):
            for name, f in VIEW_RULES:
                seen, bets, n_all = set(), [], 0
                for r in rows:
                    if r["in_play_est"] != ph or r["side"] != side or not f(r):
                        continue
                    n_all += 1
                    if r["event"] in seen:
                        continue
                    seen.add(r["event"]); bets.append(r)
                s_all = [b for b in bets if b["result"] in ("won", "lost")]
                s = sn = [b for b in s_all if b["pl_next"] is not None]  # one base for won / settled / implied / ROI
                summary.append({
                    "phase": phase, "side": side, "rule": name, "orders": n_all, "copy_bets": len(bets),
                    "unpriced": len(s_all) - len(s), "settled": len(s), "wins": sum(b["result"] == "won" for b in s),
                    "implied": round(100 * sum(b["next_price"] for b in sn) / len(sn), 1) if sn else None,
                    "pl_next": round(sum(b["pl_next"] for b in sn), 2) if sn else None,
                    "roi_next": round(100 * sum(b["pl_next"] for b in sn) / len(sn), 1) if sn else None,
                    "pl_own": round(sum(b["pl_own"] for b in s if b["pl_own"] is not None), 2) if s else None,
                    "roi_own": round(100 * sum(b["pl_own"] for b in s if b["pl_own"] is not None) / len(s), 1) if s else None})
    keep = ("trade_time", "tier", "event", "player", "opponent", "side", "usd", "price", "pre_price", "in_play_est",
            "rule", "next_price", "result", "pl_next", "pl_own")
    last = [{k: r.get(k) for k in keep} for r in rows[-recent:]][::-1]
    started = rows[0]["trade_time"] if rows else None
    alive = os.path.exists(LOG) and time.time() - os.path.getmtime(LOG) < 600
    return {"summary": summary, "recent": last, "total": len(rows), "since": started, "tracker_running": alive,
            "unverified": unverified,
            "today": sum(1 for r in rows if r["trade_time"][:10] == iso(time.time())[:10])}


def main():
    os.makedirs(os.path.dirname(CSV), exist_ok=True)
    once = "--once" in sys.argv
    if not once and os.environ.get("TENNIS_LOGS") != "1":
        log("off (Thomas, 2026-12-22: tennis paper logs shut down); TENNIS_LOGS=1 turns them back on")
        return  # a clean exit: systemd leaves the service stopped (Restart=on-failure)
    if not once:
        open(PID, "w").write(str(os.getpid()))
    T = Tracker()
    log(f"start pid {os.getpid()}")
    while True:
        t0 = time.time()
        try:
            T.cycle()
        except Exception as e:
            log(f"cycle error: {e!r}")
        if once:
            break
        n = sum(1 for r in T.rows if r["logged_at"][:10] == iso(time.time())[:10])
        log(f"cycle {time.time() - t0:.0f}s, {len(T.mk)} markets, {n} rows today")
        time.sleep(max(5, CYCLE - (time.time() - t0)))


if __name__ == "__main__":
    main()
