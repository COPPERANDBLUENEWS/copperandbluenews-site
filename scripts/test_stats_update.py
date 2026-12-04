#!/usr/bin/env python3
"""Offline tests for the Stats Updates builder, page renderer and push script. No network. Run: python3 scripts/test_stats_update.py"""
import copy, json, os, pathlib, subprocess, sys, threading, http.server
from datetime import date

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build_stats_update as b  # noqa: E402
import notify_stats as n  # noqa: E402

ROOT = b.ROOT

# ---- periods: weekly = last complete Mon-Sun week, monthly = last complete month
assert b.week_ending_before(date(2026, 12, 7)) == (date(2026, 11, 30), date(2026, 12, 6)), "Monday run covers the Mon-Sun before"
assert b.week_ending_before(date(2026, 12, 3)) == (date(2026, 11, 23), date(2026, 11, 29))
assert b.week_ending_before(date(2026, 12, 6)) == (date(2026, 11, 23), date(2026, 11, 29)), "Sunday: the week isn't over yet"
assert b.week_ending_before(date(2026, 12, 8))[1] == date(2026, 12, 6)
assert b.month_before(date(2026, 12, 1)) == (date(2026, 11, 1), date(2026, 11, 30))
assert b.month_before(date(2027, 1, 1)) == (date(2026, 12, 1), date(2026, 12, 31))
assert b.month_before(date(2027, 3, 1)) == (date(2027, 2, 1), date(2027, 2, 28))
assert b.parse_month("2026-12") == (date(2026, 12, 1), date(2026, 12, 31))

# ---- seeded updates: index is newest first, files exist, push text fits and opens the update's own page
idx = json.loads((ROOT / "data" / "stats-updates.json").read_text())["items"]
assert idx and [i["end"] for i in idx] == sorted((i["end"] for i in idx), reverse=True)
assert {i["kind"] for i in idx} == {"weekly", "monthly"}
for i in idx:
    doc = json.loads((ROOT / "data" / "stats-updates" / f"{i['id']}.json").read_text())
    page = (ROOT / i["url"]).read_text()
    assert doc["push"]["url"] == f"/stats-updates/{i['id']}.html" and i["url"] == f"stats-updates/{i['id']}.html"
    assert doc["push"]["id"] == f"stats:{i['id']}" and 0 < len(doc["push"]["body"]) <= 300 and len(doc["push"]["title"]) <= 120
    assert doc["period"]["pts"] == 2 * doc["period"]["w"] + doc["period"]["otl"] and doc["period"]["gp"] == len(doc["results"])
    assert f'data-id="{i["id"]}"' in page and "../css/style.css?v=60" in page and 'href="../stats-updates.html"' in page
    assert "Stats Updates" in page and "<script src=\"../js/pwa.js?v=57\">" in page
    assert i["id"].startswith(doc["kind"])
monthly = json.loads((ROOT / "data" / "stats-updates" / "monthly-2026-11.json").read_text())
assert monthly["movement"] and monthly["movement"]["pace_end"] and monthly["goalies_season"]
assert all("pts_gained" in r for r in monthly["standings"])
weekly = json.loads((ROOT / "data" / "stats-updates" / "weekly-2026-11-29.json").read_text())
assert weekly["movement"] is None and weekly["start"] == "2026-11-23" and date.fromisoformat(weekly["end"]).weekday() == 6

# ---- the renderer escapes everything it prints
evil = copy.deepcopy(weekly)
evil["period_leaders"][0]["name"] = '<script>alert(1)</script>"'
evil["results"][0]["opponent"] = "<img src=x onerror=alert(1)>"
html = b.render_page(evil)
assert "<script>alert(1)" not in html and "<img src=x" not in html and "&lt;script&gt;" in html

# ---- push script: exact payload, dry run, no games, missing secrets
p = n.payload_for(weekly)
assert p["type"] == "stats" and p["id"] == "stats:weekly-2026-11-29" and p["url"].startswith("/") and p["detail"]["period"] == "weekly"
env = {**os.environ, "WORKER_URL": "", "NOTIFY_SECRET": ""}
out = subprocess.run([sys.executable, str(ROOT / "scripts" / "notify_stats.py"), "weekly-2026-11-29", "--dry-run"], capture_output=True, text=True, env=env).stdout
assert json.loads(out)["title"] == weekly["push"]["title"]
out = subprocess.run([sys.executable, str(ROOT / "scripts" / "notify_stats.py"), "weekly-2026-11-29"], capture_output=True, text=True, env=env).stdout
assert "missing, skipped" in out
r = subprocess.run([sys.executable, str(ROOT / "scripts" / "notify_stats.py"), "../x"], capture_output=True, text=True, env=env)
assert r.returncode == 0 and "usage" in r.stderr

got = {}
class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        got["path"], got["auth"] = self.path, self.headers.get("Authorization")
        got["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(b'{"ok":true,"recipients":2,"sent":2}')
    def log_message(self, *a): pass
srv = http.server.HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
env = {**os.environ, "WORKER_URL": f"http://127.0.0.1:{srv.server_port}", "NOTIFY_SECRET": "s3cret"}
out = subprocess.run([sys.executable, str(ROOT / "scripts" / "notify_stats.py"), "weekly-2026-11-29"], capture_output=True, text=True, env=env).stdout
srv.shutdown()
assert got["path"] == "/notify" and got["auth"] == "Bearer s3cret" and got["body"]["type"] == "stats" and "recipients=2" in out
print("stats updates: periods, seeded data, pages, escaping, push payload OK")
