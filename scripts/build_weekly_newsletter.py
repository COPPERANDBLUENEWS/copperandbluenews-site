#!/usr/bin/env python3
"""Builds the weekly Oilers stats issue (JSON) from the public NHL API. Sends nothing.

  python3 scripts/build_weekly_newsletter.py > issue.json            # week ending today (Pacific time)
  python3 scripts/build_weekly_newsletter.py --end 2026-12-06 --out issue.json

Feed the JSON to POST /newsletter/send (mode dry-run first) or to scripts/render_newsletter_preview.mjs.
"""
import argparse, json, sys, urllib.request
from datetime import date, datetime, timedelta, timezone

API = "https://api-web.nhle.com/v1"
TEAM = "EDM"
PT = timezone(timedelta(hours=-7))  # Pacific, UTC-7 year-round in BC as of 2026


def get(path):
    req = urllib.request.Request(f"{API}/{path}", headers={"User-Agent": "copperandbluenews-newsletter"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def season_id(today):
    y = today.year if today.month >= 9 else today.year - 1
    return f"{y}{y + 1}"


def fmt_day(iso):
    d = date.fromisoformat(iso)
    return d.strftime("%a %b ") + str(d.day)


def build(end):
    start = end - timedelta(days=6)
    games = get(f"club-schedule-season/{TEAM}/{season_id(end)}")["games"]
    regular = [g for g in games if g.get("gameType") == 2]
    week = [g for g in regular if start.isoformat() <= g["gameDate"] <= end.isoformat() and g["gameState"] in ("OFF", "FINAL")]
    upcoming = [g for g in regular if end.isoformat() < g["gameDate"] <= (end + timedelta(days=7)).isoformat()]

    results = []
    for g in week:
        home = g["homeTeam"]["abbrev"] == TEAM
        us, them = (g["homeTeam"], g["awayTeam"]) if home else (g["awayTeam"], g["homeTeam"])
        extra = {"OT": " (OT)", "SO": " (SO)"}.get((g.get("gameOutcome") or {}).get("lastPeriodType"), "")
        won = us["score"] > them["score"]
        outcome = "W" if won else ("OTL" if extra else "L")
        opp = (them.get("commonName") or {}).get("default") or them["abbrev"]
        results.append({"date": fmt_day(g["gameDate"]), "opponent": opp, "home": home, "outcome": outcome,
                        "score": f"{us['score']}-{them['score']}{extra}"})

    nxt = []
    for g in upcoming:
        home = g["homeTeam"]["abbrev"] == TEAM
        them = g["awayTeam"] if home else g["homeTeam"]
        local = datetime.fromisoformat(g["startTimeUTC"].replace("Z", "+00:00")).astimezone(PT)
        nxt.append({"date": fmt_day(local.date().isoformat()), "home": home,
                    "opponent": (them.get("commonName") or {}).get("default") or them["abbrev"],
                    "time": local.strftime("%-I:%M %p PT")})

    table = get("standings/now")["standings"]
    pacific = sorted([t for t in table if t["divisionName"] == "Pacific"], key=lambda t: t["divisionSequence"])
    ours = next(t for t in pacific if t["teamAbbrev"]["default"] == TEAM)
    standings = [{"rank": t["divisionSequence"], "team": t["teamCommonName"]["default"], "gp": t["gamesPlayed"], "w": t["wins"],
                  "l": t["losses"], "otl": t["otLosses"], "pts": t["points"], "us": t["teamAbbrev"]["default"] == TEAM} for t in pacific]

    stats = get(f"club-stats/{TEAM}/now")
    skaters = sorted(stats["skaters"], key=lambda p: (-p["points"], -p["goals"]))[:5]
    scorers = [{"name": f"{p['firstName']['default']} {p['lastName']['default']}", "gp": p["gamesPlayed"], "g": p["goals"], "a": p["assists"], "pts": p["points"]} for p in skaters]
    goalies = []
    for p in sorted(stats["goalies"], key=lambda p: -p["gamesPlayed"])[:2]:
        goalies.append({"name": f"{p['firstName']['default']} {p['lastName']['default']}", "gp": p["gamesPlayed"],
                        "saves": p.get("saves", 0),
                        "shots": p.get("shotsAgainst", 0), "ga": p["goalsAgainst"]})

    wins = sum(r["outcome"] == "W" for r in results)
    intro = f"Edmonton went {wins}-{len(results) - wins} this week." if results else "A quiet week on the ice."
    return {"id": f"weekly-{end.isoformat()}", "week_label": f"{fmt_day(start.isoformat())} to {fmt_day(end.isoformat())}", "intro": intro,
            "record": {"wins": ours["wins"], "losses": ours["losses"], "ot_losses": ours["otLosses"], "points": ours["points"],
                       "division_rank": ours["divisionSequence"], "streak": f"{ours['streakCode']}{ours['streakCount']}"},
            "results": results, "scorers": scorers, "goalies": goalies, "next_games": nxt, "standings": standings}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--end", help="last day of the week, YYYY-MM-DD (default: today, Pacific)")
    ap.add_argument("--out", help="write JSON here instead of stdout")
    a = ap.parse_args()
    end = date.fromisoformat(a.end) if a.end else datetime.now(PT).date()
    text = json.dumps(build(end), indent=2) + "\n"
    (open(a.out, "w").write(text) if a.out else sys.stdout.write(text))
