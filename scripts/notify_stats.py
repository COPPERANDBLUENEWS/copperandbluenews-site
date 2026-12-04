#!/usr/bin/env python3
"""Push alert for a new weekly / monthly Stats Update. Standard library only.

  python3 scripts/notify_stats.py <update id> [--dry-run]

Reads data/stats-updates/<id>.json (written by scripts/build_stats_update.py) and POSTs one alert to the
alerts Worker:

  POST $WORKER_URL/notify   Authorization: Bearer $NOTIFY_SECRET
  {"id": "stats:<id>", "type": "stats", "title": ..., "body": ..., "url": "/stats-updates/<id>.html"}

Only subscribers who have the "Weekly & monthly stats updates" alert on get it (existing preferences are
respected). Tapping the push opens that update's page. The Worker remembers the id for 45 days, so a
second run for the same update sends nothing. Run it AFTER the page is deployed.

--dry-run prints the exact payload and sends nothing. No WORKER_URL or NOTIFY_SECRET: skipped.
An update with no games is never pushed. Always exits 0 so a push problem never fails the publish job.
"""
import json, os, pathlib, sys, urllib.request, urllib.error

ROOT = pathlib.Path(__file__).resolve().parent.parent


def payload_for(doc):
    p = doc["push"]
    return {"id": p["id"], "type": "stats", "title": p["title"], "body": p["body"], "url": p["url"],
            "matchup": "Monthly stats" if doc["kind"] == "monthly" else "Weekly stats",
            "detail": {"kind": "stats", "period": doc["kind"], "updateId": doc["id"], "label": doc["label"]}}


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry = "--dry-run" in sys.argv
    if len(args) != 1 or "/" in args[0] or ".." in args[0]:
        print("usage: notify_stats.py <update id> [--dry-run]", file=sys.stderr)
        return
    try:
        doc = json.loads((ROOT / "data" / "stats-updates" / f"{args[0]}.json").read_text())
    except Exception as e:
        print(f"stats alert: can't read update {args[0]}: {e}", file=sys.stderr)
        return
    if not doc.get("period", {}).get("gp"):
        print("stats alert: no games in that period, not pushing")
        return
    body = payload_for(doc)
    if dry:
        print(json.dumps(body, indent=2))
        return
    worker, secret = os.environ.get("WORKER_URL", "").strip(), os.environ.get("NOTIFY_SECRET", "").strip()
    if not worker or not secret:
        print("stats alert: WORKER_URL or NOTIFY_SECRET missing, skipped")
        return
    req = urllib.request.Request(worker.rstrip("/") + "/notify", data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {secret}", "User-Agent": "copperandbluenews-alerts"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            res = json.loads(r.read() or b"{}")
            print(f"stats alert {body['id']}: recipients={res.get('recipients')} sent={res.get('sent')} duplicate={res.get('duplicate')}")
    except urllib.error.HTTPError as e:
        hint = " (deploy the Worker so it knows the 'stats' alert type)" if e.code == 400 else ""
        print(f"stats alert failed: HTTP {e.code}{hint}", file=sys.stderr)
    except Exception as e:
        print(f"stats alert failed: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
