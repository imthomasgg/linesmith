"""Offline test: no Discord message pings anyone (self-audit 2026-12-20). Alerts, the daily and weekly reports and the
late-scratch and new-series messages all go through stale_lines.post or weekly_report.post, and carry outside text
(team and player names, Kalshi series titles), so an "@everyone" in a feed would otherwise ping the whole server.
The server's own deploy messages (deploy/update.sh, deploy/linesmith-update) are checked by text. No network."""
import json, os, re, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stale_lines as S
import weekly_report as W

tmp = tempfile.mkdtemp()
S.LOG = os.path.join(tmp, "l.log")
sent = []


class Resp:
    def close(self):
        pass


def fake_urlopen(req, timeout=None):
    sent.append(json.loads(req.data))
    return Resp()


S.urllib.request.urlopen = fake_urlopen   # the module both files use
hook = "https://discord.invalid/api/webhooks/1/x"
assert S.post(hook, "@everyone Lakers @here")
assert S.post(hook, {"content": "@everyone", "embeds": [{"title": "<@&123> Celtics"}]})
assert W.post(hook, {"content": "@everyone weekly", "embeds": []})
assert len(sent) == 3 and all(m["allowed_mentions"] == {"parse": []} for m in sent), sent
assert sent[0]["content"] == "@everyone Lakers @here" and sent[1]["embeds"] == [{"title": "<@&123> Celtics"}]
assert sent[2]["content"] == "@everyone weekly"
caller = {"content": "x"}
S.post(hook, caller)
assert caller == {"content": "x"}   # the caller's dict is left as it was

# the other senders go through stale_lines.post
here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for f in ("late_scratch.py", "kalshi_new_series.py"):
    assert "S.post(" in open(os.path.join(here, f), encoding="utf-8").read(), f

# the server's deploy messages
deploy = os.path.join(os.path.dirname(here), "deploy")
for f in ("update.sh", "linesmith-update"):
    assert '"allowed_mentions": {"parse": []}' in open(os.path.join(deploy, f), encoding="utf-8").read(), f
print("discord OK")
