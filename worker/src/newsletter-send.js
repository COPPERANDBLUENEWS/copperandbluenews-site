// Admin-only newsletter delivery through Resend (https://resend.com). Nothing here runs on a schedule and nothing
// sends unless an admin POSTs mode "send" with the exact confirmation phrase. Default mode is a dry run.
import * as newsletter from './newsletter.js';
import {renderWeekly, normalizeIssue, UNSUB_BASE, ADDRESS_PLACEHOLDER, IssueError} from './newsletter-email.js';

const RESEND_BATCH = 'https://api.resend.com/emails/batch', RESEND_ONE = 'https://api.resend.com/emails';
const DAILY_CAP = 100; // Resend free plan: 100 transactional emails per UTC day
const EMAIL_RE = /^[^\s@<>"]+@[^\s@<>"]+\.[^\s@<>"]+$/;
export class SendError extends Error {constructor(status, message) {super(message); this.status = status;}}

const fromAddress = env => env.NEWSLETTER_FROM || 'The Copper & Blue News <news@copperandbluenews.com>';
const addressConfigured = env => typeof env.NEWSLETTER_MAILING_ADDRESS === 'string' && env.NEWSLETTER_MAILING_ADDRESS.trim().length > 8 && !env.NEWSLETTER_MAILING_ADDRESS.includes(ADDRESS_PLACEHOLDER);
const sentKey = issueId => 'nlsent:' + issueId;

async function resend(env, url, body, idempotencyKey) {
  const r = await fetch(url, {method: 'POST', headers: {Authorization: 'Bearer ' + env.RESEND_API_KEY, 'Content-Type': 'application/json', 'Idempotency-Key': idempotencyKey}, body: JSON.stringify(body)});
  if (!r.ok) {
    let detail = ''; try {detail = (await r.json()).message || '';} catch {}
    throw new SendError(r.status === 429 ? 429 : 502, `Resend rejected the send (${r.status}). ${String(detail).slice(0, 200)}`);
  }
  return r.json();
}
const PLACEHOLDER = 'https://unsubscribe.invalid/UNSUBSCRIBE_URL'; // swapped per recipient; rendering once keeps CPU low on the Workers Free plan
const message = (env, issue, to, unsubscribeUrl, test, rendered) => {
  const {subject, html, text} = rendered || renderWeekly(issue, {unsubscribeUrl, mailingAddress: addressConfigured(env) ? env.NEWSLETTER_MAILING_ADDRESS.trim() : '', test});
  const swap = t => unsubscribeUrl && rendered ? t.split(PLACEHOLDER).join(unsubscribeUrl) : t;
  return {from: fromAddress(env), to: [to], subject, html: swap(html), text: swap(text), reply_to: env.NEWSLETTER_REPLY_TO || undefined,
    headers: unsubscribeUrl ? {'List-Unsubscribe': `<${unsubscribeUrl}>`, 'List-Unsubscribe-Post': 'List-Unsubscribe=One-Click'} : undefined};
};

// body: {issue, mode: "dry-run" | "test" | "send", to (test only), confirm (send only), max (send only, default and cap 100)}
export async function handle(body, env) {
  if (!body || typeof body !== 'object') throw new SendError(400, 'JSON body required');
  const mode = body.mode || 'dry-run';
  if (!['dry-run', 'test', 'send'].includes(mode)) throw new SendError(400, 'mode must be dry-run, test or send');
  let issue; try {issue = normalizeIssue(body.issue);} catch (e) {if (e instanceof IssueError) throw new SendError(400, e.message); throw e;}
  const rows = (await newsletter.rows(env)).sort((a, b) => a.ts.localeCompare(b.ts));
  const already = new Set((await env.ALERTS_KV.get(sentKey(issue.id), 'json')) || []);
  const pending = rows.filter(r => !already.has(r.id));
  const readiness = {resend_api_key: !!env.RESEND_API_KEY, mailing_address: addressConfigured(env), from: fromAddress(env)};

  if (mode === 'dry-run') {
    const sample = renderWeekly(issue, {mailingAddress: readiness.mailing_address ? env.NEWSLETTER_MAILING_ADDRESS.trim() : ''});
    return {ok: true, mode, issue: issue.id, subject: sample.subject, subscribers: rows.length, already_sent: already.size, would_send: Math.min(pending.length, DAILY_CAP), ready: readiness, sent: 0};
  }
  if (!env.RESEND_API_KEY) throw new SendError(503, 'RESEND_API_KEY secret is not set');

  if (mode === 'test') {
    if (typeof body.to !== 'string' || !EMAIL_RE.test(body.to) || body.to.length > 254) throw new SendError(400, 'test mode needs "to": one email address');
    const out = await resend(env, RESEND_ONE, message(env, issue, body.to.trim(), '', true), `cbn-test-${issue.id}-${Date.now()}`);
    return {ok: true, mode, issue: issue.id, sent: 1, id: out.id};
  }

  // mode === 'send'
  if (body.confirm !== `SEND ${issue.id}`) throw new SendError(400, `To send to subscribers, set confirm to exactly "SEND ${issue.id}"`);
  if (!addressConfigured(env)) throw new SendError(503, 'NEWSLETTER_MAILING_ADDRESS is not set. A real mailing address (a PO box is fine) is required in every email footer.');
  const max = Math.min(Math.max(Math.floor(Number(body.max) || DAILY_CAP), 1), DAILY_CAP), batch = pending.slice(0, max);
  if (!batch.length) return {ok: true, mode, issue: issue.id, sent: 0, remaining: 0, note: 'Everyone on the list already received this issue.'};
  const rendered = renderWeekly(issue, {unsubscribeUrl: PLACEHOLDER, mailingAddress: env.NEWSLETTER_MAILING_ADDRESS.trim()}), msgs = [];
  for (const row of batch) msgs.push(message(env, issue, row.email, UNSUB_BASE + await newsletter.unsubscribeToken(env, row.id, row.ts), false, rendered));
  // Idempotency key is stable for the same issue and recipients, so a retried request cannot double-send within 24 hours.
  const idem = `cbn-${issue.id}-${batch[0].id.slice(0, 12)}-${batch.length}`;
  await resend(env, RESEND_BATCH, msgs, idem);
  for (const row of batch) already.add(row.id);
  await env.ALERTS_KV.put(sentKey(issue.id), JSON.stringify([...already]));
  return {ok: true, mode, issue: issue.id, sent: batch.length, remaining: pending.length - batch.length,
    note: pending.length > batch.length ? 'The free plan allows 100 emails per UTC day. Run the same request again after 00:00 UTC (5 PM PT) to reach the rest.' : 'Done.'};
}
