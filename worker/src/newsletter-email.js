// Weekly Oilers stats email: pure rendering, no network, no storage. Used by newsletter-send.js and the preview script.
export const SITE = 'https://copperandbluenews.com';
export const UNSUB_BASE = 'https://cbn-alerts.copperandbluenews.workers.dev/newsletter/unsubscribe?token=';
export const ADDRESS_PLACEHOLDER = '[MAILING ADDRESS NOT SET]';
const COPPER = '#c8763a', NAVY = '#0b1a33', CARD = '#13264a', TEXT = '#ecf1fa', MUTED = '#9fb0cf';

export class IssueError extends Error {constructor(message) {super(message); this.status = 400;}}
export const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const str = (v, max, what) => {if (typeof v !== 'string' || !v.trim() || v.length > max) throw new IssueError(`issue.${what} must be a non-empty string up to ${max} characters`); return v.trim();};
const num = (v, what) => {if (!Number.isFinite(v)) throw new IssueError(`issue.${what} must be a number`); return v;};
const list = (v, max, what) => {if (!Array.isArray(v) || v.length > max) throw new IssueError(`issue.${what} must be a list of up to ${max} items`); return v;};

// Validates and copies only the fields the template uses (the admin API takes JSON, so never trust its shape).
export function normalizeIssue(raw) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) throw new IssueError('issue is required');
  const rec = raw.record || {};
  return {
    id: (() => {const id = str(raw.id, 40, 'id'); if (!/^[a-z0-9][a-z0-9-]{2,39}$/.test(id)) throw new IssueError('issue.id must be lowercase letters, numbers and dashes, e.g. weekly-2026-12-07'); return id;})(),
    week_label: str(raw.week_label, 60, 'week_label'),
    intro: raw.intro == null ? '' : str(raw.intro, 400, 'intro'),
    record: {wins: num(rec.wins, 'record.wins'), losses: num(rec.losses, 'record.losses'), ot_losses: num(rec.ot_losses, 'record.ot_losses'), points: num(rec.points, 'record.points'),
      division_rank: num(rec.division_rank, 'record.division_rank'), streak: rec.streak == null ? '' : str(rec.streak, 12, 'record.streak')},
    results: list(raw.results, 7, 'results').map(g => ({date: str(g.date, 30, 'results.date'), opponent: str(g.opponent, 40, 'results.opponent'), home: !!g.home,
      outcome: str(g.outcome, 8, 'results.outcome'), score: str(g.score, 20, 'results.score')})),
    scorers: list(raw.scorers, 5, 'scorers').map(p => ({name: str(p.name, 40, 'scorers.name'), gp: num(p.gp, 'scorers.gp'), g: num(p.g, 'scorers.g'), a: num(p.a, 'scorers.a'), pts: num(p.pts, 'scorers.pts')})),
    goalies: list(raw.goalies, 3, 'goalies').map(p => ({name: str(p.name, 40, 'goalies.name'), gp: num(p.gp, 'goalies.gp'), saves: num(p.saves, 'goalies.saves'), shots: num(p.shots, 'goalies.shots'), ga: num(p.ga, 'goalies.ga')})),
    next_games: list(raw.next_games, 7, 'next_games').map(g => ({date: str(g.date, 30, 'next_games.date'), opponent: str(g.opponent, 40, 'next_games.opponent'), home: !!g.home, time: str(g.time, 20, 'next_games.time')})),
    standings: list(raw.standings, 8, 'standings').map(t => ({rank: num(t.rank, 'standings.rank'), team: str(t.team, 40, 'standings.team'), gp: num(t.gp, 'standings.gp'), w: num(t.w, 'standings.w'),
      l: num(t.l, 'standings.l'), otl: num(t.otl, 'standings.otl'), pts: num(t.pts, 'standings.pts'), us: !!t.us})),
  };
}

const pct = (s, sh) => sh ? (s / sh).toFixed(3).replace(/^0/, '') : '-';
const th = t => `<th align="left" style="padding:6px 8px;color:${MUTED};font-size:12px;font-weight:600;text-transform:uppercase;letter-spacing:.04em;border-bottom:1px solid #27406e">${t}</th>`;
const td = (t, extra = '') => `<td style="padding:7px 8px;border-bottom:1px solid #1d3560;${extra}">${t}</td>`;
const section = (title, body) => `<tr><td style="padding:22px 24px 0"><h2 style="margin:0 0 10px;font-size:18px;line-height:1.25;color:${COPPER}">${title}</h2>${body}</td></tr>`;
const table = (head, rows) => `<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;font-size:14px;color:${TEXT}"><tr>${head.map(th).join('')}</tr>${rows.join('')}</table>`;

export function renderWeekly(rawIssue, {unsubscribeUrl, mailingAddress, test = false} = {}) {
  const i = normalizeIssue(rawIssue), r = i.record;
  const unsub = unsubscribeUrl || SITE + '/privacy.html#newsletter', address = mailingAddress || ADDRESS_PLACEHOLDER;
  const subject = `${test ? '[TEST] ' : ''}Oilers week in review: ${i.week_label} (${r.wins}-${r.losses}-${r.ot_losses})`;
  const results = i.results.length ? table(['Date', 'Opponent', 'Result', 'Score'], i.results.map(g =>
    `<tr>${td(esc(g.date))}${td(esc((g.home ? 'vs ' : '@ ') + g.opponent))}${td('<b>' + esc(g.outcome) + '</b>')}${td(esc(g.score))}</tr>`)) : `<p style="margin:0;color:${MUTED}">No games this week.</p>`;
  const scorers = table(['Player', 'GP', 'G', 'A', 'PTS'], i.scorers.map(p => `<tr>${td(esc(p.name))}${td(p.gp)}${td(p.g)}${td(p.a)}${td('<b>' + p.pts + '</b>')}</tr>`));
  const goalies = table(['Goalie', 'GP', 'SV', 'SA', 'SV%', 'GA'], i.goalies.map(p => `<tr>${td(esc(p.name))}${td(p.gp)}${td(p.saves)}${td(p.shots)}${td('<b>' + pct(p.saves, p.shots) + '</b>')}${td(p.ga)}</tr>`));
  const next = i.next_games.length ? table(['Date', 'Opponent', 'Puck drop'], i.next_games.map(g =>
    `<tr>${td(esc(g.date))}${td(esc((g.home ? 'vs ' : '@ ') + g.opponent))}${td(esc(g.time))}</tr>`)) : `<p style="margin:0;color:${MUTED}">No games scheduled next week.</p>`;
  const stand = table(['#', 'Team', 'GP', 'W', 'L', 'OTL', 'PTS'], i.standings.map(t => {
    const hi = t.us ? `background:#1d3560;color:${COPPER};font-weight:700;` : '';
    return `<tr>${td(t.rank, hi)}${td(esc(t.team), hi)}${td(t.gp, hi)}${td(t.w, hi)}${td(t.l, hi)}${td(t.otl, hi)}${td(t.pts, hi)}</tr>`;}));
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="dark light"><title>${esc(subject)}</title></head>
<body style="margin:0;padding:0;background:${NAVY};font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif">
<div style="display:none;max-height:0;overflow:hidden;opacity:0">${esc(`Edmonton is ${r.wins}-${r.losses}-${r.ot_losses} with ${r.points} points. Results, leaders and next week's games inside.`)}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:${NAVY}"><tr><td align="center" style="padding:16px 8px">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="width:100%;max-width:600px;background:${CARD};border:1px solid ${COPPER};border-radius:14px;color:${TEXT}">
<tr><td style="padding:24px 24px 8px"><div style="color:${COPPER};font-size:12px;letter-spacing:.12em;text-transform:uppercase;font-weight:700">The Copper &amp; Blue News</div>
<h1 style="margin:6px 0 4px;font-size:26px;line-height:1.2;color:${TEXT}">Oilers week in review</h1><div style="color:${MUTED};font-size:14px">${esc(i.week_label)}</div></td></tr>
<tr><td style="padding:12px 24px 0"><div style="background:${NAVY};border-radius:10px;padding:14px 16px;font-size:15px"><b style="font-size:22px;color:${COPPER}">${r.wins}-${r.losses}-${r.ot_losses}</b> &nbsp;${r.points} pts &middot; ${esc(ordinal(r.division_rank))} in the Pacific${r.streak ? ' &middot; ' + esc(r.streak) : ''}</div>${i.intro ? `<p style="margin:14px 0 0;font-size:15px;line-height:1.55">${esc(i.intro)}</p>` : ''}</td></tr>
${section("This week's results", results)}
${section('Top scorers (season)', scorers)}
${section('Goalie numbers (season)', goalies)}
${section("Next week's games", next)}
${section('Pacific Division standings', stand)}
<tr><td align="center" style="padding:24px"><a href="${SITE}/" style="display:inline-block;background:${COPPER};color:#fff;text-decoration:none;font-weight:700;padding:12px 22px;border-radius:999px">Open the Copper &amp; Blue News app</a></td></tr>
<tr><td style="padding:16px 24px 24px;border-top:1px solid #27406e;color:${MUTED};font-size:12px;line-height:1.6">You're getting this because you signed up for the game day email at copperandbluenews.com. Fan-run, not affiliated with the Edmonton Oilers or the NHL.<br>
<a href="${esc(unsub)}" style="color:#f4b37c">Unsubscribe</a> &middot; <a href="${SITE}/privacy.html#newsletter" style="color:#f4b37c">Privacy</a><br>The Copper &amp; Blue News, ${esc(address)}</td></tr>
</table></td></tr></table></body></html>`;
  const text = [`THE COPPER & BLUE NEWS: Oilers week in review (${i.week_label})`, '',
    `Record: ${r.wins}-${r.losses}-${r.ot_losses}, ${r.points} pts, ${ordinal(r.division_rank)} in the Pacific${r.streak ? ', ' + r.streak : ''}`, i.intro ? '\n' + i.intro : '', '',
    "THIS WEEK'S RESULTS", ...(i.results.length ? i.results.map(g => `- ${g.date} ${g.home ? 'vs' : '@'} ${g.opponent}: ${g.outcome} ${g.score}`) : ['- No games this week.']), '',
    'TOP SCORERS (SEASON)', ...i.scorers.map(p => `- ${p.name}: ${p.g} G, ${p.a} A, ${p.pts} PTS in ${p.gp} GP`), '',
    'GOALIES (SEASON)', ...i.goalies.map(p => `- ${p.name}: ${p.saves}/${p.shots} saves (${pct(p.saves, p.shots)}), ${p.ga} GA in ${p.gp} GP`), '',
    "NEXT WEEK'S GAMES", ...(i.next_games.length ? i.next_games.map(g => `- ${g.date} ${g.home ? 'vs' : '@'} ${g.opponent}, ${g.time}`) : ['- No games scheduled.']), '',
    'PACIFIC DIVISION', ...i.standings.map(t => `${t.rank}. ${t.team}: ${t.gp} GP, ${t.w}-${t.l}-${t.otl}, ${t.pts} pts${t.us ? '  <- Oilers' : ''}`), '',
    `Open the app: ${SITE}/`, '', `Unsubscribe: ${unsub}`, `The Copper & Blue News, ${address}`].join('\n');
  return {subject, html, text};
}
function ordinal(n) {const s = ['th', 'st', 'nd', 'rd'], v = n % 100; return n + (s[(v - 20) % 10] || s[v] || s[0]);}
