#!/usr/bin/env python3
"""Builds the weekly / monthly Oilers "Stats Updates" for copperandbluenews.com. Standard library only.

  python3 scripts/build_stats_update.py weekly                       # last complete Mon-Sun week (Pacific)
  python3 scripts/build_stats_update.py monthly                      # last complete calendar month
  python3 scripts/build_stats_update.py weekly --end 2026-11-29      # a specific week (end = the Sunday)
  python3 scripts/build_stats_update.py monthly --month 2026-11
  python3 scripts/build_stats_update.py weekly --dry-run             # print JSON, write nothing

Writes (idempotent, an update that already exists is left alone unless --force):
  data/stats-updates/<id>.json     the full update (ids: weekly-YYYY-MM-DD = the Sunday, monthly-YYYY-MM)
  stats-updates/<id>.html          its permalink page (static HTML, site chrome copied from news.html)
  data/stats-updates.json          index, newest first (the Stats Updates list reads this)
Prints `published=<id>` lines for NEW updates and writes new=<id> / push_title / push_body to $GITHUB_OUTPUT.
It never sends a push. scripts/notify_stats.py does that after the page is deployed.

Data: public NHL API only (same source as scripts/build_weekly_newsletter.py, whose helpers it reuses).
Everything is computed from regular-season box scores up to the end of the period, so a past week or
month rebuilds exactly as it was (standings come from standings/<date>).
"""
import argparse, html, json, os, pathlib, re, sys
from datetime import date, datetime, timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from build_weekly_newsletter import get, season_id, fmt_day, PT, TEAM  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = "https://copperandbluenews.com"
KEEP_INDEX = 200


# ---------- periods ----------
def week_ending_before(today):
    """The last complete Mon-Sun week: its Sunday is the most recent Sunday before today."""
    back = (today.weekday() + 1) % 7 or 7
    end = today - timedelta(days=back)
    return end - timedelta(days=6), end


def month_before(today):
    last = today.replace(day=1) - timedelta(days=1)
    return last.replace(day=1), last


def parse_month(s):
    y, m = map(int, s.split("-"))
    first = date(y, m, 1)
    return first, (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1))


def month_name(d):
    return d.strftime("%B %Y")


def short_day(d):
    return d.strftime("%b ") + str(d.day)


# ---------- NHL data ----------
def secs(toi):
    try:
        m, s = toi.split(":")
        return int(m) * 60 + int(s)
    except Exception:
        return 0


class Season:
    def __init__(self, end):
        sid = season_id(end)
        self.games = [g for g in get(f"club-schedule-season/{TEAM}/{sid}")["games"] if g.get("gameType") == 2]
        self._box = {}
        try:
            cs = get(f"club-stats/{TEAM}/now")
            self.names = {p["playerId"]: f"{p['firstName']['default']} {p['lastName']['default']}" for p in cs["skaters"] + cs["goalies"]}
        except Exception:
            self.names = {}

    def finals(self, upto, since=None):
        out = [g for g in self.games if g["gameState"] in ("OFF", "FINAL") and g["gameDate"] <= upto.isoformat()
               and (since is None or g["gameDate"] >= since.isoformat())]
        return sorted(out, key=lambda g: (g["gameDate"], g["id"]))

    def box(self, gid):
        if gid not in self._box:
            self._box[gid] = get(f"gamecenter/{gid}/boxscore")
        return self._box[gid]


def result_of(g):
    home = g["homeTeam"]["abbrev"] == TEAM
    us, them = (g["homeTeam"], g["awayTeam"]) if home else (g["awayTeam"], g["homeTeam"])
    lp = (g.get("gameOutcome") or {}).get("lastPeriodType")
    extra = {"OT": " (OT)", "SO": " (SO)"}.get(lp, "")
    won = us["score"] > them["score"]
    return {"home": home, "gf": us["score"], "ga": them["score"], "won": won, "otl": (not won) and bool(extra),
            "outcome": "W" if won else ("OTL" if extra else "L"), "extra": extra,
            "opponent": (them.get("commonName") or {}).get("default") or them["abbrev"], "opp_abbrev": them["abbrev"]}


def team_players(box):
    side = "homeTeam" if box["homeTeam"]["abbrev"] == TEAM else "awayTeam"
    return box["playerByGameStats"][side]


def tally(season, games):
    """Skater and goalie totals for the Oilers over these games."""
    sk, gl = {}, {}
    for g in games:
        tp = team_players(season.box(g["id"]))
        for p in tp["forwards"] + tp["defense"]:
            r = sk.setdefault(p["playerId"], {"name": season.names.get(p["playerId"]) or p["name"]["default"], "gp": 0, "g": 0, "a": 0, "pts": 0, "ppg": 0})
            if secs(p.get("toi", "0:00")) == 0 and not p.get("goals") and not p.get("assists"):
                continue
            r["gp"] += 1; r["g"] += p["goals"]; r["a"] += p["assists"]; r["pts"] += p["points"]; r["ppg"] += p.get("powerPlayGoals", 0)
        for p in tp["goalies"]:
            if secs(p.get("toi", "0:00")) == 0:
                continue
            r = gl.setdefault(p["playerId"], {"name": season.names.get(p["playerId"]) or p["name"]["default"], "gp": 0, "w": 0, "l": 0, "otl": 0,
                                              "saves": 0, "shots": 0, "ga": 0, "so": 0, "secs": 0})
            r["gp"] += 1; r["saves"] += p.get("saves", 0); r["shots"] += p.get("shotsAgainst", 0); r["ga"] += p.get("goalsAgainst", 0)
            r["secs"] += secs(p["toi"])
            d = p.get("decision")
            if d == "W": r["w"] += 1
            elif d == "L": r["l"] += 1
            elif d == "O": r["otl"] += 1
            if p.get("goalsAgainst", 0) == 0 and secs(p["toi"]) >= 3300: r["so"] += 1
    return sk, gl


def top_skaters(sk, n=5):
    rows = sorted((r for r in sk.values() if r["pts"] > 0), key=lambda r: (-r["pts"], -r["g"], r["gp"], r["name"]))[:n]
    return [{k: r[k] for k in ("name", "gp", "g", "a", "pts")} for r in rows]


def top_goal_scorers(sk, n=3):
    rows = sorted((r for r in sk.values() if r["g"] > 0), key=lambda r: (-r["g"], -r["pts"], r["name"]))[:n]
    return [{"name": r["name"], "g": r["g"]} for r in rows]


def goalie_rows(gl):
    out = []
    for r in sorted(gl.values(), key=lambda r: (-r["gp"], -r["saves"])):
        sv = r["saves"] / r["shots"] if r["shots"] else None
        gaa = r["ga"] * 3600 / r["secs"] if r["secs"] else None
        out.append({"name": r["name"], "gp": r["gp"], "w": r["w"], "l": r["l"], "otl": r["otl"], "saves": r["saves"], "shots": r["shots"],
                    "ga": r["ga"], "so": r["so"], "svpct": None if sv is None else round(sv, 3), "gaa": None if gaa is None else round(gaa, 2)})
    return out


def standings_on(d):
    try:
        t = get(f"standings/{d.isoformat()}")["standings"]
    except Exception:
        return None
    pac = sorted([x for x in t if x.get("divisionName") == "Pacific"], key=lambda x: x["divisionSequence"])
    if not pac:
        return None
    return [{"abbrev": x["teamAbbrev"]["default"], "team": x["teamCommonName"]["default"], "rank": x["divisionSequence"], "gp": x["gamesPlayed"],
             "w": x["wins"], "l": x["losses"], "otl": x["otLosses"], "pts": x["points"], "league_rank": x.get("leagueSequence"),
             "streak": f"{x.get('streakCode', '')}{x.get('streakCount', '')}", "us": x["teamAbbrev"]["default"] == TEAM} for x in pac]


def pace(row):
    return round(row["pts"] / row["gp"] * 82) if row and row["gp"] else None


def ordinal(n):
    return f"{n}{'th' if 10 < n % 100 < 14 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def next_games(season, after, today, limit_days=None, limit=None):
    """Games still to play: after the period, not before the publish date, not already final."""
    first = max(after + timedelta(days=1), today)
    ups = [g for g in season.games if g["gameDate"] >= first.isoformat() and g["gameState"] not in ("OFF", "FINAL")]
    ups.sort(key=lambda g: (g["gameDate"], g["id"]))
    if limit_days:
        ups = [g for g in ups if g["gameDate"] <= (after + timedelta(days=limit_days)).isoformat()]
    if limit:
        ups = ups[:limit]
    out = []
    for g in ups:
        home = g["homeTeam"]["abbrev"] == TEAM
        them = g["awayTeam"] if home else g["homeTeam"]
        local = datetime.fromisoformat(g["startTimeUTC"].replace("Z", "+00:00")).astimezone(PT)
        out.append({"date": local.strftime("%a %b ") + str(local.day), "dow": local.strftime("%a"), "home": home, "abbrev": them["abbrev"],
                    "opponent": (them.get("commonName") or {}).get("default") or them["abbrev"], "time": local.strftime("%-I:%M %p PT").replace(":00 ", " ")})
    return out


# ---------- build ----------
def build(kind, start, end, today):
    season = Season(end)
    games = season.finals(end, since=start)
    prior = season.finals(end)  # whole season through `end`
    results = []
    for g in games:
        r = result_of(g)
        results.append({"date": fmt_day(g["gameDate"]), "opponent": r["opponent"], "home": r["home"], "outcome": r["outcome"],
                        "score": f"{r['gf']}-{r['ga']}{r['extra']}", "gf": r["gf"], "ga": r["ga"]})
    w = sum(r["outcome"] == "W" for r in results); l = sum(r["outcome"] == "L" for r in results); otl = sum(r["outcome"] == "OTL" for r in results)
    gf = sum(r["gf"] for r in results); ga = sum(r["ga"] for r in results)
    got, avail = 2 * w + otl, 2 * len(results)

    sk_p, gl_p = tally(season, games)
    sk_s, gl_s = tally(season, prior)

    st_end = standings_on(end)
    st_start = standings_on(start - timedelta(days=1)) if kind == "monthly" else None
    ours_end = next((x for x in (st_end or []) if x["us"]), None)
    ours_start = next((x for x in (st_start or []) if x["us"]), None)
    start_pts = {x["abbrev"]: x["pts"] for x in (st_start or [])}
    start_rank = {x["abbrev"]: x["rank"] for x in (st_start or [])}
    standings = []
    for x in st_end or []:
        row = dict(x)
        if kind == "monthly" and st_start:
            row["pts_gained"] = x["pts"] - start_pts.get(x["abbrev"], 0)
            row["rank_start"] = start_rank.get(x["abbrev"])
        standings.append(row)

    label = f"{short_day(start)} to {short_day(end)}" if kind == "weekly" else month_name(start)
    uid = f"weekly-{end.isoformat()}" if kind == "weekly" else f"monthly-{start.strftime('%Y-%m')}"
    period_word = "this week" if kind == "weekly" else f"in {start.strftime('%B')}"
    if results:
        intro = f"Edmonton went {w}-{l}-{otl} {period_word}, earning {got} of {avail} points and outscoring opponents {gf}-{ga}."
    else:
        intro = f"No Oilers games {period_word}."
    season_rec = None
    if ours_end:
        season_rec = {"w": ours_end["w"], "l": ours_end["l"], "otl": ours_end["otl"], "pts": ours_end["pts"], "gp": ours_end["gp"],
                      "rank": ours_end["rank"], "league_rank": ours_end["league_rank"], "streak": ours_end["streak"], "pace": pace(ours_end)}
        intro += f" They finished {'the week' if kind == 'weekly' else 'the month'} {ordinal(ours_end['rank'])} in the Pacific at {ours_end['w']}-{ours_end['l']}-{ours_end['otl']} ({ours_end['pts']} pts)."
    movement = None
    if kind == "monthly" and ours_end and ours_start:
        movement = {"rank_start": ours_start["rank"], "rank_end": ours_end["rank"], "pts_start": ours_start["pts"], "pts_end": ours_end["pts"],
                    "pace_start": pace(ours_start), "pace_end": pace(ours_end), "league_rank_start": ours_start["league_rank"], "league_rank_end": ours_end["league_rank"]}
    elif kind == "monthly" and ours_end and not ours_start:
        movement = {"rank_start": None, "rank_end": ours_end["rank"], "pts_start": 0, "pts_end": ours_end["pts"], "pace_start": None, "pace_end": pace(ours_end)}

    nxt = next_games(season, end, today, limit_days=7) if kind == "weekly" else next_games(season, end, today, limit=4)
    leaders = top_skaters(sk_p)
    doc = {
        "id": uid, "kind": kind, "label": label, "start": start.isoformat(), "end": end.isoformat(),
        "title": "Oilers week in review" if kind == "weekly" else "Oilers month in review",
        "published": today.isoformat(), "intro": intro,
        "period": {"gp": len(results), "w": w, "l": l, "otl": otl, "pts": got, "pts_avail": avail, "gf": gf, "ga": ga},
        "season": season_rec, "movement": movement, "results": results,
        "period_leaders": leaders, "period_goal_scorers": top_goal_scorers(sk_p),
        "season_leaders": top_skaters(sk_s), "goalies_period": goalie_rows(gl_p), "goalies_season": goalie_rows(gl_s)[:2],
        "next_games": nxt, "standings": standings,
    }
    doc["push"] = push_text(doc)
    return doc


def push_text(d):
    """Short push: title + one body line. Opens the update's own page."""
    p, s = d["period"], d["season"]
    url = f"/stats-updates/{d['id']}.html"
    rec = f"{p['w']}-{p['l']}-{p['otl']}"
    if d["kind"] == "weekly":
        parts = [f"Oilers week: {rec}"]
    else:
        parts = [f"Oilers {d['label'].split()[0]}: {rec}"]
    if s:
        parts[0] += f", now {s['w']}-{s['l']}-{s['otl']}, {ordinal(s['rank'])} in Pacific."
    else:
        parts[0] += "."
    lead = (d["season_leaders"] or [None])[0]
    if d["kind"] == "monthly" and d["period_leaders"]:
        a = d["period_leaders"][0]
        parts.append(f"{a['name'].split()[-1]} led the month with {a['pts']} pts.")
        if s and s.get("pace"):
            parts.append(f"{s['pace']}-pt pace.")
    elif lead:
        parts.append(f"{lead['name'].split()[-1]} {lead['pts']} pts.")
    if d["next_games"]:
        g = d["next_games"][0]
        parts.append(f"Next: {g['dow']} {'vs' if g['home'] else '@'} {g['abbrev']} {g['time']}.")
    body = " ".join(parts)
    title = "Weekly stats update" if d["kind"] == "weekly" else f"{d['label'].split()[0]} stats update"
    return {"title": title, "body": body[:300], "url": url, "id": f"stats:{d['id']}"}


# ---------- page rendering ----------
E = lambda s: html.escape(str(s), quote=True)
pct = lambda v: "-" if v is None else f"{v:.3f}".lstrip("0")
OUT_CLS = {"W": "w", "L": "l", "OTL": "o"}


def table(headers, rows, cls="tbl", first_left=True):
    th = "".join(f"<th>{E(h)}</th>" for h in headers)
    body = "".join("<tr" + (f' class="{c}"' if c else "") + ">" + "".join(f"<td>{cell}</td>" for cell in r) + "</tr>" for c, r in rows)
    return f'<div class="tbl-wrap"><table class="{cls}"><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'


def delta(n, suffix=""):
    if n is None: return "-"
    return f"+{n}{suffix}" if n > 0 else (f"{n}{suffix}".replace("-", "−") if n < 0 else f"0{suffix}")


def page_body(d):
    p, s, mv = d["period"], d["season"], d["movement"]
    monthly = d["kind"] == "monthly"
    out = [f'<p class="su-kicker">{"Monthly" if monthly else "Weekly"} stats update</p>',
           f'<h1 class="page-title su-title">{E(d["title"])}</h1>',
           f'<p class="su-sub">{E(d["label"])}{"" if monthly else ""} · published {E(fmt_day(d["published"]))}</p>']
    # hero numbers
    cells = [(f'{p["w"]}-{p["l"]}-{p["otl"]}', "Record " + ("this month" if monthly else "this week")),
             (f'{p["pts"]}/{p["pts_avail"]}', "Points earned"), (f'{p["gf"]}-{p["ga"]}', "Goals for-against")]
    if s:
        cells.append((f'{s["w"]}-{s["l"]}-{s["otl"]}', f'Season, {ordinal(s["rank"])} in Pacific'))
        if monthly and s.get("pace"):
            cells.append((str(s["pace"]), "Points pace (82 GP)"))
        elif s.get("streak"):
            cells.append((s["streak"], "Streak"))
    out.append('<div class="su-hero">' + "".join(f'<div><b>{E(a)}</b><span>{E(b)}</span></div>' for a, b in cells) + "</div>")
    out.append(f'<p class="su-intro">{E(d["intro"])}</p>')

    if monthly and mv:
        rows = [("", ["Division rank", ordinal(mv["rank_start"]) if mv["rank_start"] else "-", ordinal(mv["rank_end"]), delta(mv["rank_start"] - mv["rank_end"]) if mv["rank_start"] else "-"]),
                ("", ["Points", mv["pts_start"], mv["pts_end"], delta(mv["pts_end"] - mv["pts_start"])]),
                ("", ["Points pace (82 GP)", mv["pace_start"] or "-", mv["pace_end"] or "-", delta(mv["pace_end"] - mv["pace_start"]) if mv["pace_start"] and mv["pace_end"] else "-"])]
        out.append('<section class="card su-card"><h2>Standings movement</h2>' + table(["", "Start of month", "End of month", "Change"], rows) + "</section>")

    if d["results"]:
        rows = [("", [E(r["date"]), f'{"vs" if r["home"] else "@"} {E(r["opponent"])}', f'<span class="su-res {OUT_CLS[r["outcome"]]}">{r["outcome"]}</span>', E(r["score"])]) for r in d["results"]]
        out.append(f'<section class="card su-card"><h2>{"Month" if monthly else "Week"} results</h2>' + table(["Date", "Opponent", "Result", "Score"], rows) + "</section>")

    if d["period_leaders"]:
        rows = [("", [E(x["name"]), x["gp"], x["g"], x["a"], x["pts"]]) for x in d["period_leaders"]]
        out.append(f'<section class="card su-card"><h2>{"Monthly" if monthly else "Weekly"} leaders</h2>' + table(["Player", "GP", "G", "A", "PTS"], rows) + "</section>")
    if d["season_leaders"]:
        rows = [("", [E(x["name"]), x["gp"], x["g"], x["a"], x["pts"]]) for x in d["season_leaders"]]
        out.append('<section class="card su-card"><h2>Season scoring leaders</h2>' + table(["Player", "GP", "G", "A", "PTS"], rows) + "</section>")

    if d["goalies_period"]:
        rows = [("", [E(x["name"]), x["gp"], f'{x["w"]}-{x["l"]}-{x["otl"]}', f'{x["saves"]}/{x["shots"]}', pct(x["svpct"]), "-" if x["gaa"] is None else f'{x["gaa"]:.2f}', x["so"]]) for x in d["goalies_period"]]
        out.append(f'<section class="card su-card"><h2>Goalies, {"the month" if monthly else "the week"}</h2>' + table(["Goalie", "GP", "W-L-OTL", "SV", "SV%", "GAA", "SO"], rows) + "</section>")
    if monthly and d["goalies_season"]:
        rows = [("", [E(x["name"]), x["gp"], f'{x["w"]}-{x["l"]}-{x["otl"]}', pct(x["svpct"]), "-" if x["gaa"] is None else f'{x["gaa"]:.2f}', x["so"]]) for x in d["goalies_season"]]
        out.append('<section class="card su-card"><h2>Goalies, season</h2>' + table(["Goalie", "GP", "W-L-OTL", "SV%", "GAA", "SO"], rows) + "</section>")

    if d["next_games"]:
        rows = [("", [E(g["date"]), f'{"vs" if g["home"] else "@"} {E(g["opponent"])}', E(g["time"])]) for g in d["next_games"]]
        out.append(f'<section class="card su-card"><h2>{"Coming up this week" if not monthly else "Coming up"}</h2>' + table(["Date", "Opponent", "Puck drop"], rows) + "</section>")

    if d["standings"]:
        if monthly and d["standings"][0].get("pts_gained") is not None:
            rows = [("edm" if x["us"] else "", [x["rank"], E(x["team"]), x["gp"], x["w"], x["l"], x["otl"], f'<b>{x["pts"]}</b>', delta(x["pts_gained"])]) for x in d["standings"]]
            hdr = ["#", "Team", "GP", "W", "L", "OTL", "PTS", "Month"]
        else:
            rows = [("edm" if x["us"] else "", [x["rank"], E(x["team"]), x["gp"], x["w"], x["l"], x["otl"], f'<b>{x["pts"]}</b>']) for x in d["standings"]]
            hdr = ["#", "Team", "GP", "W", "L", "OTL", "PTS"]
        out.append(f'<section class="card su-card"><h2>Pacific Division standings</h2>' + table(hdr, rows, cls="tbl board su-stand") + f'<p class="meta">As of {E(fmt_day(d["end"]))}.</p></section>')

    out.append('<p class="meta">Source: public NHL API (box scores and standings). Fan-run page, not affiliated with the Edmonton Oilers or the NHL.</p>')
    out.append('<p class="su-back"><a class="btn" href="../stats-updates.html">All stats updates</a></p>')
    return "\n".join(out)


def prefix_relative(h):
    def fix(m):
        pre, attr, url = m.group(1), m.group(2), m.group(3)
        if not url or re.match(r"^(https?:)?//", url) or url.startswith(("#", "mailto:", "../", "/")):
            return m.group(0)
        return f'{pre}{attr}="../{url[2:] if url.startswith("./") else url}"'
    return re.sub(r'(^|[\s])(href|src)="([^"]*)"', fix, h)


def render_page(d):
    tpl = (ROOT / "news.html").read_text()
    head_end = tpl.index("</head>")
    chrome_top = tpl[tpl.index('<header class="nav">'):tpl.index("<main>")]
    foot = tpl[tpl.index("</main>") + len("</main>"):tpl.index("<script")]
    url = f"{SITE}/stats-updates/{d['id']}.html"
    desc = d["push"]["body"]
    full = f"{d['title']}, {d['label']} | The Copper & Blue News"
    head = f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{E(full)}</title>
<meta name="description" content="{E(desc)}">
<link rel="canonical" href="{E(url)}">
<meta name="theme-color" content="#0b1a33">
<meta property="og:type" content="article">
<meta property="og:site_name" content="The Copper &amp; Blue News">
<meta property="og:title" content="{E(full)}">
<meta property="og:description" content="{E(desc)}">
<meta property="og:url" content="{E(url)}">
<meta property="og:image" content="{SITE}/logo.jpg">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="../favicon.ico" sizes="any">
<link rel="icon" type="image/png" sizes="32x32" href="../favicon-32.png">
<link rel="apple-touch-icon" sizes="180x180" href="../apple-touch-icon.png">
<link rel="manifest" href="../manifest.webmanifest">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="C&amp;B News">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="application-name" content="C&amp;B News">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Oswald:wght@500;700&family=Inter:wght@400;600;800&display=swap" rel="stylesheet">
<link rel="stylesheet" href="../css/style.css?v={CSS_V}">
<meta property="article:published_time" content="{E(d['published'])}">
</head>
<body>
'''
    top = prefix_relative(chrome_top).replace('<a href="../news.html">News</a>', '<a href="../news.html">News</a>')
    main = ('<main>\n<section>' + SUBTABS_HTML.replace("{{on}}", "") + f'\n<article class="su-page" id="stats-update" data-id="{E(d["id"])}">\n{page_body(d)}\n</article></section>\n</main>\n')
    scripts = ('<script src="../js/main.js?v=51"></script>\n<script src="../js/config.js?v=50"></script>\n<script src="../js/pwa.js?v=%s"></script>\n' % PWA_V
               + CF_BEACON + "\n</body></html>\n")
    return head + top + main + prefix_relative(foot) + scripts


CSS_V, PWA_V = "60", "57"
CF_BEACON = '<!-- Cloudflare Web Analytics --><script defer src="https://static.cloudflareinsights.com/beacon.min.js" data-cf-beacon=\'{"token":"63f156cfaaad47ffac9a9a15053e67a8"}\'></script><!-- End Cloudflare Web Analytics -->'
SUBTABS_HTML = ('<h1 class="page-title su-news">News</h1><div class="subtabs"><a href="../news.html#team">Team News</a><a href="../news.html#raw">Interviews</a>'
                '<a href="../news.html#fantasy">Fantasy</a><a href="../stats-updates.html" class="on">Stats Updates</a><a href="../posts.html">Posts</a></div>')


# ---------- files ----------
def read_index():
    try:
        return json.loads((ROOT / "data" / "stats-updates.json").read_text())
    except Exception:
        return {"updated": None, "items": []}


def entry(d):
    return {"id": d["id"], "kind": d["kind"], "label": d["label"], "title": d["title"], "start": d["start"], "end": d["end"], "published": d["published"],
            "record": f'{d["period"]["w"]}-{d["period"]["l"]}-{d["period"]["otl"]}', "points": f'{d["period"]["pts"]}/{d["period"]["pts_avail"]}',
            "gp": d["period"]["gp"], "season": (f'{d["season"]["w"]}-{d["season"]["l"]}-{d["season"]["otl"]}' if d["season"] else None),
            "rank": d["season"]["rank"] if d["season"] else None, "summary": d["push"]["body"], "url": d["push"]["url"].lstrip("/")}


def write_all(d, now_iso):
    (ROOT / "data" / "stats-updates").mkdir(parents=True, exist_ok=True)
    (ROOT / "stats-updates").mkdir(exist_ok=True)
    (ROOT / "data" / "stats-updates" / f"{d['id']}.json").write_text(json.dumps(d, indent=2) + "\n")
    (ROOT / "stats-updates" / f"{d['id']}.html").write_text(render_page(d))
    idx = read_index()
    items = [i for i in idx["items"] if i["id"] != d["id"]] + [entry(d)]
    items.sort(key=lambda i: (i["end"], i["kind"] == "monthly"), reverse=True)
    (ROOT / "data" / "stats-updates.json").write_text(json.dumps({"updated": now_iso, "items": items[:KEEP_INDEX]}, indent=2) + "\n")


def set_output(**kv):
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as f:
        for k, v in kv.items():
            f.write(f"{k}={v}\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=["weekly", "monthly"])
    ap.add_argument("--end", help="weekly: the Sunday that ends the week, YYYY-MM-DD")
    ap.add_argument("--month", help="monthly: YYYY-MM")
    ap.add_argument("--today", help="pretend today is this date (Pacific), YYYY-MM-DD")
    ap.add_argument("--force", action="store_true", help="rebuild an update that already exists")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    now = datetime.now(PT)
    today = date.fromisoformat(a.today) if a.today else now.date()
    if a.kind == "weekly":
        if a.end:
            end = date.fromisoformat(a.end)
            if end.weekday() != 6:
                sys.exit("--end must be a Sunday")
            start = end - timedelta(days=6)
        else:
            start, end = week_ending_before(today)
    else:
        start, end = parse_month(a.month) if a.month else month_before(today)
    uid = f"weekly-{end.isoformat()}" if a.kind == "weekly" else f"monthly-{start.strftime('%Y-%m')}"
    if any(i["id"] == uid for i in read_index()["items"]) and not a.force and not a.dry_run:
        print(f"{uid} already published, nothing to do")
        set_output(new="")
        return
    d = build(a.kind, start, end, today)
    if a.dry_run:
        print(json.dumps(d, indent=2))
        return
    write_all(d, now.isoformat(timespec="seconds"))
    print(f"published={uid}")
    print(f"push: {d['push']['title']} | {d['push']['body']}")
    set_output(new=uid)


if __name__ == "__main__":
    main()
