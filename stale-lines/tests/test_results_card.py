"""Offline test for the daily results graphics (results_card.py; Thomas, 2026-12-27): one image with each 9 AM message, with
the same numbers; no image, and a sentence why, on a day it would mislead; the message always goes out. Temp files, fake
Discord. `python test_results_card.py FOLDER` also saves the images, to look at."""
import io, json, os, sys, tempfile, urllib.error
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image
import results_card as R
import stale_lines as S

tmp = tempfile.mkdtemp()
S.TRACK, S.LOG = tmp, os.path.join(tmp, "s.log")
import clv as C
C.ALERTS = os.path.join(tmp, "alerts.json")
SAVE = sys.argv[1] if len(sys.argv) > 1 else None
DAY = date(2026, 12, 22)
drawn, draw = [], R.draw
R.draw = lambda d: drawn.append(d) or draw(d)


def image(name, png):
    """What was drawn; png is a whole 2160 x 2700 picture that Discord takes (10 MB)."""
    im = Image.open(io.BytesIO(png))
    im.load()
    assert im.format == "PNG" and im.size == (2160, 2700) and len(png) < 2_000_000, (name, im.size, len(png))
    if SAVE:
        with open(os.path.join(SAVE, name + ".png"), "wb") as f:
            f.write(png)
    return drawn[-1]


def p(result="won", pl="1.0", market="In-game points", clv=5.0, up=False, at="2026-12-23T00:40:00Z", game="g1"):
    return {"result": result, "pl": pl, "market": market, "clv": clv, "up": up, "at": at, "game": game}


def row(i, result="win", profit="1.0", sport="NBA", key="basketball_nba", market="player_points", player="P", clv="2.0",
        at="2026-12-23T00:40:00Z", event="g1"):
    return {**{c: "" for c in S.COLS}, "pick": "Over", "point": "4.5", "book": "fanduel", "price": "100", "ev": "3.0", "game": "A @ B",
            "id": str(i), "result": result, "profit": profit, "sport": sport, "sport_key": key, "market": market,
            "player": player, "clv": clv, "commence": at, "first_seen": at, "event_id": event}


log = lambda *rs: {r["id"]: r for r in rs}

# ---- the live plays: their numbers, best market first, the ones still up last
ps = [p(pl="1.2", up=True), p("lost", "-1.0", clv=-2.0), p("lost", "-1.0", "In-game threes", None, True, game="g2"),
      p("push", "0.0", "In-game threes"), p("void", "0.0", "Moneyline", None)]
png, note = R.live(ps, DAY)
d = image("live", png)
assert note is None and (d["title"], d["date"]) == ("Live plays", "DAILY RESULTS · TUE DEC 22"), d
assert d["sub"] == "5 plays across 2 NBA games, 1 unit each" and [s[:2] for s in d["stats"]] == [
    ("RECORD", "1-2-1"), ("ROI", "\u221220.0%"), ("AVG CLV", "+2.7%"), ("BEAT KALSHI", "67%")], d
assert [(n, rec, round(u, 2)) for n, rec, u in d["rows"]] == [("Points", "1-1", 0.2), ("Threes", "0-1-1", -1.0)], d  # the void has no row
assert d["extra"][:2] == ("2 still up 1 min later", "1-1") and [round(x, 2) for x in d["curve"]] == [0, 1.2, 0.2, -0.8, -0.8], d
# in the order they were logged, whatever the order of the log
png, _ = R.live([p(at="2026-12-23T02:00:00Z"), p("lost", "-1.0")], DAY)
assert drawn[-1]["curve"] == [0, -1, 0] and image("even", png)["units"] == 0

# ---- days it would mislead: no image and a sentence; nothing to show: neither
assert R.live([], DAY) == (None, None) == R.stale({}, DAY)
assert R.stale(log(row(1, at="2026-12-24T00:40:00Z")), DAY) == (None, None)            # another day's play
assert R.live([p("void", "0"), p("no result", "")], DAY) == (None, "No graphic today: every play was void.")
assert R.live([p("", "")] * 3, DAY) == (None, "No graphic today: 3 of 3 plays aren't graded yet.")
assert R.live([p()] * 7 + [p("", "")] * 2, DAY) == (None, "No graphic today: 2 of 9 plays aren't graded yet.")  # over 20%
assert R.stale(log(row(1), row(2, "", "")), DAY) == (None, "No graphic today: 1 of 2 plays aren't graded yet.")
png, note = R.live([p()] * 8 + [p("", "", clv=None)] * 2, DAY)                          # 20%: it goes out and says so
assert note is None and image("two-open", png)["sub"] == "10 plays across 1 NBA game, 1 unit each, 2 not graded yet"

# ---- one play; no closing price at all; a huge day
png, _ = R.live([p("lost", "-1.0", clv=None)], DAY)
d = image("one", png)
assert d["sub"] == "1 play across 1 NBA game, 1 unit each" and [s[1] for s in d["stats"][2:]] == ["\u2013", "\u2013"], d
assert d["extra"][:2] == ("0 still up 1 min later", "0-0") and d["extra"][2] == 0, d
image("huge", R.live([p(pl="12.5", up=True, clv=140.0) for _ in range(1200)] + [p("lost", "-1.0", "In-game rebounds")] * 1100, DAY)[0])
image("huge-loss", R.live([p("lost", "-1.0", "In-game " + k, -5.0, game=str(i)) for i in range(300) for k in
                           ("points", "threes", "rebounds", "assists", "blocks", "steals", "turnovers")], DAY)[0])
assert len(drawn[-1]["rows"]) == R.ROWS and "Other" in [r[0] for r in drawn[-1]["rows"]], drawn[-1]["rows"]
assert R.signed(-0.04) == R.signed(0.04) == "0.0" and R.tone(-0.04) == R.BONE

# ---- the stale lines: the day and the numbers of the message they go with
rs = log(row(1, clv="2.0"), row(2, "loss", "-1.0", market="player_assists", clv="-1.0"), row(3, "void", "0.0", clv="30.0"),
         row(4, "win", "0.9", market="spreads", player="", clv=""), row(5, at="2026-12-23T07:30:00Z"),  # 2:30 AM ET: still the 22nd
         row(6, "loss", "-1.0", at="2026-12-23T08:30:00Z"),                                         # 3:30 AM: the 23rd
         row(7, "push", "0.0", "Soccer", "soccer_epl", "h2h", "", event="g3"))
png, note = R.stale(rs, DAY)
d, msg = image("stale-few-sports", png), S.daily_payload(rs, DAY)
assert note is None and d["stats"][0][1] == "3-1-1" and f"{d['units']:+.2f}u" == "+1.90u", d
assert msg["content"] == "Stale lines, Tue Dec 22: 3-1-1, +1.90u", msg["content"]
assert d["sub"] == "6 plays across 2 games, 1 unit each" and d["extra"] is None, d
assert d["stats"][3][1] == "75%", d                                                     # 3 of 4: the void's CLV isn't counted
assert [r[0] for r in d["rows"]] == ["NBA Points", "NBA game lines", "Soccer", "NBA Assists"], d["rows"]
# many sports: one row each up to five, the two smallest together by name, more than that as "Other"
many = [("NBA", "basketball_nba", "P", 6), ("NBA", "basketball_nba", "", 5), ("NFL", "americanfootball_nfl", "", 4), ("NHL", "icehockey_nhl", "", 3),
        ("EPL", "soccer_epl", "", 1), ("La Liga", "soccer_spain_la_liga", "", 1), ("NCAAF", "americanfootball_ncaaf", "", 1)]
sports = lambda m: log(*(row(f"{s}{i}{n}", "loss" if n % 2 else "win", "-1.0" if n % 2 else "1.0", s, k, "h2h", pl)
                         for i, (s, k, pl, c) in enumerate(m) for n in range(c)))
names = lambda png, name: {r[0]: r[1] for r in image(name, png)["rows"]}
assert names(R.stale(sports(many), DAY)[0], "stale-many-sports") == {
    "NBA props": "3-3", "NBA game lines": "3-2", "NFL": "2-2", "NHL": "2-1", "Soccer, NCAAF": "3-0"}, drawn[-1]["rows"]
assert names(R.stale(sports(many + [("ATP", "tennis_atp_doha", "", 1)]), DAY)[0], "stale-other")["Other"] == "4-0", drawn[-1]["rows"]
total = [sum(int(r[1].split("-")[i]) for r in drawn[-1]["rows"]) for i in (0, 1)]
assert "-".join(map(str, total)) == drawn[-1]["stats"][0][1], (total, drawn[-1]["stats"])  # the rows add up to the record

# ---- the switch: only the markets on the alert list, from the day they were added, and the message says it
with open(C.ALERTS, "w") as f:
    json.dump({"markets": [{"tracker": "Stale lines", "market": S.market_name(row(1)), "added": "2026-12-22"},
                           {"tracker": "Stale lines", "market": S.market_name(row(2, market="player_assists")), "added": "2026-12-23"},
                           {"tracker": "Another", "market": S.market_name(row(4, market="spreads")), "added": "2026-12-01"}]}, f)
assert R.STALE_ALERTED_ONLY is False
R.STALE_ALERTED_ONLY = True
png, note = R.stale(rs, DAY)
assert note == "The graphic counts only the 3 alerted: 2-0, +2.00u." and image("stale-alerted", png)["stats"][0][1] == "2-0", note
R.STALE_ALERTED_ONLY = False

# ---- an image that can't be drawn leaves the message as it is, with a sentence
said, msg = [], {"content": "Stale lines"}
assert R.attach(msg, lambda: 1 / 0, said.append) is None and "ZeroDivisionError" in said[0]
assert msg["content"] == "Stale lines\nNo graphic today: it couldn't be drawn."
msg = {"content": "x"}
assert R.attach(msg, lambda: (b"png", None), said.append) == b"png" and msg == {"content": "x"} and len(said) == 1

# ---- how it is sent: a form with the message and the image; refused with the image, the message goes alone
sent, answers = [], []


class Resp:
    def close(self):
        pass


def fake_urlopen(req, timeout=None):
    sent.append((req.get_header("Content-type"), req.data, timeout))
    code = answers.pop(0) if answers else 200
    if code != 200:
        raise urllib.error.HTTPError(req.full_url, code, "no", {}, io.BytesIO(b'{"retry_after": 0}'))
    return Resp()


S.urllib.request.urlopen, S.log = fake_urlopen, said.append
hook, m = "https://discord.invalid/api/webhooks/1/x", {"content": "@everyone hi", "embeds": [{"title": "t"}]}
png = b"\x89PNG\r\n\x1a\n--\r\nx"
assert S.post(hook, m, png=png)
kind, data, _ = sent[0]
edge = kind.split("boundary=")[1].encode()
assert kind.startswith("multipart/form-data; ") and data.endswith(b"\r\n--" + edge + b"--\r\n"), kind
first, second = (x.split(b"\r\n\r\n", 1) for x in data.split(b"--" + edge)[1:3])
assert b'name="payload_json"' in first[0] and json.loads(first[1]) == {**m, "allowed_mentions": {"parse": []}}, first
assert b'name="files[0]"; filename="results.png"' in second[0] and second[1] == png + b"\r\n", second
for code in (400, 413):
    sent.clear(), said.clear()
    answers[:] = [code]
    assert S.post(hook, m, png=png) and [x[0].split(";")[0] for x in sent] == ["multipart/form-data", "application/json"], sent
    assert json.loads(sent[1][1])["embeds"] == m["embeds"] and "without" in said[0], said
sent.clear()
answers[:] = [429]                                        # rate limited: the same again, image and all
assert S.post(hook, m, png=png) and [x[0].split(";")[0] for x in sent] == ["multipart/form-data"] * 2
sent.clear()
answers[:] = [400, 400]                                   # the cards were refused too: the text alone
assert S.post(hook, m, png=png) and "embeds" not in json.loads(sent[2][1]) and len(sent) == 3
answers[:] = [500]
assert S.post(hook, m, png=png) is False

# ---- the 9 AM message with its image, once; the message goes out when the image fails
sent.clear()
S.DAILY_STATE, S.BACKUPS = os.path.join(tmp, "daily.json"), os.path.join(tmp, "backups")
S.grade_save, S.backup_problem = lambda rows, now: None, lambda now: None
os.environ["STALE_DAILY_WEBHOOK"] = hook
nine = S.ts("2026-12-23T14:00:00Z")
assert S.daily(rs, nine) and len(sent) == 1 and b"\x89PNG" in sent[0][1] and b"3-1-1, +1.90u" in sent[0][1]
assert S.daily(rs, nine + 60) is False and len(sent) == 1
os.remove(S.DAILY_STATE)
R.draw = lambda d: 1 / 0
assert S.daily(rs, nine) and sent[1][0] == "application/json" and "couldn't be drawn" in json.loads(sent[1][1])["content"]
assert said[-1] == "daily results sent for 2026-12-22, no graphic", said[-3:]
print("test_results_card: ok")
