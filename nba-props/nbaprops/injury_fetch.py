"""Download official NBA injury reports for given game days and keep only the PDF text (same format as the
historical pull, so nbaprops.injury parses both). Same report times, file-name spellings and pace as before.

The CDN answers 403 both for a missing file and for a block, so a 403 is only called a block when a report we
know exists is refused too; then it stops and the day is retried on the next run.
"""
import io, json, os, time, urllib.request, urllib.error

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
PAUSE = 2.0
SLOTS = [(11, 0), (13, 0), (15, 0), (17, 0), (17, 30), (18, 0), (18, 30), (19, 0), (19, 30), (20, 0), (20, 30), (21, 0)]
KNOWN = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_2024-01-17_05PM.pdf"


def names(day, h, mnt):
    h12 = h - 12 if h > 12 else h; ap = "PM" if h >= 12 else "AM"
    base = f"https://ak-static.cms.nba.com/referee/injury/Injury-Report_{day}_"
    c = [f"{base}{h12:02d}_{mnt:02d}{ap}.pdf"]
    if mnt == 0:
        c.insert(0, f"{base}{h12:02d}{ap}.pdf")
    return c


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""
    except (urllib.error.URLError, TimeoutError, ConnectionError):
        return None, b""


def fetch(days, out_path, log=print):
    """Append reports for each day not yet in <out_path>.done. Returns (days_done, reports, blocked)."""
    import pdfplumber
    donep = out_path + ".done"
    done = set(open(donep).read().split()) if os.path.exists(donep) else set()
    todo = [d for d in sorted(days) if d not in done]
    n_rep = 0
    with open(out_path, "a", encoding="utf-8") as f, open(donep, "a") as df:
        for d in todo:
            got, unreached = 0, 0
            for h, mnt in SLOTS:
                saved = unsure = False
                for url in names(d, h, mnt):
                    code, body = _get(url)
                    time.sleep(PAUSE)
                    if code is None or code >= 500:     # timeout or server error: the report may exist
                        unsure = True; time.sleep(3); continue
                    if code == 403:
                        kc, _ = _get(KNOWN); time.sleep(PAUSE)
                        if kc != 200:
                            log(f"injury: blocked at {d}; will retry next run")
                            return len(done), n_rep, True
                        continue
                    if code == 200 and body[:4] == b"%PDF":
                        with pdfplumber.open(io.BytesIO(body)) as pdf:
                            pages = [pg.extract_text() or "" for pg in pdf.pages]
                        f.write(json.dumps({"date": d, "slot_et": f"{h:02d}:{mnt:02d}", "url": url, "pages": pages}) + "\n")
                        got += 1; n_rep += 1; saved = True
                        break
                unreached += unsure and not saved
            f.flush()
            # a day with no report at all, or with a report we couldn't reach, is retried next run
            # (its reports are saved again; load_reports drops the duplicates)
            if got and not unreached:
                df.write(d + "\n"); df.flush(); done.add(d)
            log(f"injury {d}: {got} reports" + (f", {unreached} slots unreachable, retried next run" if unreached else ""))
    return len(done), n_rep, False
