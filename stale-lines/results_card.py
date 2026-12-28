"""The daily results graphics: one PNG (2160 x 2700, 4:5) for the live plays and one for the stale lines, posted with the
9 AM results (Thomas, 2026-12-27: "New pair every morning. Same template"). The design is the pair he approved that day
for Dec 26 (Claude Design canvas "Linesmith daily results"), in the Linesmith brand kit: only the 21+ and help line at the
bottom, no "paper" on the image (he took it off; the message it goes with says paper in its footer).

live(plays, day) gets the plays nba_live_daily.py alerted (Thomas: "Only alerted plays"), so it shows the record of the
message it goes with; stale(rows, day) gets the scanner's log from stale_lines.daily() and counts only the plays that were
sent to Discord (Thomas, 2026-12-28), by the record of the alerts themselves (lateness.taken()), so a later change of the
alert rules changes no past day. The message beside it still counts every logged play, so it gets a sentence with the
graphic's own record. Both return (png, note): the image or None, and a sentence for the message or None. No image without
a graded play, or while over MAX_OPEN of the day's plays have no result yet; up to that, the image says how many are
missing. attach() adds it to a message and never stops the message itself.
Pure drawing with Pillow (pinned in requirements.txt already) and the files in card_assets/: no network, no log is changed."""
import io, json, os

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "card_assets")  # logo; font subsets (OFL.txt), their kerning
STALE_ALERTED_ONLY = True  # the stale lines graphic: only the plays sent to Discord (True) or every logged play, as in the message
MAX_OPEN = 0.2  # most of a day's plays that may still be ungraded for the image to go out
ROWS = 5  # market rows, the "still up" row not counted

K, W, H = 2, 1080, 1350  # everything below is in units of a 1080 x 1350 page, drawn K times as large
L, R = 64, 1016  # left and right edge of the content
FORGE, LINE, SEAM, SLAG, ASH, BONE = "#0D0C0B", "#1F1C1A", "#332E29", "#6E675F", "#A39C92", "#EDE8DF"
MOLTEN, TIP, GREEN, RED = "#FF5A1F", "#FFF3E6", "#4FE3A8", "#FF6B7A"
WIDE, SLIM, BODY, SEMI, MONO, BOLD = ("archivo-wide-800", "archivo-condensed-800", "inter-tight-500", "inter-tight-600",
                                      "jetbrains-mono-500", "jetbrains-mono-700")
WON, LOST = ("win", "won"), ("loss", "lost")


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def signed(v, end=""):
    """+1.2 / −1.2 with a real minus sign; what rounds to nothing is 0.0, never -0.0."""
    v = round(v, 1)
    return ("0.0" if v == 0 else f"{v:+.1f}".replace("-", "\u2212")) + end


def tone(v):
    v = round(v, 1)
    return GREEN if v > 0 else RED if v < 0 else BONE


def count(ps):
    """The figures of some plays. A play: result (win / won, loss / lost, push, void, "no result" or "" for none yet), pl
    (units), clv (% or None), at (its place in the day), game, market."""
    g = [p for p in ps if p["result"] in WON + LOST + ("push",)]
    w, l = sum(p["result"] in WON for p in g), sum(p["result"] in LOST for p in g)
    units, clv = sum(num(p["pl"]) or 0 for p in g), [p["clv"] for p in ps if p["clv"] is not None]
    return {"n": len(ps), "graded": len(g), "record": f"{w}-{l}" + (f"-{len(g) - w - l}" if len(g) > w + l else ""),
            "units": units, "roi": 100 * units / len(g) if g else None, "clv": sum(clv) / len(clv) if clv else None,
            "beat": 100 * sum(c > 0 for c in clv) / len(clv) if clv else None, "open": sum(not p["result"] for p in ps)}


def missing(t, plays="play"):
    """Why a day with plays gets no image, or None when it does."""
    if t["open"] > MAX_OPEN * t["n"]:
        return f"No graphic today: {t['open']} of {t['n']} {plays}s aren't graded yet."
    return None if t["graded"] else f"No graphic today: every {plays} was void."


def market_rows(groups):
    """(name, record, units) of each group with a graded play, best first."""
    out = [(name, count(ps)) for name, ps in groups.items()]
    return sorted(((n, t["record"], t["units"]) for n, t in out if t["graded"]), key=lambda x: -x[2])


def card(title, day, ps, groups, beat, games="game", extra=None):
    """The PNG of one day. groups: {market name: its plays}; beat: the label of the share of plays that beat the close;
    extra: a last row of its own, (name, plays)."""
    t = count(ps)
    g = len({p["game"] for p in ps})
    curve, u = [0.0], 0.0
    for p in sorted((p for p in ps if p["result"] in WON + LOST + ("push",)), key=lambda p: p["at"]):
        u += num(p["pl"]) or 0
        curve.append(u)
    pct = lambda v, f: ("\u2013", BONE) if v is None else f(v)
    x = extra and count(extra[1])
    return draw({"title": title, "date": f"DAILY RESULTS · {day:%a %b} {day.day}".upper(), "units": t["units"], "curve": curve,
                 "sub": f"{t['n']:,} play{'' if t['n'] == 1 else 's'} across {g} {games}{'' if g == 1 else 's'}, 1 unit each"
                        + (f", {t['open']} not graded yet" if t["open"] else ""),
                 "stats": [("RECORD", t["record"], BONE), ("ROI", *pct(t["roi"], lambda v: (signed(v, "%"), tone(v)))),
                           ("AVG CLV", *pct(t["clv"], lambda v: (signed(v, "%"), tone(v)))),
                           (beat, *pct(t["beat"], lambda v: (f"{v:.0f}%", BONE)))],
                 "rows": market_rows(groups), "extra": x and (extra[0], x["record"], x["units"])})


# ---------------------------------------------------------------- the two graphics
def attach(msg, make, log):
    """make() -> (png, note): the image to post with msg, its note added to msg's text. An image that can't be drawn is
    left out: the results go out without it."""
    try:
        png, note = make()
    except Exception as e:
        log(f"results graphic: {type(e).__name__}: {e}")
        png, note = None, "No graphic today: it couldn't be drawn."
    if note:
        msg["content"] += "\n" + note
    return png


def live(ps, day):
    """The live plays' graphic. ps: the day's alerted plays as nba_live_daily.plays() has them (up: still up at the next
    check about a minute later)."""
    if not ps:
        return None, None
    why = missing(count(ps))
    if why:
        return None, why
    groups = {}
    for p in ps:
        groups.setdefault(p["market"].replace("In-game ", "").capitalize(), []).append(p)
    up = [p for p in ps if p["up"]]
    return card("Live plays", day, ps, fold(groups), "BEAT KALSHI", "NBA game", (f"{len(up)} still up 1 min later", up)), None


def stale(rows, day):
    """The stale lines' graphic. rows: the scanner's log ({id: row}); day: the dashboard's day, as in daily_payload()."""
    import stale_lines as S
    rs, plays = [r for r in rows.values() if S.bet_day(S.ts(r["commence"])) == day], "play"
    if not rs:
        return None, None
    if STALE_ALERTED_ONLY:
        import lateness
        sent, plays = lateness.taken(), "alerted play"
        rs = [r for r in rs if r["id"] in sent]
        if not rs:
            return None, "No graphic today: none of these plays was alerted."
    ps, groups = [], {}
    for r in rs:
        p = {"result": r.get("result") or "", "pl": r.get("profit"), "clv": S.play_clv(r), "game": r["event_id"],
             "at": (r["commence"], r["first_seen"]), "market": S.market_name(r)}
        ps.append(p)
        groups.setdefault(sport_group(r), []).append(p)
    t = count(ps)
    if missing(t):
        return None, missing(t, plays)
    few = len(groups) < 4 and "NBA props" in groups
    if few:  # few sports: the NBA props by market, one row more
        for p in groups.pop("NBA props"):
            groups.setdefault(p["market"], []).append(p)
    note = f"The graphic counts only the {t['n']} alerted: {t['record']}, {t['units']:+.2f}u." if STALE_ALERTED_ONLY else None
    return card("Stale lines", day, ps, fold(groups, ROWS + few), "BEAT CLOSE"), note


def sport_group(r):
    """The row a stale line counts in: its sport, the NBA's props and game lines apart, soccer and tennis as one each."""
    k = r.get("sport_key") or ""
    if r["sport"] == "NBA":
        return "NBA props" if r.get("player") else "NBA game lines"
    return "Soccer" if k.startswith("soccer_") else "Tennis" if k.startswith("tennis_") else r["sport"]


def fold(groups, most=ROWS):
    """At most `most` groups: the ones with the most plays, the rest as one row, by name when they are two."""
    if len(groups) <= most:
        return groups
    order = sorted(groups, key=lambda k: (-len(groups[k]), k))
    keep, rest = order[:most - 1], order[most - 1:]
    name = ", ".join(rest) if len(rest) == 2 and len(", ".join(rest)) <= 18 else "Other"
    return {**{k: groups[k] for k in keep}, name: [p for k in rest for p in groups[k]]}


# ---------------------------------------------------------------- drawing
def draw(d):
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (W * K, H * K), FORGE)
    pen = ImageDraw.Draw(im)
    fonts = {}
    with open(os.path.join(ASSETS, "kerning.json"), encoding="utf-8") as f:
        kerning = json.load(f)  # letter pairs, in ems (Pillow's basic layout, the one that needs no other library, skips them)

    def font(name, size):
        if (name, size) not in fonts:
            fonts[name, size] = ImageFont.truetype(os.path.join(ASSETS, name + ".ttf"), size * K,
                                                   layout_engine=ImageFont.Layout.BASIC)
        return fonts[name, size]

    def steps(s, name, size, gap):
        """Where each letter starts, and the width: the font's kerning, then gap (letter spacing) after every letter."""
        at, x, f, pairs = [], 0.0, font(name, size), kerning.get(name, {})
        for i, c in enumerate(s):
            at.append(x)
            x += f.getlength(c) + (pairs.get(s[i:i + 2], 0) * size + gap) * K
        return at, x

    def width(s, name, size, gap=0.0):
        return steps(s, name, size, gap)[1] / K

    def text(x, y, s, name, size, fill, gap=0.0, right=False):
        """s with its baseline at y, from x on (right: up to x)."""
        f = font(name, size)
        at, w = steps(s, name, size, gap)
        x = x * K - (w if right else 0)
        for c, a in zip(s, at):
            pen.text((x + a, y * K), c, font=f, fill=fill, anchor="ls")

    def fit(s, name, size, gap, room):
        """The size, at most size, at which s is no wider than room (gap: letter spacing as a share of the size)."""
        while size > 12 and width(s, name, size, gap * size) > room:
            size -= 1
        return size

    label = lambda x, y, s, right=False: text(x, y, s, MONO, 24, ASH, 1.92, right)
    rule = lambda y, fill, x0=L, x1=R: pen.rectangle((x0 * K, y * K, x1 * K - 1, (y + 2) * K - 1), fill=fill)

    for y in range(44, H, 45):  # the brand's faint draw lines
        pen.rectangle((0, y * K, W * K, y * K + K - 1), fill="#151413")
    logo = Image.open(os.path.join(ASSETS, "lockup.png")).convert("RGBA")
    im.paste(logo, (58 * K, 54 * K), logo)
    text(R, 90.5, d["date"], MONO, 28, MOLTEN, 2.24, True)
    title = d["title"].upper()
    text(L, 232.5, title, WIDE, fit(title, WIDE, 116, -0.01, R - L), BONE, -1.16)
    text(L, 292, d["sub"], BODY, fit(d["sub"], BODY, 32, 0, R - L), ASH)
    rule(325, SEAM)
    n = signed(d["units"])
    size = fit(n, SLIM, 228, -0.02, R - L - 212)
    text(L, 517, n, SLIM, size, tone(d["units"]), -0.02 * size)
    text(L + width(n, SLIM, size, -0.02 * size) + 22, 517, "units", SLIM, 112, tone(d["units"]))
    for i, (name, value, color) in enumerate(d["stats"]):
        x, room = ((L, 240), (355.8, 182), (585.2, 182), (814.6, 201))[i]
        if i:
            pen.rectangle(((x - 28) * K, 560 * K, (x - 26) * K - 1, 649 * K), fill=SEAM)
        label(x, 582.5, name)
        size = fit(value, BOLD, 50, -0.03, room)
        text(x, 642, value, BOLD, size, color, -0.03 * size)

    # the space from here to the footer: the curve takes what the rows leave
    rows = d["rows"] + ([d["extra"]] if d["extra"] else [])
    row = max(40, min(61, 327 // max(1, len(rows))))
    tall = min(330, 459 - row * len(rows))
    label(L, 697.3, "UNITS, PLAY BY PLAY")
    label(R, 697.3, "PEAK " + signed(max(d["curve"])), True)
    curve(im, d["curve"], 710, tall)
    top = 710 + tall + 22
    label(L, top + 22, "BY MARKET")
    label(R, top + 22, "UNITS", True)
    top += 41
    most = max([abs(r[2]) for r in rows] + [0.1])
    for i, (name, record, units) in enumerate(rows):
        y = top + i * row
        rule(y, SLAG if d["extra"] and i == len(rows) - 1 else LINE)
        mid = y + 1 + row / 2
        text(L, mid + 11, name, SEMI, fit(name, SEMI, 32, 0, 325), BONE)
        text(524, mid + 10, record, MONO, 28, ASH, 0, True)
        pen.rectangle((683 * K, (mid - 17) * K, 685 * K - 1, (mid + 17) * K), fill=SLAG)
        w = max(3, round(132 * abs(units) / most))
        if round(units, 1):
            up = units > 0
            x0, x1 = (685, 685 + w) if up else (683 - w, 683)
            pen.rounded_rectangle((x0 * K, (mid - 9) * K, x1 * K - 1, (mid + 9) * K - 1), 4 * K, fill=tone(units),
                                  corners=(not up, up, up, not up))
        value = signed(units) + "u"
        text(R, mid + 11, value, BOLD, 32, tone(units), -0.64, True)
    rule(1256, SEAM)
    text(L, 1298.5, "21+. Gambling problem? Call 1-800-GAMBLER.", BODY, 25, ASH)
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def curve(im, pts, top, tall):
    """The running units after each play: a line, a rule at zero and the logo's white-hot tip at the end."""
    from PIL import Image, ImageDraw
    lo, hi = min(pts), max(pts)
    pad = (hi - lo) * 0.08 or 1
    step = (R - L - 20) / (len(pts) - 1)
    y = lambda v: tall - 8 - (v - lo + pad) / (hi - lo + 2 * pad) * (tall - 16)
    pen = ImageDraw.Draw(im)
    zero = round((top + y(0)) * K)
    pen.rectangle((L * K, zero - K, R * K - 1, zero + K - 1), fill=SLAG)
    A = 4  # the line is drawn A times as large and scaled down: smooth edges
    box = ((R - L + 8) * K, (tall + 8) * K)
    mask = Image.new("L", (box[0] * A, box[1] * A), 0)
    ImageDraw.Draw(mask).line([((4 + i * step) * K * A, (4 + y(v)) * K * A) for i, v in enumerate(pts)], fill=255,
                              width=5 * K * A, joint="curve")
    mask = mask.resize(box, Image.LANCZOS)
    im.paste(Image.new("RGB", box, MOLTEN), ((L - 4) * K, (top - 4) * K), mask)
    x, e = (R - 11) * K, round((top + y(pts[-1])) * K)
    pen.rectangle((x - 13 * K, e - 11 * K, x + 11 * K - 1, e + 11 * K - 1), fill=FORGE)
    pen.rectangle((x - 8 * K, e - 9 * K, x + 10 * K - 1, e + 9 * K - 1), fill=TIP)
